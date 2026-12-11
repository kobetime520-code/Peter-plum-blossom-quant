"""factory/line/scoring.py — 強勢評分三維度（技術 40／量能 25／籌碼 35）

V9.8 factory/ 零行為重構（2026-12-11，V10 藍圖 02_Right §2.4）：函式本體自 radar.py（1dc2044）逐字搬入，
判斷條件一字未改；radar.py 以同名再匯出，既有 `radar.xxx` 呼叫與排程指令不變。
"""


def _calc_technical_score(close, ma5, ma10, ma30, rsi14) -> int:
    score = 0
    if ma5 > ma10 and ma10 > ma30:
        score += 15
    elif ma5 > ma30:
        score += 8
    elif close > ma30:
        score += 3
    if 50 <= rsi14 <= 70:
        score += 15
    elif 40 <= rsi14 < 50:
        score += 8
    elif rsi14 > 70:
        score += 5
    elif 30 <= rsi14 < 40:
        score += 2
    gap = (close - ma5) / ma5 * 100 if ma5 > 0 else 0
    if gap >= 3:
        score += 10
    elif gap >= 1:
        score += 7
    elif gap >= 0:
        score += 4
    return min(score, 40)


def _calc_volume_score(vol_lots, vol_ratio) -> int:
    score = 0
    if vol_ratio >= 2.0:
        score += 15
    elif vol_ratio >= 1.5:
        score += 12
    elif vol_ratio >= 1.0:
        score += 8
    elif vol_ratio >= 0.7:
        score += 4
    if vol_lots >= 10000:
        score += 10
    elif vol_lots >= 5000:
        score += 8
    elif vol_lots >= 3000:
        score += 6
    elif vol_lots >= 2000:
        score += 4
    return min(score, 25)


def _calc_chip_score(inst_buy, foreign_buy, trust_buy) -> int:
    score = 0
    if foreign_buy > 0 and trust_buy > 0:
        score += 15
    elif trust_buy > 0:
        score += 10
    elif foreign_buy > 0:
        score += 7
    if inst_buy >= 5000:
        score += 20
    elif inst_buy >= 1000:
        score += 15
    elif inst_buy >= 500:
        score += 10
    elif inst_buy > 0:
        score += 5
    return min(score, 35)
