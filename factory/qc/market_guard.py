"""factory/qc/market_guard.py — 全市場空跑保護（V9.4）＋最新交易日眾數（V9.5）

V9.8 factory/ 零行為重構（2026-12-11，V10 藍圖 02_Right §2.4）：函式本體自 radar.py（1dc2044）逐字搬入，
判斷條件一字未改；radar.py 以同名再匯出，既有 `radar.xxx` 呼叫與排程指令不變。
"""

from factory.config import MIN_VALID_DFS, MIN_VALID_DFS_RATIO


def _latest_trade_date(valid_dfs: dict):
    """
    V9.5：全市場最新交易日 = 各檔最後一列日期的眾數。
    不取 max：單一檔異常的未來日期會讓其餘約 2000 檔全被判為落後。
    無資料時回傳 None（守門只做量 0 判斷）。
    """
    counts = {}
    for df in valid_dfs.values():
        try:
            if df is not None and not df.empty:
                d = str(df.index[-1])[:10]
                counts[d] = counts.get(d, 0) + 1
        except Exception:
            continue
    if not counts:
        return None
    return max(counts, key=counts.get)


def is_market_data_sufficient(valid_count: int, target_count: int) -> tuple:
    """
    🛡️ V9.4 全市場空跑保護（2026-09-17 稽核）。

    判斷 yfinance 全市場下載結果是否足以產出可信戰報。
    不足時呼叫端須「中止且不覆寫戰報、不推送」——寧可沿用昨日戰報，
    也不要把全「無資料」的空殼推上線並污染隔日 Grace。

    回傳 (是否足夠, 說明字串)。
    """
    if target_count <= 0:
        return False, "下載目標清單為空（市場清單取得失敗）"
    if valid_count < MIN_VALID_DFS:
        return False, f"有效股價僅 {valid_count} 檔，低於絕對下限 {MIN_VALID_DFS} 檔"
    ratio = valid_count / target_count
    if ratio < MIN_VALID_DFS_RATIO:
        return False, (f"有效股價 {valid_count}/{target_count} 檔＝{ratio:.1%}，"
                       f"低於覆蓋率下限 {MIN_VALID_DFS_RATIO:.0%}")
    return True, ""
