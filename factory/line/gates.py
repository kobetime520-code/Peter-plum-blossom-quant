"""factory/line/gates.py — 汪洋大魚 A1／A2 雙閘門

V9.8 factory/ 零行為重構（2026-12-11，V10 藍圖 02_Right §2.4）：函式本體自 radar.py（1dc2044）逐字搬入，
判斷條件一字未改；radar.py 以同名再匯出，既有 `radar.xxx` 呼叫與排程指令不變。
"""


def _passes_ocean_gates(s_data: dict, rsi_ceiling) -> tuple:
    """
    🆕 V9.0 汪洋大魚入池雙閘門（2026-08-01 稽核 D3 由 main() 原地抽出，判斷條件未變）。

    A1 籌碼方向閘門：合計淨買超 > 0 之外，至少一主力（外資或投信）同向買超，
                     剔除「假合計正」（自營商撐起的合計正值）。
    A2 追高防護    ：RSI 達環境上限（多頭 80／中性 75／空頭 70）即剔除，避免買在波段高點。

    回傳 (通過與否, 攔截原因)；原因為 "chip"／"rsi"，通過時為空字串。
    """
    if not (s_data['foreign_buy'] > 0 or s_data['trust_buy'] > 0):
        return False, "chip"
    if s_data['rsi14'] >= rsi_ceiling:
        return False, "rsi"
    return True, ""
