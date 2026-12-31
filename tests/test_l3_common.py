"""
tests/test_l3_common.py — 2027Q1 L3 共用模組單元測試（C05；right_tech_spec.md §3.2／3.3／3.5／3.9）

涵蓋：factory/qc/exclusion.py（B1）、factory/qc/liquidity.py（B2）、factory/line/concentration.py（B4）、
      factory/warehouse/api_budget.py（B8，只驗純判定）、factory/warehouse/calendar.py（交易日曆）。
性質：全離線、零 API、零網路、零 Git；資料全為合成。唯一的檔案寫入是 W/tests/ 下以 tempfile 建立的專屬唯一暫存目錄（_tmp_l3_cal_*）內的合成假日檔，結束只刪本次自建目錄。
刻意「不入 run_all.py」（C05 範圍限制）。
執行：python -B tests/test_l3_common.py
"""
import os
import shutil
import sys
import tempfile

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import pandas as pd  # noqa: E402

from factory import config as C  # noqa: E402
from factory.qc import exclusion as EX  # noqa: E402
from factory.qc import liquidity as LQ  # noqa: E402
from factory.line import concentration as CN  # noqa: E402
from factory.warehouse import api_budget as AB  # noqa: E402
from factory.warehouse import calendar as CAL  # noqa: E402

_checks = 0


def ok(cond, msg):
    global _checks
    _checks += 1
    if not cond:
        raise AssertionError(msg)
    print(f"  ✅ {msg}")


def eq(actual, expected, msg):
    ok(actual == expected, f"{msg}｜輸入→預期 {expected!r}｜實際 {actual!r}")


def _section(t):
    print(f"\n── {t} " + "─" * max(4, 60 - len(t) * 2))


def mkdf(volumes, closes=None, end="2026-12-18"):
    """以 volumes（股）建日線，最後一列日期＝end，往前每個營業日一列。"""
    n = len(volumes)
    idx = pd.bdate_range(end=end, periods=n)
    if closes is None:
        closes = [100.0] * n
    return pd.DataFrame({"Close": closes, "Volume": volumes}, index=idx)


# =====================================================================
# B1 守門排除
# =====================================================================
def test_exclusion():
    LAST = "2026-12-18"
    base_kw = dict(latest_trade_date=LAST, industry_category="半導體業",
                   status_codes=set(), manual_codes=set())
    healthy = mkdf([1_000_000] * 130)

    _section("B1 健康基準與 X1")
    r = EX.classify_exclusion("2330", healthy, **base_kw)
    ok(not r.excluded and r.codes == () and r.verified and r.passed, "健康 130 列、證據齊全 → 通過（passed）")

    v = [1_000_000] * 130
    v[-1] = 0
    r = EX.classify_exclusion("2330", mkdf(v), **base_kw)
    ok(r.excluded and "X1" in r.codes, "X1：最後一列量 0 → 排除")

    r = EX.classify_exclusion("2330", mkdf([1_000_000] * 130, end="2026-12-17"), **base_kw)
    ok(r.excluded and r.codes == ("X1",), "X1：最後日期 12-17 落後最新交易日 12-18 → 排除")

    r = EX.classify_exclusion("2330", healthy, **{**base_kw, "latest_trade_date": None})
    ok(not r.excluded, "latest_trade_date 未知 → 不以落後判 X1（與 halt_guard 同）")

    r = EX.classify_exclusion("2330", None, **base_kw)
    ok(r.excluded and "X1" in r.codes and "X3" in r.codes, "無股價資料 → X1＋X3 排除，不當作通過")

    _section("B1 X2a：60 交易列連續零量 2 / 3")
    v2 = [1_000_000] * 130
    v2[-31:-29] = [0, 0]                       # 連續 2 日（窗口內）
    eq(EX.zero_volume_streak(mkdf(v2), 60), 2, "zero_volume_streak 連續 2 日")
    r = EX.classify_exclusion("2330", mkdf(v2), **base_kw)
    ok("X2a" not in r.codes and not r.excluded, "連續零量 2 日 → 不觸發 X2a")

    v3 = [1_000_000] * 130
    v3[-31:-28] = [0, 0, 0]
    eq(EX.zero_volume_streak(mkdf(v3), 60), 3, "zero_volume_streak 連續 3 日")
    r = EX.classify_exclusion("2330", mkdf(v3), **base_kw)
    ok("X2a" in r.codes and r.excluded, "連續零量 3 日 → X2a 排除（6173 減資停止買賣型態）")

    v_split = [1_000_000] * 130
    v_split[-31:-29] = [0, 0]
    v_split[-27:-25] = [0, 0]                  # 兩段各 2 日，中間有量
    eq(EX.zero_volume_streak(mkdf(v_split), 60), 2, "兩段各 2 日零量（不連續）→ 最長 2")

    v_old = [1_000_000] * 130
    v_old[10:14] = [0, 0, 0, 0]                # 窗口外（倒數第 120 列附近）
    eq(EX.zero_volume_streak(mkdf(v_old), 60), 0, "零量發生在近 60 列之外 → 不計")
    r = EX.classify_exclusion("2330", mkdf(v3), **{**base_kw, "x2_zero_streak": 4})
    ok("X2a" not in r.codes, "x2_zero_streak 可注入（4 日門檻下 3 日不觸發）")

    _section("B1 X3：上市交易列 119 / 120")
    r = EX.classify_exclusion("2330", mkdf([1_000_000] * 119), **base_kw)
    ok(r.excluded and "X3" in r.codes, "119 列 → X3 排除")
    r = EX.classify_exclusion("2330", mkdf([1_000_000] * 120), **base_kw)
    ok("X3" not in r.codes and not r.excluded, "120 列 → 通過 X3")
    r = EX.classify_exclusion("2330", mkdf([1_000_000] * 119), **{**base_kw, "min_listing_days": 119})
    ok("X3" not in r.codes, "min_listing_days 可注入")
    eq(EX.listing_trading_days(mkdf([1] * 50)), 50, "listing_trading_days 計有效列")

    _section("B1 X2b 狀態快照、X2c 人工核對與缺證")
    for code in ("disposition", "altered_trading", "full_delivery"):
        r = EX.classify_exclusion("2330", healthy, **{**base_kw, "status_codes": {code}})
        ok(r.excluded and r.codes == ("X2b",), f"X2b：狀態 {code} → 排除")
    r = EX.classify_exclusion("2330", healthy, **{**base_kw, "status_codes": {"attention"}})
    ok(not r.excluded and r.passed, "狀態僅 attention（注意股）→ 不排除")
    r = EX.classify_exclusion("2330", healthy, **{**base_kw, "manual_codes": {"2330", "1234"}})
    ok(r.excluded and r.codes == ("X2c",), "X2c：人工清單含該股 → 排除")
    r = EX.classify_exclusion("2330", healthy, **{**base_kw, "manual_codes": {"1234"}})
    ok(not r.excluded and r.passed, "人工清單不含該股 → 通過")

    r = EX.classify_exclusion("2330", healthy, **{**base_kw, "status_codes": None})
    ok(not r.excluded and r.unverified == ("X2b",) and not r.verified and not r.passed,
       "快照不可用（None）→ 不排除，但 unverified=X2b、passed=False（缺證不當通過）")
    r = EX.classify_exclusion("2330", healthy, **{**base_kw, "manual_codes": None})
    ok(not r.excluded and r.unverified == ("X2c",) and not r.passed,
       "人工核對未完成（None）→ 不排除，但 unverified=X2c、passed=False")
    r = EX.classify_exclusion("2330", healthy, **{**base_kw, "status_codes": None, "manual_codes": None})
    eq(r.unverified, ("X2b", "X2c"), "兩項皆缺證 → unverified 兩碼")

    _section("B1 X4 與 ETF 例外")
    for sid, ind in (("00923", "ETF"), ("00635U", "ETF"), ("1234", "受益憑證"), ("1234", "ETN"), ("12345", "")):
        r = EX.classify_exclusion(sid, healthy, **{**base_kw, "industry_category": ind})
        ok(r.excluded and "X4" in r.codes, f"X4：{sid}／{ind or '空'} → 排除")
    r = EX.classify_exclusion("00923", healthy, **{**base_kw, "industry_category": "ETF", "allow_etf": True})
    ok(not r.excluded and "X4" not in r.codes and r.passed, "allow_etf=True（避險／自選）→ 略過 X4")
    r = EX.classify_exclusion("00923", mkdf([1_000_000] * 119), **{**base_kw, "industry_category": "ETF",
                                                                 "allow_etf": True})
    ok(r.excluded and r.codes == ("X3",), "allow_etf 只略過 X4，其他關卡照判")
    ok(EX.is_etf_like("2330", "半導體業") is False and EX.is_etf_like("2330", None) is False, "一般股不是 ETF")

    _section("B1 mode=flag（自選）")
    r = EX.classify_exclusion("2330", mkdf(v3), **{**base_kw, "mode": "flag"})
    ok(not r.excluded and "X2a" in r.codes and not r.passed, "flag：excluded 恆 False，仍列出 codes、passed=False")
    try:
        EX.classify_exclusion("2330", healthy, mode="bogus", **base_kw)
        ok(False, "未知 mode 應丟 ValueError")
    except ValueError:
        ok(True, "未知 mode → ValueError")
    r = EX.classify_exclusion("2330", mkdf([1_000_000] * 119), **{**base_kw, "status_codes": {"disposition"}})
    ok(set(r.codes) == {"X2b", "X3"}, "多項同時命中 → codes 全列")


# =====================================================================
# B2 流動性
# =====================================================================
def test_liquidity():
    MIN_L, MIN_V = C.LIQ_MIN_LOTS, C.LIQ_MIN_VALUE_NTD   # 1000 張、5,000 萬

    _section("B2 stats：列數、張股換算、逐日乘積")
    s = LQ.liquidity_stats(mkdf([1_000_000] * 20, [100.0] * 20), 20)
    eq((s["n"], s["avg_vol_lots"], s["avg_value_ntd"]), (20, 1000.0, 100_000_000.0), "20 列：100 萬股＝1000 張；成交值 1 億")
    s = LQ.liquidity_stats(mkdf([1_000_000] * 19), 20)
    eq(s["n"], 19, "19 列 → n=19")
    ok(LQ.passes_liquidity(s, MIN_L, MIN_V) == (False, "short"), "19/20 列 → (False,'short')")
    ok(LQ.passes_liquidity(LQ.liquidity_stats(mkdf([1_000_000] * 20)), MIN_L, MIN_V) == (True, "ok"),
       "20/20 列且達標 → (True,'ok')")

    # 逐日 Close×Volume 再平均 ≠ 平均收盤 × 平均量
    vols = [3_000_000, 1_000_000] * 10
    cls = [10.0, 30.0] * 10
    s = LQ.liquidity_stats(mkdf(vols, cls), 20)
    eq(s["avg_value_ntd"], 30_000_000.0, "成交值＝逐日 Close×Volume 平均（3,000 萬；非均價×均量的 4,000 萬）")
    eq(s["avg_vol_lots"], 2000.0, "均量 200 萬股＝2000 張")

    v = [100_000_000] * 10 + [1_000_000] * 20
    s = LQ.liquidity_stats(mkdf(v), 20)
    eq((s["n"], s["avg_vol_lots"]), (20, 1000.0), "只取最後 20 列（前 10 列大量不計）")

    d = mkdf([1_000_000] * 22)
    d.iloc[3, d.columns.get_loc("Volume")] = float("nan")
    eq(LQ.liquidity_stats(d, 20)["n"], 20, "NaN 列先剔除再取 20 列")
    eq(LQ.liquidity_stats(None)["n"], 0, "None → n=0")
    ok(LQ.passes_liquidity(LQ.liquidity_stats(None), MIN_L, MIN_V) == (False, "short"), "無資料 → short")

    _section("B2 門檻：lots／value，等於與略低")
    # 張數門檻：價格拉高，確保成交值不是限制條件
    at = LQ.liquidity_stats(mkdf([1_000_000] * 20, [100.0] * 20), 20)
    ok(LQ.passes_liquidity(at, MIN_L, MIN_V) == (True, "ok"), "均量剛好 1000 張（等於）→ 通過")
    below = LQ.liquidity_stats(mkdf([999_000] * 20, [100.0] * 20), 20)
    ok(LQ.passes_liquidity(below, MIN_L, MIN_V) == (False, "lots"), "均量 999 張（略低）→ lots")
    # 成交值門檻：張數 2000 張足夠
    eq_v = LQ.liquidity_stats(mkdf([2_000_000] * 20, [25.0] * 20), 20)
    eq(eq_v["avg_value_ntd"], 50_000_000.0, "收盤 25×200 萬股＝5,000 萬")
    ok(LQ.passes_liquidity(eq_v, MIN_L, MIN_V) == (True, "ok"), "成交值剛好 5,000 萬（等於）→ 通過")
    low_v = LQ.liquidity_stats(mkdf([2_000_000] * 20, [24.99] * 20), 20)
    ok(LQ.passes_liquidity(low_v, MIN_L, MIN_V) == (False, "value"), "成交值略低於 5,000 萬 → value")
    both = LQ.liquidity_stats(mkdf([500_000] * 20, [10.0] * 20), 20)
    ok(LQ.passes_liquidity(both, MIN_L, MIN_V) == (False, "lots"), "兩項皆不足 → 先回 lots（判定順序 short→lots→value）")
    ok(LQ.passes_liquidity(at, 1000.5, MIN_V) == (False, "lots"), "門檻可注入（1000.5 張）")
    ok(LQ.passes_liquidity(LQ.liquidity_stats(mkdf([1_000_000] * 10), 10), MIN_L, MIN_V, window=10)
       == (True, "ok"), "window 可注入（10/10 列）")


# =====================================================================
# B4 集中度
# =====================================================================
def card(sid, theme, subcat, **kw):
    d = {"stock_id": sid, "theme": theme, "subcat": subcat}
    d.update(kw)
    return d


def test_concentration():
    CAPS = dict(total_cap=20, theme_cap=5, subcat_cap=2)

    _section("B4 邊界：總數 20／題材 5／子類 2")
    ranked = [card(f"A{i}", "T", f"S{i}") for i in range(6)]
    sel, ov = CN.apply_caps(ranked, **CAPS)
    ok([c["stock_id"] for c in sel] == ["A0", "A1", "A2", "A3", "A4"] and ov[0]["stock_id"] == "A5"
       and ov[0]["line_status"] == "上限排除:theme", "同題材第 5 檔入選、第 6 檔 → 上限排除:theme")

    ranked = [card("B0", "T0", "S"), card("B1", "T1", "S"), card("B2", "T2", "S")]
    sel, ov = CN.apply_caps(ranked, **CAPS)
    ok(len(sel) == 2 and ov[0]["stock_id"] == "B2" and ov[0]["line_status"] == "上限排除:subcat",
       "同子類第 2 檔入選、第 3 檔 → 上限排除:subcat")

    ranked = [card(f"C{i}", f"T{i % 5}", f"S{i}") for i in range(25)]
    sel, ov = CN.apply_caps(ranked, **CAPS)
    ok(len(sel) == 20 and len(ov) == 5 and all(c["line_status"] == "上限排除:total" for c in ov),
       "總數滿 20 後其餘 → 上限排除:total（題材各 4＋第 5 檔都未超題材上限）")
    ranked = [card(f"D{i}", f"T{i % 5}", f"S{i}") for i in range(20)]
    sel, ov = CN.apply_caps(ranked, **CAPS)
    ok(len(sel) == 20 and ov == [], "剛好 20 檔、各題材 4 檔 → 全入選、無 overflow")

    _section("B4 穩定順序、不改輸入")
    ranked = [card("E3", "X", "a"), card("E1", "Y", "b"), card("E2", "X", "c"), card("E4", "Z", "d")]
    snap = [dict(c) for c in ranked]
    sel, ov = CN.apply_caps(ranked, total_cap=3, theme_cap=5, subcat_cap=2)
    ok([c["stock_id"] for c in sel] == ["E3", "E1", "E2"] and [c["stock_id"] for c in ov] == ["E4"],
       "選出順序＝輸入順序（不依代碼重排）")
    ok(ranked == snap and "line_status" not in ranked[3], "輸入卡片未被修改（overflow 為副本）")
    sel2, ov2 = CN.apply_caps(ranked, total_cap=3, theme_cap=5, subcat_cap=2)
    ok(sel == sel2 and ov == ov2, "相同輸入兩次結果一致")

    _section("B4 未分類：僅暫排，不進最終或可遞補名單")
    ranked = [card("U1", "T", "📌 其他"), card("U2", None, "S1"), card("U3", "T", ""),
              card("G1", "T", "S1"), card("G2", "T", "S2")]
    sel, ov = CN.apply_caps(ranked, **CAPS)
    ok([c["stock_id"] for c in sel] == ["G1", "G2"], "排名在前的未分類不占名額，已分類 G1、G2 入選")
    ok([c["stock_id"] for c in ov] == ["U1", "U2", "U3"] and all(c["line_status"] == "未分類暫排" for c in ov),
       "三種未分類（📌 其他／theme 缺值／子類空字串）皆 → 未分類暫排")
    eq(CN.eligible_reserves(ov), [], "未分類不在可遞補名單")
    many = [card(f"V{i}", "T", "📌 其他") for i in range(5)]
    sel, ov = CN.apply_caps(many, **CAPS)
    ok(sel == [] and len(ov) == 5, "5 檔皆未分類（子類上限 2）→ 仍全暫排，不因『其他＋代碼』各占一類而入選")

    _section("B4 overflow 原因與可遞補名單（含 swap_ok_for）")
    # total=3, theme=2, subcat=1
    cp = dict(total_cap=3, theme_cap=2, subcat_cap=1)
    ranked = [card("m1", "A", "s1"), card("m2", "A", "s2"), card("m3", "B", "s3"),
              card("r1", "A", "s4"), card("r2", "B", "s3"), card("r3", "C", "s5"),
              card("u1", "C", "📌 其他")]
    sel, ov = CN.apply_caps(ranked, **cp)
    ok([c["stock_id"] for c in sel] == ["m1", "m2", "m3"], "選出 m1、m2、m3")
    reasons = {c["stock_id"]: c["line_status"] for c in ov}
    eq(reasons, {"r1": "上限排除:total", "r2": "上限排除:total", "r3": "上限排除:total", "u1": "未分類暫排"},
       "總數已滿時 overflow 原因為 total（先判總數）、未分類另列")
    # 分別驗證 theme／subcat 原因（總數未滿）
    sel_t, ov_t = CN.apply_caps(ranked, total_cap=9, theme_cap=2, subcat_cap=1)
    reasons_t = {c["stock_id"]: c["line_status"] for c in ov_t}
    eq(reasons_t, {"r1": "上限排除:theme", "r2": "上限排除:subcat", "u1": "未分類暫排"},
       "總數未滿：r1 → theme、r2 → subcat、u1 → 未分類")

    elig = CN.eligible_reserves(ov)
    eq([c["stock_id"] for c in elig], ["r1", "r2", "r3"], "可遞補＝3 檔因上限被擠出者（u1 不在內）")
    sw = CN.swap_candidates(sel, elig + [c for c in ov if c["stock_id"] == "u1"], **cp)
    swm = {c["stock_id"]: c["swap_ok_for"] for c in sw}
    eq(sorted(swm), ["r1", "r2", "r3"], "swap_candidates 會濾掉即使被傳入的未分類候補")
    eq(swm["r1"], ["m1", "m2"], "r1（題材 A 已滿）只能替換同題材的 m1、m2；換 m3 會使 A 變 3 檔")
    eq(swm["r2"], ["m3"], "r2（子類 s3 與 m3 相同）只能替換 m3；換別人會使 s3 出現 2 次")
    eq(swm["r3"], ["m1", "m2", "m3"], "r3（全新題材／子類）可替換任一成員")
    ok(all("swap_ok_for" not in c for c in elig), "swap_candidates 回傳副本，不改輸入候補")

    _section("B4 validate_frozen 獨立重算")
    params = dict(total_cap=3, theme_cap=2, subcat_cap=1)
    eq(CN.validate_frozen(sel, sw, params), [], "正確的凍結名單 → 無違規")
    bad = [dict(c) for c in sw]
    bad[0]["swap_ok_for"] = ["m3"]
    codes = [v["code"] for v in CN.validate_frozen(sel, bad, params)]
    eq(codes, ["swap_mismatch"], "swap_ok_for 被竄改 → swap_mismatch")
    nokey = [{k: v for k, v in sw[0].items() if k != "swap_ok_for"}]
    eq([v["code"] for v in CN.validate_frozen(sel, nokey, params)], ["swap_missing"], "候補缺 swap_ok_for → swap_missing")
    over = sel + [card("m4", "A", "s9")]
    codes = {v["detail"] for v in CN.validate_frozen(over, [], params) if v["code"] == "cap"}
    eq(codes, {"total", "theme:A"}, "成員超過總數與題材上限 → cap 違規（total、theme:A）")
    dup = CN.validate_frozen(sel + [dict(sel[0])], [], dict(total_cap=9, theme_cap=9, subcat_cap=9))
    ok(any(v["code"] == "duplicate" for v in dup), "代碼重複 → duplicate")
    un = CN.validate_frozen([card("x", "T", "📌 其他")], [card("y", None, "S")], dict(total_cap=9, theme_cap=9, subcat_cap=9))
    eq(sorted(v["code"] for v in un), ["unclassified_member", "unclassified_reserve"], "成員與候補含未分類 → 各一違規")

    _section("B4 其他：自選集中度警示、β 同群")
    cards = [card("s1", "T", "P"), card("s2", "T", "P"), card("s3", "T", "P"), card("s4", "T", "Q"),
             card("s5", "T", "📌 其他"), card("s6", "T", "📌 其他"), card("s7", "T", "📌 其他")]
    eq(CN.concentration_flags(cards, 2), {"s1": ["concentration_subcat>2"], "s2": ["concentration_subcat>2"],
                                          "s3": ["concentration_subcat>2"]},
       "同子類 3 檔 > 2 → 全數警示；未分類不計入群")
    eq(CN.concentration_flags(cards[:2] + cards[3:4], 2), {}, "同子類剛好 2 檔 → 不警示")
    mg = CN.merge_beta_theme([card("p", "AI", "x"), card("q", "記憶體", "y")], {"AI"})
    eq([c["theme"] for c in mg], ["AI", "β 同群"], "β 模式：非豁免題材併為『β 同群』，豁免題材保留")
    ok(mg[0] is not None and card("p", "AI", "x")["theme"] == "AI", "merge_beta_theme 回傳副本")


# =====================================================================
# B8 API 預算（純判定）
# =====================================================================
def test_non_string_labels():
    _section("B4 非字串標籤拒收")
    caps = dict(total_cap=2, theme_cap=2, subcat_cap=2)
    for tk, sk in (("theme", "subcat"), ("theme_final", "subcat_final")):
        keys = dict(theme_key=tk, subcat_key=sk)
        params = dict(**caps, **keys)
        good = {"stock_id": "1000", tk: "T", sk: "S"}
        spare = dict(good, stock_id="2000", swap_ok_for=["1000"])
        for field in (tk, sk):
            for value in ([], {}, 1, 2.5, True, None):
                bad = {**good, field: value}
                reserve = {**spare, field: value}
                msg = f"{field}={value!r}"
                selected, overflow = CN.apply_caps([bad, good], **params)
                eq(selected, [good], msg + " 選取排除")
                eq(overflow, [dict(bad, line_status=CN.STATUS_UNCLASSIFIED)], msg + " 暫排")
                eq(CN.eligible_reserves([dict(reserve, line_status="上限排除:total")], **keys),
                   [], msg + " 不可遞補")
                eq(CN.swap_candidates([good], [reserve], **params), [], msg + " 拒絕異常候補")
                eq(CN.swap_candidates([bad], [spare], **params), [], msg + " 異常成員不模擬替換")
                for members, reserves, code, sid in (([bad], [spare], "unclassified_member", "1000"),
                                                      ([good], [reserve], "unclassified_reserve", "2000")):
                    errors = CN.validate_frozen(members, reserves, params)
                    eq([(e["code"], e["stock_ids"]) for e in errors], [(code, [sid])], msg)
                    ok(field in errors[0]["detail"] and "非字串" in errors[0]["detail"], msg + " 原因")
                if field == tk:
                    eq(CN.merge_beta_theme([bad], set(), theme_key=tk), [bad], msg + " 不掩蓋異常")
                else:
                    eq(CN.concentration_flags([bad], subcat_cap=0, subcat_key=sk), {}, msg + " 不分群")


def test_api_budget():
    _section("B8 radar：軟 170／硬 195")
    b = AB.ApiBudget(170, 195)
    for used in (169,):
        ok(all(b.allow(used, p) for p in (1, 2, 3, 4, 5, 8)), f"used={used}（<軟上限）→ 任何優先序皆放行")
    ok(all(b.allow(170, p) for p in (1, 2, 3)) and not any(b.allow(170, p) for p in (4, 5, 8)),
       "used=170（軟上限）→ 僅 priority ≤ 3 放行")
    ok(all(b.allow(194, p) for p in (1, 2, 3)) and not any(b.allow(194, p) for p in (4, 5, 8)),
       "used=194（硬上限前一）→ 仍僅 priority ≤ 3 放行")
    ok(not any(b.allow(195, p) for p in (1, 2, 3, 4, 5, 8)), "used=195（硬上限）→ 全拒絕")
    ok(not any(b.allow(250, p) for p in (1, 2, 3)), "used=250（超過硬上限）→ 全拒絕")
    ok(not b.allow(170, None) and not b.allow(170, True) and b.allow(169, None),
       "priority 缺值／布林在軟上限後視為最低優先；軟上限前仍放行")
    eq((b.zone(169), b.zone(170), b.zone(194), b.zone(195)), ("open", "soft", "soft", "hard"), "zone 分區")

    _section("B8 建表：硬上限 190（189／190）")
    bb = AB.ApiBudget.build_budget()
    eq((bb.soft, bb.hard), (C.BUILD_API_BUDGET, C.BUILD_API_BUDGET), "build_budget 取 config.BUILD_API_BUDGET（無軟上限）")
    ok(bb.allow(189, 1) and bb.allow(189, 9), "used=189 → 放行（任何優先序）")
    ok(not bb.allow(190, 1) and not bb.allow(190, 9), "used=190 → 全拒絕（含最高優先）")
    rb = AB.ApiBudget.radar_budget()
    eq((rb.soft, rb.hard), (C.API_SOFT, C.API_HARD), "radar_budget 取 config.API_SOFT／API_HARD")
    ok((C.API_SOFT, C.API_HARD, C.BUILD_API_BUDGET) == (170, 195, 190), "config 預設值＝170／195／190")
    for bad in ((-1, 5), (6, 5)):
        try:
            AB.ApiBudget(*bad)
            ok(False, f"ApiBudget{bad} 應丟 ValueError")
        except ValueError:
            ok(True, f"ApiBudget{bad} → ValueError")
    ok(AB.ApiBudget(10, 20, protected_priority=1).allow(10, 1) and not AB.ApiBudget(10, 20, protected_priority=1).allow(10, 2),
       "protected_priority 可注入")


# =====================================================================
# 交易日曆
# =====================================================================
def test_calendar():
    # 專屬唯一暫存目錄：不碰既有的 tests/_tmp_l3_calendar（可能是他人檔案或連結）；只清本次自建者
    tmp = tempfile.mkdtemp(prefix="_tmp_l3_cal_", dir=os.path.join(ROOT, "tests"))
    try:
        # 2026-12-19 為週六 → 2026-12-21 週一；2027-01-02 週六、2027-01-04 週一
        H = {"2026-12-24", "2026-12-31", "2027-01-01"}   # 合成假日（非真實休市表）

        _section("日曆：週末、假日")
        ok(not CAL.is_trading_day("2026-12-19", set()) and not CAL.is_trading_day("2026-12-20", set()),
           "週六、週日 → 非交易日（無假日檔也成立）")
        ok(CAL.is_trading_day("2026-12-21", H) and not CAL.is_trading_day("2026-12-24", H), "平日一般日 → 交易日；合成假日 → 否")
        eq(CAL.prev_trading_day("2026-12-21", H), "2026-12-18", "週一的前一交易日＝上週五")
        eq(CAL.next_trading_day("2026-12-18", H), "2026-12-21", "週五的下一交易日＝下週一")
        eq(CAL.next_trading_day("2026-12-23", H), "2026-12-25", "12-24 為假日 → 下一交易日跳到 12-25")
        eq(CAL.prev_trading_day("2026-12-25", H), "2026-12-23", "反向跳過假日")

        _section("日曆：trading_days_between（不含起日、含迄日）")
        eq(CAL.trading_days_between("2026-12-23", "2026-12-28", H), 2, "12-23→12-28：24 假日、26/27 週末 → 25、28 共 2 日")
        eq(CAL.trading_days_between("2026-12-18", "2026-12-21", set()), 1, "週五→週一＝1 日")
        eq(CAL.trading_days_between("2026-12-21", "2026-12-21", H), 0, "起迄同日＝0")
        eq(CAL.trading_days_between("2026-12-28", "2026-12-23", H), -2, "迄日在前 → 負值鏡像")
        eq(CAL.trading_days_between("2026-12-14", "2026-12-18", set()), 4, "同週一→五＝4 日")

        _section("日曆：跨年")
        eq(CAL.prev_trading_day("2027-01-04", H), "2026-12-30", "01-04 往前：01-03 日、01-02 六、01-01 假、12-31 假 → 12-30")
        eq(CAL.next_trading_day("2026-12-30", H), "2027-01-04", "12-30 往後跨年 → 01-04")
        eq(CAL.trading_days_between("2026-12-30", "2027-01-04", H), 1, "12-30→01-04 只含 01-04 一日")
        eq(CAL.trading_days_between("2026-12-29", "2027-01-05", H), 3, "12-29→01-05：12-30、01-04、01-05 共 3 日")
        eq(CAL.shift_trading_days("2027-01-04", -3, H), "2026-12-28", "事件窗口前 3 交易日：01-04 → 12-30、12-29、12-28")
        eq(CAL.shift_trading_days("2026-12-29", 2, H), "2027-01-04", "往後 2 交易日跨年（12-30、01-04）")
        eq(CAL.shift_trading_days("2026-12-30", 0, H), "2026-12-30", "n=0 回原日期")
        eq(CAL.shift_trading_days("2026-12-19", 1, H), "2026-12-21", "起日為週六亦可位移")
        eq(CAL.prev_trading_day("2027-01-04", set()), "2027-01-01", "不給假日 → 僅排除週末（01-03 日、01-02 六 → 01-01）")

        _section("日曆：假日檔缺失警告（合成檔）")
        missing = os.path.join(tmp, "nope.txt")
        hol, warns = CAL.load_holidays_checked(missing)
        ok(hol == set() and len(warns) == 1 and "缺失" in warns[0], "假日檔不存在 → 空集合＋缺失警告")
        eq(CAL.load_holidays(missing), set(), "load_holidays 缺檔不丟例外、回空集合")
        empty = os.path.join(tmp, "empty.txt")
        open(empty, "w", encoding="utf-8").close()
        hol, warns = CAL.load_holidays_checked(empty)
        ok(hol == set() and len(warns) == 1 and "無有效日期" in warns[0], "假日檔存在但無有效日期 → 警告")
        good = os.path.join(tmp, "holidays.txt")
        with open(good, "w", encoding="utf-8-sig") as f:
            f.write("2026-12-24 合成假日\n# 註解行\n壞行\n2027/01/01\n2027-01-01\n\n2026-12-31\n")
        hol, warns = CAL.load_holidays_checked(good)
        ok(hol == {"2026-12-24", "2027-01-01", "2026-12-31"} and warns == [], "解析：只收 yyyy-MM-dd 開頭行（含 BOM），壞行與斜線格式略過、無警告")
        w = CAL.year_coverage_warnings({"2026-12-24"}, ["2026-12-30", "2027-01-04"])
        ok(len(w) == 1 and "2027" in w[0], "假日檔沒有 2027 年資料而需判斷 2027 日期 → 年度覆蓋警告")
        eq(CAL.year_coverage_warnings(H, ["2026-12-30", "2027-01-04"]), [], "兩個年度都有資料 → 無警告")

        _section("日曆：與 premarket 同口徑（合成檔對照）")
        try:
            import premarket as PM
        except Exception as e:  # noqa: BLE001
            ok(True, f"（略過）premarket 無法匯入：{type(e).__name__}")
        else:
            eq(PM.load_holidays(good), CAL.load_holidays(good), "load_holidays 與 premarket 同結果")
            for d in ("2026-12-21", "2027-01-04", "2026-12-25"):
                eq(PM.prev_trading_day(d, H), CAL.prev_trading_day(d, H), f"prev_trading_day({d}) 與 premarket 同")
    finally:
        if os.path.isdir(tmp) and not os.path.islink(tmp):
            shutil.rmtree(tmp, ignore_errors=True)


# =====================================================================
# C05.1 補測：B1 zero_volume_streak 簽名、B4 top_n 對應、X2b/X2c 缺證
# =====================================================================
def test_c05_1():
    _section("C05.1 B1 zero_volume_streak(df, lookback, min_streak) 相容性")
    def vol(zeros_at, n=130):
        v = [1_000_000] * n
        for i in zeros_at:
            v[i] = 0
        return v
    v2, v3 = vol([-3, -2]), vol([-4, -3, -2])
    v_split = vol([-8, -7, -3, -2])
    v_out = vol([5, 6, 7, 8])
    ok(len(v2) == 130, "合成資料 130 列")
    eq(EX.zero_volume_streak(mkdf(v2), 60, 3), 2, "位置參數 (df, 60, 3)：連續 2 日 → 實際值 2（低於門檻仍回實際值）")
    eq(EX.zero_volume_streak(mkdf(v3), lookback=60, min_streak=3), 3, "關鍵字 lookback／min_streak：連續 3 日 → 3")
    eq(EX.zero_volume_streak(mkdf(v_split), 60, 3), 2, "分段（2＋2）→ 最長 2")
    eq(EX.zero_volume_streak(mkdf(v_out), 60, 3), 0, "視窗外零量 → 0")
    eq(EX.zero_volume_streak(mkdf(v3)), 3, "不帶門檻參數（預設）仍可呼叫")
    eq(EX.zero_volume_streak(mkdf(v3), 60), 3, "舊呼叫 (df, 60) 不變")
    eq(EX.zero_volume_streak(mkdf(v3), 60, 4), 3, "自訂 min_streak=4 不改原始計數（仍 3）")
    eq(EX.zero_volume_streak(mkdf(v3), 60, 1), 3, "min_streak=1 不改原始計數（仍 3）")
    eq(EX.zero_volume_streak(None, 60, 3), 0, "無資料 → 0")
    kw = dict(latest_trade_date="2026-12-18", industry_category="半導體業", status_codes=set(), manual_codes=set())
    r3 = EX.classify_exclusion("2330", mkdf(v3), **kw)
    r4 = EX.classify_exclusion("2330", mkdf(v3), x2_zero_streak=4, **kw)
    ok("X2a" in r3.codes and "X2a" not in r4.codes, "判定只由 classify_exclusion 的 x2_zero_streak 決定（3 觸發、4 不觸發）")
    eq(EX.zero_volume_streak(mkdf(v3), 60), 3, "分類門檻改變後原始計數不變")

    _section("C05.1 B4 params.top_n → total_cap")
    def cards20(n=20):
        # 4 題材 × 5 檔、10 子類 × 2 檔，剛好貼著 20/5/2
        return [card(f"c{i:02d}", f"T{i // 5}", f"S{i // 2}") for i in range(n)]
    official = dict(top_n=20, theme_cap=5, subcat_cap=2)
    snap = dict(official)
    m20 = cards20()
    eq(CN.validate_frozen(m20, [], official), [], "正式 params（top_n=20/5/2）：20 檔通過")
    eq(official, snap, "validate_frozen 不修改傳入 params（外部 JSON／雜湊不變）")
    eq(CN.validate_frozen(m20, [], dict(total_cap=20, theme_cap=5, subcat_cap=2)), [], "舊鍵 total_cap 仍接受")
    eq(CN.validate_frozen(m20, [], dict(top_n=20, total_cap=20, theme_cap=5, subcat_cap=2)), [], "兩鍵相同 → 接受")
    m21 = m20 + [card("c20", "T4", "S10")]
    v = CN.validate_frozen(m21, [], official)
    eq([(x["code"], x["detail"]) for x in v], [("cap", "total")], "21 檔超限 → cap/total（既有違規契約）")
    for bad, why in ((dict(top_n=20, total_cap=19, theme_cap=5, subcat_cap=2), "total_cap_conflict"),
                     (dict(theme_cap=5, subcat_cap=2), "total_cap_missing"),
                     (dict(top_n=0, theme_cap=5, subcat_cap=2), "top_n_invalid"),
                     (dict(top_n="20", theme_cap=5, subcat_cap=2), "top_n_invalid"),
                     (dict(top_n=None, theme_cap=5, subcat_cap=2), "top_n_invalid"),
                     (dict(top_n=True, theme_cap=5, subcat_cap=2), "top_n_invalid"),
                     (dict(top_n=-1, theme_cap=5, subcat_cap=2), "top_n_invalid"),
                     (dict(top_n=20, subcat_cap=2), "theme_cap_missing"),
                     (dict(top_n=20, theme_cap=5, subcat_cap=0), "subcat_cap_invalid"),
                     ({}, "total_cap_missing")):
        v = CN.validate_frozen(m20, [], bad)
        ok(len(v) == 1 and v[0]["code"] == "params_invalid" and why in v[0]["detail"],
           f"非法 params {bad} → params_invalid（{why}），不丟 KeyError、不默認 20")
    v = CN.validate_frozen(m21, [], dict(top_n=20, total_cap=19, theme_cap=5, subcat_cap=2))
    eq([x["code"] for x in v], ["params_invalid"], "矛盾 params 不因名單內容而被靜默接受")
    ok(CN.normalize_cap_params(official)[0] == dict(total_cap=20, theme_cap=5, subcat_cap=2), "normalize_cap_params 對應 top_n→total_cap")

    _section("C05.1 B4 20 檔／theme 5／subcat 2 下候補 swap_ok_for 一致")
    caps = dict(total_cap=20, theme_cap=5, subcat_cap=2)
    rs = [card("r_new", "T9", "S99"),            # 全新題材／子類：可換任一成員
          card("r_t0", "T0", "S98")]             # 題材 T0 已滿 5：只能換 T0 的 5 檔
    sw = CN.swap_candidates(m20, rs, **caps)
    by = {c["stock_id"]: c["swap_ok_for"] for c in sw}
    eq(len(by["r_new"]), 20, "全新候補可替換 20 檔任一")
    eq(by["r_t0"], [f"c{i:02d}" for i in range(5)], "T0 候補只能替換 T0 的 5 檔")
    eq(CN.validate_frozen(m20, sw, official), [], "swap_candidates 結果與 validate_frozen（top_n 鍵）一致 → 無違規")
    tampered = [dict(c) for c in sw]
    tampered[1]["swap_ok_for"] = ["c10"]
    eq([x["code"] for x in CN.validate_frozen(m20, tampered, official)], ["swap_mismatch"], "swap_ok_for 被竄改 → swap_mismatch")

    _section("C05.1 B4 與 G3 分工：19 檔不因 B4 判違規")
    eq(CN.validate_frozen(cards20(19), [], official), [], "19 檔未超限 → B4 無違規（首日最低檔數由 G3 判）")

    _section("C05.1 X2b／X2c 缺證")
    healthy = mkdf([1_000_000] * 130)
    k = dict(latest_trade_date="2026-12-18", industry_category="半導體業")
    r = EX.classify_exclusion("2330", healthy, status_codes=None, manual_codes=None, **k)
    ok(r.excluded is False and r.verified is False and r.passed is False and r.unverified == ("X2b", "X2c"),
       "兩者皆 None：excluded=False 但 verified=False、passed=False")
    r = EX.classify_exclusion("2330", healthy, status_codes=set(), manual_codes=None, **k)
    ok(r.unverified == ("X2c",) and not r.passed, "manual_codes=None → X2c 缺證")
    r = EX.classify_exclusion("2330", healthy, status_codes=None, manual_codes=set(), **k)
    ok(r.unverified == ("X2b",) and not r.passed, "status_codes=None → X2b 缺證")
    r = EX.classify_exclusion("2330", healthy, status_codes=set(), manual_codes=set(), **k)
    ok(r.verified and r.passed and not r.excluded, "兩者皆空集合（有證據、無命中）→ verified／passed")
    r = EX.classify_exclusion("2330", healthy, status_codes={"disposition"}, manual_codes=set(), **k)
    ok(r.excluded and r.codes == ("X2b",) and r.verified and not r.passed, "status 命中 → X2b 排除")
    r = EX.classify_exclusion("2330", healthy, status_codes=set(), manual_codes={"2330"}, **k)
    ok(r.excluded and r.codes == ("X2c",) and r.verified and not r.passed, "manual 命中 → X2c 排除")
    r = EX.classify_exclusion("2330", healthy, status_codes=None, manual_codes=None, mode="flag", **k)
    ok(r.excluded is False and not r.verified and not r.passed, "自選 flag 模式缺證：仍 verified=False、passed=False")
    r = EX.classify_exclusion("00923", healthy, status_codes=set(), manual_codes=set(), mode="flag",
                              allow_etf=True, **{**k, "industry_category": "ETF"})
    ok(r.passed and not r.excluded, "自選 flag＋allow_etf、證據齊全 → passed")


def main():
    for fn in (test_exclusion, test_liquidity, test_concentration, test_non_string_labels, test_api_budget, test_calendar, test_c05_1):
        fn()
    print(f"\n✅ L3 共用模組測試全過：{_checks} 項")


if __name__ == "__main__":
    main()
