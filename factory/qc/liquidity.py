"""factory/qc/liquidity.py — B2 流動性（2027Q1 L3，right_tech_spec.md §3.3）

資料來源 valid_dfs（yfinance 日線，Volume 單位為「股」，1 張＝1000 股）；零 API、純函式。
成交值＝逐日 Close × Volume（股）後取平均，不是 平均收盤 × 平均量。
門檻（LIQ_MIN_LOTS／LIQ_MIN_VALUE_NTD／LIQ_WINDOW）由呼叫端注入。
"""
SHARES_PER_LOT = 1000


def liquidity_stats(df_price, window: int = 20) -> dict:
    """{'avg_vol_lots': 近 window 列均量（張）, 'avg_value_ntd': 近 window 列逐日 Close×Volume 均值（元）, 'n': 實際列數}。
    取 Close／Volume 皆非空的最後 window 列；不足 window 列則 n < window（由 passes_liquidity 判 short）。"""
    empty = {"avg_vol_lots": 0.0, "avg_value_ntd": 0.0, "n": 0}
    try:
        if df_price is None or len(df_price) == 0:
            return empty
        d = df_price.dropna(subset=["Close", "Volume"]).tail(window)
        n = len(d)
        if n == 0:
            return empty
        vol = d["Volume"].astype(float)
        value = (d["Close"].astype(float) * vol)
        return {
            "avg_vol_lots": float(vol.mean()) / SHARES_PER_LOT,
            "avg_value_ntd": float(value.mean()),
            "n": int(n),
        }
    except (KeyError, TypeError, ValueError):
        return empty


def passes_liquidity(stats: dict, min_lots: float, min_value_ntd: float, window: int = 20) -> tuple:
    """回傳 (通過, 原因碼 'ok'|'lots'|'value'|'short')。判定順序 short → lots → value；門檻「等於」視為通過。"""
    if not stats or stats.get("n", 0) < window:
        return False, "short"
    if stats["avg_vol_lots"] < min_lots:
        return False, "lots"
    if stats["avg_value_ntd"] < min_value_ntd:
        return False, "value"
    return True, "ok"
