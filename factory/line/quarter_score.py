"""factory/line/quarter_score.py — 季度精選四維度計分（2027Q1 L8／L9，right_tech_spec.md §3.4）

公式 Q1-1.0：JW 2026-12-25 核准。之後若要改公式，版本先加 draft- 前綴，建表程式會拒絕正式凍結。
公式、理由與未採用的方案見 lab_49 的 02_評分公式草案.md。

總分 100＝基本面 30＋題材 25＋技術 25＋籌碼 20。題材以外三項＝權重 × 候選名單內百分位。
  基本面：近 3 個月營收年增率平均；每檔都用同樣三個月（截至基準日已過申報期限者）
  題材　：題材熱度 ÷ 100；不在題材宇宙為 0
  技術　：60 交易日報酬減 ^TWII
  籌碼　：外資＋投信淨買張數 ÷ 20 日均量，不含自營商

缺值規則（P0-12）：缺資料回 None、不補 0；任一維度為 None 者總分為 None，不排名、不入選。
欄位缺漏、NaN、無限值、非數字一律視為缺資料；合法的淨買超 0 保留為 0。
純函式、零 I/O。輸入為 FinMind 原始列（list[dict]）與 yfinance 日線。
"""
import math
from datetime import date

WEIGHTS = {"fundamental": 30, "theme": 25, "technical": 25, "chip": 20}   # P7，首季不調參
DIMS = tuple(WEIGHTS)
SCORER_VERSION = "Q1-1.0"
REVENUE_DUE_DAY = 15      # 上月營收次月 10 日前申報，遇假日順延；15 日起才要求一定要有
# 外資＋投信，名稱須完全相同。外資自營商 Foreign_Dealer_Self 屬自營商，不計入
CHIP_BUYERS = frozenset({"Foreign_Investor", "Investment_Trust", "外資", "外陸資", "投信"})


def num(v):
    """有限數值 → float；缺漏、布林、非數字、NaN、無限值 → None。"""
    if v is None or isinstance(v, bool):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError, OverflowError):
        return None
    return x if math.isfinite(x) else None


def close_asof(df, day):
    """day（含）以前最後一筆收盤；無資料回 None。"""
    s = df["Close"].dropna()
    s = s[s.index <= day]
    return float(s.iloc[-1]) if len(s) else None


def relative_strength(df_stock, df_twii, window: int = 60):
    """個股減 ^TWII 的 window 交易日報酬（百分點）。以指數的日期為準，停牌缺日不會錯位。不足回 None。"""
    idx = df_twii["Close"].dropna()
    if len(idx) <= window:
        return None
    d0, d1 = idx.index[-1 - window], idx.index[-1]
    p0, p1, i0, i1 = map(num, (close_asof(df_stock, d0), close_asof(df_stock, d1), idx.iloc[-1 - window], idx.iloc[-1]))
    if not all(p and p > 0 for p in (p0, p1, i0, i1)):
        return None
    return ((p1 / p0) - (i1 / i0)) * 100


def revenue_month_due(base_date: str) -> int:
    """基準日應已公布的最新營收月份，以 年×12＋月−1 表示。"""
    d = date.fromisoformat(base_date)
    return d.year * 12 + d.month - 1 - (1 if d.day >= REVENUE_DUE_DAY else 2)


def raw_fundamental(revenue_rows, base_date: str):
    """近 3 個月營收年增率平均（%）。三個月固定為 revenue_month_due 起往前算，資料停在更早月份的
    不會拿舊月份充數；三個月或去年同月任一筆缺漏或不是有限數值 → None。"""
    rev, bad = {}, set()
    for r in revenue_rows or []:
        try:
            m = int(r["revenue_year"]) * 12 + int(r["revenue_month"]) - 1
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        rev[m] = num(r.get("revenue"))
        if rev[m] is None:
            bad.add(m)
    rev.update(dict.fromkeys(bad))                      # 同月有一筆壞值就整月不採用，不受資料順序影響
    last = revenue_month_due(base_date)
    pairs = [(rev.get(m), rev.get(m - 12)) for m in (last, last - 1, last - 2)]
    if any(a is None or not b or b <= 0 for a, b in pairs):
        return None
    return sum(a / b - 1 for a, b in pairs) / 3 * 100


def raw_chip(inst_rows, avg_lots):
    """外資＋投信淨買張數 ÷ 20 日均量。查無資料或任一筆買賣欄位無效 → None（與淨買超 0 分開）。"""
    sides = [(num(r.get("buy")), num(r.get("sell"))) for r in inst_rows or [] if r.get("name") in CHIP_BUYERS]
    lots = num(avg_lots)
    if not sides or not lots or lots < 0 or any(b is None or s is None for b, s in sides):
        return None
    return sum(b - s for b, s in sides) / 1000 / lots


def _quarter_eps(fin_rows):
    out = {}
    for r in fin_rows or []:
        if r.get("type") != "EPS":
            continue
        try:
            d = date.fromisoformat(str(r["date"])[:10])
        except (KeyError, ValueError):
            continue
        if num(r.get("value")) is not None:
            out[d.year * 4 + (d.month - 1) // 3] = num(r["value"])
    return out


def x5_flag(fin_rows):
    """X5：單季 EPS 連 2 季低於去年同季，且近 4 季合計 ≤ 0。不足連續 8 季 → None（不當成健康）。
    「衰退」以去年同季比較仍待 JW 核准；建表只標示，不剔除。"""
    eps = _quarter_eps(fin_rows)
    if not eps:
        return None
    q = max(eps)
    if any(q - i not in eps for i in range(8)):
        return None
    return all(eps[q - i] < eps[q - i - 4] for i in (0, 1)) and sum(eps[q - i] for i in range(4)) <= 0


def percentile_scores(raw: dict, weight: float) -> dict:
    """{代碼: 原值或 None} → {代碼: 分數或 None}。同值同分（取平均名次）；百分位＝平均名次 ÷ 有值檔數。"""
    raw = {sid: num(v) for sid, v in raw.items()}
    vals = sorted(v for v in raw.values() if v is not None)
    n = len(vals)
    out = {}
    for sid, v in raw.items():
        if v is None:
            out[sid] = None
            continue
        less = sum(1 for x in vals if x < v)
        same = sum(1 for x in vals if x == v)
        out[sid] = round(weight * (less + (same + 1) / 2) / n, 4)
    return out


def score_candidates(raws: dict) -> dict:
    """raws：{代碼: {fundamental, technical, chip（原值或 None）, theme（熱度 0–100；宇宙外 0；缺資料 None）}}。
    回傳 {代碼: {total, fundamental, theme, technical, chip, missing_dims}}。"""
    by_dim = {d: percentile_scores({s: r[d] for s, r in raws.items()}, WEIGHTS[d])
              for d in DIMS if d != "theme"}
    heat = {s: num(r["theme"]) for s, r in raws.items()}
    by_dim["theme"] = {s: round(WEIGHTS["theme"] * h / 100, 4) if h is not None and 0 <= h <= 100 else None
                       for s, h in heat.items()}
    out = {}
    for sid in raws:
        parts = {d: by_dim[d][sid] for d in DIMS}
        missing = [d for d in DIMS if parts[d] is None]
        out[sid] = {"total": None if missing else round(sum(parts.values()), 4), **parts, "missing_dims": missing}
    return out
