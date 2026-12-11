"""
tests/test_premarket.py — V9.8 盤前班（premarket.py）離線回歸測試

性質：純離線。不連 yfinance、不呼叫 FinMind、不推送、不寫戰報。
戰報輸入取自 tests/fixtures/golden_v98.json 凍結的 12-10 戰報（V9.8 前產出，無 primary_pool → 走補算路徑）。
重點守住 B5：盤前班只排序／確認／警示，不產生新的「買入加碼」、不改寫來源戰報。
"""
import copy
import json
import os
import re
import sys
import tempfile

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import radar
import premarket as pm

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
    mv = pm.overnight_moves({"^SOX": [("2026-12-09", 100.0), ("2026-12-10", 95.0)], "TSM": [("2026-12-10", 1.0)]})
    ok(mv["^SOX"]["chg_pct"] == -5.0 and mv["^SOX"]["date"] == "2026-12-10", "漲跌幅＝末兩筆收盤")
    ok("TSM" not in mv, "資料不足 2 筆的標的略過")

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

    print(f"\n✅ 盤前班全數通過：{_checks} 項斷言")
    return _checks


if __name__ == "__main__":
    main()
