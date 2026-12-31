"""factory/line/theme_heat.py — 題材熱度與連動（2027Q1 L6，right_tech_spec.md §3.7）

前六個函式自 grace_theme_gen.py 逐字搬入（只去掉三個對外函式的前置底線），Grace 改由此匯入，單一正本。
純函式、零 I/O、零 API。
"""
MIN_LINK_POINTS = 10      # 相關係數至少需要的日報酬筆數
STATE_UP, STATE_FLAT, STATE_DOWN = "升溫", "盤整", "降溫"


def _ret(closes: list, n: int):
    """近 n 日報酬（%）；資料不足回傳 None。"""
    if len(closes) <= n or not closes[-1 - n]:
        return None
    return round((closes[-1] / closes[-1 - n] - 1) * 100, 2)


def _daily_returns(closes: list) -> list:
    return [closes[i] / closes[i - 1] - 1 for i in range(1, len(closes)) if closes[i - 1]]


def theme_index_returns(stocks: list, n_days: int = 20) -> list:
    """題材等權日報酬：取各股近 n_days 筆日報酬，依尾端對齊後逐日平均；不足 n_days 筆的個股不納入。"""
    series = []
    for s in stocks:
        closes = [c for c in (s.get("closes_21d") or []) if isinstance(c, (int, float))]
        r = _daily_returns(closes)
        if len(r) >= n_days:
            series.append(r[-n_days:])
    if not series:
        return []
    return [sum(col) / len(col) for col in zip(*series)]


def _pearson(a: list, b: list):
    n = min(len(a), len(b))
    if n < MIN_LINK_POINTS:
        return None
    a, b = a[-n:], b[-n:]
    ma, mb = sum(a) / n, sum(b) / n
    va = sum((x - ma) ** 2 for x in a)
    vb = sum((y - mb) ** 2 for y in b)
    if va == 0 or vb == 0:
        return None
    cov = sum((x - ma) * (y - mb) for x, y in zip(a, b))
    return round(cov / (va * vb) ** 0.5, 3)


def theme_heat(stocks: list) -> dict:
    """
    題材熱度。廣度＝收盤 ≥ MA5 的比例；ret_5d＝成分股近 5 日報酬平均。
      升溫：廣度 ≥ 60% 且 ret_5d > 0
      降溫：廣度 ≤ 30% 且 ret_5d < 0
      其餘：盤整（含資料不足）
    heat（0～100 參考分）＝廣度 50% ＋ 平均評分 30% ＋ 5 日報酬（±10% 截斷）20%
    """
    valid = [s for s in stocks
             if isinstance(s.get("close"), (int, float)) and isinstance(s.get("ma5"), (int, float))]
    total = len(stocks)
    if not valid:
        return {"status": "盤整", "heat": 0, "breadth": 0.0, "buy_n": 0, "total": total,
                "avg_score": 0, "ret_5d": None, "ret_20d": None}
    above = sum(1 for s in valid if s["ma5"] > 0 and s["close"] >= s["ma5"])
    breadth = above / len(valid)
    avg_score = sum(s.get("strength_score", 0) for s in valid) / len(valid)
    r5 = [x for x in (_ret(s.get("closes_21d") or [], 5) for s in valid) if x is not None]
    r20 = [x for x in (_ret(s.get("closes_21d") or [], 20) for s in valid) if x is not None]
    ret_5d = round(sum(r5) / len(r5), 2) if r5 else None
    ret_20d = round(sum(r20) / len(r20), 2) if r20 else None
    if ret_5d is not None and breadth >= 0.6 and ret_5d > 0:
        status = "升溫"
    elif ret_5d is not None and breadth <= 0.3 and ret_5d < 0:
        status = "降溫"
    else:
        status = "盤整"
    r5c = max(-10.0, min(10.0, ret_5d or 0.0))
    heat = round(breadth * 50 + avg_score * 0.3 + (r5c + 10) * 1.0)
    return {"status": status, "heat": max(0, min(100, heat)), "breadth": round(breadth, 3),
            "buy_n": sum(1 for s in valid if s.get("action") == "買入加碼"), "total": total,
            "avg_score": round(avg_score, 1), "ret_5d": ret_5d, "ret_20d": ret_20d}


def correlation_matrix(index_returns: dict) -> dict:
    """各題材等權日報酬的 Pearson 相關矩陣（尾端對齊；筆數不足 MIN_LINK_POINTS 的題材不列入）。"""
    names = [k for k, v in index_returns.items() if len(v) >= MIN_LINK_POINTS]
    if len(names) < 2:
        return {"names": names, "matrix": [[None] * len(names) for _ in names]}
    n = min(len(index_returns[k]) for k in names)
    aligned = {k: index_returns[k][-n:] for k in names}
    matrix = [[1.0 if a == b else _pearson(aligned[a], aligned[b]) for b in names] for a in names]
    return {"names": names, "matrix": matrix}


# ------------------------------------------------------------------ 2027Q1：radar 同輪計算
def mean_correlation(corr: dict, name: str = None):
    """name=None：全題材兩兩平均 ρ；否則為該題材與其他題材的平均 ρ。無資料回 None。"""
    names, m = corr["names"], corr["matrix"]
    if name is None:
        vals = [m[i][j] for i in range(len(names)) for j in range(i + 1, len(names)) if m[i][j] is not None]
    elif name in names:
        i = names.index(name)
        vals = [r for j, r in enumerate(m[i]) if j != i and r is not None]
    else:
        vals = []
    return round(sum(vals) / len(vals), 3) if vals else None


def heat_report(universe: dict) -> tuple:
    """universe＝戰報頂層 theme_watch。回傳 (theme_heat 欄位 {題材: {state, score, breadth, ret5, mean_corr}}, 全題材平均 ρ)。"""
    stocks = {k: (v or {}).get("stocks") or [] for k, v in universe.items()}
    corr = correlation_matrix({k: theme_index_returns(v) for k, v in stocks.items()})
    out = {}
    for name, cards in stocks.items():
        h = theme_heat(cards)
        out[name] = {"state": h["status"], "score": h["heat"], "breadth": h["breadth"], "ret5": h["ret_5d"],
                     "mean_corr": mean_correlation(corr, name)}
    return out, mean_correlation(corr)


def beta_mode(mean_corr, threshold: float, prev_state: dict, release_days: int = 3, today: str = "") -> tuple:
    """β 行情（04 藍圖 §2.5）：平均 ρ ≥ threshold 啟動；連續 release_days 日低於門檻才解除。
    mean_corr 為 None（資料不足）→ 沿用前一狀態、不計日。
    state["base"] 保留當日開始前的狀態，同一天重跑不會重複計日。回傳 (是否 β 模式, 新 state)。"""
    prev = prev_state if isinstance(prev_state, dict) else {}
    if today and prev.get("date") == today and isinstance(prev.get("base"), dict):
        prev = prev["base"]
    base = {"on": prev.get("on") is True, "below_days": int(prev.get("below_days") or 0)}
    on, below = base["on"], base["below_days"]
    if mean_corr is not None:
        if mean_corr >= threshold:
            on, below = True, 0
        elif on:
            below += 1
            if below >= release_days:
                on, below = False, 0
    return on, {"on": on, "below_days": below, "date": today, "base": base}


def beta_exempt_themes(heat: dict, mean_corr, gap: float) -> set:
    """獨立題材豁免：與其他題材的平均 ρ ≤ 全體平均 ρ − gap。"""
    if mean_corr is None:
        return set()
    return {k for k, v in heat.items() if v.get("mean_corr") is not None and v["mean_corr"] <= mean_corr - gap}
