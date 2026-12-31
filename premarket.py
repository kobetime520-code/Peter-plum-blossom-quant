"""
premarket.py — V9.9 盤前 08:00 選股班（Moly-PreMarket；V10 藍圖 00 第三節、04_Peter §4、B5）

定位（B5，JW 2026-12-10 拍板）：盤前班**只排序、確認、警示，不產生新的「買入加碼」**。
  ‧ 正式訊號唯一來源仍是盤後 20:39 的 plum_blossom_data.json；本程式只讀、不改寫該檔，也不寫 ocean_history.json。
  ‧ 輸出獨立檔 premarket_brief.json；每張卡的 action 原樣抄錄，不重新判定。

2027Q1 只排序戰術層 live 買入，展示主身分與正式訊號來源分列；核心／避險衝突只記錄。
舊版參與範圍（04_Peter §4「三班參與」欄）：
  ‧ 戰術層（🔗 題材觀察池、🃏 被動卡娃、🌊 汪洋大魚）→ 盤前排序＋警示
  ‧ 核心層（楓大、彼神黃金）、避險層（姊夫 ETF）→ 盤後訊號、盤中停損警示（V9.9），盤前不排序
  ‧ 觀察層（題材候補區）→ 僅盤後展示；標記層（猛虎）→ 以持續性次數併入排序鍵
  跨池重複個股以 primary_pool（V9.8 主身分）為準：主身分不在戰術層者列入 excluded。

外部資料：yfinance 隔夜美股（^SOX、^IXIC、TSM ADR）各 1 檔，**FinMind API 0 次**（不需 token）；
          抓取失敗只降級為「隔夜資料不可用」，不中斷產出。
          漲跌只用「最近兩個美股交易日」的收盤；缺任一天就列為資料不完整，不計算漲跌、不發費半警示（PM-1.2）。

開工前檢查（V9.9）：交易日曆讀不到、有無法解析的資料、或沒涵蓋所需年度 → 不產出（退出碼 1）；休市日 → 不產出（退出碼 0）。
                   戰報不是本版認得的格式 → 不產出、不覆寫既有簡報（退出碼 1）。
交易日曆：環境變數 DREAMSTOCK_HOLIDAY_FILE 指定的檔案；沒設定時用 C:\\Moly\\holidays.txt。

執行：python premarket.py            （產出並以 git_sync 推送 premarket_brief.json）
      python premarket.py --no-push  （只產出，不推送）
排程：C:\\Moly\\premarket_start.ps1（交易日判斷、獨立日誌 premarket_ps.log），工作排程器 Moly-PreMarket 週一～五 08:00
"""
import sys
import io

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
else:
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

import copy
import json
import logging
import os
from datetime import datetime, timedelta, timezone

LOCAL_PATH = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, LOCAL_PATH)

from factory import pool_keys as K
from factory.line.pool_identity import assign_primary_pool

PREMARKET_VERSION = "PM-1.2"
REPORT_FILE = os.path.join(LOCAL_PATH, "plum_blossom_data.json")
OCEAN_FILE = os.path.join(LOCAL_PATH, "ocean_history.json")
OUTPUT_NAME = "premarket_brief.json"
OUTPUT_FILE = os.path.join(LOCAL_PATH, OUTPUT_NAME)
HOLIDAY_FILE = os.environ.get("DREAMSTOCK_HOLIDAY_FILE") or r"C:\Moly\holidays.txt"
TW_TZ = timezone(timedelta(hours=8))

B5_RULE = "B5：盤前班只排序、確認、警示，不產生新的買入加碼；正式訊號以盤後戰報（plum_blossom_data.json）為準"

# 警示門檻（暫定值：只影響提示文字，不改任何訊號；調整請記入版本日誌）
PM_STOP_GAP_WARN_PCT = 3.0     # 收盤距停損 < 3% → 接近停損
PM_CHASE_WARN_PCT = 3.0        # 收盤高於甜蜜區上緣 > 3% → 開盤勿追高
PM_RSI_HOT = 75                # RSI ≥ 75 → 偏熱
PM_SOX_DROP_PCT = -2.0         # 費半前夜跌幅 ≤ −2% → 電子鏈開盤承壓

OVERNIGHT_TICKERS = {"^SOX": "費城半導體", "^IXIC": "那斯達克", "TSM": "台積電 ADR"}

# 美股休市日（NYSE 全日休市，只列平日）。沒列到的年度照平日算：休市隔天會列為資料不完整，不會算錯。每年底補下一年
US_HOLIDAYS = {"2026-12-25", "2027-01-01", "2027-01-18", "2027-02-15", "2027-03-26", "2027-05-31",
               "2027-06-18", "2027-07-05", "2027-09-06", "2027-11-25", "2027-12-24"}

# 受費半連動的題材標籤（theme_tag 子字串比對）
TECH_TAG_KEYS = ["半導體", "AI", "記憶體", "封裝", "測試", "CCL", "PCB", "玻纖布", "高頻樹脂",
                 "散熱", "電源", "特化", "電子材料", "HDD", "被動元件", "網通"]

TACTICAL_LAYER = "tactical"


# ---------------------------------------------------------------------------
# 純函式（離線可測）
# ---------------------------------------------------------------------------
def load_holidays(path=HOLIDAY_FILE) -> set:
    """讀 holidays.txt（每行 yyyy-MM-dd，與 moly_start.ps1 同解析式）；檔案不存在回傳空集合。
    寬鬆版，不能用來判斷能不能開工；開工一律用 require_calendar。"""
    out = set()
    try:
        with open(path, encoding="utf-8-sig") as f:
            for line in f:
                tok = line.strip().split()
                if tok and len(tok[0]) == 10 and tok[0][4] == "-" and tok[0][7] == "-":
                    out.add(tok[0])
    except OSError:
        pass
    return out


def require_calendar(path: str, today_str: str) -> set:
    """
    嚴格讀取交易日曆：讀不到拋 OSError；空的、有無法解析的資料列、或沒涵蓋今天與前一交易日的年度都拋 ValueError。
    不得把「讀不到」當成「沒有假日」。只能認出整年缺漏，某年只填了一部分是看不出來的。
    """
    with open(path, encoding="utf-8-sig") as f:
        rows = [ln.split()[0] for ln in f if ln.strip() and not ln.lstrip().startswith("#")]
    holidays = {datetime.strptime(r, "%Y-%m-%d").strftime("%Y-%m-%d") for r in rows}
    missing = {today_str[:4], prev_trading_day(today_str, holidays)[:4]} - {h[:4] for h in holidays}
    if missing:
        raise ValueError(f"沒有涵蓋所需年度 {'、'.join(sorted(missing))}")
    return holidays


def check_report(report, pool_layers: dict) -> None:
    """
    只放行本版認得的戰報格式，其餘拋 ValueError。認得兩種：沒有版本欄位的舊版，以及 2027Q1 新魚池。
    版本欄位與池鍵的對應由 K.validate_pool_scheme 判斷；新魚池的分層一律用 factory.pool_keys，不用傳入值。
    """
    if not isinstance(report, dict):
        raise ValueError("戰報最外層不是物件")
    if K.validate_pool_scheme(report) == K.POOL_SCHEME:
        pool_layers = K.POOL_LAYERS
    pools = report.get("pools")
    if not isinstance(pools, dict) or not pools:
        raise ValueError(f"pools 不是有內容的物件：{type(pools).__name__}")
    unknown = sorted(set(pools) - set(pool_layers))
    if unknown:
        raise ValueError(f"本版不認得的魚池：{'、'.join(unknown)}")
    if not all(isinstance(cards, list) and all(isinstance(c, dict) for c in cards) for cards in pools.values()):
        raise ValueError("魚池內容不是卡片清單")
    if not isinstance(report.get("theme_watch", {}), dict):
        raise ValueError("theme_watch 不是物件")


def prev_trading_day(today_str: str, holidays: set) -> str:
    """today 之前最近一個交易日（跳過週六日與 holidays）。"""
    d = datetime.strptime(today_str, "%Y-%m-%d")
    for _ in range(30):
        d -= timedelta(days=1)
        s = d.strftime("%Y-%m-%d")
        if d.weekday() < 5 and s not in holidays:
            return s
    return ""


def report_price_date(report: dict):
    """戰報基準日：全部卡片 price_date 的眾數（排除 0000-00-00）。"""
    counts = {}
    for cards in (report.get("pools") or {}).values():
        for c in cards or []:
            d = str(c.get("price_date", ""))
            if d and d != "0000-00-00":
                counts[d] = counts.get(d, 0) + 1
    for theme in (report.get("theme_watch") or {}).values():
        for c in (theme or {}).get("stocks", []) or []:
            d = str(c.get("price_date", ""))
            if d and d != "0000-00-00":
                counts[d] = counts.get(d, 0) + 1
    return max(counts, key=counts.get) if counts else None


def overnight_moves(closes: dict, today_str: str) -> dict:
    """
    closes＝{ticker: [(date, close), ...]} → {ticker: {name, date, close, prev_close, chg_pct}}。
    只比最近兩個美股交易日（台北今天之前）。任一天缺收盤價就略過該標的，不拿更早的一天頂替：
    2026-12-24 Yahoo 缺 12-22 收盤，舊寫法把兩天的漲跌當成一天，費半 +1.75% 誤報成 −2.91%。
    """
    d1 = prev_trading_day(today_str, US_HOLIDAYS)
    d0 = prev_trading_day(d1, US_HOLIDAYS)
    out = {}
    for tk, rows in (closes or {}).items():
        by_day = {str(d)[:10]: float(c) for d, c in rows if c is not None and float(c) > 0}   # NaN > 0 為 False，一併濾掉
        if d0 not in by_day or d1 not in by_day:
            continue
        c0, c1 = by_day[d0], by_day[d1]
        out[tk] = {"name": OVERNIGHT_TICKERS.get(tk, tk), "date": d1,
                   "close": round(c1, 2), "prev_close": round(c0, 2),
                   "chg_pct": round((c1 / c0 - 1) * 100, 2)}
    return out


def _is_tech(theme_tag: str) -> bool:
    return any(k in (theme_tag or "") for k in TECH_TAG_KEYS)


def card_warnings(card: dict, moves: dict) -> list:
    """單張卡的盤前警示（只產生提示文字，不改 card）。"""
    w = []
    close = card.get("close")
    if not isinstance(close, (int, float)) or close <= 0:
        return ["⚠️ 收盤價無資料"]
    stop = card.get("stop_loss")
    if isinstance(stop, (int, float)) and stop > 0:
        gap = (close - stop) / close * 100
        if gap < PM_STOP_GAP_WARN_PCT:
            w.append(f"🛑 接近停損：收盤距停損 {gap:.1f}%")
    high = card.get("sweet_buy_high")
    if isinstance(high, (int, float)) and high > 0:
        over = (close / high - 1) * 100
        if over > PM_CHASE_WARN_PCT:
            w.append(f"🏃 收盤高於甜蜜區上緣 {over:.1f}%：開盤勿追高，等回甜蜜區 {card.get('sweet_buy_low')}～{high}")
    rsi = card.get("rsi14")
    if isinstance(rsi, (int, float)) and rsi >= PM_RSI_HOT:
        w.append(f"🔥 RSI {rsi} 偏熱")
    sox = (moves or {}).get("^SOX")
    if sox and sox["chg_pct"] <= PM_SOX_DROP_PCT and _is_tech(card.get("theme_tag", "")):
        w.append(f"🌙 費半前夜 {sox['chg_pct']}%：電子鏈開盤恐承壓")
    return w


def _persistence_hits(card: dict, ocean: dict, today_str: str, window_hits_fn) -> int:
    badge = card.get("persistence_badge")
    if isinstance(badge, dict) and isinstance(badge.get("hits"), int):
        return badge["hits"]
    entry = (ocean or {}).get(card.get("stock_id"))
    if entry is None or window_hits_fn is None:
        return 0
    try:
        return int(window_hits_fn(entry, today_str))
    except Exception:
        return 0


def build_brief(report: dict, ocean: dict, moves: dict, today_str: str, holidays: set,
                pool_layers: dict, assign_primary_fn, window_hits_fn, display_names: dict = None,
                engine_version: str = "", generated_at: str = "") -> dict:
    """
    組裝盤前簡報。report／ocean 只讀（內部 deepcopy），回傳新 dict。
    pool_layers／assign_primary_fn／window_hits_fn 由呼叫端傳入（正式執行時取自 radar），便於離線測試。
    戰報格式不是本版認得的就拋 ValueError。
    """
    check_report(report, pool_layers)
    rep = copy.deepcopy(report)
    scheme = rep.get("pool_scheme")      # 已由 check_report 驗過
    is_q1 = scheme == K.POOL_SCHEME
    pools = rep.get("pools") or {}
    theme_watch = rep.get("theme_watch") or {}
    display_names = display_names or {}

    # 主身分：新戰報已帶 primary_pool；舊戰報（V9.8 前）於副本上補算
    need_assign = any("primary_pool" not in c for cards in pools.values() for c in (cards or []))
    if is_q1:
        pool_layers = K.POOL_LAYERS
        display_names = K.POOL_DISPLAY_NAMES
        if need_assign:
            assign_primary_pool(pools, theme_watch, pool_layers, K.POOL_PRIORITY)
    elif need_assign and assign_primary_fn is not None:
        assign_primary_fn(pools, theme_watch)

    # 收集卡片：{sid: {"card": 主身分卡, "pools": [出現過的池鍵]}}
    seen = {}

    def _add(pool_key, card):
        sid = card.get("stock_id")
        if not sid:
            return
        ent = seen.setdefault(sid, {"cards": {}, "pools": []})
        if pool_key not in ent["pools"]:
            ent["pools"].append(pool_key)
        ent["cards"].setdefault(pool_key, card)

    for pool_key, cards in pools.items():
        for c in cards or []:
            _add(pool_key, c)
    for theme in theme_watch.values():
        for c in (theme or {}).get("stocks", []) or []:
            _add(K.KEY_UNIVERSE, c)

    watchlist, excluded = [], []
    conflicts = []
    for sid, ent in seen.items():
        any_card = next(iter(ent["cards"].values()))
        primary = any_card.get("primary_pool")
        if primary is None:   # 只在標記層（猛虎）出現
            primary = ent["pools"][0]
        card = ent["cards"].get(primary, any_card)
        layer = pool_layers.get(primary)
        if is_q1:
            # 多張正式卡依池優先序取一張，避免依賴 JSON 鍵序。警示及排序也取同一張。
            signal_pool = min(
                (key for key, c in ent["cards"].items()
                 if pool_layers[key] == TACTICAL_LAYER and c.get("signal_mode") == "live"
                 and c.get("action") == "買入加碼" and not c.get("signal_paused")),
                key=K.POOL_PRIORITY.get, default=None)
            if layer in ("core", "hedge") and signal_pool:
                conflicts.append({"stock_id": sid, "primary_pool": primary, "signal_pool": signal_pool})
                continue
            if layer == TACTICAL_LAYER and signal_pool:
                card = ent["cards"][signal_pool]
            elif card.get("signal_mode") != "live" or layer not in ("core", "hedge", TACTICAL_LAYER):
                continue
        if layer != TACTICAL_LAYER:
            if card.get("action") == "買入加碼":
                excluded.append({"stock_id": sid, "stock_name": card.get("stock_name"),
                                 "primary_pool": primary, "layer": layer,
                                 "reason": "主身分非戰術層：依三班參與表，盤前不排序（盤後訊號為準）"})
            continue
        if card.get("action") != "買入加碼" or (is_q1 and signal_pool is None):
            if card.get("signal_paused"):
                excluded.append({"stock_id": sid, "stock_name": card.get("stock_name"),
                                 "primary_pool": primary, "layer": layer,
                                 "reason": card.get("data_note") or "訊號暫停"})
            continue
        warnings = card_warnings(card, moves)
        close, stop = card.get("close"), card.get("stop_loss")
        stop_gap = (round((close - stop) / close * 100, 2)
                    if isinstance(close, (int, float)) and isinstance(stop, (int, float)) and close > 0 else None)
        watchlist.append({
            "stock_id": sid, "stock_name": card.get("stock_name"),
            "primary_pool": primary, "primary_display": display_names.get(primary, primary),
            "source_pools": ent["pools"],
            **({"signal_pool": signal_pool} if is_q1 else {}),
            "action": card.get("action"),               # 原樣抄錄，盤前不重新判定（B5）
            "strength_score": card.get("strength_score"),
            "persistence_hits": _persistence_hits(card, ocean, today_str, window_hits_fn),
            "close": close, "stop_loss": stop, "stop_gap_pct": stop_gap,
            "sweet_buy_low": card.get("sweet_buy_low"), "sweet_buy_high": card.get("sweet_buy_high"),
            "rsi14": card.get("rsi14"), "vol_ratio": card.get("vol_ratio"),
            "chip_signal": card.get("chip_signal"), "theme_tag": card.get("theme_tag"),
            "price_date": card.get("price_date"),
            "status": "警示" if warnings else "維持",
            "warnings": warnings,
        })

    def _num(x):
        return x if isinstance(x, (int, float)) else -1

    watchlist.sort(key=lambda r: (-_num(r["strength_score"]), -r["persistence_hits"],
                                  -_num(r["vol_ratio"]), r["stock_id"]))
    for i, r in enumerate(watchlist, 1):
        r["rank"] = i

    price_date = report_price_date(rep)
    expected = prev_trading_day(today_str, holidays)
    fresh = bool(price_date) and price_date >= expected
    alerts = []
    if not price_date:
        alerts.append("❌ 戰報無有效 price_date，排序結果不可信")
    elif not fresh:
        alerts.append(f"⚠️ 戰報基準日 {price_date} 落後前一交易日 {expected}：昨晚盤後班可能未完成，排序以舊資料為準")
    lacking = [tk for tk in OVERNIGHT_TICKERS if tk not in (moves or {})]
    if not moves:
        alerts.append("ℹ️ 隔夜美股資料不可用（抓取失敗或缺收盤價），本次不含費半連動警示")
    else:
        if lacking:
            alerts.append(f"ℹ️ 美股資料不完整：{'、'.join(OVERNIGHT_TICKERS[tk] for tk in lacking)} 缺收盤價，不計算漲跌"
                          + ("，本次不含費半連動警示" if "^SOX" in lacking else ""))
        sox = moves.get("^SOX")
        if sox and sox["chg_pct"] <= PM_SOX_DROP_PCT:
            alerts.append(f"🌙 費半前夜 {sox['chg_pct']}%（{sox['date']}）：電子鏈開盤留意承壓")

    return {
        "schema": "premarket.v1",
        **({"pool_scheme": scheme, "conflicts": conflicts} if is_q1 else {}),
        "premarket_version": PREMARKET_VERSION,
        "engine_version": engine_version,
        "generated_at": generated_at,
        "trade_date": today_str,
        "rule": B5_RULE,
        "scope": ("戰術層（題材輪動、動能）正式買入；核心／避險衝突不排序" if is_q1 else
                  "戰術層（題材觀察池、被動卡娃、汪洋大魚）；核心／避險層盤後訊號為準，觀察層僅盤後展示"),
        "source": {"file": "plum_blossom_data.json", "last_updated": report.get("last_updated"),
                   "price_date": price_date, "expected_price_date": expected, "fresh": fresh},
        "overnight": {"ok": bool(moves), "complete": not lacking, "missing": lacking, "moves": moves or {}},
        "thresholds": {"stop_gap_warn_pct": PM_STOP_GAP_WARN_PCT, "chase_warn_pct": PM_CHASE_WARN_PCT,
                       "rsi_hot": PM_RSI_HOT, "sox_drop_pct": PM_SOX_DROP_PCT},
        "alerts": alerts,
        "summary": {"watchlist": len(watchlist),
                    "confirmed": sum(1 for r in watchlist if r["status"] == "維持"),
                    "warned": sum(1 for r in watchlist if r["status"] == "警示"),
                    "excluded": len(excluded),
                    "finmind_api_calls": 0},
        "watchlist": watchlist,
        "excluded": excluded,
    }


# ---------------------------------------------------------------------------
# 執行（連網：yfinance 隔夜美股；推送：git_sync）
# ---------------------------------------------------------------------------
def fetch_overnight(today_str: str) -> dict:
    try:
        import yfinance as yf
        closes = {}
        for tk in OVERNIGHT_TICKERS:
            try:
                df = yf.Ticker(tk).history(period="7d")
                if df is not None and not df.empty:
                    closes[tk] = [(str(i)[:10], float(c)) for i, c in df["Close"].items()]
            except Exception:
                continue
        return overnight_moves(closes, today_str)
    except Exception:
        return {}


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    from log_setup import setup_logging
    setup_logging("Moly 🌅 [PreMarket]")
    now = datetime.now(TW_TZ)
    today = now.strftime("%Y-%m-%d")
    logging.info("=== 盤前班啟動（%s，%s）===", PREMARKET_VERSION, B5_RULE)

    try:
        holidays = require_calendar(HOLIDAY_FILE, today)
    except (OSError, ValueError) as e:
        logging.error("❌ 交易日曆不可用，不產出、不交付：%s", e)
        return 1
    if now.weekday() >= 5 or today in holidays:
        logging.info("📅 今日休市（%s），不產出、不交付", today)
        return 0

    try:
        with open(REPORT_FILE, encoding="utf-8") as f:
            report = json.load(f)
    except Exception as e:
        logging.error("❌ 讀取 plum_blossom_data.json 失敗：%s", e)
        return 1
    try:
        with open(OCEAN_FILE, encoding="utf-8") as f:
            ocean = json.load(f)
    except Exception:
        ocean = {}

    import radar   # 只取分層定義與純函式；不執行 main()、不呼叫 FinMind
    moves = fetch_overnight(today)
    try:
        brief = build_brief(report, ocean, moves, today, holidays,
                            pool_layers=radar.POOL_LAYERS, assign_primary_fn=radar._assign_primary_pool,
                            window_hits_fn=radar._window_hits, display_names=radar.POOL_DISPLAY_NAMES,
                            engine_version=radar.RADAR_VERSION, generated_at=now.strftime("%Y-%m-%d %H:%M:%S"))
    except ValueError as e:
        logging.error("❌ 戰報格式不符，不產出盤前簡報：%s", e)
        return 1
    if not brief["source"]["price_date"]:
        logging.error("❌ 戰報無有效 price_date，不產出盤前簡報")
        return 1

    tmp = OUTPUT_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(brief, f, ensure_ascii=False, indent=2)
    os.replace(tmp, OUTPUT_FILE)
    s = brief["summary"]
    logging.info("✅ %s：排序 %d 檔（維持 %d／警示 %d）、排除 %d 檔；基準日 %s（%s）；FinMind 0 次",
                 OUTPUT_NAME, s["watchlist"], s["confirmed"], s["warned"], s["excluded"],
                 brief["source"]["price_date"], "新鮮" if brief["source"]["fresh"] else "落後")
    for a in brief["alerts"]:
        logging.info("   %s", a)

    if "--no-push" in argv:
        logging.info("（--no-push：略過推送）")
        return 0
    import git_sync
    ok = git_sync.sync_to_github(files=[OUTPUT_NAME],
                                 commit_msg=f"🌅 盤前班：premarket_brief {now.strftime('%Y-%m-%d %H:%M')}",
                                 entry="PreMarket")
    if ok:
        logging.info("✅ premarket_brief.json 已推送")
    else:
        logging.error("❌ 盤前簡報已產出，交付未完成；保存結果見同步輸出，不會自動補送，待獨立核准後接手")
    logging.info("=== 盤前班結束 ===")
    return 0 if ok else 20      # 0＝完成或休市；1＝未產出；20＝已產出、交付未完成


if __name__ == "__main__":
    sys.exit(main())
