"""
tests/test_backtest_engine.py — V9.9 回測主程式 aftersales/signal_backtest.py 離線測試

性質：純離線。手造價格與戰報、暫存 git repo；不碰專案 repo、不連網、FinMind 0 次。
標準答案來源：手算（算式寫在各段註解），或本檔另寫的獨立算法；不以被測程式的輸出當答案。
執行：python tests/run_all.py     （或 python tests/test_backtest_engine.py）
讀取器 replay_loader 的測試在 test_signal_backtest.py。
"""
import contextlib
import io
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import date, timedelta

import numpy as np
import pandas as pd

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from aftersales import replay_loader as L  # noqa: E402
from aftersales import signal_backtest as B  # noqa: E402

FENG, BI, SCOUT = "🍁 楓大永動魚池", "🌟 彼神黃金魚池", "🔭 測試員觀察水域"
_checks = 0


def ok(cond, msg):
    global _checks
    _checks += 1
    if not cond:
        raise AssertionError(msg)
    print(f"  ✅ {msg}")


def near(a, b, tol=1e-6):
    return a is not None and b is not None and abs(a - b) <= tol


def section(title):
    print(f"\n── {title} " + "─" * max(0, 56 - len(title)))


def weekdays(start, n):
    d, out = date.fromisoformat(start), []
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out


def px(sid, days, close, open_=None, adj=None, high=None, low=None, volume=None):
    """手造價格長表列（close 可為單一值或序列；未給的欄位等於 close）。"""
    n = len(days)
    seq = lambda v, default: list(default) if v is None else ([v] * n if np.isscalar(v) else list(v))
    c = seq(close, [])
    o, a = seq(open_, c), seq(adj, c)
    h = seq(high, [max(x, y) for x, y in zip(o, c)])
    lo = seq(low, [min(x, y) for x, y in zip(o, c)])
    v = seq(volume, [5_000_000] * n)
    return [dict(date=d, stock_id=sid, ticker=sid, open=o[i], high=h[i], low=lo[i], close=c[i], adj_close=a[i], volume=v[i])
            for i, d in enumerate(days)]


def frame(*groups):
    return pd.DataFrame([r for g in groups for r in g])


def card(sid, day, action=L.BUY, **kw):
    c = {"stock_id": sid, "stock_name": f"股{sid}", "action": action, "price_date": day, "close": 100.0, "ma5": 99.0,
         "volume": 3000, "strength_score": 60, "vol_ratio": 1.5, "rsi14": 60.0, "chip_signal": "穩固", "trend_quality": "強",
         "stop_loss": 90.0, "target_price": 120.0}
    c.update(kw)
    return c


def report(pools, regime="多頭", theme_watch=None):
    ceil = {"多頭": 80, "中性": 75, "空頭": 70}[regime]
    r = {"pools": pools, "market_regime": {"regime": regime, "score_factor": 1.0, "rsi_ceiling": ceil}}
    if theme_watch:
        r["theme_watch"] = theme_watch
    return r


def rows_of(day_reports):
    return [row for d, rep in day_reports for row in L.rows_from_report(rep, d, "c-" + d)]


# ───────────────────────── ① 統計 ─────────────────────────

def test_stats():
    section("① 統計：NW t、p、多空差、BH、bootstrap（手算）")
    y, one = [1.0, 2.0, 3.0, 4.0], np.ones((4, 1))
    # 殘差 −1.5 −.5 .5 1.5：γ0＝5；lag1 和＝.75−.25+.75＝1.25，權重 1/2 → S＝5+2×.5×1.25＝6.25；se＝2.5/4＝.625；t＝4
    b, se = B.hac_ols(one, y, [0, 1, 2, 3], 1)
    ok(near(b[0], 2.5) and near(se[0], 0.625) and near(b[0] / se[0], 4.0), "NW lag 1：平均 2.5、標準誤 0.625、t＝4")
    b, se = B.hac_ols(one, y, [0, 1, 2, 3], 0)
    ok(near(se[0], math.sqrt(5) / 4), "lag 0 退回一般異質變異標準誤 √5/4")
    # 第 2、3 筆隔了一個交易日：該對距離 2 > lag 1，不計 → S＝5+2×.5×(.75+.75)＝6.5
    b, se = B.hac_ols(one, y, [0, 1, 3, 4], 1)
    ok(near(se[0], math.sqrt(6.5) / 4), "日子不連續：以交易日距離計，跨缺日的兩筆不當相鄰")
    # 兩組差：a＝1,3（平均 2）、b＝0,0；lag 0 時 var＝(1+1)/2²＝.5
    X = np.column_stack([np.ones(4), [1, 1, 0, 0]])
    b, se = B.hac_ols(X, [1.0, 3.0, 0.0, 0.0], [0, 1, 10, 11], 0)
    ok(near(b[1], 2.0) and near(se[1], math.sqrt(.5)), "兩組差迴歸：差 2、標準誤 √0.5")
    d = B.group_difference({0: 1.0, 1: 3.0}, {10: 0.0, 11: 0.0}, 5)
    ok(near(d["diff"], 2.0) and d["nw_t"] is None, "組別日數 < 30：給差值、不給 t")
    ok(near(B.p_two_sided(1.959964), 0.05, 1e-6) and near(B.p_two_sided(-2.575829), 0.01, 1e-6), "p 值：t＝1.96 → 0.05、t＝−2.576 → 0.01")
    q = B.bh_adjust([0.01, 0.04, 0.03, None, 0.005])
    ok([None if x is None else round(x, 6) for x in q] == [0.02, 0.04, 0.04, None, 0.02], "BH：.005/.01/.03/.04 → .02/.02/.04/.04，None 不計入")
    ok([round(x, 6) for x in B.bh_adjust([0.01, 0.04, 0.041])] == [0.03, 0.041, 0.041], "BH 單調修正：.04 原為 .06，不得大於後一名的 .041")

    ci = B.block_bootstrap_ci([0.02] * 20, [i * 3 for i in range(20)], 5)
    ok(near(ci[0], 0.02) and near(ci[1], 0.02), "bootstrap：常數序列（中間有缺日）區間＝該常數，缺日沒有補 0")
    rng = np.random.default_rng(7)
    e = rng.normal(0, 1, 400)
    ci = B.block_bootstrap_ci(e, range(400), 1)
    want = 2 * 1.959964 * e.std() / 20
    ok(abs((ci[1] - ci[0]) / want - 1) < 0.08 and ci == B.block_bootstrap_ci(e, range(400), 1), "獨立資料：區間寬約 2×1.96×標準差/√n，且重跑相同")
    ar = [0.0]
    for x in e:
        ar.append(0.9 * ar[-1] + x)
    w1, w10 = (B.block_bootstrap_ci(ar[1:], range(400), k) for k in (1, 10))
    ok((w10[1] - w10[0]) > 1.8 * (w1[1] - w1[0]), "高度自相關資料：區塊 10 的區間明顯寬於區塊 1")

    short, enough = B.describe_series({i: 0.01 for i in range(29)}, 5), B.describe_series({i: 0.01 + (i % 2) * .01 for i in range(30)}, 5)
    ok(short["insufficient"] and short["ci95"] is None and near(short["mean"], .01), "29 日：只有平均、標樣本不足")
    ok(not enough["insufficient"] and enough["ci95"] and enough["nw_t"] > 0 and near(enough["mean"], .015), "30 日：給 t 與區間")
    ok(enough["ci99"][0] <= enough["ci95"][0] and enough["ci99"][1] >= enough["ci95"][1] and enough["ci99"] != enough["ci95"] and short["ci99"] is None, "99% 區間包住 95% 區間；不足 30 日沒有")
    ok(B.describe_series({}, 5)["mean"] is None, "空序列不出錯")
    d20 = B.describe_series({i: 0.01 + (i % 2) * .01 for i in range(60)}, 20)
    ok(near(d20["mean"], .015) and d20["ci95"] is None and d20["nw_t"] is None and d20["p"] is None, "20 日持有只給平均，不出 t、p、區間（J2）")


def test_calendar_time():
    section("①-2 日曆時間投組檢定（手算、查表）")
    ok(all(near(B.t_crit(df, c), v, 5e-4) for df, c, v in ((30, .95, 2.0423), (30, .99, 2.7500), (100, .99, 2.6259), (29, .99, 2.7564))), "t 臨界值與查表相同")
    # 30 日 .01／.03 交替：平均 .02、標準誤 .01/√29；×10 日 → 區間 (.02 ± 2.7564×.01/√29)×10
    a, b = ({i: x + (i % 2) * .02 for i in range(30)} for x in (.01, .0))
    se = .01 / math.sqrt(29)
    c = B.calendar_time_test(a, 10)
    ok(near(c["mean_x_h"], .2) and near(c["t"], .02 / se, 1e-3) and near(c["ci99"][0], (.02 - 2.7564 * se) * 10, 1e-5), "單組：平均、t、99% 區間")
    c = B.calendar_time_test(a, 10, b)
    ok(near(c["mean_x_h"], .1) and near(c["t"], .01 / (se * math.sqrt(2)), 1e-3) and near(c["ci99"][1], (.01 + 2.6633 * se * math.sqrt(2)) * 10, 1e-5), "兩組差（Welch，自由度 58）")
    ok(B.calendar_time_test({i: .01 * (i % 2) for i in range(29)}, 10)["ci99"] is None and B.calendar_time_test({}, 10)["mean_x_h"] is None, "不足 30 日不檢定；空組不出錯")
    ok(B.lag1_autocorr({i: float(i % 2) for i in range(40)}) == -1.0 and B.lag1_autocorr({i * 2: float(i) for i in range(40)}) is None, "一階自相關：交替序列 −1；沒有相鄰交易日就不給值")
    days, bk = small_book()
    d = bk.daily_excess("1101", 0, 5)
    ok(near(d[0], .10) and near(d[1], 111 / 110 - 1 - .002) and near(d[4], 121 / (113 * .9) - 1 - (1010 / 1006 - 1)), "逐日超額：首日開盤→收盤，其後用還原收盤價")
    ok(near(bk.daily_excess("1103", 0, 6)[4], -(1010 / 1006 - 1)), "持有期間停牌：個股當日報酬 0，仍扣基準")
    vol = [1e6, 1e6, 1e6, 0, 1e6, 1e6, 1e6, 1e6, 1e6]
    halt = B.PriceBook(frame(px("^TWII", days, 1000.0), px("0050", days, 100.0), px("1105", days, [50, 50, 52, 99, 55, 55, 55, 55, 55], volume=vol)))
    ok([round(v, 6) for v in halt.daily_excess("1105", 0, 5)[1:4]] == [.04, 0.0, round(55 / 52 - 1, 6)], "停牌日的掛價不採用：沿用前一日 52，復牌日才一次反映")
    sig = [{"sid": s, "t": t, "ex": {6: bk.excess(s, t, 6)[1]}} for s, t in (("1101", 0), ("1103", 1), ("1101", 1))]
    p, one = B.calendar_portfolio(sig, bk, 6), bk.daily_excess("1101", 0, 6)
    two = (bk.daily_excess("1101", 1, 6) + bk.daily_excess("1103", 1, 6)) / 2
    ok(near(p[1], one[0]) and near(p[2], (one[1] + two[0]) / 2) and near(p[7], two[5]) and len(p) == 7, "同訊號日先平均成一批，再平均當日仍持有的各批")


def test_verdict_rules():
    section("② 判定規則（規劃書第三節）")
    v = lambda m, lo, hi, alt, n=60: B.verdict_j1({"n_days": n, "mean": m, "ci95": [lo, hi]}, alt)[0]
    ok(v(.01, .002, .02, .01) == "pass", "平均 > 0、下緣 > 0、0050 同向 → 通過")
    ok(v(.01, -.002, .02, .01) == "not_rejected", "平均 > 0、區間跨 0 → 不否決")
    ok(v(-.01, -.02, -.002, -.01) == "rejected", "平均 < 0、上緣 < 0 → 否決")
    ok(v(-.01, -.02, .002, -.01) == "not_rejected", "平均 < 0、區間跨 0 → 不否決（JW 12-23 核定）")
    ok(v(.01, .002, .02, -.01) == "not_rejected", "贏 ^TWII 但輸 0050 → 不否決（JW 12-23 核定）")
    ok(v(.01, .002, .02, None) == "undefined", "缺 0050 對照 → 需人工判斷，不自行歸類")
    up, down, cross = [.001, .03], [-.03, -.001], [-.001, .03]
    c = lambda code, ci, *cal: B.conclude(code, "x", ci, [{"ci99": k} for k in cal])["supports_rule_change"]
    ok(c("pass", up, up) is c("candidate", up, up) is c("rejected", down, down) is c("close_bear_ocean", down, down, down) is True, "兩道 99% 都同向成立 → 可據以改規則")
    ok(not any(c(*x) for x in (("pass", cross, up), ("pass", up, cross), ("candidate", None, up), ("candidate", up, None), ("rejected", cross, down), ("rejected", down, cross))), "任一道跨 0 或沒有區間 → 不可")
    ok(c("close_bear_ocean", down, down, cross) is False and c("close_bear_ocean", down, cross, down) is False, "關閉空頭：空頭層與多空差的日曆時間檢定缺一不可")
    ok(c("pass", down, down) is False and c("rejected", up, up) is False and c("pass", up) is False, "方向相反、或沒做日曆時間檢定 → 不可")
    ok(c("not_rejected", up, up) is None and "不據以改規則" in B.conclude("pass", "x", cross)["verdict_text"], "不否決本來就不改規則；未全過時寫進結論文字")
    ok(v(.01, .002, .02, .01, 29) == "insufficient", "29 日 → 樣本不足")


# ───────────────────────── ② 價格與報酬 ─────────────────────────

def small_book():
    days = weekdays("2026-07-06", 9)                      # 07-06(一)…07-16(四)
    holiday = "2026-07-11"                                # 週六：個股多一列休市補列，^TWII 沒有
    twii = px("^TWII", days, [990, 1000, 1002, 1004, 1006, 1010, 1020, 1030, 1040], open_=[985, 1000, 1001, 1003, 1005, 1008, 1015, 1025, 1035], volume=0)
    etf = px("0050", days, [99, 100, 101, 101, 101, 102, 103, 104, 105], open_=[98, 100, 100, 101, 101, 101, 102, 103, 104])
    # 個股：第 0～4 日還原係數 0.9，之後 1.0（第 5 日除權息）
    s_close = [95, 110, 111, 112, 113, 121, 122, 123, 124]
    s = px("1101", days, s_close, open_=[94, 100, 110, 111, 112, 120, 121, 122, 123], adj=[c * (.9 if i < 5 else 1.0) for i, c in enumerate(s_close)])
    s += px("1101", [holiday], 113.0, adj=113.0 * .9, volume=0)
    halt_in = px("1102", days, 50.0, volume=[1e6, 0, 1e6, 1e6, 1e6, 1e6, 1e6, 1e6, 1e6])
    halt_out = px("1103", days, 50.0, volume=[1e6, 1e6, 1e6, 1e6, 1e6, 0, 1e6, 1e6, 1e6])
    gone = px("1104", days[:4], 50.0)
    return days, B.PriceBook(frame(twii, etf, s, halt_in, halt_out, gone))


def test_returns():
    section("③ 進出場、還原價、超額、缺價、日曆（手算）")
    days, bk = small_book()
    for bench, day in (("^TWII", days[4]), ("0050", days[6])):
        full = frame(*(px(b, days, 100.0) for b in ("^TWII", "0050")), px("1101", days, 50.0), px("1102", days, 50.0), px("1101", ["2026-07-11"], 50.0, volume=0))
        try:
            B.PriceBook(full[~((full["stock_id"] == bench) & (full["date"].astype(str).str[:10] == day))])
            said = ""
        except ValueError as e:
            said = str(e)
        ok(bench in said and day in said, f"{bench} 缺一個交易日 → 停止並指出日期")
    ok(bk.calendar == days and bk.off_calendar_rows == 1, "日曆只認 ^TWII；個股休市補列丟棄並計數 1")
    # T＝第 0 日；進場第 1 日開盤 100×.9＝90；出場第 5 日收盤 121 → 121/90−1
    r, ex, why = bk.excess("1101", 0, 5)
    ok(why == "ok" and near(r, 121 / 90 - 1), "T+1 開盤進場、T+5 收盤出場，開盤以還原係數換算：+34.44%")
    ok(near(ex, 121 / 90 - 1 - .01), "超額＝個股 − ^TWII 同進出場（1000 → 1010）")
    ok(near(bk.excess("1101", 0, 5, B.BENCH_ALT)[1], 121 / 90 - 1 - .02), "0050 對照同口徑（100 → 102）")
    ok(near(bk.excess("1101", 0, 5, entry="close")[1], 121 / 85.5 - 1 - (1010 / 990 - 1)), "敏感度：T 收盤進場（95×.9＝85.5），基準也改用 T 收盤")
    ok(bk.holding_return("1102", 0, 5) == (None, "entry_missing"), "進場日量 0 → 記缺失，不補 0")
    ok(bk.holding_return("1103", 0, 5) == (None, "exit_missing"), "出場日量 0 → 記缺失")
    ok(bk.holding_return("1104", 0, 5) == (None, "exit_missing"), "出場日沒有列 → 記缺失")
    ok(bk.holding_return("9999", 0, 5) == (None, "no_price"), "快取沒有這檔 → no_price")
    ok(bk.holding_return("1101", 3, 5)[1] == "ok" and bk.holding_return("1101", 4, 5) == (None, "immature"), "T+5 恰為最後一日可算；再晚一日 → 未成熟")
    ok(bk.signal_pos("2026-07-12") == 4 and bk.signal_pos("2026-07-01") == -1, "訊號日落在週日 → 取前一交易日；早於日曆 → −1")
    ok(bk.holding_return("1101", -1, 5) == (None, "no_price"), "訊號早於價格日曆 → 缺價，不拿日曆第一天頂替")
    for bad in (B.BENCH_MAIN, B.BENCH_ALT):
        df = frame(px("^TWII", days, 1000.0), px("0050", days, 100.0))
        try:
            B.PriceBook(df[df["stock_id"] != bad])
            raised = False
        except ValueError:
            raised = True
        ok(raised, f"缺基準 {bad} → 停止，不默默改用別的基準")


def test_liquidity_rsi():
    section("④ 20 日均量、Wilder RSI（手算）")
    days = weekdays("2026-06-01", 25)
    vol = [1_000_000] * 5 + [2_000_000] * 10 + [3_000_000] * 10
    bk = B.PriceBook(frame(px("^TWII", days, 1000.0), px("0050", days, 100.0), px("1101", days, 50.0, volume=vol)))
    ok(near(bk.adv_lots("1101", 24), 2500.0) and near(bk.adv_lots("1101", 19), (5 * 1000 + 10 * 2000 + 5 * 3000) / 20), "20 日均量含當日、單位張：2,500／2,000")
    ok(bk.adv_lots("1101", 18) is None, "不足 20 日 → 無值，不以短窗代替")
    # 14 筆漲跌 +1 −1 交替：平均漲跌各 .5；第 15 筆 +1 → 漲 (.5×13+1)/14、跌 .5×13/14 → RSI 53.5714（簡單平均會是 50）
    c = [100.0]
    for i in range(15):
        c.append(c[-1] + (1 if i % 2 == 0 else -1))
    ok(near(B.wilder_rsi14(c), 100 * 7.5 / 14, 1e-9), "Wilder RSI14 第 15 筆＝53.5714")
    ok(B.wilder_rsi14(c[:15]) == 50.0 and B.wilder_rsi14(c[:14]) is None and B.wilder_rsi14(range(1, 20)) == 100.0, "剛好 14 筆漲跌＝50；不足 → 無值；只漲不跌＝100")


def test_stop_target():
    section("⑤ 停損停利先觸及（手算）")
    days = weekdays("2026-07-06", 8)
    base = dict(open_=[100] * 8, high=[101] * 8, low=[99] * 8)

    def run(stop=90, target=110, card_close=100, adj=None, volume=None, **chg):
        k = {f: list(v) for f, v in base.items()}
        close = [100.0] * 8
        for f, edits in chg.items():
            for i, v in edits.items():
                (close if f == "close" else k[f])[i] = v
        bk = B.PriceBook(frame(px("^TWII", days, [1000, 1000, 1010, 1020, 1030, 1040, 1050, 1060], open_=1000), px("0050", days, 100.0),
                               px("1101", days, close, adj=adj, volume=volume, **k)))
        return B.stop_target_return(bk, "1101", 0, 5, stop, target, card_close)

    r, ex, how = run(low={3: 89})
    ok(how == "stop" and near(r, -.10) and near(ex, -.10 - .02), "第 3 日低點破停損 → 以停損價出場，基準也算到第 3 日")
    r, ex, how = run(high={2: 111})
    ok(how == "target" and near(r, .10) and near(ex, .09), "第 2 日高點到停利 → 以停利價出場")
    ok(run(low={3: 89}, high={3: 111})[2] == "stop", "同日兩者都碰到 → 先算停損")
    r, _, how = run(open_={3: 85}, low={3: 84})
    ok(how == "stop" and near(r, -.15), "跳空開在停損以下 → 以開盤價成交，不是停損價")
    r, _, how = run(open_={3: 115}, high={3: 116})
    ok(how == "target" and near(r, .15), "跳空開在停利以上 → 以開盤價成交")
    r, _, how = run(close={5: 104})
    ok(how == "time" and near(r, .04), "都沒碰到 → T+5 收盤出場")
    ok(run(low={3: 89}, volume=[1e6, 1e6, 1e6, 0, 1e6, 1e6, 1e6, 1e6])[2] == "time", "停牌日（量 0）的價位不算觸及")
    ok(run(open_={1: 89})[2] == "entry_beyond_levels", "進場開盤已破停損 → 不列入")
    # 卡片價 200、快取價 100（事後減資等回溯調整）：停損 180 → 90
    r, _, how = run(stop=180, target=220, card_close=200, low={3: 89})
    ok(how == "stop" and near(r, -.10), "卡片價位先換算到快取口徑再比")
    r, _, how = run(low={3: 89}, adj=[90, 90, 90, 100, 100, 100, 100, 100])
    ok(how == "stop" and near(r, 90 / 90 - 1), "持有期間除權息：進出場各用當日還原係數")
    ok(run(stop=None)[2] == "no_levels" and run(stop=0)[2] == "no_levels", "卡片沒有價位 → 不列入")


# ───────────────────────── ③ 訊號與規則 ─────────────────────────

def test_signals():
    section("⑥ 去重、歸屬、停牌剔除、版本切段")
    days, bk = small_book()
    d = days[1]
    rep = report({
        L.OCEAN: [card("1101", d), card("2201", d), card("3301", d), card("4401", d, volume=0), card("5501", d, price_date=days[0]), card("6601", d, "靜候觀察")],
        L.TIGER: [card("1101", d), card("7701", d)],
        FENG: [card("1101", d, strength_score=88)],
        SCOUT: [card("3301", d)],
        "🃏 被動卡娃魚池": [card("8801", d)],
    }, theme_watch={"記憶體/HDD": {"icon": "", "stocks": [card("2201", d), card("9901", d)]}})
    good, halted = B.build_signals(rows_of([(d, rep)]), bk, days[0])
    q1 = [dict(r, signal_date="9999-01-04", pool_scheme="2027Q1") for r in rows_of([(d, rep)])]
    try:
        B.build_signals(rows_of([(d, rep)]) + q1, bk, days[0])
        stopped = ""
    except ValueError as e:
        stopped = str(e)
    ok("9999-01-04" in stopped, "期間含 2027Q1 新魚池戰報 → 停止，不混算")
    ok([s["sid"] for s in B.build_signals(rows_of([(d, rep)]) + q1, bk, days[0], until=d)[0]] == [s["sid"] for s in good], "用 until 截掉新魚池 → 結果和原來相同")
    by = {s["sid"]: s for s in good}
    ok(sorted(by) == ["1101", "2201", "3301", "7701"], "同日同代碼只留一筆；非買入、純展示池不進主結論")
    ok(by["1101"]["home"] == FENG and by["1101"]["card"]["strength_score"] == 88 and by["1101"]["pools"] == {L.OCEAN, L.TIGER, FENG},
       "汪洋＋猛虎＋楓大重疊 → 歸楓大一次，仍記得出現過的池")
    ok(by["2201"]["home"] == L.OCEAN and by["2201"]["primary"] == L.THEME_WATCH_POOL_KEY, "主身分是純展示題材池 → 歸有買入卡的汪洋")
    ok(by["3301"]["home"] == L.OCEAN and by["7701"]["home"] == L.TIGER, "汪洋優先於測試員；只在猛虎出現者歸猛虎")
    ok(sorted(s["sid"] for s in halted) == ["4401", "5501"], "量 0、price_date 落後 → 整筆剔除並列出")
    paused = report({L.OCEAN: [card("1101", d)], FENG: [card("1101", d, signal_paused=True)]})
    ok(B.build_signals(rows_of([(d, paused)]), bk, days[0])[0] == [], "任一張卡標示暫停 → 該代碼當日剔除")
    ok(len(B.build_signals(rows_of([(d, rep)]), bk, days[2])[0]) == 0 and len(B.build_signals(rows_of([(d, rep)]), bk, days[0], days[0])[0]) == 0, "起訖日過濾")
    ahead = report({L.OCEAN: [card("1101", d), card("2201", d, price_date=days[2]), card("3301", d, volume=0)]})
    good, out = B.build_signals(rows_of([(d, ahead)]), bk, days[0])
    ok([s["sid"] for s in good] == ["1101"] and {s["sid"]: s["excluded"] for s in out} == {"2201": "price_date_ahead", "3301": "halt"}, "price_date 晚於訊號日 → 剔除，原因與停牌分開記")
    tw = report({}, theme_watch={"甲": {"stocks": [card("2201", d, price_date=days[2]), card("1101", d)]}})
    ok([s["sid"] for s in B.theme_buys(rows_of([(d, tw)]), bk, days[0])] == ["1101"], "題材買入也剔除日期超前者")
    wk = weekdays("2026-10-01", 60)
    cal = B.PriceBook(frame(px("^TWII", wk, 1000.0), px("0050", wk, 100.0)))
    hit = lambda day: B.touches_sharp_drop(cal, cal.signal_pos(day), 10)
    ok([hit(x) for x in ("2026-10-23", "2026-10-26", "2026-11-20", "2026-11-23")] == [False, True, True, False], "排除急跌段看持有期 T+1～T+10，不是只看訊號日")
    up = B.PriceBook(frame(px("^TWII", days, 1000.0), px("0050", days, 100.0), px("1101", days, [100, 110] + [110] * 7), px("1102", days, [100, 110] + [110] * 7, low=[100, 109] + [110] * 7), px("1103", days, [100, 105] + [105] * 7)))
    ok([up.locked_limit_up(x, 0) for x in ("1101", "1102", "1103")] == [True, False, False], "T+1 整日鎖在 +10% 才算買不到；盤中有低價或漲幅不足不算")
    # 除息 3 元：前收 100 → 參考價 97，鎖在 106.5（+9.8%）；原始價只差 6.5%
    div = B.PriceBook(frame(px("^TWII", days, 1000.0), px("0050", days, 100.0), px("1104", days, [100] + [106.5] * 8, adj=[97] + [106.5] * 8)))
    ok(div.locked_limit_up("1104", 0), "除息日鎖漲停也抓得到")
    ok([B.engine_version(x) for x in ("2026-08-21", "2026-08-22", "2026-10-18", "2026-10-19", "2026-12-10", "2026-12-23", "2026-12-24")] == ["V9.2 以前", "V9.3", "V9.5／V9.6", "V9.7", "V9.8", "V9.8", "V9.9"], "引擎版本切段含起日")
    lab = lambda sid: B.home_label({"home": B.JIEFU, "sid": sid})
    ok(lab("00674R").endswith("反向") and lab("00708L").endswith("正向") and lab("1111").endswith("已移出名單"), "姊夫池正反向分開")


def test_tiger():
    section("⑦ H3 猛虎晉升事件")
    tig = lambda *sids: {L.TIGER: [card(s, "x") for s in sids]}
    seq = [("2026-06-01", ("A",)), ("2026-07-07", ("B",)), ("2026-07-08", ("B", "A")), ("2026-08-05", ("B",)), ("2026-09-03", ("B",))]
    out, cens = B.tiger_promotions(rows_of([(d, report(tig(*s))) for d, s in seq]), "2026-07-07")
    # B：07-07 首見（非歷史首日）→ 晉升；07-08 延續；08-05 距 28 天 → 延續；09-03 距 29 天 → 再晉升。A：06-01 是歷史首日 → 剔除；07-08 隔 37 天 → 晉升
    ok(dict(out) == {"B": ["2026-07-07", "2026-09-03"], "A": ["2026-07-08"]} and cens == 1, "28 天內算延續、29 天算再晉升；歷史首個猛虎日剔除 1 筆")
    days = weekdays("2026-07-06", 30)
    bk = B.PriceBook(frame(px("^TWII", days, 1000.0), px("0050", days, 100.0), px("A", days, [100.0 * 1.01 ** i for i in range(30)], open_=[100.0 * 1.01 ** i for i in range(30)]),
                           px("Z", days, 100.0)))
    rows = rows_of([(days[0], report(tig("Z"))), (days[2], report(tig("A"))), (days[3], report(tig("A")))])
    h3 = B.h3_tiger(rows, bk, days[0], None, set())
    # 每日漲 1%、開盤＝收盤：任一天進場持有 5 日（開盤 t+1 → 收盤 t+5）都是 1.01⁴−1，晉升後第 N 日與當日差 0
    ok(h3["events"] == 1 and near(h3["after_n_days"]["0"]["5"]["excess"]["mean"], 1.01 ** 4 - 1), "晉升當日超額＝1.01⁴−1")
    ok(near(h3["after_n_days"]["3"]["5"]["minus_day0"]["mean"], 0.0) and h3["held_day_1_to_5"]["5"]["n_days"] == 5 and h3["verdict"] == "insufficient" and h3["supports_rule_change"] is None, "第 3 日與當日差 0；留任 5 日合併；樣本不足不裁定")
    ok(B.h3_tiger(rows, bk, days[0], None, {(days[2], "A")})["events"] == 0, "停牌剔除的訊號不算晉升事件")


def test_theme_rules():
    section("⑧ H6～H8 題材熱度閘與 β 模式")
    up, down = [100 + i for i in range(21)], [120 - i for i in range(21)]
    wig = [100 + (3 if i % 2 else 0) + i * .1 for i in range(21)]
    tcard = lambda sid, closes, above: card(sid, "2026-11-02", closes_21d=closes, close=100.0, ma5=99.0 if above else 101.0)
    rep = {"pools": {}, "theme_watch": {"甲": {"stocks": [tcard("1", up, True)]}, "乙": {"stocks": [tcard("2", down, False)]}, "丙": {"stocks": [tcard("3", wig, True)]}}}
    ctx = B.theme_context({"2026-11-02": rep, "2026-07-07": {"pools": {}}})
    c = ctx["2026-11-02"]
    ok(list(ctx) == ["2026-11-02"] and c["status"]["甲"] == "升溫" and c["status"]["乙"] == "降溫", "熱度狀態沿用現行函式；無題材池的日子不列")
    kawa = dict(rep, pools={"🃏 被動卡娃魚池": [tcard("4", down, False)]})
    ok(B.theme_context({"2026-11-02": kawa})["2026-11-02"]["status"]["被動元件"] == "降溫", "被動卡娃併為第七題材")
    x = lambda t, th, v: {"day": f"d{t}", "t": t, "themes": {th}, "ex": dict.fromkeys(B.HORIZONS, v), "ret": dict.fromkeys(B.HORIZONS, v), "ex_alt": dict.fromkeys(B.HORIZONS, v), "why": dict.fromkeys(B.HORIZONS, "ok")}
    cold = {f"d{t}": {"status": {"甲": "降溫", "乙": "盤整"}, "mean_corr": .8, "with_others": {"甲": .8}} for t in range(4)}
    sig = [x(0, "甲", -.05), x(1, "甲", -.05), x(2, "甲", -.05), x(2, "乙", .01), x(3, "乙", .01)]
    h7, h8 = B.h7_heat(sig, cold), B.h8_beta(sig, cold)["thresholds"]["0.75"]
    ok(h7["blocked"] == 3 and h7["days_all_blocked"] == 2 and near(h7["blocked_result"]["10"]["mean_excess"], -.05), "H7 另列被擋者的報酬與整日全擋天數，不被「差值」漏掉")
    ok(h8["released_signals"] == 3 and near(h8["released_result"]["10"]["mean_excess"], -.05), "H8 另列 β 模式放回者的報酬")
    ctx = {"d1": {"status": {"甲": "降溫", "乙": "盤整", "丙": "降溫"}, "mean_corr": .80, "with_others": {"甲": .85, "丙": .60}}}
    s = lambda *th: {"day": "d1", "themes": set(th)}
    ok(not B.heat_allows(s("甲"), ctx) and B.heat_allows(s("乙"), ctx) and B.heat_allows(s("甲", "乙"), ctx), "降溫擋下；跨題材只要一個未降溫即放行")
    ok(B.heat_allows(s("甲"), ctx, {"d1"}), "β 模式：非豁免題材的熱度閘失效")
    ok(not B.heat_allows(s("丙"), ctx, {"d1"}), "β 模式：獨立題材（.60 ≤ .80−.20）豁免，熱度閘照常")
    corr = lambda *xs: {f"d{i}": {"mean_corr": x} for i, x in enumerate(xs)}
    ok(B.beta_mode_days(corr(.6, .75, .7, .7, .75, .7, .7, .7, .7), .75) == {"d1", "d2", "d3", "d4", "d5", "d6"}, "β 進入含等於；連續 3 日低於才解除，中途回升重算")
    ok(B.beta_mode_days(corr(.8, None, .7), .75) == {"d0", "d1", "d2"}, "無相關值的日子維持前一狀態")


# ───────────────────────── ④ 整體 ─────────────────────────

def market(n_days=130, start="2026-05-04", seed=11):
    """自造市場：^TWII 每日 +0.1%；U* 每日比大盤多 0.4%、D* 少 0.4%，各加小雜訊。"""
    days = weekdays(start, n_days)
    rng = np.random.default_rng(seed)
    twii = 1000 * np.cumprod(np.full(n_days, 1.001))
    groups = [px("^TWII", days, twii, volume=0), px("0050", days, twii / 10)]
    for k, drift in (("U", .004), ("D", -.004)):
        for j in range(4):
            c = 100 * np.cumprod(1.001 + drift + rng.normal(0, .004, n_days))
            groups.append(px(f"{k}{j}", days, c, open_=np.r_[c[0], c[:-1]], high=c * 1.02, low=c * .98))
    return days, frame(*groups)


def brute_force_excess(prices, calendar, picks, h):
    """獨立算法：直接查表逐筆算，再取每日平均的平均（開盤 → 收盤，本市場 adj＝close）。"""
    p = {(r.date, r.stock_id): r for r in prices.itertuples()}
    per_day = []
    for t, sids in picks:
        a, b = calendar[t + 1], calendar[t + h]
        bench = p[b, "^TWII"].close / p[a, "^TWII"].open
        per_day.append(np.mean([p[b, s].close / p[a, s].open - bench for s in sids]))
    return float(np.mean(per_day)), len(per_day)


def test_whole_run():
    section("⑨ 整體：多頭賺、空頭賠的自造市場")
    days, prices = market()
    first, reports, bull, bear = 45, [], [], []
    for t in range(first, 125):
        is_bull = (t // 4) % 2 == 0
        sids = ["U0", "U1", "U2"] if is_bull else ["D0", "D1"]
        (bull if is_bull else bear).append((t, sids))
        cards = [card(s, days[t], vol_ratio=2.0 if s.endswith("0") else 1.0) for s in sids]
        reports.append((days[t], report({L.OCEAN: cards, BI: [card("U3", days[t])]}, "多頭" if is_bull else "空頭")))
    rep = B.run_backtest(rows_of(reports), prices, dict(reports), since=days[first], input_kind="synthetic")
    H = rep["hypotheses"]
    for h in (5, 10):
        both = [x for x in bull + bear if x[0] + h < len(days)]
        m, n = brute_force_excess(prices, days, both, h)
        got = H["H1"]["result"][str(h)]
        ok(near(got["mean_excess"], m, 2e-6) and got["n_days"] == n, f"H1 {h} 日平均超額與獨立算法一致（{m:+.4%}、{n} 日）")
    late = sum(len(s) for t, s in bull + bear if t + 10 >= len(days))
    ok(H["H1"]["result"]["10"]["immature"] == late > 0 and rep["missing_rate"] == 0, f"未成熟 {late} 筆另計，不混進缺價率")
    ok(H["H2"]["verdict"] == "close_bear_ocean" and H["H2"]["bear_minus_bull"]["10"]["nw_t"] < -2 and H["H2"]["supports_rule_change"] is True, "空頭顯著賠 → H2 達關閉條件，且 99% 成立")
    ct = H["H2"]["calendar_time"]
    ok(H["H2"]["rule_change_checks"] == {"interval99": True, "calendar99": True} and "可（區間過、日曆時間過）" in B.render_markdown(rep) and ct["bear"]["ci99"][1] < 0 and ct["bear_minus_bull"]["ci99"][1] < 0, "H2 兩道都過，草稿寫明各自結果")
    m = [brute_force_excess(prices, days, [x for x in part if x[0] + 10 < len(days)], 10)[0] for part in (bear, bull)]
    ok(near(H["H2"]["bear_minus_bull"]["10"]["diff"], m[0] - m[1], 3e-6), "空頭減多頭與獨立算法一致")
    ok(H["H4"]["by_pool"][BI]["10"]["mean_excess"] > 0 and list(H["H4"]["by_pool"]) == [BI], "固定池另列，不混入汪洋")
    ok(set(rep["strata"]) == {"regime", "pool", "strength_score", "chip_signal", "trend_quality", "engine_version"} and "q_bh" in rep["strata"]["regime"]["空頭"]["10"], "六個分層維度齊全且附 q 值")
    ok(set(rep["display_only_controls"]) == L.DISPLAY_ONLY_POOLS and rep["overall"]["10"]["n_signals"] == sum(c["10"]["n_signals"] for c in rep["strata"]["pool"].values()), "純展示池另列對照組；各池分層加總＝全體")
    need = {"generated_at", "engine_range", "sample_days", "signal_count", "entry_rule", "benchmarks", "overall", "strata", "missing_rate", "manual_review", "caveats", "hypotheses"}
    ok(need <= set(rep) and list(H) == [f"H{i}" for i in range(1, 11)] and all("verdict" in v for v in H.values()), "報告欄位齊全、H1～H10 都有結論")
    ok(H["H10"]["verdict"] == "no_data" and rep["caveats"][0].startswith("⚠️ 合成資料"), "H10 固定資料不足；合成資料標示在第一條警語")
    json.dumps(rep, ensure_ascii=False, allow_nan=False)
    md = B.render_markdown(rep)
    ok(all(f"| H{i} |" in md for i in range(1, 11)) and "合成資料" in md and "規劃書未寫明" in md, "判讀草稿逐題一行，附定義與警語")
    ok("只看急跌段 2026-11-07～2026-11-23" in md and "加回被停牌規則剔除的 0 筆" in md and "停損停利先觸及" in md, "判讀草稿列出急跌段、停牌回溯差異、停損停利版")
    ok("| 5 |" in md and "減當日進場" in md and "日曆時間檢定（10 日合計" in md and "0.585%" in md and "backtest_generator" in md, "判讀草稿列出猛虎逐日差、日曆時間檢定、成本與週回測差異")
    long = B.run_backtest(rows_of([(d, report({L.OCEAN: [card("U0", d)]})) for d in ("2026-12-11", "2026-12-14")]), market(170)[1], {})
    ok(long["last_day"] == "2026-12-11" and long["sample_days"] == 1, "預設截止 2026-12-11：之後的訊號不混入主樣本")
    tw = {"甲": {"stocks": [card("U1", "x", closes_21d=[100 + i for i in range(21)])]}, "乙": {"stocks": [card("U2", "x", closes_21d=[50 + i for i in range(21)])]}}
    span = ["2026-12-09", "2026-12-10", "2026-12-11", "2026-12-14", "2026-12-15"]
    reps = [(d, report({L.OCEAN: [card("U0", d)]}, theme_watch=tw)) for d in span]
    late = B.run_backtest(rows_of(reps), market(170)[1], dict(reps), commit_times={"c-2026-12-09": "2026-12-09T21:00:00+08:00"})
    ok(late["hypotheses"]["H7"]["days_with_heat"] == 3 and late["hypotheses"]["H8"]["thresholds"]["0.70"]["beta_days"] <= 3, "截止日也套用在題材熱度與 β 日數")
    ok(late["commit_time_unknown_days"] == 2 and not late["late_commits"] and any("查不到戰報產生時間" in x for x in late["caveats"]), "查不到戰報時間的日數另外列出，不當成沒問題")
    ok(any("單一急跌事件" in x for x in late["caveats"]), "H2 排除急跌段後日數不足時寫進警語")
    good = B.run_backtest(rows_of([(d, report({L.OCEAN: [card("U0", d), card("U1", d)]}, "多頭")) for d in days[first:115]]), prices, {}, since=days[first])
    g = good["hypotheses"]["H1"]
    ok(near(g["calendar_time"]["mean_x_h"], g["result"]["10"]["mean_excess"], .002) and g["supports_rule_change"] is True, "單向市場：日曆時間投組 ×10 日與 10 日平均超額相近，兩種檢定都成立")
    ok(good["hypotheses"]["H1"]["verdict"] == "pass" and good["hypotheses"]["H2"]["verdict"] == "insufficient", "全多頭且真的有超額 → H1 通過；沒有空頭樣本 → H2 不裁定")
    bad = B.run_backtest(rows_of([(d, report({L.OCEAN: [card("D0", d)]}, "多頭")) for d in days[first:115]]), prices, {}, since=days[first])
    ok(bad["hypotheses"]["H1"]["verdict"] == "rejected", "持續落後大盤 → H1 否決")


def test_liquidity_selection():
    section("⑩ H5 樣本內選、樣本外驗；H9 單向翻轉")
    days, prices = market(170, "2026-05-04")
    vol = {"U0": 3e6, "D0": 3e5}
    for sid, v in vol.items():
        prices.loc[prices["stock_id"] == sid, "volume"] = v
    span = [d for d in days if "2026-07-07" <= d <= "2026-12-11"]
    rows = rows_of([(d, report({L.OCEAN: [card("U0", d), card("D0", d)]})) for d in span])
    h5 = B.run_backtest(rows, prices, {}, "2026-07-07")["hypotheses"]["H5"]
    f = h5["floors"]["1000"]
    n_in = sum(d <= "2026-10-31" for d in span)
    ok(f["in_sample"]["kept"] == f["in_sample"]["removed"] == n_in and f["out_of_sample"]["kept"] == len(span) - n_in, "以 10-31 切樣本內外，量 300 張者被濾掉")
    ok(h5["verdict"] == "candidate" and f["in_sample"]["minus_all"]["mean"] > 0, "低量股較差 → 底線列為候選")
    ok(f["out_of_sample"]["minus_all"]["n_days"] == 30 and h5["supports_rule_change"] is True, "樣本外滿 30 日且 99% 成立 → 可據以改規則")
    cut = B.run_backtest(rows, prices[prices["date"] <= "2026-12-22"], {}, "2026-07-07")["hypotheses"]["H5"]
    ok(cut["verdict"] == "candidate" and cut["supports_rule_change"] is False and "不據以改規則" in cut["verdict_text"], "股價只到 12-22：樣本外未滿 30 日 → 仍是候選，但不可據以改規則")
    ok(cut["calendar_time"]["n_days"][0] >= 30 and cut["calendar_time"]["ci99"] is None and cut["rule_change_checks"] == {"interval99": False, "calendar99": False}, "持有日滿 30、訊號日未滿 30：日曆時間檢定也不給結果")
    # 11-02 起兩檔走勢互換（乘上接縫比例，價格連續）：樣本外變成低量股較好
    swap, cols = prices.copy(), ["open", "high", "low", "close", "adj_close"]
    u, d = (prices[prices["stock_id"] == s].set_index("date")[cols] for s in ("U0", "D0"))
    k = u.loc["2026-10-30", "close"] / d.loc["2026-10-30", "close"]
    late = u.index >= "2026-11-02"
    for sid, own, other in (("U0", u, d * k), ("D0", d, u / k)):
        swap.loc[swap["stock_id"] == sid, cols] = np.where(late[:, None], other, own)
    h5 = B.run_backtest(rows, swap, {}, "2026-07-07")["hypotheses"]["H5"]
    ok(h5["verdict"] == "not_adopted" and "樣本外" in h5["verdict_text"], "樣本外方向相反 → 不採用")
    h9 = B.h9_wilder(B.attach_returns(B.build_signals(rows, B.PriceBook(prices), "2026-07-07")[0], B.PriceBook(prices)), B.PriceBook(prices))
    ok(h9["compared"] == h9["flipped"] + h9["kept_result"]["5"]["n_signals"] + h9["kept_result"]["5"]["immature"] and h9["flipped"] > 0, "Wilder RSI ≥ 上限者列為翻轉，其餘保留")


def _git(cwd, *args):
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)}: {r.stderr}")
    return r.stdout


def test_cli():
    section("⑪ 命令列：3 個 commit 的暫存 repo → JSON 與判讀草稿")
    root = tempfile.mkdtemp(prefix="backtest_test_")
    try:
        _git(root, "init", "-b", "main")
        for k, v in (("user.name", "test"), ("user.email", "test@example.com"), ("core.autocrlf", "false"), ("commit.gpgsign", "false")):
            _git(root, "config", k, v)
        days = weekdays("2026-07-06", 20)
        tw = lambda d: {"記憶體/HDD": {"icon": "", "stocks": [card("U1", d, closes_21d=[100 + i for i in range(21)])]}}
        seq = [report({L.OCEAN: [card("D0", days[1])]}), report({L.OCEAN: [card("U0", days[1])]}), report({L.OCEAN: [card("U0", days[2])]}, theme_watch=tw(days[2]))]
        for i, rep in enumerate(seq):                      # 第 2 個 commit 重跑同一訊號日，應取代第 1 個
            with open(os.path.join(root, L.REPORT_FILE), "w", encoding="utf-8", newline="\n") as f:
                json.dump(rep, f, ensure_ascii=False)
            _git(root, "add", L.REPORT_FILE)
            _git(root, "commit", "-q", "-m", f"c{i}", "--date", f"2026-07-{10 + i}T21:00:00+08:00")
        out, md, cache = (os.path.join(root, x) for x in ("r.json", "r.md", "p.parquet"))
        args = ["--repo", root, "--since", "2026-07-07", "--prices", cache, "--out", out, "--markdown", md, "--synthetic"]
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = B.main(args)
        ok(code == 2 and "不會自動下載" in buf.getvalue() and not os.path.exists(out), "沒有價格快取 → 結束碼 2、說明原因、不寫報告")
        flat = lambda s: px(s, days, 100.0)
        up = [100.0 * 1.01 ** i for i in range(20)]
        frame(px("^TWII", days, 1000.0, volume=0), flat("0050"), px("U0", days, up), px("U1", days, up), flat("D0")).to_parquet(cache)
        with contextlib.redirect_stdout(io.StringIO()):
            code = B.main(args)
        with open(out, encoding="utf-8") as f:
            rep = json.load(f)
        c = rep["hypotheses"]["H1"]["result"]["5"]
        ok(code == 0 and rep["sample_days"] == 2 and rep["signal_count"] == 2 and near(c["mean_excess"], 1.01 ** 4 - 1), "重跑版取代舊版；2 日 2 筆；超額＝1.01⁴−1")
        ok(sorted(rep["late_commits"]) == [days[1], days[2]] and rep["sensitivity"]["ocean_excluding_late_commits"]["5"]["n_signals"] == 0, "戰報晚於 T+1 開盤才提交 → 列出訊號日並另算排除版")
        ok(rep["input_kind"] == "synthetic" and rep["hypotheses"]["H1"]["verdict"] == "insufficient" and rep["hypotheses"]["H7"]["signals"] == 1, "標示合成；日數不足不裁定；題材買入由戰報讀回")
        with open(md, encoding="utf-8") as f:
            ok("只驗證程式，不是回測結論" in f.read(), "判讀草稿寫出並標示合成資料")
        with contextlib.redirect_stdout(io.StringIO()):
            ok(B.main(["--repo", root, "--since", "2027-01-01", "--prices", cache, "--no-write"]) == 2, "起日之後沒有訊號 → 結束碼 2")
            full = pd.read_parquet(cache)
            hole = sorted(full.loc[full["stock_id"] == "^TWII", "date"])[-3]
            full[~((full["stock_id"] == "^TWII") & (full["date"] == hole))].to_parquet(cache + ".gap", index=False)
            bad = os.path.join(root, "gap.json")
            ok(B.main(["--repo", root, "--prices", cache + ".gap", "--out", bad]) == 2 and not os.path.exists(bad), "基準缺交易日 → 結束碼 2，不產出報告")
    finally:
        shutil.rmtree(root, onexc=lambda f, p, e: (os.chmod(p, 0o700), f(p)))


def test_constants():
    section("⑫ 與 radar 現行門檻核對")
    with open(os.path.join(os.path.dirname(L.__file__), os.pardir, "radar.py"), encoding="utf-8") as f:
        src = f.read()
    found = {m[0]: float(m[1]) for m in re.findall(r'regime, emoji, vt, vr, sf, rc = "(..)", "[^"]+", \d+, ([\d.]+),', src)}
    ok(found == B.VOLRATIO_GATE, f"量比門檻與 radar._calc_market_regime 相同：{found}")
    ok(set(B.MAIN_POOLS) <= set(L.POOL_PRIORITY) and all(L.POOL_PRIORITY[p] for p in B.MAIN_POOLS), "主結論池在 radar 都有優先序")


TESTS = [test_stats, test_calendar_time, test_verdict_rules, test_returns, test_liquidity_rsi, test_stop_target, test_signals, test_tiger, test_theme_rules,
         test_whole_run, test_liquidity_selection, test_cli, test_constants]


def main():
    for t in TESTS:
        t()
    print(f"\n🎉 回測主程式測試全數通過（{_checks} 項斷言，0 次 API 呼叫）")


if __name__ == "__main__":
    try:
        main()
    except AssertionError as e:
        print(f"\n❌ 測試失敗：{e}")
        sys.exit(1)
