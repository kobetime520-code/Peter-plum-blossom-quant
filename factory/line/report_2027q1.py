"""factory/line/report_2027q1.py — 2027Q1 新魚池的戰報組裝（L7，right_tech_spec.md §2.4、附錄 A）

radar.main() 在 config.RADAR_POOL_SCHEME＝"2027Q1" 時走本檔；V9.9 舊格式流程不經過這裡。
R＝執行中的 radar 模組（由呼叫端傳入，不可在此 import radar：radar 以 __main__ 執行時會變成兩份全域狀態）。
"""
import json
import os
from datetime import date, timedelta

from factory import config as C
from factory import pool_keys as K
from factory.line import pool_identity as PI
from factory.line import quarter_pool as QP
from factory.line import theme_heat as TH
from factory.line.concentration import concentration_flags
from factory.line.price_only import cap_momentum, price_only_card
from factory.line.theme_line import run_theme_line
from factory.qc.exclusion import classify_exclusion, is_etf_like
from factory.qc.liquidity import liquidity_stats
from factory.warehouse import calendar as CAL
from factory.warehouse.api_budget import ApiBudget
from factory.warehouse.paths import in_path, out_path
from factory.warehouse.status_source import refresh_status

BUY, WATCH = "買入加碼", "靜候觀察"
INST = "TaiwanStockInstitutionalInvestorsBuySell"
ETF_CHIP_NOTE = "ETF 法人買賣含造市避險，籌碼條件僅供參考"
BUDGET_NOTE = "API 預算保護，籌碼資料暫缺"
RISK_CODES = ("X1", "X2a", "X2b", "X2c")     # X3 需 1 年日線，雷達只有 60 日，不在每日判斷


def _read(path):
    """(內容, 位元組)；缺檔或非 JSON 物件回 (None, None)。"""
    try:
        with open(path, "rb") as f:
            raw = f.read()
        doc = json.loads(raw.decode("utf-8-sig"))
        return (doc, raw) if isinstance(doc, dict) else (None, None)
    except (OSError, ValueError):
        return None, None


def _prev_quarter(q):
    y, n = QP._quarter_key(q)
    return f"{y}Q{n - 1}" if n > 1 else f"{y - 1}Q4"


def quarter_progress(quarter, today, holidays, review_start="", milestones=()) -> dict:
    """季度航段（首頁倒數用）：起訖交易日、總交易日數、已過與剩餘天數、節點位置、連休。
    季末當天剩 0；季初第一個交易日前已過 0。假日檔缺失或未涵蓋該年度 → 天數為 None，不以推估值冒充。"""
    y, n = QP._quarter_key(quarter)
    first = f"{y}-{n * 3 - 2:02d}-01"
    nxt = f"{y + (n == 4)}-{(n * 3) % 12 + 1:02d}-01"
    hol = holidays or set()
    start = first if CAL.is_trading_day(first, hol) else CAL.next_trading_day(first, hol)
    end = CAL.prev_trading_day(nxt, hol)
    out = {"quarter": quarter, "start": start, "end": end, "as_of": today, "review_start": review_start or None,
           "trading_days_total": None, "trading_days_elapsed": None, "trading_days_left": None,
           "calendar_days_left": max(0, (date.fromisoformat(end) - date.fromisoformat(today)).days), "milestones": [], "closures": []}
    if not holidays or CAL.year_coverage_warnings(hol, [first]):
        return out

    def day_no(d):
        return CAL.trading_days_between(start, d, hol) + int(d >= start)
    total = day_no(end)
    d, gap = date.fromisoformat(start), []
    while d <= date.fromisoformat(end):          # 連休：連續 5 天以上沒有交易（春節）
        if CAL.is_trading_day(d.isoformat(), hol):
            if len(gap) >= 5:
                out["closures"].append({"from": gap[0], "to": gap[-1]})
            gap = []
        else:
            gap.append(d.isoformat())
        d += timedelta(days=1)
    done = min(max(day_no(today), 0), total)
    out.update(trading_days_total=total, trading_days_elapsed=done, trading_days_left=total - done,
               milestones=[{"date": d, "label": t, "day": day_no(d)} for d, t in milestones if start <= d <= end])
    return out


class Report2027Q1:
    def __init__(self, R, today):
        self.R, self.today = R, today
        q = C.WATCHLIST_QUARTER
        cur, prev = (in_path(f"watchlist/{x}.json") for x in (q, _prev_quarter(q)))
        self.self_ids = list(dict.fromkeys(R.V10_SELF_POOL))
        self.wl = wl = QP.load_watchlist(cur, prev, today, self_ids=set(self.self_ids))
        doc, _ = _read({"current": cur, "previous": prev}.get(wl["source"], ""))
        # 載入器已驗證過的同一份內容才取附屬名單；讀兩次之間被換檔就不用
        self.doc = doc if doc and QP.canonical_content_hash(doc) == wl["content_hash"] else {}
        self.members = QP.active_members(wl, today)
        self.universe = R._v10_universe()
        self.theme_of = {s: t for t, cfg in self.universe.items() for g in cfg["groups"].values() for s in g}
        noms = [n for n in self.doc.get("nominations") or [] if n.get("approved_by")][:10]
        fixed = set(self.self_ids) | {m["stock_id"] for m in self.members}
        self.reserves = [r for r in (self.doc.get("reserves") or []) + noms if r["stock_id"] not in fixed]
        if wl["fallback"]:
            # 無當季名單：舊名單中沒有其他去處的個股仍列出（G5 舊名單不得消失）
            shown = fixed | set(self.theme_of) | set(R.JIEFU_ETF_POOL)
            old = [s for v in K.LEGACY_MEMBERSHIP.values() for s in v]
            self.migration = [s for s in dict.fromkeys(old) if s not in shown]
        else:
            self.migration = [m["stock_id"] for m in self.doc.get("migration_watch") or [] if m["until"] >= today]

        self.events_file = f"watchlist/events_{q}.json"
        self.events, _ = _read(in_path(self.events_file))
        self.event_warnings = [] if self.events else ["事件檔缺漏或無法讀取：事件警示未查核"]
        path = os.environ.get("DREAMSTOCK_HOLIDAY_FILE", CAL.DEFAULT_HOLIDAY_FILE)
        self.holidays = CAL.load_holidays(path) or None
        name = f"watchlist/status_{q}.json"
        if C.QC_STATUS_FETCH:
            refresh = refresh_status(R.requests, R.datetime.utcnow() + timedelta(hours=8), in_path(name), out_path(name))
            self.status = refresh if refresh["fetched_at"][:10] == today else None
        else:
            self.status = self._today_only(name, "fetched_at")
        self.manual = self._today_only(f"watchlist/manual_exclusions_{q}.json", "checked_at")

        self.budget = ApiBudget.radar_budget()
        self.skipped, self.notes = [], list(wl["warnings"])
        if len(self.self_ids) > C.SELF_POOL_MAX:
            self.notes.append(f"自選 {len(self.self_ids)} 檔，超過 {C.SELF_POOL_MAX} 檔（只提示、不截斷）")
        prev_report, _ = _read(in_path("plum_blossom_data.json"))
        self.beta_prev = (((prev_report or {}).get("run_stats") or {}).get("theme_line") or {}).get("beta_state") or {}

    def _today_only(self, name, stamp):
        """處置股快照與人工核對只在當天有效；過期一律當作未查核，不拿舊資料證明今天沒事。"""
        doc, _ = _read(in_path(name))
        return doc if doc and str(doc.get(stamp, ""))[:10] == self.today else None

    def price_sids(self) -> list:
        """全市場掃描以外也要下載股價的代碼。"""
        return list(dict.fromkeys(
            list(self.R.JIEFU_ETF_POOL) + self.self_ids + [m["stock_id"] for m in self.members] + list(self.theme_of)
            + [r["stock_id"] for r in self.reserves] + self.migration))

    # ------------------------------------------------------------ 資料與製卡
    def fetch(self, dataset, start, sid, priority):
        """(資料, 是否被預算或額度擋下)。每次送出前（含重試）都檢查：軟上限後只放行核心池，到硬上限一律不送。
        快取命中不受預算限制。"""
        budget = self.budget
        df = self.R.fetch_finmind(dataset, start, self.today, sid, allow=lambda used: budget.allow(used, priority))
        blocked = bool(df.attrs.get("api_blocked"))
        if blocked:
            self.skipped.append(sid)
        return df, blocked

    def fetch_momentum(self, start_30d, sid):
        return self.fetch(INST, start_30d, sid, K.POOL_PRIORITY[K.KEY_MOMENTUM])

    def _price(self, sid, priority=None):
        """priority=None：候補／遷移觀察，只用 yfinance，不得動用 FinMind。"""
        df = self.dfs.get(sid)
        if df is None or df.empty:
            df = self.R.download_yf_data_single(sid, self.market_map)
            if (df is None or df.empty) and priority is not None:
                df, _ = self.fetch("TaiwanStockPrice", self.start_60d, sid, priority)
            if df is not None and not df.empty:
                self.dfs[sid] = df
        return df

    def _names(self, sid):
        yf_info = {"industry": self.yf_ind.get(sid, ""), "sector": self.yf_sec.get(sid, "")}
        return self.name_map.get(sid, sid), self.industry_map.get(sid, "未分類"), yf_info

    def card(self, sid, priority, hedge=False):
        name, ind, yf_info = self._names(sid)
        calls = self.R._api_calls_count
        df = self._price(sid, priority)
        inst, blocked = self.fetch(INST, self.start_30d, sid, priority)
        c = self.R.calculate_stock_data(sid, name, ind, df, inst, force_show=True, yf_info=yf_info)
        if hedge:
            c = self.R._apply_jiefu_etf_signal(self.R._apply_jiefu_risk_params(c))
        c = self.R._apply_trading_halt_guard(c, self.latest)
        if blocked:
            c["data_note"] = "；".join(filter(None, [c.get("data_note"), BUDGET_NOTE]))
        c["closes_21d"] = self.R._recent_closes(df)
        if self.R._api_calls_count > calls:
            self.R.time.sleep(0.5)
        return c

    def price_cards(self, sids):
        out = []
        for sid in sids:
            name, ind, yf_info = self._names(sid)
            c = price_only_card(self.R.calculate_stock_data, sid, name, ind, self._price(sid), yf_info)
            if c:
                out.append(self.R._apply_trading_halt_guard(c, self.latest))
        return out

    def risk(self, sid):
        """今天可判的守門旗標（只標示）。回傳 (命中碼, 未查核碼)。"""
        st = QP.status_codes_for(self.status, sid, self.market_map.get(sid))
        man = None
        if self.manual:
            ex = {str(e["stock_id"]) for e in self.manual.get("excluded") or []}
            man = QP.manual_codes_for(ex, {str(s) for s in self.manual.get("checked_ids") or []} | ex, sid)
        r = classify_exclusion(sid, self.dfs.get(sid), latest_trade_date=self.latest,
                               industry_category=self.industry_map.get(sid), status_codes=st, manual_codes=man,
                               mode="flag", allow_etf=True, min_listing_days=0)
        return [c for c in r.codes if c in RISK_CODES], list(r.unverified)

    @staticmethod
    def hold(card, keep_raw=True):
        if keep_raw:
            card["raw_action"] = card["action"]
        card["action"] = WATCH
        return card

    # ------------------------------------------------------------ 各池
    def _quarter(self):
        fallback = self.wl["fallback"]
        mode = "none" if fallback else C.QUARTER_SIGNAL_MODE
        twii = QP.twii_freeze_of(self.wl["benchmark_freeze"])
        cards = []
        for m in self.members:
            c = self.card(m["stock_id"], K.POOL_PRIORITY[K.KEY_QUARTER])
            f = QP.quarter_card_fields(m, c, twii, self.regime.get("twii_close") or None)
            c.update({"q_badge": "🧭" + self.wl["quarter"][-2:], "q_rank": m.get("rank"), "q_score": m.get("q_score"),
                      "freeze_price": f["freeze_price"], "q_return_since_freeze": f["q_return_since_freeze"],
                      "q_excess_vs_twii": f["q_excess_vs_twii"], "reason": m.get("reason"),
                      "theme": m["theme_final"], "subcat": m["subcat_final"], "signal_mode": mode})
            if mode != "live":
                self.hold(c)
            cards.append(c)
        return cards

    def _theme_universe(self):
        memo, out = {}, {}
        tiers = {s: t for t, ids in self.R.PASSIVE_KAWA_TIERS.items() for s in ids}
        for theme, cfg in self.universe.items():
            cards = []
            for group, sids in cfg["groups"].items():
                for sid in sids:
                    if sid not in memo:
                        memo[sid] = self.hold(self.card(sid, K.POOL_PRIORITY[K.KEY_UNIVERSE]))
                    c = dict(memo[sid], theme=theme, subcat=group, signal_mode="none")
                    if theme == K.UNIVERSE_PASSIVE_THEME:
                        c["tier"] = tiers[sid]
                    cards.append(c)
            out[theme] = {"icon": cfg["icon"], "stocks": cards}
        return out

    def _theme_line(self, theme_watch):
        try:
            heat, mean = TH.heat_report(theme_watch)
        except Exception as e:                      # 熱度算不出來不擋整份戰報；run_stats 會標 heat_error
            print(f"  - ⚠️ 題材熱度計算失敗，全部視為盤整：{type(e).__name__}")
            heat, mean = None, None
        on, state = TH.beta_mode(mean, C.THEME_BETA_THRESHOLD, self.beta_prev, C.THEME_BETA_RELEASE_DAYS, self.latest)
        exempt = TH.beta_exempt_themes(heat or {}, mean, C.THEME_BETA_EXEMPT_GAP) if on else set()
        params = {"total_cap": C.THEME_LINE_TOTAL_CAP, "theme_cap": C.THEME_LINE_THEME_CAP,
                  "subcat_cap": C.THEME_LINE_SUBCAT_CAP, "min_lots": C.LIQ_MIN_LOTS,
                  "min_value_ntd": C.LIQ_MIN_VALUE_NTD, "window": C.LIQ_WINDOW}
        liq = {s: liquidity_stats(self.dfs.get(s), C.LIQ_WINDOW) for s in self.theme_of}
        picks, stats = run_theme_line(theme_watch, heat, {"on": on, "exempt": exempt}, self.regime["rsi_ceiling"],
                                      liq, params)
        for c in picks:
            c["signal_mode"] = "live" if C.THEME_LINE_LIVE else "shadow"
            c["action"] = c["line_action"] if C.THEME_LINE_LIVE else WATCH
        stats.update({"mean_corr": mean, "beta_exempt": sorted(exempt), "beta_state": state})
        return picks, stats, heat or {}, on

    def _decorate(self, pools, theme_watch, momentum_all):
        """全部卡片共通欄位：標籤、舊池來源、事件警示。"""
        in_momentum = {c["stock_id"] for c in momentum_all}
        groups = list(pools.items()) + [(K.KEY_UNIVERSE, t["stocks"]) for t in theme_watch.values()]
        active, cache = {}, {}
        for key, cards in groups:
            for c in cards:
                sid = c["stock_id"]
                c["theme_tag"] = self.R._v10_theme_tag(sid, c.get("theme_tag") or "📌 其他")
                old = PI.legacy_pool_of(sid, K.LEGACY_MEMBERSHIP, K.LEGACY_POOL_PRIORITY, sid in in_momentum)
                c["legacy_pool"] = old
                if old:
                    c["legacy_source_label"] = K.LEGACY_DISPLAY_SHORT[old]
                if self.events is None:
                    continue
                theme = c.get("theme") or self.theme_of.get(sid)
                if (key, sid, theme) not in cache:
                    cache[key, sid, theme] = QP.event_flags_report(
                        {"stock_id": sid, "theme": theme}, key, self.events, self.today, self.holidays)
                rep = cache[key, sid, theme]
                for w in rep["warnings"]:
                    if w not in self.event_warnings:
                        self.event_warnings.append(w)
                if rep["flags"]:
                    c["event_flags"] = [dict(f) for f in rep["flags"]]
                    active.update({f["id"]: None for f in rep["flags"]})
        return list(active)

    # ------------------------------------------------------------ 組裝
    def build(self, *, dfs, latest, market_pool, history, regime, name_map, industry_map, market_map,
              yf_ind, yf_sec, start_30d, start_60d, gates) -> dict:
        """market_pool：已排序、未截斷，且記憶海已依它寫入。回傳完整戰報 dict。"""
        self.dfs, self.latest, self.regime = dfs, latest, regime
        self.name_map, self.industry_map, self.market_map = name_map, industry_map, market_map
        self.yf_ind, self.yf_sec, self.start_30d, self.start_60d = yf_ind, yf_sec, start_30d, start_60d
        R, P = self.R, K.POOL_PRIORITY

        # 同分時全市場掃描順序不固定，補次序讓截斷結果可重現
        market_pool.sort(key=lambda c: (-c.get("strength_score", 0), -(c.get("vol_ratio") or 0), c["stock_id"]))
        momentum, dropped = cap_momentum(market_pool, C.MOMENTUM_CAP)
        for c in momentum:
            c["signal_mode"] = "live"
            badge = R._persistence_badge(history.get(c["stock_id"]), self.today)
            if badge:
                c["persistence_badge"] = badge
        hedge = [dict(self.card(s, P[K.KEY_HEDGE], hedge=True), signal_mode="live") for s in R.JIEFU_ETF_POOL]
        own = [dict(self.card(s, P[K.KEY_SELF]), signal_mode="live") for s in self.self_ids]
        quarter = self._quarter()
        theme_watch = self._theme_universe()
        picks, line_stats, heat, beta = self._theme_line(theme_watch)
        pools = {K.KEY_HEDGE: hedge, K.KEY_SELF: own, K.KEY_QUARTER: quarter, K.KEY_THEME_LINE: picks,
                 K.KEY_MOMENTUM: momentum,
                 K.KEY_RESERVE: self.price_cards([r["stock_id"] for r in self.reserves]),
                 K.KEY_MIGRATION: self.price_cards(self.migration)}
        info = {r["stock_id"]: r for r in self.reserves}
        for c in pools[K.KEY_RESERVE]:           # 候補序號、分數、理由與提名人，只供顯示
            r = info[c["stock_id"]]
            c.update({k: v for k, v in (("q_rank", r.get("rank")), ("q_score", r.get("q_score")),
                                        ("reason", r.get("reason")), ("subcat", r.get("subcat_final")),
                                        ("nominated_by", r.get("nominated_by"))) if v is not None})
        active_events = self._decorate(pools, theme_watch, market_pool)

        unverified = {}
        crowd = concentration_flags(own, C.Q_SUBCAT_CAP, subcat_key="theme_tag")
        for key in (K.KEY_SELF, K.KEY_QUARTER):
            for c in pools[key]:
                sid = c["stock_id"]
                hits, missing = self.risk(sid)
                flags = hits + (crowd.get(sid, []) if key == K.KEY_SELF else [])
                if flags:
                    c["risk_flags"] = flags
                if missing:
                    unverified[sid] = missing
                if key == K.KEY_SELF and is_etf_like(sid, self.industry_map.get(sid)):
                    c["chip_note"] = ETF_CHIP_NOTE
        for key, cards in pools.items():
            if key != K.KEY_THEME_LINE:
                for c in cards:
                    c.pop("closes_21d", None)     # 只供題材熱度與 Grace 使用
        PI.assign_primary_pool(pools, theme_watch, K.POOL_LAYERS, K.POOL_PRIORITY)

        ratio, by_pool = R._dashboard_signal_stats(pools, K.POOL_SCHEME)
        inds = {}
        for c in market_pool:
            inds[c.get("industry", "未分類")] = inds.get(c.get("industry", "未分類"), 0) + 1
        wl, doc = self.wl, self.doc
        output = {
            "pool_scheme": K.POOL_SCHEME, "schema_version": K.SCHEMA_VERSION, "engine_version": R.RADAR_VERSION,
            "latest_trade_date": latest, "market_regime": regime,
            "dashboard_stats": {
                "industry_distribution": [{"industry": k, "count": v}
                                          for k, v in sorted(inds.items(), key=lambda x: -x[1])[:12]],
                "action_ratio": ratio, "pool_buy_stats": by_pool, "ocean_total": len(market_pool)},
            "pools": pools, "theme_watch": theme_watch, "theme_heat": heat, "beta_mode": beta,
            "pool_meta": PI.build_pool_meta(K.POOL_LAYERS, K.POOL_PRIORITY, K.POOL_DISPLAY_NAMES, K.POOL_CAPS,
                                            K.POOL_SIGNAL_MODE, K.LEGACY_TO_NEW),
            "legacy_pool_map": K.LEGACY_TO_NEW,
            "watchlist_meta": {
                "quarter": wl["quarter"], "status": doc.get("status", "missing"),
                "rule_version": doc.get("rule_version"), "frozen_at": doc.get("frozen_at"),
                "content_hash": wl["content_hash"],
                "base_date": doc.get("base_date"), "members_n": len(wl["members"]), "active_n": len(self.members),
                "fallback": wl["fallback"], "blocking": wl["blocking"], "warnings": self.notes,
                "changes": [{k: ch.get(k) for k in ("date", "type", "stock_id", "trigger", "replaced_by")}
                            for ch in wl["changes"] if ch["date"] <= self.today]},
            "quarter_meta": quarter_progress(C.WATCHLIST_QUARTER, self.today, self.holidays,
                                             C.QUARTER_REVIEW_START, C.QUARTER_MILESTONES),
            "events_meta": {"file": self.events_file, "version": (self.events or {}).get("version"),
                            "active_events": active_events, "warnings": self.event_warnings},
            "run_stats": {
                "api_calls": R._api_calls_count, "cache_hits": R._cache_hits_count,
                "api_budget": {"soft": self.budget.soft, "hard": self.budget.hard, "skipped": self.skipped,
                               "sent": R._api_calls_count, "zone": self.budget.zone(R._api_calls_count),
                               "stopped": R._finmind_stop or None},
                "momentum": {**gates, "before_cap": len(market_pool), "after_cap": len(momentum),
                             "dropped": [c["stock_id"] for c in dropped]},
                "theme_line": line_stats,
                "quarter": {"members": len(wl["members"]), "active": len(self.members), "fallback": wl["fallback"],
                            "overlap": wl["overlap"], "transfers": wl["transfers"],
                            "excluded_x": {c["stock_id"]: c["risk_flags"] for c in quarter if c.get("risk_flags")}},
                "unverified": unverified},
        }
        K.validate_pool_scheme(output)
        return output
