"""
aftersales/signal_backtest.py — V9.9 歷史訊號回測：進出場、超額報酬、分層、檢定、H1–H10 判定

規格正本：docs/05_Team_stock/V10_藍圖/05_V9.9_回測規劃.md（第一、三、四節）
報告格式：docs/05_Team_stock/V10_藍圖/02_Right_架構藍圖.md §3.1
題材熱度與 β：docs/05_Team_stock/V10_藍圖/04_Peter_魚池重設計.md §2.3、§2.5

性質：離線。只讀 git 歷史戰報（replay_loader）與價格快取（price_cache 產生的 parquet）；
      不連網、不呼叫 FinMind、不下載股價（快取不存在就停止，不會自動去抓）、不推送。
輸出：signal_backtest_report.json；加 --markdown 另寫判讀草稿。

口徑
  訊號日 T   戰報卡片 price_date 眾數；交易日曆一律用 ^TWII（個股自身列序含休市補列，不可用）
  進場       T+1 開盤（主）；T 收盤（敏感度）
  出場       T+h 收盤，h＝5／10／20（T+1 為第 1 日，與 data_audit.window_check 同口徑）
  報酬       還原價：開盤以 open × adj_close / close 換算；超額＝個股 − 同進出場日的基準
  缺價       進出場日無列、無價或量 0（停牌補列）→ 記缺失，不補 0
  未成熟     T+h 超出日曆 → 不計入該 h，也不算缺失
  統計單位   先算「每日平均超額」再檢定，個股不當獨立樣本
  檢定       Newey-West（lag＝h−1）與區塊 bootstrap（區塊長＝h），兩者都以「交易日距離」計，
             分層後日子不連續時，相隔超過 lag 的兩日不會被當成相鄰

規劃書沒有寫明、由本程式先訂下的定義列在 DEFINITIONS，會原樣寫進報告；跑真實資料前須由 JW／複核者確認。

用法：
  python aftersales/signal_backtest.py --markdown docs/.../06_V9.9_回測報告.md
"""
import argparse
import bisect
import json
import math
import os
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from aftersales import data_audit as A  # noqa: E402
from aftersales import replay_loader as L  # noqa: E402
from factory.config import TIGER_WINDOW_DAYS  # noqa: E402
from factory.line.indicators import _calc_rsi14  # noqa: E402
from grace_theme_gen import (  # noqa: E402
    PASSIVE_POOL, PASSIVE_THEME, _correlation_matrix, _link_threshold, _theme_heat, _theme_index_returns,
)
from radar import JIEFU_ETF_PARAMS  # noqa: E402

REPORT_JSON = os.path.join(_ROOT, "signal_backtest_report.json")
SPEC = "docs/05_Team_stock/V10_藍圖/05_V9.9_回測規劃.md"

HORIZONS = (5, 10, 20)
MAIN_H = 10                                   # J1：判定以 10 日為主
BENCH_MAIN, BENCH_ALT = "^TWII", "0050"
MIN_DAYS = 30                                 # B3：日數 < 30 只描述
BOOT_N, BOOT_SEED = 5000, 20261219
SPLIT_LAST_IN_SAMPLE = "2026-10-31"           # 第三節：07-07～10-31 選、11-01～12-11 驗
OUT_OF_SAMPLE_END = "2026-12-11"              # 規劃書預先登記的主樣本截止日，也是預設 until
DESCRIBE_ONLY_H = 20                          # J2：20 日只描述，不出 t、p、區間、q
SHARP_DROP = ("2026-11-07", "2026-11-23")     # 第二節限制 4：急跌段獨立列表
LIQUIDITY_FLOORS = (500, 1000, 2000)          # C1（張，20 日均量）
ADV_DAYS = 20
VOLRATIO_GATE = {"多頭": 1.2, "中性": 1.35, "空頭": 1.5}   # radar._calc_market_regime 現值，測試會核對
BETA_THRESHOLDS = (0.70, 0.75, 0.80)          # C4
BETA_EXEMPT_GAP, BETA_RELEASE_DAYS = 0.2, 3
TIGER_AFTER = (1, 2, 3, 4, 5)                 # H3：晉升後第 N 日
JIEFU = "🔥 姊夫爆發小魚池"
MAIN_POOLS = (*L.LEGACY_FIXED_POOLS, L.OCEAN)        # 可作為歸屬的池；猛虎是標記，另列
ENGINE_VERSIONS = (                           # radar.py 版本註記；訊號日 ≥ 起日即屬該版
    ("V9.2 以前", "0000-00-00"), ("V9.3", "2026-08-22"), ("V9.4", "2026-09-17"),
    ("V9.5／V9.6", "2026-10-18"), ("V9.7", "2026-10-19"), ("V9.8", "2026-12-10"),
    ("V9.9", "2026-12-24"),
)

DEFINITIONS = {
    "H1_母體": "所有汪洋買入卡（規劃書第二節把 3,161 張全部汪洋卡列為樣本）；只算主身分為汪洋者另列敏感度",
    "跨池歸屬": "主身分若是該訊號有買入卡的主結論池，歸主身分；否則（例如主身分為純展示的題材池）歸有買入卡的池中優先序最高者",
    "停牌訊號": "signal_paused 或 V9.5 守門規則回溯命中者，整筆（訊號日×代碼）剔除，並報告不剔除時的差異",
    "量0": "進場日或出場日成交量為 0 視為停牌補列，記缺失",
    "停損停利同日觸及": "先算停損（保守）；開盤已越過價位時以開盤價成交；進場開盤就在停損以下或停利以上者不列入此版本",
    "H3_首日": "歷史上第一個猛虎日無法判斷是否為延續，不算晉升",
    "H3_判定": "晉升後第 1～5 日進場合併，只回答「是否仍贏大盤」；留任與否、留幾天要看逐日與當日的差，程式不給改規則建議",
    "H5_選擇": "樣本內 10 日「篩後 − 全部」每日差平均最大且 > 0 者入選；樣本外同向才列候選",
    "H5_改規則": "99% 區間看樣本外的「篩後 − 全部」差；樣本外不足 30 個訊號日就沒有區間，兩種檢定都一律不據以改規則",
    "H7_跨題材": "一檔屬多個題材時，所屬題材全部降溫才算被擋下；盤整上限減半需精選上限（JW 未定），未模擬",
    "H8_解除": "平均相關連續 3 個訊號日低於門檻才解除 β 模式",
    "H8_樣本外": "規劃書要求 07-07～10-31 選、11-01 起驗，但題材資料 10-19 才開始，樣本內不足 10 日，故不選參數、只描述",
    "H8_未模擬": "只模擬降級動作①（熱度閘失效）；②同群上限、③前端標示、④收斂精選上限未模擬",
    "日期晚於訊號日": "卡片 price_date 晚於訊號日者剔除（等於已知 T+1 價格），另列筆數",
    "急跌段": "「只看急跌段」以訊號日計；「排除急跌段」則剔除持有期（T+1～T+h）碰到急跌段的訊號",
    "日曆時間檢定": "把每日仍在持有的各批訊號平均成一個日超額，再做一般 t 檢定（多空差用 Welch）；數值 ×h 以便對照。每個交易日同權，訊號稀疏的日子份量較重，平均值可能與 10 日平均超額不同，甚至不同號。與 99% 區間兩道都過，才可據以改規則",
    "H9_Wilder": "以前 14 筆漲跌平均起算、之後指數平滑；快取僅往前約 40 個交易日，樣本初期殘留起始值影響",
    "p值": "常態近似雙尾；日數少於 30 不出 t、p、信賴區間",
    "BH校正": "同一持有天數的全部分層格為一族",
}
APPROVED_RULES = (                            # JW 2026-12-23 核定，跑真實資料之前定案
    "日平均超額不為正但 95% 區間跨 0 → 不否決（維持現行、繼續累積）",
    "贏 ^TWII（95% 區間下緣 > 0）但未贏 0050 → 不否決（維持現行、繼續累積）",
    "判定仍用 95% 區間；要據以改選股規則時，99% 區間與日曆時間檢定（99%）兩道都必須同向成立",
    f"H3 晉升＝連續 {TIGER_WINDOW_DAYS} 個日曆天未出現在猛虎池後再出現；晉升後第 N 日取 N＝1～5",
)


# ───────────────────────── 統計（純函式） ─────────────────────────

def hac_ols(X, y, pos, lag):
    """OLS＋Newey-West。pos：各觀測的交易日序號；權重 1 − d/(lag+1)，d 為交易日距離。回傳 (係數, 標準誤)。"""
    X, y, pos = np.asarray(X, float), np.asarray(y, float), np.asarray(pos)
    bread = np.linalg.inv(X.T @ X)
    beta = bread @ X.T @ y
    s = X * (y - X @ beta)[:, None]
    d = np.abs(pos[:, None] - pos[None, :])
    w = np.where(d <= lag, 1.0 - d / (lag + 1.0), 0.0)
    cov = bread @ (s.T @ w @ s) @ bread
    return beta, np.sqrt(np.maximum(np.diag(cov), 0.0))


def _ratio(b, se):
    return float(b / se) if se > 0 else None


def p_two_sided(t):
    return None if t is None else math.erfc(abs(t) / math.sqrt(2.0))


def block_bootstrap_ci(values, pos, block, n_boot=BOOT_N, seed=BOOT_SEED, alpha=0.05):
    """環狀區塊 bootstrap 的平均值百分位信賴區間。在交易日格線上抽區塊，沒有訊號的日子留空、不補 0。"""
    values, pos = np.asarray(values, float), np.asarray(pos)
    size = int(pos.max() - pos.min()) + 1
    grid = np.full(size, np.nan)
    grid[pos - pos.min()] = values
    rng = np.random.default_rng(seed)
    starts = rng.integers(0, size, size=(n_boot, math.ceil(size / block)))
    idx = ((starts[:, :, None] + np.arange(block)) % size).reshape(n_boot, -1)[:, :size]
    sample = grid[idx]
    cnt = (~np.isnan(sample)).sum(axis=1)
    means = np.nansum(sample, axis=1)[cnt > 0] / cnt[cnt > 0]
    lo, hi = np.percentile(means, [100 * alpha / 2, 100 * (1 - alpha / 2)])
    return [float(lo), float(hi)]


_T_GRID = np.linspace(0.0, 60.0, 60001)


def t_crit(df, conf):
    """Student t 雙尾臨界值（數值積分；環境沒有 scipy）。"""
    pdf = np.exp(math.lgamma((df + 1) / 2) - math.lgamma(df / 2)) / math.sqrt(df * math.pi) * (1 + _T_GRID ** 2 / df) ** (-(df + 1) / 2)
    area = np.r_[0.0, np.cumsum((pdf[1:] + pdf[:-1]) / 2 * _T_GRID[1])]
    return float(np.interp(conf / 2, area, _T_GRID))


def lag1_autocorr(series):
    """相鄰交易日的一階自相關；日曆時間檢定假設它接近 0。"""
    pairs = [(v, series[d + 1]) for d, v in series.items() if d + 1 in series]
    if len(pairs) < MIN_DAYS - 1:
        return None
    x, y = np.array(pairs).T
    return _r(np.corrcoef(x, y)[0, 1], 3) if x.std() > 0 and y.std() > 0 else None


def calendar_time_test(a, h, b=None):
    """日曆時間投組檢定。a、b：{交易日序號: 當日投組超額}；給 b 則檢定 a − b（Welch）。任一組不足 MIN_DAYS 日不檢定。"""
    x = [np.array(list(v.values()), float) for v in ((a,) if b is None else (a, b))]
    out = {"n_days": [len(v) for v in x], "mean_x_h": None, "t": None, "ci99": None,
           "autocorr1": [lag1_autocorr(v) for v in ((a,) if b is None else (a, b))]}
    if min(out["n_days"]) == 0:
        return out
    mean = x[0].mean() - (x[1].mean() if b is not None else 0.0)
    out["mean_x_h"] = _r(mean * h)
    if min(out["n_days"]) >= MIN_DAYS:
        v = [y.var(ddof=1) / len(y) for y in x]
        se = math.sqrt(sum(v))
        if se > 0:
            c = t_crit(sum(v) ** 2 / sum(q * q / (len(y) - 1) for q, y in zip(v, x)), 0.99)
            out.update(t=_r(mean / se, 4), ci99=[_r((mean - c * se) * h), _r((mean + c * se) * h)])
    return out


def bh_adjust(pvals):
    """Benjamini-Hochberg q 值；None 原樣保留且不計入檢定數。"""
    idx = sorted((i for i, p in enumerate(pvals) if p is not None), key=lambda i: pvals[i])
    q, running = [None] * len(pvals), 1.0
    for rank in range(len(idx), 0, -1):
        i = idx[rank - 1]
        running = min(running, pvals[i] * len(idx) / rank)
        q[i] = running
    return q


def _r(x, nd=6):
    return None if x is None or x != x else round(float(x), nd)


def describe_series(day_values, h, lag=None):
    """day_values：{交易日序號: 當日平均}。回傳 n_days／mean／nw_t／p／ci95／ci99；日數 < MIN_DAYS 或 20 日持有只給平均。"""
    pos = np.array(sorted(day_values), dtype=int)
    out = {"n_days": int(len(pos)), "mean": None, "nw_t": None, "p": None, "ci95": None, "ci99": None,
           "insufficient": len(pos) < MIN_DAYS}
    if not len(pos):
        return out
    v = np.array([day_values[p] for p in pos], float)
    out["mean"] = _r(v.mean())
    if not out["insufficient"] and h != DESCRIBE_ONLY_H:
        b, se = hac_ols(np.ones((len(v), 1)), v, pos, (h - 1) if lag is None else lag)
        t = _ratio(b[0], se[0])
        out.update(nw_t=_r(t, 4), p=_r(p_two_sided(t)), ci95=[_r(x) for x in block_bootstrap_ci(v, pos, h)],
                   ci99=[_r(x) for x in block_bootstrap_ci(v, pos, h, alpha=0.01)])
    return out


def group_difference(a, b, h):
    """兩組不同日子的平均差 a − b（同一條迴歸、虛擬變數、NW）。任一組日數 < MIN_DAYS 不檢定。"""
    out = {"diff": None, "nw_t": None, "n_a": len(a), "n_b": len(b)}
    if not a or not b:
        return out
    pos = np.array(sorted([*a, *b]), dtype=int)
    y = np.array([a[p] if p in a else b[p] for p in pos], float)
    dummy = np.array([1.0 if p in a else 0.0 for p in pos])
    beta, se = hac_ols(np.column_stack([np.ones(len(pos)), dummy]), y, pos, h - 1)
    out["diff"] = _r(beta[1])
    if min(len(a), len(b)) >= MIN_DAYS and h != DESCRIBE_ONLY_H:
        out["nw_t"] = _r(_ratio(beta[1], se[1]), 4)
    return out


def verdict_j1(main, alt_mean):
    """第三節判定規則＋APPROVED_RULES 前兩條。回傳 (代碼, 說明)；缺 0050 對照時回 undefined，不自行歸類。"""
    if main["n_days"] < MIN_DAYS:
        return "insufficient", f"樣本不足（{main['n_days']} 日 < {MIN_DAYS}），只描述"
    m, (lo, hi) = main["mean"], main["ci95"]
    if m > 0 and lo > 0:
        if alt_mean is None:
            return "undefined", "【需人工判斷】缺 0050 對照，無法套用規則"
        if alt_mean > 0:
            return "pass", "✅ 通過"
        return "not_rejected", "🟡 不否決（贏 ^TWII 但未贏 0050）：維持現行、繼續累積"
    if m > 0:
        return "not_rejected", "🟡 不否決：維持現行、影子訊號延長累積"
    if hi < 0:
        return "rejected", "❌ 否決：依 B2 先修訊號"
    return "not_rejected", "🟡 不否決（平均不為正但不顯著）：維持現行、繼續累積"


def conclude(code, text, ci99, calendar=()):
    """
    加上「可否據以改選股規則」：會帶來改動的結論，99% 區間與日曆時間檢定的 99% 區間（calendar，可多個）都須同向成立。
    None＝這個結論本來就不改規則。
    """
    sign = {"pass": 1, "candidate": 1, "rejected": -1, "close_bear_ocean": -1}.get(code)
    checks = support = None
    if sign:
        same = lambda ci: ci is not None and min(sign * ci[0], sign * ci[1]) > 0
        checks = {"interval99": same(ci99), "calendar99": len(calendar) > 0 and all(same(c["ci99"]) for c in calendar)}
        support = all(checks.values())
    return {"verdict": code, "verdict_text": text + ("；兩道 99% 檢定未全過，不據以改規則" if support is False else ""),
            "supports_rule_change": support, "rule_change_checks": checks}


# ───────────────────────── 價格 ─────────────────────────

def benchmark_gaps(df):
    """{基準: [缺的交易日]}。當天有列的個股過半有成交，就是交易日；交易日缺基準會讓持有期整段錯位。"""
    good = df[(df["open"] > 0) & (df["close"] > 0) & (df["adj_close"] > 0)]
    stock = df[~df["stock_id"].isin((BENCH_MAIN, BENCH_ALT))]
    traded = (stock["volume"] > 0).groupby(stock["d"]).mean()
    days = set(traded[traded > 0.5].index)
    gaps = {b: sorted(days - set(good.loc[good["stock_id"] == b, "d"])) for b in (BENCH_MAIN, BENCH_ALT)}
    return {b: v for b, v in gaps.items() if v}


class PriceBook:
    """價格長表 → 對齊 ^TWII 日曆的陣列。日曆外的列（休市補列）捨棄並計數。"""

    def __init__(self, prices):
        df = prices.copy()
        df["d"] = df["date"].map(lambda x: x if isinstance(x, str) else x.strftime("%Y-%m-%d"))
        self.calendar = sorted(df.loc[df["stock_id"] == BENCH_MAIN, "d"].unique())
        if not self.calendar:
            raise ValueError(f"價格快取沒有 {BENCH_MAIN}，無法建立交易日曆")
        if not (df["stock_id"] == BENCH_ALT).any():
            raise ValueError(f"價格快取沒有 {BENCH_ALT}，無法做對照")
        gaps = benchmark_gaps(df)
        if gaps:
            raise ValueError("基準缺交易日，持有期會算錯：" + "；".join(f"{b} 缺 {'、'.join(v)}" for b, v in gaps.items())
                             + "。請重新下載，或把股價截到缺日之前")
        self.index = {d: i for i, d in enumerate(self.calendar)}
        on = df["d"].isin(self.index)
        self.off_calendar_rows = int((~on).sum())
        self.data, self.bench_path = {}, {}
        for sid, g in df[on].groupby("stock_id"):
            arr = {c: np.full(len(self.calendar), np.nan) for c in ("open", "high", "low", "close", "adj_close", "volume")}
            i = g["d"].map(self.index).to_numpy()
            for c in arr:
                arr[c][i] = g[c].to_numpy(float)
            self.data[str(sid)] = arr

    def signal_pos(self, day):
        """訊號日在日曆的位置（該日或之前最近一個交易日）；早於日曆回 -1。"""
        return bisect.bisect_right(self.calendar, day) - 1

    def adjusted(self, sid, i, field):
        a = self.data[sid]
        c = a["close"][i]
        return a[field][i] * a["adj_close"][i] / c if c > 0 else np.nan

    def tradable(self, sid, i):
        """該日可成交：有列、有價、量 > 0。指數與 0050 不看量（指數量欄可能為 0）。"""
        a = self.data.get(sid)
        if a is None or not a["close"][i] > 0 or not a["open"][i] > 0 or not a["adj_close"][i] > 0:
            return False
        return sid in (BENCH_MAIN, BENCH_ALT) or a["volume"][i] > 0

    def holding_return(self, sid, t, h, entry="open"):
        """(報酬, 狀態)。t＝訊號日序號；entry＝'open'（T+1 開盤）或 'close'（T 收盤）。"""
        e, x = (t + 1, t + h) if entry == "open" else (t, t + h)
        if t < 0 or sid not in self.data:                # 訊號早於價格日曆，或快取沒有這檔
            return None, "no_price"
        if x >= len(self.calendar):
            return None, "immature"
        if not self.tradable(sid, e):
            return None, "entry_missing"
        if not self.tradable(sid, x):
            return None, "exit_missing"
        return float(self.adjusted(sid, x, "close") / self.adjusted(sid, e, entry) - 1.0), "ok"

    def excess(self, sid, t, h, bench=BENCH_MAIN, entry="open"):
        r, why = self.holding_return(sid, t, h, entry)
        if why != "ok":
            return None, None, why
        b, bwhy = self.holding_return(bench, t, h, entry)
        if bwhy != "ok":
            return None, None, "bench_missing"
        return r, r - b, "ok"

    def daily_excess(self, sid, t, h):
        """T+1～T+h 逐日超額（首日開盤→收盤，其後收盤→收盤）；停牌日沿用前一日價。呼叫前須確認進出場可成交。"""
        def path(x):
            c = np.array([self.data[x]["adj_close"][i] if self.tradable(x, i) else np.nan for i in range(t + 1, t + h + 1)])
            c = c[np.maximum.accumulate(np.where(np.isnan(c), 0, np.arange(h)))]
            p = np.r_[self.adjusted(x, t + 1, "open"), c]
            return p[1:] / p[:-1] - 1.0
        if (BENCH_MAIN, t, h) not in self.bench_path:
            self.bench_path[BENCH_MAIN, t, h] = path(BENCH_MAIN)
        return path(sid) - self.bench_path[BENCH_MAIN, t, h]

    def locked_limit_up(self, sid, t):
        """T+1 整日鎖在同一價且較 T 日收盤漲 ≥ 9%：開盤實際上買不到。"""
        a, i = self.data[sid], t + 1                     # 用還原價比，除權息日才不會漏抓
        return bool(a["low"][i] >= a["high"][i] and self.adjusted(sid, i, "open") >= a["adj_close"][t] * 1.09)

    def open_gap(self, sid):
        """開盤相對前收的平均絕對跳空，用來檢查基準開盤價有沒有反映跳空。"""
        a = self.data[sid]
        return float(np.nanmean(np.abs(a["open"][1:] / a["close"][:-1] - 1)))

    def adv_lots(self, sid, t, n=ADV_DAYS):
        """T 日止 n 日均量（張）；不足 n 日有列者回 None。"""
        a = self.data.get(sid)
        if a is None or t + 1 < n:
            return None
        v = a["volume"][t + 1 - n:t + 1]
        return None if np.isnan(v).any() else float(v.mean() / 1000.0)

    def closes_until(self, sid, t):
        c = self.data[sid]["close"][:t + 1]
        return c[~np.isnan(c)]


def stop_target_return(book, sid, t, h, stop, target, card_close):
    """
    停損停利實戰版：T+1 開盤進場，觸及停損／停利先到者出場，否則 T+h 收盤。
    卡片價位是當時原始價，先乘「快取 close(T) ÷ 卡片 close」換到快取口徑。回傳 (報酬, 超額, 狀態)。
    """
    try:
        stop, target, card_close = float(stop), float(target), float(card_close)
    except (TypeError, ValueError):
        return None, None, "no_levels"
    if not (stop > 0 and target > 0 and card_close > 0):
        return None, None, "no_levels"
    _, why = book.holding_return(sid, t, h)
    if why != "ok":
        return None, None, why
    a = book.data[sid]
    if not a["close"][t] > 0:
        return None, None, "no_levels"
    scale = a["close"][t] / card_close
    stop, target, entry = stop * scale, target * scale, a["open"][t + 1]
    if entry <= stop or entry >= target:
        return None, None, "entry_beyond_levels"
    exit_i, exit_px, how = t + h, a["close"][t + h], "time"
    for i in range(t + 1, t + h + 1):
        if not a["volume"][i] > 0 or not a["low"][i] > 0 or not a["high"][i] > 0:
            continue                                     # 停牌或缺列：當日無法成交
        o = a["open"][i]
        if i > t + 1 and o <= stop:
            exit_i, exit_px, how = i, o, "stop"
        elif i > t + 1 and o >= target:
            exit_i, exit_px, how = i, o, "target"
        elif a["low"][i] <= stop:
            exit_i, exit_px, how = i, stop, "stop"
        elif a["high"][i] >= target:
            exit_i, exit_px, how = i, target, "target"
        else:
            continue
        break
    r = exit_px * a["adj_close"][exit_i] / a["close"][exit_i] / book.adjusted(sid, t + 1, "open") - 1.0
    b = book.adjusted(BENCH_MAIN, exit_i, "close") / book.adjusted(BENCH_MAIN, t + 1, "open") - 1.0
    return float(r), float(r - b), how


def wilder_rsi14(closes):
    """Wilder 平滑 RSI14；少於 15 筆回 None。"""
    c = np.asarray(closes, float)
    if len(c) < 15:
        return None
    d = np.diff(c)
    gain, loss = np.maximum(d, 0.0), np.maximum(-d, 0.0)
    g, ls = gain[:14].mean(), loss[:14].mean()
    for i in range(14, len(d)):
        g, ls = (g * 13 + gain[i]) / 14, (ls * 13 + loss[i]) / 14
    return 100.0 if ls == 0 else float(100 - 100 / (1 + g / ls))


# ───────────────────────── 訊號 ─────────────────────────

def engine_version(day):
    return [name for name, start in ENGINE_VERSIONS if day >= start][-1]


def build_signals(rows, book, since, until=None):
    """
    主結論池（汪洋／猛虎／四固定池）的買入卡 → 以（訊號日, 代碼）去重的訊號。
    回傳 (有效訊號, 剔除的訊號)；剔除原因在 excluded（halt／price_date_ahead）。每筆：day, sid, t, pools, home, primary, regime, card, …
    """
    q1 = sorted({r["signal_date"] for r in rows if r.get("pool_scheme") and r["signal_date"] >= since and (until is None or r["signal_date"] <= until)})
    if q1:                                    # 歸屬與 H1～H9 都是照舊魚池定義的，混算會把新池的訊號記到猛虎名下
        raise ValueError(f"期間含 2027Q1 新魚池戰報（{q1[0]} 起），本程式只適用舊魚池；請用 until 截到前一個訊號日")
    by_key = defaultdict(list)
    for r in A.main_buy_cards(rows, since):
        if until is None or r["signal_date"] <= until:
            by_key[(r["signal_date"], r["stock_id"])].append(r)
    good, halted = [], []
    for (day, sid), cards in sorted(by_key.items()):
        pools = {c["pool_norm"] for c in cards}
        ranked = sorted((p for p in pools if p in MAIN_POOLS), key=lambda p: (L.POOL_PRIORITY[p], MAIN_POOLS.index(p)))
        primary = cards[0]["primary_pool"]
        home = primary if primary in ranked else (ranked[0] if ranked else L.TIGER)
        card = next((c for c in cards if c["pool_norm"] == home), cards[0])
        s = {"day": day, "sid": sid, "t": book.signal_pos(day), "pools": pools, "home": home, "primary": primary,
             "regime": card["regime"], "card": card}
        bad = any(c["signal_paused"] is True or A.halt_guard_retro(c["volume"], c["price_date"], day) for c in cards)
        ahead = any(isinstance(c["price_date"], str) and c["price_date"] > day for c in cards)
        s["excluded"] = "price_date_ahead" if ahead else "halt" if bad else None
        (halted if s["excluded"] else good).append(s)
    return good, halted


def attach_returns(signals, book):
    """逐訊號填入 ret[h]／ex[h]（^TWII）／ex_alt[h]（0050）／ex_close[h]（T 收盤進場）／why[h]。"""
    for s in signals:
        s["ret"], s["ex"], s["ex_alt"], s["ex_close"], s["why"] = {}, {}, {}, {}, {}
        for h in HORIZONS:
            s["ret"][h], s["ex"][h], s["why"][h] = book.excess(s["sid"], s["t"], h)
            s["ex_alt"][h] = book.excess(s["sid"], s["t"], h, BENCH_ALT)[1]
            s["ex_close"][h] = book.excess(s["sid"], s["t"], h, entry="close")[1]
    return signals


def daily(signals, h, field="ex", value=None):
    """{交易日序號: 當日平均}；缺值訊號略過。"""
    acc = defaultdict(list)
    for s in signals:
        v = value(s) if value else s[field][h]
        if v is not None:
            acc[s["t"]].append(v)
    return {t: sum(v) / len(v) for t, v in acc.items()}


def cell(signals, h):
    """一格統計：以每日平均超額為準；win_rate 為個別訊號超額 > 0 的比例（描述用）。"""
    used = [s for s in signals if s["ex"][h] is not None]
    st = describe_series(daily(used, h), h)
    ret = daily(used, h, "ret")
    alt = daily([s for s in used if s["ex_alt"][h] is not None], h, "ex_alt")
    return {
        "n_days": st["n_days"], "n_signals": len(used),
        "mean_ret": _r(np.mean(list(ret.values()))) if ret else None,
        "mean_excess": st["mean"], "mean_excess_0050": _r(np.mean(list(alt.values()))) if alt else None,
        "win_rate": _r(sum(s["ex"][h] > 0 for s in used) / len(used), 4) if used else None,
        "nw_t": st["nw_t"], "p": st["p"], "ci95": st["ci95"], "ci99": st["ci99"], "insufficient": st["insufficient"],
        "immature": sum(s["why"][h] == "immature" for s in signals),
        "missing": dict(Counter(s["why"][h] for s in signals if s["why"][h] not in ("ok", "immature"))),
    }


def cells(signals):
    return {str(h): cell(signals, h) for h in HORIZONS}


def judge(signals, calendar=()):
    c = cell(signals, MAIN_H)
    return conclude(*verdict_j1({"n_days": c["n_days"], "mean": c["mean_excess"], "ci95": c["ci95"]}, c["mean_excess_0050"]), c["ci99"], calendar)


def calendar_portfolio(signals, book, h):
    """{交易日序號: 投組當日超額}。同訊號日先平均成一批，再把當日仍持有的各批平均（與每日平均超額同樣以批為單位）。"""
    batch, held = defaultdict(list), defaultdict(list)
    for s in signals:
        if s["ex"][h] is not None:
            batch[s["t"]].append(book.daily_excess(s["sid"], s["t"], h))
    for t, paths in batch.items():
        for i, v in enumerate(np.mean(paths, axis=0)):
            held[t + 1 + i].append(v)
    return {d: float(np.mean(v)) for d, v in held.items()}


def touches_sharp_drop(book, t, h):
    """持有期 T+1～T+h 是否碰到急跌段。"""
    cal = book.calendar
    return t + 1 < len(cal) and cal[t + 1] <= SHARP_DROP[1] and cal[min(t + h, len(cal) - 1)] >= SHARP_DROP[0]


def late_commit_days(signals, book, times):
    """{訊號日: commit 時間}：採用的戰報版本晚於 T+1 09:00 才產生者，代表當時未必看得到這份訊號。"""
    out = {}
    for s in signals:
        when, i = times.get(s["card"]["commit"]), s["t"] + 1
        if when and i < len(book.calendar) and datetime.fromisoformat(when) >= datetime.fromisoformat(book.calendar[i] + "T09:00:00+08:00"):
            out[s["day"]] = when
    return out


def paired_difference(sub, full, h, lag=None):
    """同一天「子集平均 − 全體平均」的序列統計；子集當天為空的日子不列入。"""
    a, b = daily(sub, h), daily(full, h)
    return describe_series({t: a[t] - b[t] for t in a if t in b}, h, lag)


# ───────────────────────── 分層 ─────────────────────────

def score_quintiles(signals):
    """強勢評分五分位；同分歸同一組。回傳 {id(signal): 'Q1'…'Q5'} 與切點。"""
    vals = [(s, s["card"]["strength_score"]) for s in signals if isinstance(s["card"]["strength_score"], (int, float))]
    if not vals:
        return {}, []
    cuts = [float(x) for x in np.percentile([v for _, v in vals], [20, 40, 60, 80])]
    return {id(s): f"Q{1 + sum(v > c for c in cuts)}" for s, v in vals}, cuts


def home_label(s):
    if s["home"] != JIEFU:
        return s["home"]
    kind = (JIEFU_ETF_PARAMS.get(s["sid"]) or {}).get("direction")
    return f"{JIEFU}｜" + {"多": "正向", "空": "反向"}.get(kind, "已移出名單")


def build_strata(signals):
    quint, cuts = score_quintiles(signals)
    dims = {
        "regime": lambda s: s["regime"] or "未記錄",
        "pool": home_label,
        "strength_score": lambda s: quint.get(id(s), "未記錄"),
        "chip_signal": lambda s: s["card"]["chip_signal"] or "未記錄",
        "trend_quality": lambda s: s["card"]["trend_quality"] or "未記錄",
        "engine_version": lambda s: engine_version(s["day"]),
    }
    out = {}
    for dim, key in dims.items():
        groups = defaultdict(list)
        for s in signals:
            groups[str(key(s))].append(s)
        out[dim] = {k: cells(v) for k, v in sorted(groups.items())}
    for h in map(str, HORIZONS):
        flat = [c[h] for groups in out.values() for c in groups.values()]
        for c, q in zip(flat, bh_adjust([c["p"] for c in flat])):
            c["q_bh"] = _r(q)
    return out, cuts


# ───────────────────────── H1–H10 ─────────────────────────

def h1_ocean(ocean, book):
    ct = calendar_time_test(calendar_portfolio(ocean, book, MAIN_H), MAIN_H)
    return {"question": "汪洋買入加碼 T+1 開盤進場，超額是否 > 0", "result": cells(ocean), "calendar_time": ct, **judge(ocean, [ct])}


def h2_bear(ocean, book):
    by = {r: [s for s in ocean if s["regime"] == r] for r in ("多頭", "空頭", "中性")}
    diff = {str(h): group_difference(daily(by["空頭"], h), daily(by["多頭"], h), h) for h in HORIZONS}
    bear, d = cell(by["空頭"], MAIN_H), diff[str(MAIN_H)]
    if bear["insufficient"] or d["nw_t"] is None:
        v = ("insufficient", "樣本不足，不裁定")
    elif bear["ci95"][1] < 0 and d["nw_t"] <= -2:
        v = ("close_bear_ocean", "❌ 達 B6 條件：空頭關閉汪洋買入")
    else:
        v = ("keep", "未達 B6 關閉條件（須同時：空頭層 CI 上緣 < 0、空頭減多頭 NW t ≤ −2）")
    calm = {r: [s for s in x if not touches_sharp_drop(book, s["t"], MAIN_H)] for r, x in by.items()}
    port = {r: calendar_portfolio(by[r], book, MAIN_H) for r in ("空頭", "多頭")}
    ct = {"bear": calendar_time_test(port["空頭"], MAIN_H), "bear_minus_bull": calendar_time_test(port["空頭"], MAIN_H, port["多頭"])}
    return {"question": "空頭期間汪洋買入是否顯著劣於多頭；空頭是否應關閉", "by_regime": {k: cells(x) for k, x in by.items()},
            "bear_minus_bull": diff, "calendar_time": ct,
            "excluding_sharp_drop": {"bear": cell(calm["空頭"], MAIN_H),
                                     "bear_minus_bull": group_difference(daily(calm["空頭"], MAIN_H), daily(calm["多頭"], MAIN_H), MAIN_H)},
            **conclude(*v, bear["ci99"], ct.values())}


def tiger_promotions(rows, since, until=None):
    """{代碼: [晉升日…]}（只留樣本內、非歷史首個猛虎日）。rows 須含樣本前的歷史，才知道是否為延續。"""
    days = defaultdict(set)
    for r in rows:
        if r["pool_norm"] == L.TIGER and r["stock_id"]:
            days[r["stock_id"]].add(r["signal_date"])
    first = min((d for v in days.values() for d in v), default=None)
    out, censored = defaultdict(list), 0
    for sid, ds in days.items():
        prev = None
        for d in sorted(ds):
            gap = None if prev is None else (datetime.strptime(d, "%Y-%m-%d") - datetime.strptime(prev, "%Y-%m-%d")).days
            prev = d
            if gap is not None and gap <= TIGER_WINDOW_DAYS:
                continue
            if d == first:
                censored += 1
            elif d >= since and (until is None or d <= until):
                out[sid].append(d)
    return out, censored


def h3_tiger(rows, book, since, until, halted_keys):
    promos, censored = tiger_promotions(rows, since, until)
    events = [(book.signal_pos(d), sid) for sid, ds in promos.items() for d in ds if (d, sid) not in halted_keys]
    per_n, held = {}, {h: defaultdict(list) for h in HORIZONS}
    for n in (0, *TIGER_AFTER):
        per_n[str(n)] = {}
        for h in HORIZONS:
            ex, diff = defaultdict(list), defaultdict(list)
            for t, sid in events:
                v = book.excess(sid, t + n, h)[1]
                if v is None:
                    continue
                ex[t].append(v)
                if n:
                    held[h][t + n].append(v)
                    base = book.excess(sid, t, h)[1]
                    if base is not None:
                        diff[t].append(v - base)
            mean = {t: sum(x) / len(x) for t, x in ex.items()}
            dmean = {t: sum(x) / len(x) for t, x in diff.items()}
            per_n[str(n)][str(h)] = {"excess": describe_series(mean, h), "n_events": sum(map(len, ex.values())),
                                     "minus_day0": describe_series(dmean, h, h - 1 + n) if n else None}
    pooled = {str(h): describe_series({t: sum(v) / len(v) for t, v in held[h].items()}, h) for h in HORIZONS}
    alt = defaultdict(list)
    for t, sid in events:
        for n in TIGER_AFTER:
            v = book.excess(sid, t + n, MAIN_H, BENCH_ALT)[1]
            if v is not None:
                alt[t + n].append(v)
    alt_mean = float(np.mean([sum(v) / len(v) for v in alt.values()])) if alt else None
    code, text = verdict_j1(pooled[str(MAIN_H)], alt_mean)
    return {"question": "猛虎晉升後第 1～5 日進場是否仍贏大盤；與當日進場差多少（逐日見下表）", "events": len(events),
            "left_censored": censored, "after_n_days": per_n, "held_day_1_to_5": pooled,
            "held_mean_excess_0050": _r(alt_mean), "verdict": code, "supports_rule_change": None,
            "verdict_text": text + "（只代表是否贏大盤；要不要留任、留幾天請看逐日差）"}


def h4_fixed(signals):
    groups = defaultdict(list)
    for s in signals:
        if s["home"] in L.FIXED_POOLS:
            groups[home_label(s)].append(s)
    return {"question": "固定池買入訊號表現（描述為主）", "by_pool": {k: cells(v) for k, v in sorted(groups.items())},
            "verdict": "descriptive", "verdict_text": "只描述，不裁定"}


def h5_liquidity(ocean, book):
    for s in ocean:
        s["adv"] = book.adv_lots(s["sid"], s["t"]) if s["t"] >= 0 else None
    known = [s for s in ocean if s["adv"] is not None]
    parts = {"in_sample": [s for s in known if s["day"] <= SPLIT_LAST_IN_SAMPLE],
             "out_of_sample": [s for s in known if SPLIT_LAST_IN_SAMPLE < s["day"] <= OUT_OF_SAMPLE_END]}
    table = {}
    for floor in LIQUIDITY_FLOORS:
        table[str(floor)] = {}
        for name, part in parts.items():
            sub = [s for s in part if s["adv"] >= floor]
            table[str(floor)][name] = {
                "kept": len(sub), "removed": len(part) - len(sub),
                "days_emptied": len({s["t"] for s in part} - {s["t"] for s in sub}),
                "result": cell(sub, MAIN_H), "removed_result": cell([s for s in part if s["adv"] < floor], MAIN_H), "minus_all": paired_difference(sub, part, MAIN_H)}
    ranked = [(table[str(f)]["in_sample"]["minus_all"]["mean"], f) for f in LIQUIDITY_FLOORS
              if table[str(f)]["in_sample"]["minus_all"]["mean"] is not None]
    best = max(ranked, default=(None, None))
    oos = table[str(best[1])]["out_of_sample"]["minus_all"] if best[1] else None
    thin = best[1] is None or min(table[str(best[1])][p]["minus_all"]["n_days"] for p in parts) < MIN_DAYS
    ct = None
    if best[1]:
        port = [calendar_portfolio(x, book, MAIN_H) for x in ([s for s in parts["out_of_sample"] if s["adv"] >= best[1]], parts["out_of_sample"])]
        ct = calendar_time_test({d: x - port[1][d] for d, x in port[0].items()}, MAIN_H)
        if oos["n_days"] < MIN_DAYS:                    # 持有日會比訊號日多；門檻以訊號日為準（B3）
            ct.update(t=None, ci99=None)
    if best[0] is None or best[0] <= 0:
        v = ("not_adopted", "不採用：樣本內沒有任何底線優於不設底線")
    elif oos["mean"] is None or oos["mean"] <= 0:
        v = ("not_adopted", f"不採用：樣本內選出 {best[1]} 張，樣本外方向不一致")
    else:
        v = ("candidate", f"{best[1]} 張樣本內外同向，列為候選（只是方向一致，沒有統計保證）")
    return {"question": "流動性底線 500／1,000／2,000 張（只能對既有訊號做減法）", "adv_unknown": len(ocean) - len(known),
            "floors": table, "selected": best[1], "sample_thin": thin,
            **conclude(v[0], v[1] + ("（日數不足 30，只供參考）" if thin else ""), oos["ci99"] if oos else None, [ct] if ct else ()),
            "calendar_time": ct}


def theme_buys(rows, book, since, until=None):
    """題材池＋被動卡娃的買入訊號（純展示池，不進主結論），以（訊號日, 代碼）去重並記所屬題材。"""
    out = {}
    for r in rows:
        if r["pool_norm"] not in L.DISPLAY_ONLY_POOLS or r["action"] != L.BUY or not r["stock_id"]:
            continue
        day = r["signal_date"]
        if day < since or (until and day > until):
            continue
        if r["signal_paused"] is True or A.halt_guard_retro(r["volume"], r["price_date"], day) \
                or (isinstance(r["price_date"], str) and r["price_date"] > day):
            continue
        s = out.setdefault((day, r["stock_id"]), {"day": day, "sid": r["stock_id"], "t": book.signal_pos(day), "themes": set(),
                                                  "regime": r["regime"], "card": r, "home": r["pool_norm"]})
        s["themes"].add(r["theme"] or PASSIVE_THEME)
    return [out[k] for k in sorted(out)]


def theme_context(reports):
    """{訊號日: 戰報} → {訊號日: {"status": {題材: 狀態}, "mean_corr": x, "with_others": {題材: 平均相關}}}。"""
    out = {}
    for day, rep in reports.items():
        themes = {k: [c for c in (v or {}).get("stocks") or [] if isinstance(c, dict)]
                  for k, v in (rep.get("theme_watch") or {}).items()}
        if not themes:
            continue
        kawa = [c for c in (rep.get("pools") or {}).get(PASSIVE_POOL) or [] if isinstance(c, dict)]
        if kawa:
            themes[PASSIVE_THEME] = kawa
        corr = _correlation_matrix({k: _theme_index_returns(v) for k, v in themes.items()})
        others = {}
        for i, name in enumerate(corr["names"]):
            vals = [x for j, x in enumerate(corr["matrix"][i]) if j != i and x is not None]
            others[name] = sum(vals) / len(vals) if vals else None
        out[day] = {"status": {k: _theme_heat(v)["status"] for k, v in themes.items()},
                    "mean_corr": _link_threshold(corr)[1], "with_others": others}
    return out


def beta_mode_days(ctx, threshold, release=BETA_RELEASE_DAYS):
    """逐日判定 β 模式：平均相關 ≥ 門檻即進入；連續 release 日低於門檻才解除。無相關值的日子維持前一狀態。"""
    on, below, days = False, 0, set()
    for day in sorted(ctx):
        m = ctx[day]["mean_corr"]
        if m is not None:
            if m >= threshold:
                on, below = True, 0
            elif on:
                below += 1
                on = below < release
        if on:
            days.add(day)
    return days


def heat_allows(s, ctx, beta_days=frozenset()):
    """熱度閘是否放行。β 模式日，非豁免題材的熱度閘失效（視為放行）。"""
    c = ctx[s["day"]]
    for th in s["themes"]:
        if c["status"].get(th) != "降溫":
            return True
        if s["day"] in beta_days:
            o = c["with_others"].get(th)
            exempt = o is not None and c["mean_corr"] is not None and o <= c["mean_corr"] - BETA_EXEMPT_GAP
            if not exempt:
                return True
    return False


def h6_volratio(signals, themes):
    pool, seen = [], set()
    for s in [x for x in signals if x["home"] in L.FIXED_POOLS and x["home"] != JIEFU] + themes:
        if (s["day"], s["sid"]) not in seen and isinstance(s["card"]["vol_ratio"], (int, float)):
            seen.add((s["day"], s["sid"]))
            pool.append(s)
    out = {}
    for name, ok in (("依大盤門檻", lambda s: s["card"]["vol_ratio"] >= VOLRATIO_GATE.get(s["regime"], VOLRATIO_GATE["中性"])),
                     ("固定 1.0", lambda s: s["card"]["vol_ratio"] >= 1.0)):
        yes, no = [s for s in pool if ok(s)], [s for s in pool if not ok(s)]
        out[name] = {"pass": cells(yes), "fail": cells(no),
                     "pass_minus_all": {str(h): paired_difference(yes, pool, h) for h in HORIZONS}}
    return {"question": "量比由閘門降為評分項（固定池不含姊夫＋題材池；姊夫訊號本身已要求量比 ≥ 1.0）", "signals": len(pool),
            "gates": out, "verdict": "descriptive", "verdict_text": "只描述，不裁定"}


def h7_heat(themes, ctx):
    known = [s for s in themes if s["day"] in ctx]
    kept = [s for s in known if heat_allows(s, ctx)]
    return {"question": "題材熱度閘（降溫不出買入）有／無對照", "days_with_heat": len(ctx), "signals": len(known), "blocked": len(known) - len(kept),
            "days_all_blocked": len({s["t"] for s in known} - {s["t"] for s in kept}),
            "blocked_result": cells([s for s in known if not heat_allows(s, ctx)]),
            "without_gate": cells(known), "with_gate": cells(kept),
            "with_minus_without": {str(h): paired_difference(kept, known, h) for h in HORIZONS},
            "verdict": "descriptive", "verdict_text": "只描述，不裁定"}


def h8_beta(themes, ctx):
    known = [s for s in themes if s["day"] in ctx]
    plain = [s for s in known if heat_allows(s, ctx)]
    out = {}
    for th in BETA_THRESHOLDS:
        days = beta_mode_days(ctx, th)
        kept = [s for s in known if heat_allows(s, ctx, days)]
        out[f"{th:.2f}"] = {"beta_days": len(days), "released_signals": len(kept) - len(plain), "result": cells(kept),
                            "released_result": cells([s for s in kept if not heat_allows(s, ctx)]),
                            "minus_heat_gate_only": {str(h): paired_difference(kept, plain, h) for h in HORIZONS}}
    return {"question": "β 門檻 0.70／0.75／0.80、豁免差距 0.2（熱度閘＋β 降級，對照只有熱度閘）", "thresholds": out,
            "verdict": "descriptive", "verdict_text": "只描述，不裁定"}


def h9_wilder(ocean, book):
    flipped, kept, unknown, sma_match, sma_n = [], [], 0, 0, 0
    for s in ocean:
        ceil, t = s["card"]["rsi_ceiling"], s["t"]
        w = wilder_rsi14(book.closes_until(s["sid"], t)) if s["sid"] in book.data and t >= 0 else None
        if w is None or not isinstance(ceil, (int, float)):
            unknown += 1
            continue
        if isinstance(s["card"]["rsi14"], (int, float)):
            sma_n += 1
            sma_match += abs(_calc_rsi14(pd.Series(book.closes_until(s["sid"], t)[-15:])) - s["card"]["rsi14"]) <= 1.0
        (flipped if w >= ceil else kept).append(s)
    n = len(flipped) + len(kept)
    return {"question": "RSI 改 Wilder 會把哪些 A2 通過者翻成攔截（單向）", "compared": n, "unknown": unknown, "flipped": len(flipped),
            "flipped_rate": _r(len(flipped) / n, 4) if n else None,
            "sma_rsi_matches_card_rate": _r(sma_match / sma_n, 4) if sma_n else None,
            "flipped_result": cells(flipped), "kept_result": cells(kept),
            "kept_minus_all": {str(h): paired_difference(kept, flipped + kept, h) for h in HORIZONS},
            "verdict": "descriptive", "verdict_text": "只描述，不裁定"}


def h10_plan_h():
    return {"question": "PLAN H 低分快取的誤跳過比例", "verdict": "no_data",
            "verdict_text": "【資料不足】stock_result_cache.json 沒有歷史；依 J3 移出 V9.9，另行逐日記錄"}


# ───────────────────────── 主流程 ─────────────────────────

def stop_target_summary(signals, book):
    out = {}
    for h in HORIZONS:
        ex, how = defaultdict(list), Counter()
        for s in signals:
            c = s["card"]
            _, x, why = stop_target_return(book, s["sid"], s["t"], h, c["stop_loss"], c["target_price"], c["close"])
            how[why] += 1
            if x is not None:
                ex[s["t"]].append(x)
        out[str(h)] = {**describe_series({t: sum(v) / len(v) for t, v in ex.items()}, h), "outcomes": dict(how)}
    return out


def corporate_action_review(signals, prices, book):
    """沿用 data_audit 的公司行動掃描。回傳 (人工核對清單, 高優先影響的 (日, 代碼))。"""
    df = prices.copy()
    df["d"] = df["date"].map(lambda x: x if isinstance(x, str) else x.strftime("%Y-%m-%d"))
    want = {s["sid"] for s in signals}
    series = defaultdict(list)
    for r in df[df["stock_id"].isin(want)].sort_values(["stock_id", "d"]).itertuples(index=False):
        series[r.stock_id].append((r.d, r.open, r.close, r.volume))
    names = {s["sid"]: s["card"].get("stock_name") for s in signals}
    keys = [(s["day"], s["sid"]) for s in signals if s["sid"] in series]
    rep = A.audit_corporate_actions(series, keys, book.calendar, names, HORIZONS)
    high = set()
    for m in rep["manual_review"]:
        if m["priority"] != "high" or not m.get("date"):
            continue
        for day, sid in keys:
            t = book.signal_pos(day)
            if sid == m["stock_id"] and day <= m["date"] <= book.calendar[min(t + max(HORIZONS), len(book.calendar) - 1)]:
                high.add((day, sid))
    return rep["manual_review"], high


def run_backtest(rows, prices, reports, since="2026-07-07", until=OUT_OF_SAMPLE_END, input_kind="real", stats=None, commit_times=None):
    """
    rows：replay_loader 的全歷史列（含 since 以前，供判斷猛虎晉升是否為延續）。
    reports：{訊號日: 戰報 dict}，供題材熱度與相關（卡片 closes_21d 不在 rows 內）。
    commit_times：{commit: 時間}，檢查戰報是否晚於 T+1 開盤才產生；不給就不檢查。
    input_kind：real／synthetic，原樣寫進報告，避免合成結果被當成真實結論。
    """
    book = PriceBook(prices)
    signals, halted = build_signals(rows, book, since, until)
    attach_returns(signals, book)
    attach_returns(halted, book)
    ocean = [s for s in signals if L.OCEAN in s["pools"]]
    themes = attach_returns(theme_buys(rows, book, since, until), book)
    ctx = theme_context({d: r for d, r in reports.items() if d >= since and (not until or d <= until)})
    strata, cuts = build_strata(signals)
    manual, high = corporate_action_review(signals, prices, book)
    halted_keys = {(s["day"], s["sid"]) for s in halted}
    paused = [s for s in halted if s["excluded"] == "halt"]
    late = late_commit_days(signals, book, commit_times) if commit_times else None
    no_time = len({s["day"] for s in signals if s["card"]["commit"] not in commit_times}) if commit_times else None
    locked = [s for s in ocean if s["ex"][5] is not None and book.locked_limit_up(s["sid"], s["t"])]
    locked_ids = {id(s) for s in locked}
    days = sorted({r["signal_date"] for r in rows if r["signal_date"] >= since and (not until or r["signal_date"] <= until)})

    main_h = [s for s in signals if s["why"][MAIN_H] != "immature"]
    missing_rate = sum(s["why"][MAIN_H] != "ok" for s in main_h) / len(main_h) if main_h else None
    drop = [s for s in ocean if SHARP_DROP[0] <= s["day"] <= SHARP_DROP[1]]
    hypotheses = {
        "H1": h1_ocean(ocean, book), "H2": h2_bear(ocean, book), "H3": h3_tiger(rows, book, since, until, halted_keys), "H4": h4_fixed(signals),
        "H5": h5_liquidity(ocean, book), "H6": h6_volratio(signals, themes), "H7": h7_heat(themes, ctx), "H8": h8_beta(themes, ctx),
        "H9": h9_wilder(ocean, book), "H10": h10_plan_h(),
    }
    caveats = [
        "20 日持有的不重疊段很少，20 日結果只描述；主推論為 5／10 日",
        "被閘門擋下的股票沒有留下卡片：H5、H6、H9 只能對已通過者做減法",
        "報酬未扣成本：來回手續費與證交稅約 0.585%（牌告費率），平均超額要大於它才算扣成本後為正",
        "個股報酬含息、^TWII 不含息：除息旺季（約 7～9 月）對 ^TWII 的超額會偏高，請對照以 0050（含息）為基準的列",
        "現行週回測 backtest_generator.py 是拿目前成員回顧持股（有存活者偏誤）；本報告逐日用當時戰報的買入訊號計算，兩者數字不能直接相比",
        "多頭多在前段、空頭多在後段，H2 的多空差同時混有時間、引擎版本與個股 β 的影響",
        "強勢評分五分位的切點取自全樣本，只能描述，不能直接當選股門檻",
        "樣本內外以訊號日切分，10 月底訊號的持有期會跨入 11 月",
        "持有期重疊使區間偏窄。自造「真實效果為 0」的 10 日持有資料：95% 區間誤判約 16～18%（98 日）、22～31%（連續 45～37 日），"
        "99% 區間誤判約 9%、14～23%；日曆時間檢定在每日超額沒有自相關時約為名目值，自相關 0.1／0.2 時 1% 會變成約 2%／3%",
        "「不可據以改規則」只代表現有資料無法確認，不代表沒有效果。以日曆時間 99% 檢定（98 日、空頭 37～45 日，且每日超額無自相關、多空波動相同、"
        "多頭真實超額為 0），H1 約需 1.1 個、H2 約需 2 個「每日平均後投組的 10 日超額標準差」（不是個股的），才有八成機會測出",
        "戰報產生時間取自 git author date；rebase 或 amend 後可能仍是舊時間",
    ]
    immature = len({s["day"] for s in ocean if s["why"][MAIN_H] == "immature"})
    if immature:
        caveats.append(f"股價只到 {book.calendar[-1]}：汪洋有 {immature} 個訊號日的 10 日報酬未滿，未計入")
    if no_time:
        caveats.append(f"有 {no_time} 個訊號日查不到戰報產生時間，未檢查是否晚於 T+1 開盤")
    for k, x, y in (("H1", hypotheses["H1"]["result"][str(MAIN_H)]["mean_excess"], hypotheses["H1"]["calendar_time"]["mean_x_h"]),
                    ("H2 空頭層", hypotheses["H2"]["by_regime"]["空頭"][str(MAIN_H)]["mean_excess"], hypotheses["H2"]["calendar_time"]["bear"]["mean_x_h"])):
        if x and y and x * y < 0:
            caveats.append(f"{k}：10 日平均超額與日曆時間投組不同號，兩者權重不同，方向不可靠")
    if hypotheses["H2"]["excluding_sharp_drop"]["bear"]["insufficient"]:
        caveats.append("H2 排除急跌段後空頭日數不足 30，無法排除結論主要來自單一急跌事件")
    if late:
        caveats.append(f"有 {len(late)} 個訊號日採用的戰報晚於 T+1 開盤才產生，當時未必看得到（見 late_commits）")
    if input_kind != "real":
        caveats.insert(0, "⚠️ 合成資料，只驗證程式，不是回測結論")
    if missing_rate is not None and missing_rate >= A.MISSING_RATE_LIMIT:
        caveats.append(f"缺價率 {missing_rate:.1%} ≥ 5%")
    for k, v in hypotheses.items():
        if v["verdict"] == "insufficient":
            caveats.append(f"{k} 樣本不足")
        if v["verdict"] == "undefined":
            caveats.append(f"{k} 缺 0050 對照，須人工判斷")
    return {
        "generated_at": datetime.now().isoformat(timespec="seconds"), "spec": SPEC, "input_kind": input_kind,
        "engine_range": sorted({engine_version(d) for d in days}, key=[n for n, _ in ENGINE_VERSIONS].index),
        "since": since, "until": until, "first_day": days[0] if days else None, "last_day": days[-1] if days else None,
        "sample_days": len(days), "signal_count": len(signals),
        "price_calendar": [book.calendar[0], book.calendar[-1]], "late_commits": late, "commit_time_unknown_days": no_time,
        "locked_limit_up": [[s["day"], s["sid"]] for s in locked],
        "bench_mean_open_gap": {b: _r(book.open_gap(b)) for b in (BENCH_MAIN, BENCH_ALT)}, "off_calendar_rows_dropped": book.off_calendar_rows,
        "entry_rule": "T+1 open", "exit_rule": "T+h close", "benchmarks": [BENCH_MAIN, BENCH_ALT],
        "inference": {"main_horizon": MAIN_H, "nw_lag": "h-1（交易日距離）", "bootstrap": {"n": BOOT_N, "seed": BOOT_SEED, "block": "h"},
                      "min_days": MIN_DAYS},
        "definitions": DEFINITIONS, "approved_rules": list(APPROVED_RULES),
        "overall": cells(signals), "strata": strata, "strength_score_cuts": cuts,
        "stop_target": stop_target_summary(ocean, book),
        "display_only_controls": {p: cells([s for s in themes if s["home"] == p]) for p in sorted(L.DISPLAY_ONLY_POOLS)},
        "sharp_drop": {"range": list(SHARP_DROP), "ocean": cells(drop)},
        "sensitivity": {
            "ocean_entry_T_close": {str(h): describe_series(daily(ocean, h, "ex_close"), h) for h in HORIZONS},
            "ocean_vs_0050": {str(h): describe_series(daily(ocean, h, "ex_alt"), h) for h in HORIZONS},
            "ocean_excluding_locked_limit_up": cells([s for s in ocean if id(s) not in locked_ids]),
            "ocean_excluding_late_commits": cells([s for s in ocean if s["day"] not in late]) if late else None,
            "ocean_primary_only": cells([s for s in ocean if s["primary"] == L.OCEAN]),
            "ocean_including_halted": cells(ocean + [s for s in paused if L.OCEAN in s["pools"]]),
            "ocean_excluding_high_priority_review": cells([s for s in ocean if (s["day"], s["sid"]) not in high]),
            "ocean_excluding_sharp_drop": {str(h): cell([s for s in ocean if not touches_sharp_drop(book, s["t"], h)], h) for h in HORIZONS},
        },
        "halted_excluded": [[s["day"], s["sid"]] for s in paused],
        "price_date_ahead_excluded": [[s["day"], s["sid"]] for s in halted if s["excluded"] == "price_date_ahead"],
        "missing_rate": _r(missing_rate, 4), "manual_review": manual, "caveats": caveats,
        "hypotheses": hypotheses, "loader_stats": stats,
    }


def _pct(x):
    return "—" if x is None else f"{x:+.2%}"


def _line(c):
    ci = c.get("ci95")
    mean = c.get("mean_excess", c.get("mean"))
    return (f"{_pct(mean)}（{c['n_days']} 日" + (f"，95% CI {_pct(ci[0])}～{_pct(ci[1])}，t {c['nw_t']}" if ci else "，樣本不足不檢定") + "）")


def _calendar(c):
    ci = c["ci99"]
    rho = "／".join("—" if r is None else f"{r:+.2f}" for r in c["autocorr1"])
    return _pct(c["mean_x_h"]) + (f"（99% CI {_pct(ci[0])}～{_pct(ci[1])}，自相關 {rho}）" if ci else "（不檢定）")


def render_markdown(rep):
    H, h = rep["hypotheses"], str(MAIN_H)
    ev = {
        "H1": lambda x: "10 日 " + _line(x["result"][h]) + f"；0050 對照 {_pct(x['result'][h]['mean_excess_0050'])}",
        "H2": lambda x: f"空頭 {_line(x['by_regime']['空頭'][h])}；空頭減多頭 {_pct(x['bear_minus_bull'][h]['diff'])}，t {x['bear_minus_bull'][h]['nw_t']}；"
                         f"持有期不碰急跌段：空頭 {_line(x['excluding_sharp_drop']['bear'])}、差 {_pct(x['excluding_sharp_drop']['bear_minus_bull']['diff'])}",
        "H3": lambda x: f"晉升 {x['events']} 次；第 1～5 日合併 {_line(x['held_day_1_to_5'][h])}",
        "H4": lambda x: "；".join(f"{k} {_line(v[h])}" for k, v in x["by_pool"].items()) or "無訊號",
        "H5": lambda x: "；".join(f"{k} 張：樣本內 {_pct(v['in_sample']['minus_all']['mean'])}、樣本外 {_pct(v['out_of_sample']['minus_all']['mean'])}" for k, v in x["floors"].items()),
        "H6": lambda x: "；".join(f"{k} 過 {_line(v['pass'][h])}、未過 {_line(v['fail'][h])}" for k, v in x["gates"].items()),
        "H7": lambda x: f"擋下 {x['blocked']}／{x['signals']} 筆；被擋者 {_line(x['blocked_result'][h])}；整日全擋 {x['days_all_blocked']} 日；有閘減無閘 {_pct(x['with_minus_without'][h]['mean'])}（不含全擋日）",
        "H8": lambda x: "；".join(f"{k}：β 日 {v['beta_days']}、放回 {v['released_signals']} 筆 {_line(v['released_result'][h])}" for k, v in x["thresholds"].items()),
        "H9": lambda x: f"翻成攔截 {x['flipped']}／{x['compared']} 筆；被翻者 {_line(x['flipped_result'][h])}",
        "H10": lambda x: "—",
    }
    def change(v):
        c = v.get("rule_change_checks")
        return "—" if not c else ("可" if v["supports_rule_change"] else "不可") + f"（區間{'過' if c['interval99'] else '未過'}、日曆時間{'過' if c['calendar99'] else '未過'}）"
    out = ["# V9.9 歷史訊號回測報告（判讀草稿）", "",
           "> 由 `aftersales/signal_backtest.py` 自動產生。結論欄是規則套用結果，最終裁定由 JW 填寫。", ""]
    if rep["input_kind"] != "real":
        out += ["**⚠️ 本份使用合成資料，只驗證程式，不是回測結論。**", ""]
    out += [f"- 樣本：{rep['first_day']}～{rep['last_day']}，{rep['sample_days']} 個訊號日、{rep['signal_count']:,} 筆訊號",
            f"- 進場 T+1 開盤、出場 T+h 收盤；基準 {'、'.join(rep['benchmarks'])}；缺價率 " + ("—" if rep["missing_rate"] is None else f"{rep['missing_rate']:.1%}"), "",
            "| # | 問題 | 規則結論 | 可否據以改規則（兩道 99% 都要過） | 證據（10 日） | JW 裁定 |", "|---|---|---|---|---|---|"]
    out += [f"| {k} | {v['question']} | {v['verdict_text']} | {change(v)} | {ev[k](v)} | |" for k, v in H.items()]
    out += ["", f"日曆時間檢定（10 日合計，vs ^TWII）：H1 {_calendar(H['H1']['calendar_time'])}；H2 空頭 {_calendar(H['H2']['calendar_time']['bear'])}、"
                f"空頭減多頭 {_calendar(H['H2']['calendar_time']['bear_minus_bull'])}"]
    out += ["", "## 猛虎：晉升後第 N 日進場（持有 10 日）", "", "| N | 日平均超額 | 減當日進場 |", "|---|---|---|"]
    out += [f"| {n} | {_line(v[h]['excess'])} | {_line(v[h]['minus_day0']) if v[h]['minus_day0'] else '—'} |" for n, v in H["H3"]["after_n_days"].items()]
    sens, day5 = rep["sensitivity"], H["H1"]["result"]["5"]
    extra = [("主結果（10 日）", H["H1"]["result"][h]), ("持有 5 日", day5), ("停損停利先觸及者出場", rep["stop_target"][h]),
             ("改以 0050（含息）為基準", sens["ocean_vs_0050"][h]), (f"排除 T+1 鎖漲停買不到的 {len(rep['locked_limit_up'])} 筆", sens["ocean_excluding_locked_limit_up"][h]),
             ("改以 T 收盤進場", sens["ocean_entry_T_close"][h]), ("只算主身分為汪洋者", sens["ocean_primary_only"][h]),
             (f"加回被停牌規則剔除的 {len(rep['halted_excluded'])} 筆（全部池）", sens["ocean_including_halted"][h]),
             ("排除高優先人工核對者", sens["ocean_excluding_high_priority_review"][h]),
             (f"只看急跌段 {'～'.join(rep['sharp_drop']['range'])}", rep["sharp_drop"]["ocean"][h]), ("排除持有期碰到急跌段者", sens["ocean_excluding_sharp_drop"][h])]
    out += ["", "## 汪洋買入：換個算法結論會不會變", "", "| 算法 | 日平均超額（vs ^TWII） |", "|---|---|"] + [f"| {k} | {_line(c)} |" for k, c in extra]
    if sens["ocean_excluding_late_commits"]:
        out += [f"| 排除戰報晚於 T+1 開盤產生的 {len(rep['late_commits'])} 日 | {_line(sens['ocean_excluding_late_commits'][h])} |"]
    out += ["", f"另剔除 price_date 晚於訊號日 {len(rep['price_date_ahead_excluded'])} 筆；平均開盤跳空 ^TWII {rep['bench_mean_open_gap'][BENCH_MAIN]:.2%}、0050 {rep['bench_mean_open_gap'][BENCH_ALT]:.2%}（差很多代表 ^TWII 開盤價沒反映跳空）"]
    out += ["", "## 警語", ""] + [f"- {c}" for c in rep["caveats"]]
    out += ["", "## 規劃書未寫明、程式先訂的定義（待複核）", ""] + [f"- **{k}**：{v}" for k, v in rep["definitions"].items()]
    out += ["", "## JW 已核定的補充規則（2026-12-23）", ""] + [f"- {g}" for g in rep["approved_rules"]]
    high = [m for m in rep["manual_review"] if m["priority"] == "high"]
    out += ["", f"## 人工核對（高優先 {len(high)} 筆）", ""] + [f"- {m['stock_id']} {m.get('stock_name') or ''} {m.get('date') or ''}：{m['note']}" for m in high]
    return "\n".join(out) + "\n"


def load_theme_reports(repo, rows, since):
    """含題材池的訊號日 → 讀回該日採用的戰報（每日一次 git show）。"""
    commits = {r["signal_date"]: r["commit"] for r in rows if r["pool_norm"] == L.THEME_WATCH_POOL_KEY and r["signal_date"] >= since}
    out = {d: L.load_report_at(repo, c) for d, c in sorted(commits.items())}
    return {d: r for d, r in out.items() if isinstance(r, dict)}


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="V9.9 歷史訊號回測（離線；不下載股價）")
    ap.add_argument("--repo", default=_ROOT)
    ap.add_argument("--since", default="2026-07-07")
    ap.add_argument("--until", default=OUT_OF_SAMPLE_END, help="預設為規劃書預先登記的主樣本截止日")
    ap.add_argument("--prices", default=None, help="價格快取 parquet；預設 aftersales/.cache/prices.parquet")
    ap.add_argument("--out", default=REPORT_JSON)
    ap.add_argument("--markdown", default=None, help="另寫判讀草稿到此路徑")
    ap.add_argument("--synthetic", action="store_true", help="輸入為合成資料；報告會標示不是結論")
    ap.add_argument("--no-write", action="store_true")
    a = ap.parse_args(argv)
    from aftersales.price_cache import PRICES_FILE
    path = a.prices or PRICES_FILE
    if not os.path.isfile(path):
        print(f"❌ 找不到價格快取：{path}\n   請先執行 aftersales/price_cache.py（會連網下載）；本程式不會自動下載。")
        return 2
    rows, stats = L.load_replay(a.repo)
    if not any(r["signal_date"] >= a.since for r in rows):
        print(f"❌ {a.since} 之後沒有任何訊號日")
        return 2
    try:
        rep = run_backtest(rows, pd.read_parquet(path), load_theme_reports(a.repo, rows, a.since), a.since, a.until,
                           "synthetic" if a.synthetic else "real", stats, dict(L.list_report_commits(a.repo)))
    except ValueError as e:
        print(f"❌ 無法計算，未產出報告：{e}")
        return 2
    text = render_markdown(rep)
    if not a.no_write:
        with open(a.out, "w", encoding="utf-8", newline="\n") as f:
            json.dump(rep, f, ensure_ascii=False, indent=1, allow_nan=False)
        if a.markdown:
            with open(a.markdown, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
