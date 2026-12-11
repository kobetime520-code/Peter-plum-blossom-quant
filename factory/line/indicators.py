"""factory/line/indicators.py — 技術指標（RSI14／ATR14／MA5 突破日／3-5-8 趨勢品質）

V9.8 factory/ 零行為重構（2026-12-11，V10 藍圖 02_Right §2.4）：函式本體自 radar.py（1dc2044）逐字搬入，
判斷條件一字未改；radar.py 以同名再匯出，既有 `radar.xxx` 呼叫與排程指令不變。
"""

import pandas as pd


def _calc_rsi14(prices: pd.Series) -> float:
    if len(prices) < 15:
        return 50.0
    delta = prices.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.rolling(window=14).mean().iloc[-1]
    avg_loss = loss.rolling(window=14).mean().iloc[-1]
    if avg_loss == 0:
        return 100.0
    return round(100 - (100 / (1 + avg_gain / avg_loss)), 1)


def _calc_atr14(df: pd.DataFrame):
    """V8.9 任務2：計算 ATR14（波動度停損用），零 API 消耗。
    回傳 (atr14: float, mode: str)
      - mode="ATR"          ：有 High/Low，標準 True Range
      - mode="VOL_FALLBACK" ：缺 High/Low（FinMind 後備），改用 |收盤變動| 近似
      - mode="N/A"          ：資料不足（< 15 筆）
    平滑法採 rolling(14).mean()，與 _calc_rsi14 風格一致。
    """
    try:
        if df is None or len(df) < 15:
            return 0.0, "N/A"

        has_hl = ("High" in df.columns) and ("Low" in df.columns)
        close = df["Close"].astype(float)
        prev_close = close.shift(1)

        if has_hl:
            high = df["High"].astype(float)
            low = df["Low"].astype(float)
            tr = pd.concat([
                (high - low).abs(),
                (high - prev_close).abs(),
                (low - prev_close).abs(),
            ], axis=1).max(axis=1)
            mode = "ATR"
        else:
            # 後備：缺 High/Low 時以收盤對收盤變動近似真實波幅
            tr = (close - prev_close).abs()
            mode = "VOL_FALLBACK"

        atr = tr.rolling(window=14).mean().iloc[-1]
        if pd.isna(atr) or atr <= 0:
            return 0.0, "N/A"
        return round(float(atr), 2), mode
    except Exception:
        return 0.0, "N/A"


def _calc_ma5_breakout(df_prices: pd.DataFrame) -> dict:
    """V8.7 Joe：計算 MA5 突破 MA30 後第幾天（用現有 60 日 yfinance K 線，零 API）"""
    try:
        if len(df_prices) < 30:
            return {"ma5_breakout_day": 0, "breakout_label": "", "ma5_above_ma10_days": 0}

        closes = df_prices['Close']
        ma5_series  = closes.rolling(window=5).mean()
        ma10_series = closes.rolling(window=10).mean()
        ma30_series = closes.rolling(window=30).mean()

        breakout_day = 0
        for i in range(1, min(len(df_prices), 30)):
            ma5_now   = ma5_series.iloc[-i]
            ma30_now  = ma30_series.iloc[-i]
            if pd.isna(ma5_now) or pd.isna(ma30_now):
                continue
            if ma5_now > ma30_now:
                breakout_day += 1
            else:
                break

        ma5_above_ma10_days = 0
        for i in range(1, min(len(df_prices), 30)):
            ma5_val  = ma5_series.iloc[-i]
            ma10_val = ma10_series.iloc[-i]
            if pd.isna(ma5_val) or pd.isna(ma10_val):
                continue
            if ma5_val > ma10_val:
                ma5_above_ma10_days += 1
            else:
                break

        if breakout_day == 0:
            breakout_label = ""
        elif breakout_day == 1:
            breakout_label = "🔥 第一日強勢突破"
        elif breakout_day <= 3:
            breakout_label = f"⚡ 突破確認中（第 {breakout_day} 日）"
        elif breakout_day <= 7:
            breakout_label = f"✅ 突破穩固（第 {breakout_day} 日）"
        else:
            breakout_label = f"📈 趨勢延伸（第 {breakout_day} 日）"

        return {
            "ma5_breakout_day":    breakout_day,
            "breakout_label":      breakout_label,
            "ma5_above_ma10_days": ma5_above_ma10_days,
        }
    except Exception:
        return {"ma5_breakout_day": 0, "breakout_label": "", "ma5_above_ma10_days": 0}


def _calc_trend_quality(df: pd.DataFrame) -> dict:
    """
    V8.8 PLAN G-v2：3/5/8 趨勢品質法則
    輸入: 60 日 OHLCV DataFrame (yfinance，含 Close / Low 欄位)
    輸出: trend_quality dict
    零 API 消耗（純 yfinance 本地計算）
    """
    # V8.9 任務2：缺 Low 欄位（FinMind 後備路徑）時容錯回傳 N/A，
    # 避免拋例外導致整張卡走「計算異常」分支（讓 ATR VOL_FALLBACK 得以生效）
    if 'Low' not in df.columns or 'Close' not in df.columns:
        return {
            "trend_quality": "N/A",
            "above_ma5_streak": 0,
            "low_guard_today": False,
            "bottom_rising": False,
            "node_3": False, "node_5": False, "node_8": False,
        }

    closes = df['Close'].values
    lows   = df['Low'].values
    n = len(closes)

    if n < 9:
        return {
            "trend_quality": "N/A",
            "above_ma5_streak": 0,
            "low_guard_today": False,
            "bottom_rising": False,
            "node_3": False, "node_5": False, "node_8": False,
        }

    ma5_arr = pd.Series(closes).rolling(window=5).mean().values

    above_ma5_streak = 0
    for i in range(n - 1, max(n - 10, -1), -1):
        if pd.isna(ma5_arr[i]):
            break
        if closes[i] >= ma5_arr[i]:
            above_ma5_streak += 1
        else:
            break

    low_guard_today = bool(lows[-1] >= lows[-2] * 0.995)

    bottom_rising = bool(
        lows[-1] >= lows[-2] * 0.995 and
        lows[-2] >= lows[-3] * 0.995
    )

    node_3 = above_ma5_streak >= 3
    node_5 = above_ma5_streak >= 5
    node_8 = above_ma5_streak >= 8

    if above_ma5_streak >= 8 and bottom_rising and low_guard_today:
        trend_quality = "STRONG"
    elif above_ma5_streak >= 5 and bottom_rising:
        trend_quality = "HEALTHY"
    elif above_ma5_streak >= 3 and low_guard_today:
        trend_quality = "WATCH"
    else:
        trend_quality = "WEAK"

    return {
        "trend_quality":    trend_quality,
        "above_ma5_streak": above_ma5_streak,
        "low_guard_today":  low_guard_today,
        "bottom_rising":    bottom_rising,
        "node_3":           node_3,
        "node_5":           node_5,
        "node_8":           node_8,
    }
