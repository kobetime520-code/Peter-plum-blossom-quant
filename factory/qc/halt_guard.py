"""factory/qc/halt_guard.py — 停牌／資料落後守門（V9.5）

V9.8 factory/ 零行為重構（2026-12-11，V10 藍圖 02_Right §2.4）：函式本體自 radar.py（1dc2044）逐字搬入，
判斷條件一字未改；radar.py 以同名再匯出，既有 `radar.xxx` 呼叫與排程指令不變。
"""


def _apply_trading_halt_guard(s_data: dict, latest_trade_date) -> dict:
    """
    V9.5 停牌／資料落後守門（2026-10-18，6173 信昌電現金減資停止買賣 10/7～10/16）。
    Yahoo 對停牌股補「收盤凍結、量 0」的列，5 日後 MA5 = 收盤，close ≥ MA5 恆成立，
    再加上 30 日法人買超 > 0 就產生假「買入加碼」。
    當日量 0，或 price_date 落後全市場最新交易日 → 強制「靜候觀察」並加註；
    評分、停損等其餘欄位一律不動。
    """
    try:
        if not isinstance(s_data.get("close"), (int, float)):
            return s_data   # 「無資料」「計算異常」卡本來就是靜候觀察

        reason = ""
        if s_data.get("volume") == 0:
            reason = "停牌／無成交"
        elif latest_trade_date and str(s_data.get("price_date", "")) < str(latest_trade_date):
            reason = f"股價資料停在 {s_data.get('price_date')}，落後最新交易日 {latest_trade_date}"

        if reason:
            s_data["action"] = "靜候觀察"
            s_data["data_note"] = f"⏸️ {reason}，訊號暫停"
            s_data["signal_paused"] = True
    except Exception:
        pass
    return s_data
