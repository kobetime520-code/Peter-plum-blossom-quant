"""factory/line/display_pools.py — 題材觀察池／被動卡娃（display-only）輔助

名單正本 THEME_WATCH 仍在 radar.py，由呼叫端以 theme_watch 傳入（唯一改動：全域名稱 → 參數）

V9.8 factory/ 零行為重構（2026-12-11，V10 藍圖 02_Right §2.4）：函式本體自 radar.py（1dc2044）逐字搬入，
判斷條件一字未改；radar.py 以同名再匯出，既有 `radar.xxx` 呼叫與排程指令不變。
"""

import pandas as pd

from factory.warehouse.finmind_client import normalize_finmind_price_df


def _theme_watch_sids(theme_watch: dict) -> list:
    """V9.7：THEME_WATCH 全部代碼（去重、保留首次出現順序）。"""
    seen = []
    for cfg in theme_watch.values():
        for sids in cfg["groups"].values():
            for sid in sids:
                if sid not in seen:
                    seen.append(sid)
    return seen


def _recent_closes(df_prices, n: int = 21) -> list:
    """V9.7：近 n 日收盤（供 Grace 算題材連動）；資料不足或格式異常回傳空清單，不中斷主流程。"""
    try:
        if df_prices is None or df_prices.empty:
            return []
        if 'Close' not in df_prices.columns:
            df_prices = normalize_finmind_price_df(df_prices)
        closes = pd.to_numeric(df_prices['Close'], errors='coerce').dropna().tail(n)
        return [round(float(x), 2) for x in closes]
    except Exception:
        return []
