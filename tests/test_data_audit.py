"""
tests/test_data_audit.py — V9.9 回測資料品質稽核（aftersales/data_audit.py）離線測試

性質：純離線、手造價格序列與卡片；不讀價格快取、不讀 git 歷史、不連網、FinMind 0 次。
執行：python tests/run_all.py     （或 python tests/test_data_audit.py）

涵蓋：B 缺日／未成熟／T+1 量 0、C 差異判定與固定係數分類、D 跳空偵測（含漲跌停 10% 邊界）與 Yahoo 股本調整邊界、
      E 量 0／日期落後回溯、A 缺價統計、DQS 計算、6173 必列。
"""
import os
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from aftersales import data_audit as A  # noqa: E402

_checks = 0


def ok(cond, msg):
    global _checks
    _checks += 1
    if not cond:
        raise AssertionError(msg)
    print(f"  ✅ {msg}")


def section(title):
    print(f"\n── {title} " + "─" * max(0, 56 - len(title)))


CAL = [f"2026-08-{d:02d}" for d in (3, 4, 5, 6, 7, 10, 11, 12, 13, 14)]   # 10 個交易日


def test_b_alignment():
    section("B 日期對齊")
    full = {d: 1000 for d in CAL}
    w = A.window_check(CAL, full, "2026-08-03", horizons=(5,))
    ok(w["entry_day"] == "2026-08-04" and w["entry_ok"], "T+1＝日曆下一交易日且存在")
    ok(w["mature"][5] and w["complete"][5], "T+1..T+5 完整")
    ok(A.next_trading_day(CAL, "2026-08-08") == "2026-08-10", "週末訊號日 → 下週一")

    gap = dict(full)
    del gap["2026-08-06"]
    w = A.window_check(CAL, gap, "2026-08-03", horizons=(5,))
    ok(w["mature"][5] and not w["complete"][5] and w["missing_days"][5] == ["2026-08-06"], "窗口缺 1 日 → 不完整並列出缺日")

    nogo = dict(full)
    del nogo["2026-08-04"]
    w = A.window_check(CAL, nogo, "2026-08-03", horizons=(5,))
    ok(not w["entry_ok"], "T+1 缺列 → entry_ok False")

    zero = dict(full, **{"2026-08-04": 0})
    w = A.window_check(CAL, zero, "2026-08-03", horizons=(5,))
    ok(w["entry_ok"] and w["entry_zero_vol"] and w["zero_vol_days"][5] == ["2026-08-04"], "T+1 量 0（停牌補列）被標記")

    w = A.window_check(CAL, full, "2026-08-07", horizons=(5, 10))
    ok(w["mature"][5] and not w["mature"][10], "T+5 已到、T+10 未到 → 10 日未成熟")
    w = A.window_check(CAL, full, "2026-08-14", horizons=(5,))
    ok(w["entry_day"] is None and not w["entry_ok"] and not w["mature"][5], "最後一日訊號 → 無 T+1、未成熟")

    rep = A.audit_alignment([("2026-08-03", "X"), ("2026-08-03", "Y"), ("2026-08-14", "X")], CAL,
                            {"X": full, "Y": nogo}, horizons=(5, 10))
    ok(rep["entry_missing"] == 1 and rep["no_entry_day_yet"] == 1, "彙總：T+1 缺列 1、尚無 T+1 1")
    ok(rep["immature"] == {"5": 1, "10": 3} and rep["incomplete_window"]["5"] == 1, "彙總：未成熟與不完整計數")


def test_c_price():
    section("C 價格一致性")
    rel, bad = A.price_diff(101.0, 100.0)
    ok(abs(rel - 0.01) < 1e-12 and bad is False, "差 1.00% 不算超過（> 1% 才算）")
    ok(A.price_diff(101.5, 100.0)[1] is True, "差 1.5% → 超過")
    ok(A.price_diff(98.0, 100.0)[1] is True, "差 −2% → 超過（取絕對值）")
    ok(A.price_diff("無資料", 100.0) == (None, None), "卡片 close 非數值 → 不比對")
    ok(A.price_diff(100.0, 0) == (None, None), "快取價 ≤ 0 → 不比對")

    cards = [{"signal_date": d, "price_date": d, "stock_id": "R", "stock_name": "減資股", "close": 50.0}
             for d in CAL[:3]]
    cards += [{"signal_date": CAL[0], "price_date": CAL[0], "stock_id": "N", "stock_name": "雜訊股", "close": 100.0},
              {"signal_date": CAL[1], "price_date": CAL[1], "stock_id": "N", "stock_name": "雜訊股", "close": 100.0},
              {"signal_date": CAL[2], "price_date": CAL[2], "stock_id": "OK", "stock_name": "正常股", "close": 30.0},
              {"signal_date": CAL[2], "price_date": "0000-00-00", "stock_id": "OK", "stock_name": "正常股", "close": 30.0}]
    px = {("R", d): (50.0 / 0.94, 50.0 / 0.94) for d in CAL[:3]}            # 事後減資 6%：快取＝卡片 ÷ 0.94
    px[("N", CAL[0])] = (90.0, 90.0)
    px[("N", CAL[1])] = (110.0, 110.0)
    px[("OK", CAL[2])] = (30.0, 29.4)                                       # 除息：adj 較低，close 一致
    rep = A.audit_price_consistency(cards, px)
    ok(rep["compared"] == 6 and rep["not_comparable"] == 1, "0000 日期卡不比對")
    ok(rep["over_1pct_vs_close"] == 5, "vs close 超過 1%：減資股 3＋雜訊股 2")
    ok(set(rep["constant_factor_ratio_card_over_cache"]) == {"R"}
       and abs(rep["constant_factor_ratio_card_over_cache"]["R"] - 0.94) < 1e-4, "固定係數 0.94 歸類為股本調整")
    ok(rep["irregular_codes"] == ["N"] and rep["irregular_cards"] == 2, "比例不固定者列無法解釋")
    ok(rep["over_1pct_vs_adj_close"] == 6, "vs adj_close：除息股也超過 → 戰報比對應用 close")


def _ser(rows):
    return [(d, o, c, v) for d, o, c, v in rows]


def test_d_gaps():
    section("D 跳空與 Yahoo 股本調整")
    s = _ser([("d1", 145.0, 145.0, 10), ("d2", 159.5, 159.5, 10)])
    ok(A.detect_gaps(s) == [], "漲停 +10.0%（159.5/145 浮點誤差）不列事件")
    s = _ser([("d1", 100.0, 100.0, 10), ("d2", 88.0, 88.0, 10)])
    ev = A.detect_gaps(s)
    ok(len(ev) == 1 and ev[0]["date"] == "d2" and ev[0]["gap"] == -0.12, "開盤跳空 −12% 列事件")
    s = _ser([("d1", 302.0, 302.0, 10), ("d2", 302.0, 302.0, 0), ("d3", 302.0, 302.0, 0), ("d4", 271.5, 271.5, 10)])
    ev = A.detect_gaps(s)
    ok(len(ev) == 1 and ev[0]["date"] == "d4" and ev[0]["prev_date"] == "d1", "停牌量 0 列不當前收、復牌日跳空被抓到")
    s = _ser([("d1", 100.0, 100.0, 10), ("d2", 130.0, 130.0, 0)])
    ok(A.detect_gaps(s) == [], "量 0 的補列不列事件")

    ok(A.off_tick(302.127655) and not A.off_tick(302.5) and not A.off_tick(45.45)
       and A.off_tick(18.1586) and not A.off_tick(1450.0) and A.off_tick(1452.0), "台股升降單位格點判定")
    s = _ser([("d1", 1, 302.127655, 10), ("d2", 1, 300.212766, 10), ("d3", 1, 301.170213, 10),
              ("d4", 1, 271.5, 10), ("d5", 1, 272.0, 10)])
    b = A.capital_adjust_boundary(s)
    ok(b == {"date": "d4", "last_off_tick": "d3", "off_tick_days": 3}, "非格點收盤的下一列＝股本事件日")
    s = _ser([("d1", 1, 302.127655, 10), ("d2", 1, 300.0, 10), ("d3", 1, 301.0, 10)])
    ok(A.capital_adjust_boundary(s) is None, "非格點天數 < 3 視為雜訊")

    cal = ["d1", "d2", "d3", "d4", "d5"]
    series = {"6173": _ser([("d1", 302.1, 302.127655, 10), ("d2", 302.1, 300.212766, 10), ("d3", 300.0, 301.170213, 10),
                            ("d4", 271.5, 271.5, 10), ("d5", 272.0, 272.0, 10)]),
              "2330": _ser([(d, 100.0, 100.0, 10) for d in cal])}
    rep = A.audit_corporate_actions(series, [("d1", "6173"), ("d2", "2330")], cal,
                                    {"6173": "信昌電", "2330": "台積電"}, horizons=(5,))
    hi = [m for m in rep["manual_review"] if m["stock_id"] == "6173"]
    ok(hi and all(m["priority"] == "high" for m in hi) and any(m["date"] == "d4" for m in hi), "6173 必列且為 high")
    ok(rep["affected_signals"] == 1 and not any(m["stock_id"] == "2330" for m in rep["manual_review"]), "無事件個股不列")
    rep = A.audit_corporate_actions({"2330": series["2330"]}, [("d2", "2330")], cal, {}, horizons=(5,))
    ok(any(m["stock_id"] == "6173" and m["date"] is None for m in rep["manual_review"]), "6173 不在樣本時仍列說明")


def test_e_halt():
    section("E 停牌汙染（V9.5 回溯）")
    ok(A.halt_guard_retro(0, "2026-10-14", "2026-10-14") == "volume_zero", "量 0 → volume_zero")
    ok(A.halt_guard_retro("0", "2026-10-14", "2026-10-14") == "volume_zero", "量為字串 0 也判定")
    ok(A.halt_guard_retro(2388, "2026-08-26", "2026-08-27") == "price_date_lag", "price_date 落後訊號日 → lag")
    ok(A.halt_guard_retro(2388, "2026-08-27", "2026-08-27") is None, "正常卡不誤殺")
    ok(A.halt_guard_retro(None, "2026-08-27", "2026-08-27") is None, "量缺值不視為 0")
    ok(A.halt_guard_retro(100, "0000-00-00", "2026-08-27") is None, "0000 日期不判落後")
    cards = [{"signal_date": "2026-08-27", "stock_id": "1563", "stock_name": "巧新", "pool_norm": "🌊 汪洋大魚",
              "price_date": "2026-08-26", "volume": 2388, "signal_paused": None},
             {"signal_date": "2026-10-14", "stock_id": "6173", "stock_name": "信昌電", "pool_norm": "🌊 汪洋大魚",
              "price_date": "2026-10-14", "volume": 0, "signal_paused": None},
             {"signal_date": "2026-10-14", "stock_id": "2330", "stock_name": "台積電", "pool_norm": "🌊 汪洋大魚",
              "price_date": "2026-10-14", "volume": 30000, "signal_paused": None},
             {"signal_date": "2026-11-02", "stock_id": "9999", "stock_name": "後期", "pool_norm": "🌊 汪洋大魚",
              "price_date": "2026-10-30", "volume": 100, "signal_paused": True}]
    rep = A.audit_halt_contamination(cards)
    ok(rep["contaminated_cards"] == 2 and rep["cards_before_cutoff"] == 3, "10-18 前 3 張中 2 張應改判")
    ok(rep["by_reason"] == {"price_date_lag": 1, "volume_zero": 1}, "原因分類")
    ok(rep["after_cutoff_hits"] == 1, "10-18 後命中另列（不計入汙染）")
    ok(rep["exclude_from_main_conclusion"] == [("2026-08-27", "1563"), ("2026-10-14", "6173")], "剔除清單")


def test_a_and_dqs():
    section("A 缺價、DQS")
    cards = [{"signal_date": "2026-07-08", "stock_id": s, "stock_name": s, "pool_norm": "🌊 汪洋大魚"}
             for s in ("1", "1", "2", "3")]
    info = {"2": {"stock_name": "下市股", "date": "2026-08-20", "industry_category": "金融保險", "type": "twse"}}
    rep = A.audit_missing(cards, {"1", "3"}, "2026-12-08", info, ["1", "2", "3", "4"])
    ok(rep["missing_codes"] == 2 and rep["missing_code_rate"] == 0.5, "缺價率＝缺價代碼 ÷ 下載代碼")
    ok(rep["affected_main_buy_cards"] == 1 and rep["affected_card_rate"] == 0.25, "受影響買入卡占比")
    m2 = next(m for m in rep["missing"] if m["stock_id"] == "2")
    ok("2026-08-20" in m2["possible_cause"] and "資料不足" in m2["possible_cause"], "最後列名日早於全表 → 推斷下市並標資料不足")
    m4 = next(m for m in rep["missing"] if m["stock_id"] == "4")
    ok("資料不足" in m4["possible_cause"] and m4["main_buy_cards"] == 0, "無資訊代碼 → 資料不足")
    ok(rep["status"] == "warn", "缺價率 ≥ 5% → 警示")
    score, parts = A.dqs({"A": 0.0, "B": 0.0, "C": 0.0, "D": 0.0, "E": 0.0})
    ok(score == 100.0, "全無不良 → DQS 100")
    score, parts = A.dqs({"A": 0.1, "B": 0.0, "C": 0.0, "D": 0.0, "E": 0.0})
    ok(parts["A"] == 90.0 and score == 97.0, "A 不良 10% × 權重 30 → DQS 97")


def main():
    test_b_alignment()
    test_c_price()
    test_d_gaps()
    test_e_halt()
    test_a_and_dqs()
    print(f"\n✅ V9.9 資料品質稽核：{_checks} 項全過")


if __name__ == "__main__":
    main()
