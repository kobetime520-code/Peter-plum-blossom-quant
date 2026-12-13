"""
aftersales/data_audit.py — V9.9 歷史訊號回測：資料品質稽核（2026-12-13）

規格正本：docs/05_Team_stock/V10_藍圖/05_V9.9_回測規劃.md 第五節 12/13 列（完成標準：缺價率 < 5%，否則列警語）、
          第六節 R5（停牌汙染）。

性質：純讀取。讀 git 歷史戰報（replay_loader）、價格快取（aftersales/.cache/prices.parquet）、
      本機 finmind_info_cache.json；FinMind 0 次、不連網、不推送。
輸出：aftersales/data_audit_report.json（進版控）＋ aftersales/data_audit_summary.md（人讀摘要，進版控）。

主樣本買入訊號＝訊號日 ≥ --since 的「買入加碼」卡，池別限汪洋／猛虎／四個固定池（與 replay_loader.buy_stock_ids 同口徑，
但此處保留 signal_paused 卡以便 E 項回溯）；以 (signal_date, stock_id) 去重為「訊號」，卡片數另列。

檢查項：
  A 缺價       快取無價格的代碼、受影響買入卡數與占比、可能原因（本機資訊快取推斷，無法確認標【資料不足】）
  B 日期對齊   交易日曆＝^TWII 日期；T+1 進場日是否存在於個股序列；T+1～T+h（h=5/10/20）是否完整；未成熟數
  C 價格一致性 戰報卡片 close vs 快取同日 close／adj_close，差異 > 1% 的比例與清單
  D 公司行動   |開盤／前收 − 1| > 10% 的跳空事件；影響買入訊號窗口者列 manual_review（6173 必列）
  E 停牌汙染   V9.5 守門規則回溯：卡片 volume == 0 或 price_date 落後訊號日 → 應改判靜候觀察（10-18 前）

用法：
  python aftersales/data_audit.py --since 2026-07-07
"""
import argparse
import json
import os
import sys
from collections import Counter, defaultdict
from datetime import datetime

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

REPORT_JSON = os.path.join(_HERE, "data_audit_report.json")
SUMMARY_MD = os.path.join(_HERE, "data_audit_summary.md")
INFO_CACHE = os.path.join(_ROOT, "finmind_info_cache.json")

HORIZONS = (5, 10, 20)
PRICE_DIFF_TOL = 0.01          # C：差異 > 1% 視為不一致
GAP_THRESHOLD = 0.10           # D：台股漲跌幅上限 10%，超過多半是公司行動
HALT_GUARD_CUTOFF = "2026-10-18"   # V9.5 上線日；之前的訊號未經守門
MISSING_RATE_LIMIT = 0.05      # 12/13 完成標準
MUST_REVIEW = {"6173": "信昌電 2026-10 現金減資 6%：10/7–10/16 停牌、10/19 復牌"}

# DQS 權重（合計 100）；各項分數＝100 ×（1 − 不良率），不良率定義見 dqs()
DQS_WEIGHTS = {"A": 30, "B": 25, "C": 20, "D": 10, "E": 15}


# ───────────────────────── 純函式（tests/test_data_audit.py 直接驗） ─────────────────────────

def next_trading_day(calendar, d):
    """calendar：已排序的 'YYYY-MM-DD' 字串 list。回傳 d 之後第一個交易日；無則 None。"""
    import bisect
    i = bisect.bisect_right(calendar, d)
    return calendar[i] if i < len(calendar) else None


def window_check(calendar, stock_days, signal_date, horizons=HORIZONS):
    """
    B 項判定。stock_days：{date: volume}（該股快取有價格的日子）。
    回傳 dict：
      entry_day        T+1（日曆）；None＝資料尚未到 T+1（未成熟）
      entry_ok         T+1 存在於個股序列
      entry_zero_vol   T+1 有列但量 0（停牌補列）
      mature[h]        日曆上 T+h 已存在
      complete[h]      已成熟且 T+1..T+h 全部有列
      missing_days[h]  T+1..T+h 中個股缺列的日子
      zero_vol_days[h] T+1..T+h 中個股量 0 的日子
    """
    import bisect
    i = bisect.bisect_right(calendar, signal_date)
    out = {"entry_day": calendar[i] if i < len(calendar) else None}
    out["entry_ok"] = out["entry_day"] is not None and out["entry_day"] in stock_days
    out["entry_zero_vol"] = bool(out["entry_ok"] and (stock_days.get(out["entry_day"]) or 0) == 0)
    out["mature"], out["complete"], out["missing_days"], out["zero_vol_days"] = {}, {}, {}, {}
    for h in horizons:
        win = calendar[i:i + h]
        mature = len(win) == h
        miss = [d for d in win if d not in stock_days]
        zero = [d for d in win if d in stock_days and (stock_days.get(d) or 0) == 0]
        out["mature"][h] = mature
        out["complete"][h] = mature and not miss
        out["missing_days"][h] = miss
        out["zero_vol_days"][h] = zero
    return out


def price_diff(card_close, cache_close, tol=PRICE_DIFF_TOL):
    """C 項判定：回傳 (相對差異, 是否超過 tol)；任一方無法轉數值或快取 ≤ 0 → (None, None)。"""
    try:
        a, b = float(card_close), float(cache_close)
    except (TypeError, ValueError):
        return None, None
    if b <= 0 or a != a or b != b:
        return None, None
    rel = a / b - 1.0
    return rel, round(abs(rel), 6) > tol       # 取 6 位小數避免 101/100−1 的浮點誤差


def detect_gaps(series, threshold=GAP_THRESHOLD):
    """
    D 項判定。series：依日期排序的 [(date, open, close, volume)]。
    以「前一個有量交易日的收盤」為前收（跳過量 0 的停牌補列），開盤 / 前收 − 1 的絕對值 > threshold 即事件。
    回傳 [{"date", "prev_date", "prev_close", "open", "gap"}]。
    """
    events, prev = [], None
    for d, o, c, v in series:
        if prev is not None and o is not None and o == o and prev[1] > 0:
            gap = o / prev[1] - 1.0
            # 取 4 位小數再比：漲跌停價向下取跳動單位，真實漲跌停 ≤ 10%，避免 159.5/145 的浮點誤差誤判
            if round(abs(gap), 4) > threshold and (v or 0) > 0:
                events.append({"date": d, "prev_date": prev[0], "prev_close": round(prev[1], 4),
                               "open": round(o, 4), "gap": round(gap, 4)})
        if c is not None and c == c and (v or 0) > 0:
            prev = (d, c)
    return events


def tw_tick(price):
    """台股個股（非 ETF）升降單位。"""
    if price < 10:
        return 0.01
    if price < 50:
        return 0.05
    if price < 100:
        return 0.1
    if price < 500:
        return 0.5
    if price < 1000:
        return 1.0
    return 5.0


def off_tick(price, eps=1e-4):
    """價格不在台股升降單位格點上 → Yahoo 事後乘過股本調整係數（減資／股票股利／分割）。"""
    try:
        p = float(price)
    except (TypeError, ValueError):
        return False
    if p != p or p <= 0:
        return False
    q = p / tw_tick(p)
    return abs(q - round(q)) > eps


def capital_adjust_boundary(series, min_off=3):
    """
    D 項補充：Yahoo「Close」對股本事件（減資、股票股利、分割）會回溯乘係數，事件日前的價格因此落在非跳動單位上，
    事件日後恢復正常。series：[(date, open, close, volume)]，依日期排序。
    回傳 {"date": 事件日（最後一個非格點收盤的下一列）, "last_off_tick": …, "off_tick_days": n} 或 None。
    非格點天數 < min_off 視為雜訊；最後一列仍非格點（事件未出現在序列內）回傳 date=None。
    """
    off = [i for i, (_, _, c, v) in enumerate(series) if (v or 0) > 0 and off_tick(c)]
    if len(off) < min_off:
        return None
    last = off[-1]
    nxt = series[last + 1][0] if last + 1 < len(series) else None
    return {"date": nxt, "last_off_tick": series[last][0], "off_tick_days": len(off)}


def halt_guard_retro(card_volume, price_date, signal_date):
    """
    E 項：V9.5 `_apply_trading_halt_guard` 規則回溯（不 import radar 的函式，避免依賴其卡片結構）。
    回傳原因字串（'volume_zero'／'price_date_lag'）或 None。量欄位缺值不視為 0。
    """
    try:
        if card_volume is not None and float(card_volume) == 0:
            return "volume_zero"
    except (TypeError, ValueError):
        pass
    if isinstance(price_date, str) and price_date and not price_date.startswith("0000") \
            and isinstance(signal_date, str) and price_date < signal_date:
        return "price_date_lag"
    return None


def dqs(bad_rates, weights=DQS_WEIGHTS):
    """各項不良率（0–1）→ 加權分數（0–100，取一位小數）與各項分數。"""
    parts = {k: round(100 * (1 - min(max(bad_rates.get(k, 0.0), 0.0), 1.0)), 1) for k in weights}
    total = sum(parts[k] * w for k, w in weights.items()) / sum(weights.values())
    return round(total, 1), parts


# ───────────────────────── 資料準備 ─────────────────────────

def main_buy_cards(rows, since=None):
    from aftersales.replay_loader import BUY, OCEAN, TIGER, FIXED_POOLS
    pools = (OCEAN, TIGER, *FIXED_POOLS)
    return [r for r in rows if r["action"] == BUY and r["pool_norm"] in pools and r["stock_id"]
            and (since is None or r["signal_date"] >= since)]


def load_info(path=INFO_CACHE):
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        latest = d.get("date")
        return latest, {str(x.get("stock_id")): x for x in d.get("data") or [] if isinstance(x, dict)}
    except Exception:
        return None, {}


def _iso(ts):
    return ts.strftime("%Y-%m-%d")


# ───────────────────────── 各項稽核 ─────────────────────────

def audit_missing(cards, have_ids, info_latest, info, requested_ids):
    missing_ids = sorted(set(requested_ids) - set(have_ids))
    by_sid = defaultdict(list)
    for r in cards:
        by_sid[r["stock_id"]].append(r)
    affected = [r for r in cards if r["stock_id"] not in have_ids]
    detail = []
    for sid in missing_ids:
        rs = by_sid.get(sid, [])
        meta = info.get(sid) or {}
        last_listed = meta.get("date")
        if last_listed and info_latest and last_listed < info_latest:
            cause = (f"推斷：FinMind 股票資訊最後列名日 {last_listed}（全表最新 {info_latest}），"
                     f"之後未再列名 → 可能下市、合併或轉板改代碼【資料不足，未核對公告】")
        elif meta:
            cause = "本機資訊快取仍列名，yfinance .TW／.TWO 皆無資料【資料不足】"
        else:
            cause = "本機資訊快取無此代碼【資料不足】"
        names = sorted({r["stock_name"] for r in rs if r.get("stock_name")})
        detail.append({
            "stock_id": sid, "stock_name": names[0] if names else meta.get("stock_name"),
            "industry": meta.get("industry_category"), "listing_type": meta.get("type"),
            "info_last_listed": last_listed,
            "main_buy_cards": len(rs),
            "signal_dates": [min(r["signal_date"] for r in rs), max(r["signal_date"] for r in rs)] if rs else None,
            "pools": sorted({r["pool_norm"] for r in rs}),
            "possible_cause": cause,
        })
    code_rate = len(missing_ids) / len(requested_ids) if requested_ids else 0.0
    card_rate = len(affected) / len(cards) if cards else 0.0
    return {
        "requested_codes": len(requested_ids), "missing_codes": len(missing_ids),
        "missing_code_rate": round(code_rate, 4),
        "main_buy_cards": len(cards), "affected_main_buy_cards": len(affected),
        "affected_card_rate": round(card_rate, 4),
        "missing": detail,
        "status": "pass" if max(code_rate, card_rate) < MISSING_RATE_LIMIT else "warn",
    }


def audit_alignment(signals, calendar, stock_days_by_sid, horizons=HORIZONS):
    """signals：[(signal_date, stock_id)]（已去重、已排除缺價代碼）。"""
    n = len(signals)
    no_entry_yet, entry_missing, entry_zero = [], [], []
    immature = {h: 0 for h in horizons}
    incomplete = {h: [] for h in horizons}
    zero_in_window = {h: 0 for h in horizons}
    for sd, sid in signals:
        w = window_check(calendar, stock_days_by_sid.get(sid, {}), sd, horizons)
        if w["entry_day"] is None:
            no_entry_yet.append((sd, sid))
        elif not w["entry_ok"]:
            entry_missing.append({"signal_date": sd, "stock_id": sid, "entry_day": w["entry_day"]})
        elif w["entry_zero_vol"]:
            entry_zero.append({"signal_date": sd, "stock_id": sid, "entry_day": w["entry_day"]})
        for h in horizons:
            if not w["mature"][h]:
                immature[h] += 1
            elif not w["complete"][h]:
                incomplete[h].append({"signal_date": sd, "stock_id": sid, "missing_days": w["missing_days"][h]})
            if w["mature"][h] and w["zero_vol_days"][h]:
                zero_in_window[h] += 1
    entry_evaluable = n - len(no_entry_yet)
    bad = len(entry_missing) + len(entry_zero)
    entry_bad_rate = bad / entry_evaluable if entry_evaluable else 0.0
    inc20 = len(incomplete[max(horizons)])
    mature20 = n - immature[max(horizons)]
    return {
        "signals": n, "calendar_first": calendar[0] if calendar else None,
        "calendar_last": calendar[-1] if calendar else None,
        "no_entry_day_yet": len(no_entry_yet),
        "entry_missing": len(entry_missing), "entry_missing_list": entry_missing[:50],
        "entry_zero_volume": len(entry_zero), "entry_zero_volume_list": entry_zero[:50],
        "entry_bad_rate": round(entry_bad_rate, 4),
        "immature": {str(h): immature[h] for h in horizons},
        "mature": {str(h): n - immature[h] for h in horizons},
        "incomplete_window": {str(h): len(incomplete[h]) for h in horizons},
        "incomplete_window_list_20": incomplete[max(horizons)][:50],
        "zero_volume_in_window": {str(h): zero_in_window[h] for h in horizons},
        "status": "pass" if entry_bad_rate < 0.01 and (inc20 / mature20 if mature20 else 0) < 0.02 else "warn",
        "_bad_rate": entry_bad_rate,
    }


def audit_price_consistency(cards, px_by_key):
    """cards：主樣本買入卡；px_by_key：{(stock_id, date): (close, adj_close)}。以卡片 price_date 比對。"""
    compared, over_close, over_adj, nomatch = 0, [], [], 0
    for r in cards:
        pd_ = r.get("price_date")
        if not isinstance(pd_, str) or pd_.startswith("0000"):
            nomatch += 1
            continue
        px = px_by_key.get((r["stock_id"], pd_))
        if px is None:
            nomatch += 1
            continue
        rel_c, bad_c = price_diff(r.get("close"), px[0])
        rel_a, bad_a = price_diff(r.get("close"), px[1])
        if rel_c is None:
            nomatch += 1
            continue
        compared += 1
        item = {"signal_date": r["signal_date"], "price_date": pd_, "stock_id": r["stock_id"],
                "stock_name": r.get("stock_name"), "card_close": r.get("close"),
                "cache_close": round(px[0], 4), "cache_adj_close": round(px[1], 4),
                "diff_vs_close": round(rel_c, 4), "diff_vs_adj": round(rel_a, 4) if rel_a is not None else None}
        if bad_c:
            over_close.append(item)
        if bad_a:
            over_adj.append(item)
    rate_c = len(over_close) / compared if compared else 0.0
    rate_a = len(over_adj) / compared if compared else 0.0
    by_sid = Counter(x["stock_id"] for x in over_close)
    by_date = Counter(x["price_date"] for x in over_close)
    ratios = defaultdict(list)
    for x in over_close:
        ratios[x["stock_id"]].append(1 + x["diff_vs_close"])
    constant = {sid: round(sum(v) / len(v), 4) for sid, v in ratios.items() if max(v) - min(v) < 0.005}
    irregular = sorted(set(ratios) - set(constant))
    cards_constant = sum(by_sid[s] for s in constant)
    return {
        "constant_factor_codes": len(constant), "constant_factor_cards": cards_constant,
        "constant_factor_ratio_card_over_cache": constant,
        "irregular_codes": irregular, "irregular_cards": sum(by_sid[s] for s in irregular),
        "compared": compared, "not_comparable": nomatch,
        "over_1pct_vs_close": len(over_close), "over_1pct_vs_close_rate": round(rate_c, 4),
        "over_1pct_vs_adj_close": len(over_adj), "over_1pct_vs_adj_close_rate": round(rate_a, 4),
        "top_stock_ids": by_sid.most_common(15), "top_price_dates": by_date.most_common(10),
        "list_vs_close": sorted(over_close, key=lambda x: -abs(x["diff_vs_close"]))[:80],
        # 固定係數差異＝Yahoo 股本調整口徑（可換算），不算資料錯誤；不良率只計「非固定係數」的差異
        "unexplained_rate": round(sum(by_sid[s] for s in irregular) / compared, 4) if compared else 0.0,
        "status": "pass" if (sum(by_sid[s] for s in irregular) / compared if compared else 0) < 0.01 else "warn",
        "_bad_rate": sum(by_sid[s] for s in irregular) / compared if compared else 0.0,
    }


def audit_corporate_actions(series_by_sid, signals, calendar, names, horizons=HORIZONS):
    """series_by_sid：{sid: [(date, open, close, volume)]}；只掃主樣本訊號涉及的代碼。"""
    import bisect
    hmax = max(horizons)
    sig_by_sid = defaultdict(list)
    for sd, sid in signals:
        sig_by_sid[sid].append(sd)
    events, manual, cap_adj = [], [], []
    affected_signals = set()
    for sid in sorted(sig_by_sid):
        ser = series_by_sid.get(sid, [])
        evs = [dict(e, type="gap_gt_10pct") for e in detect_gaps(ser)]
        if not sid.startswith("00"):                  # ETF 升降單位不同，不做格點判定
            b = capital_adjust_boundary(ser)
            if b:
                cap_adj.append(dict(b, stock_id=sid, stock_name=names.get(sid)))
                if b["date"] and not any(e["date"] == b["date"] for e in evs):
                    evs.append({"date": b["date"], "prev_date": b["last_off_tick"], "prev_close": None,
                                "open": None, "gap": None, "type": "yahoo_capital_adjust"})
        for ev in evs:
            hit = []
            for sd in sig_by_sid[sid]:
                i = bisect.bisect_right(calendar, sd)
                win = calendar[max(i - 1, 0):i + hmax]       # T..T+20
                if win and win[0] <= ev["date"] <= win[-1]:
                    hit.append(sd)
            ev = dict(ev, stock_id=sid, stock_name=names.get(sid), affected_signals=len(hit),
                      affected_signal_dates=hit[:10])
            events.append(ev)
            for sd in hit:
                affected_signals.add((sd, sid))
            if hit or sid in MUST_REVIEW:
                default_note = ("跳空 > 10%：疑似減資／分割／資料錯誤，需人工核對公告" if ev["type"] == "gap_gt_10pct"
                                else "Yahoo 股本調整邊界（此日前收盤為非跳動單位）：疑似減資／股票股利／分割，需人工核對公告")
                prio = "high" if (sid in MUST_REVIEW or ev["type"] == "gap_gt_10pct") else "low"
                manual.append(dict(ev, priority=prio, note=MUST_REVIEW.get(sid, default_note)))
    # 必列個股若無事件，仍列說明
    for sid, note in MUST_REVIEW.items():
        if not any(m["stock_id"] == sid for m in manual):
            in_sample = sid in sig_by_sid
            manual.append({"stock_id": sid, "stock_name": names.get(sid), "date": None, "priority": "high",
                           "note": note + ("；價格序列未偵測到 > 10% 跳空" if in_sample
                                           else "；非主樣本買入訊號代碼，未掃描")})
    rate = len(affected_signals) / len(signals) if signals else 0.0
    return {
        "threshold": GAP_THRESHOLD, "events": len(events),
        "events_by_type": dict(Counter(e["type"] for e in events)),
        "yahoo_capital_adjusted_codes": len(cap_adj),
        "yahoo_capital_adjusted_list": cap_adj,
        "event_list": sorted(events, key=lambda e: (e["stock_id"], e["date"])),
        "affected_signals": len(affected_signals), "affected_signal_rate": round(rate, 4),
        "manual_review": sorted(manual, key=lambda m: (m["priority"] != "high", m["stock_id"], m.get("date") or "")),
        "manual_review_count": len(manual),
        "manual_review_by_priority": dict(Counter(m["priority"] for m in manual)),
        "priority_note": ("high＝跳空 > 10%（Yahoo 未調整或資料錯誤，報酬會被扭曲）或必列個股；"
                          "low＝Yahoo 已回溯調整的股本事件（序列內部一致，只影響停損停利換算）"),
        "status": "warn" if manual else "pass",
        "_bad_rate": rate,
    }


def audit_halt_contamination(cards, cutoff=HALT_GUARD_CUTOFF):
    pre, post = [], []
    for r in cards:
        why = halt_guard_retro(r.get("volume"), r.get("price_date"), r["signal_date"])
        if not why:
            continue
        item = {"signal_date": r["signal_date"], "stock_id": r["stock_id"], "stock_name": r.get("stock_name"),
                "pool": r["pool_norm"], "price_date": r.get("price_date"), "volume": r.get("volume"),
                "signal_paused": r.get("signal_paused"), "reason": why}
        (pre if r["signal_date"] < cutoff else post).append(item)
    pre_cards = [r for r in cards if r["signal_date"] < cutoff]
    pre_signals = {(x["signal_date"], x["stock_id"]) for x in pre}
    rate = len(pre) / len(pre_cards) if pre_cards else 0.0
    return {
        "cutoff": cutoff, "cards_before_cutoff": len(pre_cards),
        "contaminated_cards": len(pre), "contaminated_signals": len(pre_signals),
        "contaminated_rate": round(rate, 4),
        "by_reason": dict(Counter(x["reason"] for x in pre)),
        "by_pool": dict(Counter(x["pool"] for x in pre)),
        "list": pre,
        "after_cutoff_hits": len(post), "after_cutoff_list": post[:20],
        "exclude_from_main_conclusion": sorted(pre_signals),
        "status": "warn" if pre else "pass",
        "_bad_rate": rate,
    }


# ───────────────────────── 主流程 ─────────────────────────

PRICE_BASIS = {
    "yfinance_setting": "auto_adjust=False（aftersales/price_cache.py）",
    "close": "Yahoo「Close」：已做分割／減資類股本調整（如 6173 10/6 前價格出現 302.127655 等非跳動單位值），未做現金股利調整；最接近當日原始成交價",
    "adj_close": "Yahoo「Adj Close」：另含現金股利還原，除息日前的價格往下修",
    "returns_use": "adj_close",
    "returns_reason": "持有期跨除息日時，原始價會把配息當成下跌、低估報酬；調整價把股利再投入，報酬口徑一致。T+1 開盤進場價以 open × adj_close / close 換算到同一口徑",
    "entry_price_check_use": "close",
    "entry_price_check_reason": "戰報卡片 close 為當時 Yahoo 原始收盤，比對進場價與停損／目標價須用同口徑；adj_close 會因事後除息而與戰報不一致",
    "stop_target_rescale": ("停損停利實戰版：卡片 stop_loss／target_price 是當時原始價，個股若事後有減資／股票股利／分割，"
                            "快取 close 已被 Yahoo 回溯乘係數（見 C 項 constant_factor 與 D 項 yahoo_capital_adjusted_list）。"
                            "觸價判斷前先以 scale＝快取 close(price_date) ÷ 卡片 close 換算停損停利，再與快取高低價比較"),
}


def run_audit(since="2026-07-07", rows=None, prices=None):
    import pandas as pd
    from aftersales.replay_loader import load_replay, all_buy_stock_ids
    from aftersales.price_cache import load_prices, META_FILE, BENCHMARKS

    if rows is None:
        rows, _ = load_replay(since=since)
    if prices is None:
        prices = load_prices()
    meta = {}
    try:
        with open(META_FILE, encoding="utf-8") as f:
            meta = json.load(f)
    except Exception:
        pass

    cards = main_buy_cards(rows, since)
    requested = all_buy_stock_ids(rows)
    prices = prices.copy()
    prices["d"] = prices["date"].map(_iso)
    have_ids = set(prices["stock_id"].unique())
    info_latest, info = load_info()

    calendar = sorted(prices.loc[prices["stock_id"] == "^TWII", "d"].unique())
    bench = {name: {"first": None, "last": None, "rows": 0} for name in BENCHMARKS}
    for name in BENCHMARKS:
        s = prices.loc[prices["stock_id"] == name, "d"]
        if len(s):
            bench[name] = {"first": s.min(), "last": s.max(), "rows": int(len(s))}
    last_signal = max(r["signal_date"] for r in rows) if rows else None

    stock_days, series, px_by_key = defaultdict(dict), defaultdict(list), {}
    for t in prices.sort_values(["stock_id", "date"]).itertuples(index=False):
        stock_days[t.stock_id][t.d] = t.volume
        series[t.stock_id].append((t.d, t.open, t.close, t.volume))
        px_by_key[(t.stock_id, t.d)] = (t.close, t.adj_close)
    cal_set = set(calendar)
    off_cal = Counter(d for dd in stock_days.values() for d in dd if d not in cal_set) if calendar else Counter()
    extra_days = sum(off_cal.values())

    names = {}
    for r in cards:
        names.setdefault(r["stock_id"], r.get("stock_name"))
    signals_all = sorted({(r["signal_date"], r["stock_id"]) for r in cards})
    signals = [s for s in signals_all if s[1] in have_ids]

    A = audit_missing(cards, have_ids, info_latest, info, requested)
    B = audit_alignment(signals, calendar, stock_days)
    B["benchmarks"] = bench
    B["benchmarks_cover_last_signal"] = all(b["last"] and last_signal and b["last"] >= last_signal for b in bench.values())
    B["stock_rows_off_calendar"] = extra_days
    B["off_calendar_dates"] = dict(sorted(off_cal.items()))
    B["calendar_note"] = ("交易日曆以 ^TWII 為準。個股序列在 ^TWII 無資料的日子多為休市補列（如 2026-10-23 颱風休市，"
                          "Yahoo 對全市場補量 0 列），回測取 T+1／T+h 一律走 ^TWII 日曆，不可用個股自身列序")
    C = audit_price_consistency(cards, px_by_key)
    D = audit_corporate_actions(series, signals, calendar, names)
    cap_ids = {x["stock_id"] for x in D["yahoo_capital_adjusted_list"]}
    const_ids = set(C["constant_factor_ratio_card_over_cache"])
    C["constant_factor_codes_also_off_tick"] = len(const_ids & cap_ids)
    C["constant_factor_codes_not_off_tick"] = sorted(const_ids - cap_ids)
    E = audit_halt_contamination(cards)
    # 補充交叉檢查：快取在訊號日的量為 0（卡片量欄未必為 0，如 Yahoo 事後補列）
    E["cache_zero_volume_on_signal_date"] = sorted(
        {(r["signal_date"], r["stock_id"]) for r in cards
         if r["signal_date"] < HALT_GUARD_CUTOFF and stock_days.get(r["stock_id"], {}).get(r["signal_date"], None) == 0})

    score, parts = dqs({"A": A["affected_card_rate"], "B": B["_bad_rate"], "C": C["_bad_rate"],
                        "D": D["_bad_rate"], "E": E["_bad_rate"]})
    for x in (B, C, D, E):
        x.pop("_bad_rate", None)
    overall_missing = max(A["missing_code_rate"], A["affected_card_rate"])
    report = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "spec": "docs/05_Team_stock/V10_藍圖/05_V9.9_回測規劃.md §5 12/13、§6 R5",
        "since": since, "last_signal_date": last_signal,
        "price_cache": {k: meta.get(k) for k in ("built_at", "start", "end", "requested", "got",
                                                  "missing", "missing_rate", "elapsed_sec")},
        "sample": {"main_buy_cards": len(cards), "main_buy_signals": len(signals_all),
                   "main_buy_signals_with_price": len(signals), "requested_codes_all_pools": len(requested)},
        "price_basis": PRICE_BASIS,
        "A_missing_price": A, "B_date_alignment": B, "C_price_consistency": C,
        "D_corporate_actions": D, "E_halt_contamination": E,
        "summary": {
            "missing_rate": overall_missing,
            "missing_rate_below_5pct": overall_missing < MISSING_RATE_LIMIT,
            "status": {"A": A["status"], "B": B["status"], "C": C["status"], "D": D["status"], "E": E["status"]},
            "dqs": score, "dqs_parts": parts, "dqs_weights": DQS_WEIGHTS,
            "dqs_method": ("各項分數＝100×(1−不良率)，加權平均。不良率：A＝缺價代碼受影響之買入卡占比；"
                           "B＝已到 T+1 之訊號中 T+1 缺列或量 0 的占比；C＝卡片 close 與快取 close 差異 > 1% 占比；"
                           "D＝T..T+20 窗口內含 > 10% 跳空或 Yahoo 股本調整邊界之訊號占比；E＝10-18 前買入卡中依 V9.5 規則應改判之占比"),
            "manual_review_count": D["manual_review_count"],
            "halt_contaminated_cards": E["contaminated_cards"],
            "halt_contaminated_signals": E["contaminated_signals"],
        },
    }
    return report


def render_summary(rep):
    A, B, C = rep["A_missing_price"], rep["B_date_alignment"], rep["C_price_consistency"]
    D, E, S = rep["D_corporate_actions"], rep["E_halt_contamination"], rep["summary"]
    mark = {"pass": "✅ 通過", "warn": "🟡 警示"}
    L = [f"# V9.9 回測資料品質稽核摘要（{rep['generated_at'][:10]}）", "",
         f"> 自動產生：`python aftersales/data_audit.py --since {rep['since']}`；完整明細見 `data_audit_report.json`。FinMind 0 次。", "",
         f"- 主樣本：訊號日 {rep['since']}～{rep['last_signal_date']}，買入卡 {rep['sample']['main_buy_cards']:,} 張、"
         f"去重訊號 {rep['sample']['main_buy_signals']:,} 筆（汪洋＋猛虎＋四固定池）",
         f"- 價格快取：{rep['price_cache'].get('built_at')} 建置，{rep['price_cache'].get('got')}/{rep['price_cache'].get('requested')} 檔，"
         f"耗時 {rep['price_cache'].get('elapsed_sec')} 秒", "",
         "| 項目 | 結果 | 關鍵數字 |", "|---|---|---|",
         f"| A 缺價 | {mark[A['status']]} | 缺 {A['missing_codes']} 檔（{A['missing_code_rate']:.2%}）；影響買入卡 {A['affected_main_buy_cards']} 張（{A['affected_card_rate']:.2%}） |",
         f"| B 日期對齊 | {mark[B['status']]} | 基準末日 ^TWII {B['benchmarks']['^TWII']['last']}／0050 {B['benchmarks']['0050']['last']}；"
         f"T+1 缺列 {B['entry_missing']}、T+1 量 0 {B['entry_zero_volume']}；窗口不完整 {B['incomplete_window']}；窗口內含量 0 日 {B['zero_volume_in_window']}；未成熟 5/10/20 日＝{B['immature']['5']}/{B['immature']['10']}/{B['immature']['20']}；日曆外補列 {B['off_calendar_dates']} |",
         f"| C 價格一致性 | {mark[C['status']]} | 比對 {C['compared']:,} 張；vs close 差 > 1%：{C['over_1pct_vs_close']}（{C['over_1pct_vs_close_rate']:.2%}），其中固定係數 {C['constant_factor_cards']} 張／{C['constant_factor_codes']} 檔（Yahoo 股本調整，可換算）、無法解釋 {C['irregular_cards']} 張（{C['unexplained_rate']:.2%}）；vs adj_close：{C['over_1pct_vs_adj_close']}（{C['over_1pct_vs_adj_close_rate']:.2%}） |",
         f"| D 除權息／減資 | {mark[D['status']]} | 事件 {D['events']} 件（{D['events_by_type']}）；Yahoo 股本調整代碼 {D['yahoo_capital_adjusted_codes']} 檔；影響訊號 {D['affected_signals']} 筆；人工核對 {D['manual_review_count']} 筆 |",
         f"| E 停牌汙染（R5） | {mark[E['status']]} | 10-18 前應改判 {E['contaminated_cards']} 張（{E['contaminated_signals']} 筆訊號，{E['contaminated_rate']:.2%}）；10-18 後殘留 {E['after_cutoff_hits']} |",
         "", f"**整體缺價率 {S['missing_rate']:.2%}（{'< 5%，達標' if S['missing_rate_below_5pct'] else '≥ 5%，警語'}）；DQS {S['dqs']}**", "",
         f"DQS 計算：{S['dqs_method']}。權重 {S['dqs_weights']}；各項分數 {S['dqs_parts']}。", "",
         "## 價格口徑", "",
         f"- 回測報酬用 **{rep['price_basis']['returns_use']}**：{rep['price_basis']['returns_reason']}",
         f"- 進場價／戰報比對用 **{rep['price_basis']['entry_price_check_use']}**：{rep['price_basis']['entry_price_check_reason']}",
         f"- {rep['price_basis']['stop_target_rescale']}", "",
         "## A 缺價代碼", "", "| 代碼 | 名稱 | 產業 | 買入卡 | 訊號日區間 | 可能原因 |", "|---|---|---|---|---|---|"]
    for m in A["missing"]:
        L.append(f"| {m['stock_id']} | {m['stock_name']} | {m['industry']} | {m['main_buy_cards']} | "
                 f"{'～'.join(m['signal_dates']) if m['signal_dates'] else '—'} | {m['possible_cause']} |")
    L += ["", "## D 人工核對清單（manual_review）", "", f"優先序：{D['priority_note']}；high {D['manual_review_by_priority'].get('high', 0)}／low {D['manual_review_by_priority'].get('low', 0)} 筆", "",
          "| 優先 | 代碼 | 名稱 | 日期 | 前收 → 開盤 | 跳空 | 影響訊號 | 備註 |", "|---|---|---|---|---|---|---|---|"]
    for m in D["manual_review"]:
        gap = f"{m['gap']:+.1%}" if m.get("gap") is not None else "—"
        pc = m.get("prev_close")
        po = m.get("open")
        L.append(f"| {m['priority']} | {m['stock_id']} | {m.get('stock_name') or ''} | {m.get('date') or '—'} | "
                 f"{'—' if pc is None else pc} → {'—' if po is None else po} | {gap} | {m.get('affected_signals', 0)} | {m['note']} |")
    L += ["", "## E 停牌汙染（回測主結論須剔除）", "", "| 訊號日 | 代碼 | 名稱 | 池 | price_date | 量 | 原因 |", "|---|---|---|---|---|---|---|"]
    for x in E["list"]:
        L.append(f"| {x['signal_date']} | {x['stock_id']} | {x['stock_name']} | {x['pool']} | {x['price_date']} | {x['volume']} | {x['reason']} |")
    if C["top_stock_ids"]:
        L += ["", "## C 差異集中代碼（vs close > 1%）", "",
              "、".join(f"{sid}×{n}" for sid, n in C["top_stock_ids"]), "",
              f"- 固定係數（卡片 ÷ 快取）：{C['constant_factor_ratio_card_over_cache']}",
              f"- 其中同時被 D 項偵測為 Yahoo 股本調整者 {C['constant_factor_codes_also_off_tick']} 檔；未被偵測：{C['constant_factor_codes_not_off_tick']}",
              f"- 無法以固定係數解釋：{C['irregular_codes']}"]
    return "\n".join(L) + "\n"


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="V9.9 回測資料品質稽核（零 API）")
    ap.add_argument("--since", default="2026-07-07")
    ap.add_argument("--no-write", action="store_true")
    a = ap.parse_args(argv)
    rep = run_audit(a.since)
    md = render_summary(rep)
    if not a.no_write:
        with open(REPORT_JSON, "w", encoding="utf-8") as f:
            json.dump(rep, f, ensure_ascii=False, indent=1, default=str)
        with open(SUMMARY_MD, "w", encoding="utf-8") as f:
            f.write(md)
    print(md)
    return 0


if __name__ == "__main__":
    sys.exit(main())
