"""
tests/test_premarket.py — V9.9 盤前班（premarket.py）離線回歸測試

性質：純離線。不連 yfinance、不呼叫 FinMind、不推送、不寫戰報。
戰報輸入取自 tests/fixtures/golden_v98.json 凍結的 12-10 戰報（V9.8 前產出，無 primary_pool → 走補算路徑）。
重點守住 B5：盤前班只排序／確認／警示，不產生新的「買入加碼」、不改寫來源戰報。
V9.9 增加 ⑦ 交易日曆、⑧ 戰報格式、⑨ 主程式：日曆不可用、休市、格式不符都不產出，也不覆寫既有簡報。
"""
import copy
import json
import os
import re
import sys
import tempfile
from datetime import datetime
from unittest.mock import patch

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import radar
import premarket as pm
from factory import pool_keys as K

_checks = 0


def ok(cond, msg):
    global _checks
    _checks += 1
    if not cond:
        raise AssertionError(msg)
    print(f"  ✅ {msg}")


def _report():
    with open(os.path.join(ROOT, "tests", "fixtures", "golden_v98.json"), encoding="utf-8") as f:
        g = json.load(f)
    return g["inputs"]["report"], g["inputs"]["ocean"]


def _refused(fn, *a):
    """被拒絕時回錯誤訊息；沒被拒絕回空字串。"""
    try:
        fn(*a)
    except (OSError, ValueError) as e:
        return f"{type(e).__name__}：{e}"
    return ""


def _run_main(td, report, calendar, at):
    """在暫存目錄跑一次真正的 main（--no-push、不連網），回 (退出碼, 既有簡報是否原封不動, 有沒有殘留暫存檔)。"""
    paths = {k: os.path.join(td, k) for k in ("report.json", "ocean.json", "brief.json", "holidays.txt")}
    for name, text in (("report.json", json.dumps(report, ensure_ascii=False)), ("ocean.json", "{}"), ("brief.json", "OLD"), ("holidays.txt", calendar)):
        with open(paths[name], "w", encoding="utf-8") as f:
            f.write(text)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.fromisoformat(at).astimezone(tz)
    import log_setup
    with patch.multiple(pm, REPORT_FILE=paths["report.json"], OCEAN_FILE=paths["ocean.json"], OUTPUT_FILE=paths["brief.json"],
                        HOLIDAY_FILE=paths["holidays.txt"], fetch_overnight=lambda today: {}, datetime=Clock), \
            patch.object(log_setup, "setup_logging", lambda *a, **k: None):
        code = pm.main(["--no-push"])
    with open(paths["brief.json"], encoding="utf-8") as f:
        kept = f.read() == "OLD"
    return code, kept, os.path.exists(paths["brief.json"] + ".tmp")


def _brief(report, ocean, moves, today, holidays=frozenset()):
    return pm.build_brief(report, ocean, moves, today, set(holidays),
                          pool_layers=radar.POOL_LAYERS, assign_primary_fn=radar._assign_primary_pool,
                          window_hits_fn=radar._window_hits, display_names=radar.POOL_DISPLAY_NAMES,
                          engine_version=radar.RADAR_VERSION, generated_at="test")


def main():
    global _checks
    _checks = 0
    print("\n── ① 交易日 ──")
    ok(pm.prev_trading_day("2026-12-14", set()) == "2026-12-11", "週一的前一交易日＝上週五")
    ok(pm.prev_trading_day("2026-12-11", set()) == "2026-12-10", "週五的前一交易日＝週四")
    ok(pm.prev_trading_day("2026-12-11", {"2026-12-10"}) == "2026-12-09", "前一日休市則再往前")
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "holidays.txt")
        with open(p, "w", encoding="utf-8-sig") as f:
            f.write("# 註解\n2027-02-01 封關\n2027-02-02\nxx\n")
        ok(pm.load_holidays(p) == {"2027-02-01", "2027-02-02"}, "holidays.txt 解析（含 BOM、註解、尾註）")
    ok(pm.load_holidays(os.path.join(ROOT, "不存在.txt")) == set(), "holidays.txt 不存在 → 空集合")

    print("\n── ② 隔夜美股 ──")
    mv = pm.overnight_moves({"^SOX": [("2026-12-09", 100.0), ("2026-12-10", 95.0)], "TSM": [("2026-12-10", 1.0)]}, "2026-12-11")
    ok(mv["^SOX"]["chg_pct"] == -5.0 and mv["^SOX"]["date"] == "2026-12-10", "漲跌幅＝末兩筆收盤")
    ok("TSM" not in mv, "資料不足 2 筆的標的略過")
    nan = float("nan")
    full = [("2026-12-21", 10125.62), ("2026-12-22", 9662.64), ("2026-12-23", 9831.26)]
    ok(pm.overnight_moves({"^SOX": full}, "2026-12-24")["^SOX"]["chg_pct"] == 1.75, "12-24 實例：資料齊全 → 費半 +1.75%")
    ok(pm.overnight_moves({"^SOX": [full[0], ("2026-12-22", nan), full[2]]}, "2026-12-24") == {}, "12-24 實例：前一天是 NaN → 不計算，不跨兩天")
    ok(pm.overnight_moves({"^SOX": [full[0], full[2]]}, "2026-12-24") == {}, "12-24 實例：前一天整列不見 → 不計算")
    ok(pm.overnight_moves({"^SOX": full[:2] + [("2026-12-23", nan)]}, "2026-12-24") == {}, "最近一天缺收盤 → 不拿前一晚的漲跌頂替")
    ok(pm.overnight_moves({"^SOX": full + [("2026-12-24", 1.0)]}, "2026-12-24")["^SOX"]["date"] == "2026-12-23", "盤中補跑：當天未收盤的列不採用")
    ok(pm.overnight_moves({"^SOX": [("2026-12-23", 100.0), ("2026-12-24", 101.0)]}, "2026-12-28")["^SOX"]["chg_pct"] == 1.0
       and pm.overnight_moves({"^SOX": [("2026-12-24", 100.0), ("2026-12-28", 102.0)]}, "2026-12-29")["^SOX"]["chg_pct"] == 2.0, "週一、週二都跳過週末與聖誕休市")
    ok(all(datetime.strptime(d, "%Y-%m-%d").weekday() < 5 for d in pm.US_HOLIDAYS), "美股休市日清單只列平日")

    print("\n── ③ 單卡警示（只產提示、不改卡） ──")
    card = {"close": 100.0, "stop_loss": 98.0, "sweet_buy_low": 90, "sweet_buy_high": 95.0, "rsi14": 78,
            "theme_tag": "🔬 半導體", "action": "買入加碼"}
    before = copy.deepcopy(card)
    w = pm.card_warnings(card, {"^SOX": {"chg_pct": -2.5, "date": "x"}})
    ok(card == before, "card_warnings 不改動卡片")
    ok(any("接近停損" in x for x in w), "距停損 2% < 3% → 接近停損")
    ok(any("勿追高" in x for x in w), "高於甜蜜區上緣 5.3% → 勿追高")
    ok(any("RSI" in x for x in w), "RSI 78 ≥ 75 → 偏熱")
    ok(any("費半" in x for x in w), "半導體題材＋費半 −2.5% → 承壓")
    calm = {"close": 100.0, "stop_loss": 90.0, "sweet_buy_low": 98, "sweet_buy_high": 101.0, "rsi14": 60,
            "theme_tag": "🚢 航運"}
    ok(pm.card_warnings(calm, {"^SOX": {"chg_pct": -5, "date": "x"}}) == [], "非電子題材、條件皆未觸發 → 無警示")
    ok(pm.card_warnings({"close": "無資料"}, {}) == ["⚠️ 收盤價無資料"], "無資料卡 → 單一提示")

    print("\n── ④ B5：不產生新買入、不改來源戰報 ──")
    report, ocean = _report()
    src = copy.deepcopy(report)
    src_ocean = copy.deepcopy(ocean)
    api_before = radar._api_calls_count
    b = _brief(report, ocean, {"^SOX": {"name": "費半", "date": "2026-12-10", "close": 1, "prev_close": 1, "chg_pct": -4.7}},
               "2026-12-11")
    ok(report == src and ocean == src_ocean, "來源戰報與記憶海物件未被改動（含 primary_pool 補算只在副本）")
    ok(radar._api_calls_count == api_before and b["summary"]["finmind_api_calls"] == 0, "FinMind API 0 次")

    buy_by_pool = {}
    for pk, cards in report["pools"].items():
        for c in cards:
            if c.get("action") == "買入加碼":
                buy_by_pool.setdefault(c["stock_id"], set()).add(pk)
    for theme in report["theme_watch"].values():
        for c in theme.get("stocks", []):
            if c.get("action") == "買入加碼":
                buy_by_pool.setdefault(c["stock_id"], set()).add("theme_watch")
    ok(len(b["watchlist"]) > 0, f"有排序結果（{len(b['watchlist'])} 檔）")
    ok(all(r["action"] == "買入加碼" for r in b["watchlist"]), "watchlist 的 action 皆為原戰報抄錄的買入加碼")
    ok(all(r["primary_pool"] in buy_by_pool.get(r["stock_id"], set()) for r in b["watchlist"]),
       "每檔皆在其主身分池的原戰報卡片即為買入加碼（無新買入）")
    ok(all(radar.POOL_LAYERS[r["primary_pool"]] == "tactical" for r in b["watchlist"]), "只排序戰術層主身分")
    ok(len({r["stock_id"] for r in b["watchlist"]}) == len(b["watchlist"]), "跨池去重")
    scores = [r["strength_score"] for r in b["watchlist"]]
    ok(scores == sorted(scores, reverse=True), "依強勢評分由高到低排序")
    ok([r["rank"] for r in b["watchlist"]] == list(range(1, len(b["watchlist"]) + 1)), "rank 連號")
    core_buys = [e for e in b["excluded"] if e["layer"] in ("core", "hedge")]
    ok(all("盤前不排序" in e["reason"] for e in core_buys), "核心／避險層買入卡列入 excluded 並註明原因")
    ok(any("費半" in a for a in b["alerts"]), "費半 −4.7% → 全域警示")
    ok(b["source"]["fresh"] is True and b["source"]["price_date"] == "2026-12-10", "12-11 讀 12-10 戰報 → 新鮮")

    print("\n── ⑤ 降級路徑 ──")
    b2 = _brief(report, ocean, {}, "2026-12-16")
    ok(b2["source"]["fresh"] is False and any("落後" in a for a in b2["alerts"]), "戰報落後前一交易日 → 警示")
    ok(any("隔夜美股資料不可用" in a for a in b2["alerts"]), "隔夜資料抓取失敗 → 降級提示、照常產出")
    ok(all(not any("費半" in w for w in r["warnings"]) for r in b2["watchlist"]), "無隔夜資料時不出費半卡片警示")
    ok(b2["overnight"]["complete"] is False and len(b2["overnight"]["missing"]) == 3, "無隔夜資料 → missing 列出全部標的")
    part = {"^IXIC": {"name": "那斯達克", "date": "2026-12-10", "close": 1, "prev_close": 1, "chg_pct": 0.5}}
    b4 = _brief(report, ocean, part, "2026-12-11")
    ok(any("不完整" in a and "費城半導體" in a and "不含費半" in a for a in b4["alerts"]), "只缺費半與 ADR → 說明缺哪些、不發費半警示")
    ok(all(not any("費半" in w for w in r["warnings"]) for r in b4["watchlist"]), "缺費半時卡片不出費半警示")
    allm = {tk: {"name": n, "date": "2026-12-10", "close": 1, "prev_close": 1, "chg_pct": 0.5} for tk, n in pm.OVERNIGHT_TICKERS.items()}
    b5 = _brief(report, ocean, allm, "2026-12-11")
    ok(b5["overnight"]["complete"] is True and not any("美股" in a for a in b5["alerts"]), "資料齊全 → 不出不完整提示")
    rep3 = copy.deepcopy(report)
    for cards in rep3["pools"].values():
        for c in cards:
            c["primary_pool"] = "🌊 汪洋大魚" if c.get("stock_id") else None
    b3 = _brief(rep3, ocean, {}, "2026-12-11")
    ok(all(r["primary_pool"] == "🌊 汪洋大魚" or r["primary_pool"] == "theme_watch" for r in b3["watchlist"]),
       "新戰報已帶 primary_pool 時沿用、不重算")

    print("\n── ⑥ 只寫獨立輸出檔 ──")
    src_text = open(os.path.join(ROOT, "premarket.py"), encoding="utf-8").read()
    writes = re.findall(r'open\(([^,]+),\s*"w"', src_text)
    ok(writes == ["tmp"], f"premarket.py 唯一的寫檔為 premarket_brief.json 暫存檔（實得 {writes}）")
    ok("os.replace(tmp, OUTPUT_FILE)" in src_text and pm.OUTPUT_NAME == "premarket_brief.json", "原子改名寫入獨立檔")
    ok("fetch_finmind" not in src_text, "程式不呼叫 fetch_finmind")

    print("\n── ⑦ 交易日曆：讀不到或過期不得當成沒有假日 ──")
    good = "# 註解\n2026-01-01 元旦\n2026-12-25\n2027-01-01\n"
    with tempfile.TemporaryDirectory() as td:
        def cal(text, today):
            p = os.path.join(td, "h.txt")
            with open(p, "w", encoding="utf-8-sig") as f:
                f.write(text)
            return _refused(pm.require_calendar, p, today) or pm.require_calendar(p, today)
        ok(cal(good, "2026-12-30") == {"2026-01-01", "2026-12-25", "2027-01-01"}, "正常日曆（含 BOM、註解、尾註）")
        ok("FileNotFoundError" in _refused(pm.require_calendar, os.path.join(td, "沒有.txt"), "2026-12-30"), "檔案不存在 → 拒絕")
        ok("2026" in cal("\n", "2026-12-30") and "2026" in cal("# 只有註解\n", "2026-12-30"), "空的 → 拒絕")
        ok(all("ValueError" in cal(good + bad, "2026-12-30") for bad in ("2026-13-45\n", "2026/12/31\n", "xx\n")), "有無法解析的列 → 拒絕，不默默略過")
        ok("2027" in cal("2026-01-01\n2026-12-25\n", "2027-01-04"), "跨年後沒有新年度 → 拒絕")
        ok("2026" in cal("2027-01-01\n", "2027-01-04"), "前一交易日在去年、日曆只有今年 → 拒絕")
        ok(isinstance(cal("2026-01-01\n", "2026-12-31"), set), "年底最後一天只需要當年度")

    print("\n── ⑧ 戰報格式：不是本版的格式就拒絕 ──")
    ok(_refused(pm.check_report, report, radar.POOL_LAYERS) == "", "既有格式放行")
    ok(all("pools" in _refused(pm.check_report, dict(report, pools=x), radar.POOL_LAYERS) for x in (None, [], ["🌊 汪洋大魚"], True, 0, "", {})), "pools 不是有內容的物件 → 拒絕")
    ok(all("pool_scheme" in _refused(pm.check_report, dict(report, pool_scheme=x), radar.POOL_LAYERS) for x in (None, "", 0, "2027Q1", "2027Q2")), "舊魚池卻帶 pool_scheme（含 null）→ 拒絕")
    ok("schema_version" in _refused(pm.check_report, dict(report, schema_version="x"), radar.POOL_LAYERS), "出現 schema_version → 拒絕")
    ok(K.KEY_QUARTER in _refused(pm.check_report, dict(report, pools={**report["pools"], K.KEY_QUARTER: []}), radar.POOL_LAYERS), "舊格式混入新魚池 → 拒絕並指出名稱")
    ok("亂寫的池" in _refused(pm.check_report, dict(report, pools={**report["pools"], "亂寫的池": []}), radar.POOL_LAYERS), "有不認得的魚池 → 拒絕並指出名稱")
    ok(all(_refused(pm.check_report, dict(report, pools={"🌊 汪洋大魚": x}), radar.POOL_LAYERS) for x in (None, "卡", {"a": 1}, [1])), "魚池內容不是卡片清單 → 拒絕")
    ok(all(_refused(pm.check_report, x, radar.POOL_LAYERS) for x in ([], None, "x", dict(report, theme_watch=[]))), "最外層或 theme_watch 不是物件 → 拒絕")
    q1 = dict(report, pool_scheme=K.POOL_SCHEME, schema_version=K.SCHEMA_VERSION, pools={K.KEY_QUARTER: [], K.KEY_SELF: []}, theme_watch={})
    q1_no = lambda **kw: _refused(pm.check_report, dict(q1, **kw), radar.POOL_LAYERS)
    ok(q1_no() == "", "完整的 2027Q1 格式放行，分層不看傳入的舊池")
    ok("pool_scheme" in q1_no(schema_version="x"), "2027Q1 但 schema_version 不對 → 拒絕")
    ok("亂寫的池" in q1_no(pools={**q1["pools"], "亂寫的池": []}), "2027Q1 有不認得的魚池 → 拒絕並指出名稱")
    ok(all(q1_no(pools={K.KEY_QUARTER: x}) for x in (None, "卡", {"a": 1}, [1])) and all(q1_no(pools=x) for x in (None, [], {})), "2027Q1 的魚池內容不對 → 拒絕")
    ok(q1_no(theme_watch=[]) != "", "2027Q1 的 theme_watch 不是物件 → 拒絕")
    ok("pool_scheme" in _refused(_brief, dict(report, pool_scheme=None), ocean, {}, "2026-12-11"), "組簡報時也會檢查，不只主程式")

    print("\n── ⑨ 主程式：退出碼、不覆寫、不留暫存檔 ──")
    with tempfile.TemporaryDirectory() as td:
        run = lambda rep=report, c=good, at="2026-12-11T08:00:00+08:00": _run_main(td, rep, c, at)
        ok(run() == (0, False, False), "交易日＋正常日曆＋正常戰報 → 產出")
        ok(run(at="2026-12-25T08:00:00+08:00") == run(at="2026-12-12T08:00:00+08:00") == (0, True, False), "假日與週末 → 退出 0、不產出")
        ok(run(at="2026-12-24T16:30:00+00:00") == (0, True, False), "以台灣日期判斷：UTC 前一天晚上已是台灣假日")
        ok(run(c="") == run(c="2025-01-01\n") == (1, True, False), "日曆不可用 → 退出 1、保留既有簡報")
        ok(run(dict(report, pools=None)) == run(dict(report, pool_scheme="2027Q1")) == (1, True, False), "戰報格式不符 → 退出 1、保留既有簡報")

    print(f"\n✅ 盤前班全數通過：{_checks} 項斷言")
    return _checks


if __name__ == "__main__":
    main()
