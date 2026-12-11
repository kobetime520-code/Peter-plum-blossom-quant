"""factory/config.py — 門檻常數正本（名單類常數仍在 radar.py，待 JW 決策 F1）

V9.8 factory/ 零行為重構（2026-12-11，V10 藍圖 02_Right §2.4）：函式本體自 radar.py（1dc2044）逐字搬入，
判斷條件一字未改；radar.py 以同名再匯出，既有 `radar.xxx` 呼叫與排程指令不變。
"""

# 🛡️ V9.4 全市場空跑保護門檻（說明見 radar.py「V9.4 全市場空跑保護門檻」註解）
MIN_VALID_DFS = 100                           # 有效股價檔數絕對下限
MIN_VALID_DFS_RATIO = 0.30                    # 有效股價佔下載目標的比例下限

# 🐅 V9.6 猛虎晉升滑動窗口（說明見 radar.py 註解；回滾以調整此值為主，勿整檔回退 radar.py）
TIGER_WINDOW_DAYS = 28
TIGER_MIN_HITS = 3

# 🔥 V9.3 姊夫 ETF 池風控與訊號門檻（名單與商品參數 JIEFU_ETF_PARAMS 仍在 radar.py）
JIEFU_RISK_BUDGET = 2000  # 單筆最大可承受虧損（10萬本金 × 2%）
JIEFU_SIGNAL_VOLRATIO = 1.0  # 訊號量比門檻：ETF 法人資料失真，改以價（站上 MA5）＋量（量比）雙確認
