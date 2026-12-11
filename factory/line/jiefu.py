"""factory/line/jiefu.py — 姊夫 ETF 池分級風控與技術訊號

名單正本 JIEFU_ETF_PARAMS 仍在 radar.py，由呼叫端以 etf_params 傳入（唯一改動：全域名稱 → 參數）

V9.8 factory/ 零行為重構（2026-12-11，V10 藍圖 02_Right §2.4）：函式本體自 radar.py（1dc2044）逐字搬入，
判斷條件一字未改；radar.py 以同名再匯出，既有 `radar.xxx` 呼叫與排程指令不變。
"""

from factory.config import JIEFU_RISK_BUDGET, JIEFU_SIGNAL_VOLRATIO


def _apply_jiefu_risk_params(s_data: dict, etf_params: dict) -> dict:
    """
    V9.3：姊夫池（貴金屬 ETF）專屬停損停利，依商品槓桿倍數分級，
    取代全局 ATR 動態停損。建議部位以 10 萬本金、單筆 2% 曝險反推
    （曝險金額 ÷ 停損幅度），槓桿商品因停損幅度較寬，部位自動縮小。
    僅作用於姊夫池，不影響其他魚池既有 stop_loss／target_price 計算。
    """
    try:
        close_price = s_data.get("close")
        if not isinstance(close_price, (int, float)) or close_price <= 0:
            return s_data

        sid = str(s_data.get("stock_id", ""))
        cfg = etf_params.get(sid, {})
        stop_pct   = cfg.get("stop_pct", 0.07)
        target_pct = cfg.get("target_pct", 0.08)

        s_data["stop_loss"]    = round(close_price * (1 - stop_pct), 2)
        s_data["target_price"] = round(close_price * (1 + target_pct), 2)
        s_data["first_target"] = s_data["target_price"]
        s_data["stop_loss_mode"] = f"JIEFU_ETF_{int(round(stop_pct * 100))}PCT"
        s_data["suggested_position"] = int(round((JIEFU_RISK_BUDGET / stop_pct) / 1000) * 1000)

        if cfg:
            s_data["etf_label"]     = cfg["label"]
            s_data["etf_kind"]      = cfg["kind"]
            s_data["etf_underlying"] = cfg["underlying"]
            s_data["etf_direction"] = cfg["direction"]
            s_data["etf_leverage"]  = cfg["leverage"]
            s_data["etf_note"]      = cfg["note"]
    except Exception:
        pass
    return s_data


def _apply_jiefu_etf_signal(s_data: dict, etf_params: dict) -> dict:
    """
    V9.3：姊夫池（貴金屬 ETF）專屬動作訊號。
    全局邏輯為 close >= MA5 且 inst_buy_30d > 0，但 ETF 的三大法人買賣超
    以自營商避險造市為主（Dealer_Hedging），不代表看多，據以判斷會失真。
    改為純技術雙確認：close >= MA5（價站上）且 vol_ratio >= 1.0（量能不縮）。
    反向 ETF 另加註方向說明，避免把「買入加碼」誤讀成看多金價。
    """
    try:
        close_price = s_data.get("close")
        ma5 = s_data.get("ma5")
        if not isinstance(close_price, (int, float)) or not isinstance(ma5, (int, float)):
            return s_data

        vol_ratio = s_data.get("vol_ratio") or 0
        is_buy = close_price >= ma5 and vol_ratio >= JIEFU_SIGNAL_VOLRATIO
        s_data["action"] = "買入加碼" if is_buy else "靜候觀察"
        s_data["action_basis"] = f"技術雙確認：收盤 ≥ MA5 且 量比 ≥ {JIEFU_SIGNAL_VOLRATIO}（ETF 不採法人條件）"
        s_data["chip_note"] = "ℹ️ 期貨ETF的法人買賣以自營商避險造市為主，不代表看多看空，故不納入訊號判定"

        sid = str(s_data.get("stock_id", ""))
        cfg = etf_params.get(sid, {})
        if cfg.get("direction") == "空":
            s_data["signal_direction_note"] = "🔻 訊號成立＝偏向金價下跌方向（本ETF與金價反向）"
        elif cfg:
            s_data["signal_direction_note"] = f"🔺 訊號成立＝偏向{cfg['underlying'].replace('單日正向2倍', '')}上漲方向"
    except Exception:
        pass
    return s_data
