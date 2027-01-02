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

# =====================================================================
# 🧭 2027Q1 魚池重設計參數（docs/2027Q1_impl/right_tech_spec.md §3.10，P15 預設值）
#    本檔為唯一參數正本；12-19 V9.9 報告出來後只改值、不改結構。
#    RADAR_POOL_SCHEME 為 None 時，每日排程不讀下列參數，改值不影響戰報。
# =====================================================================
# 魚池版本總開關：None＝V9.9 舊池（現行正式）；"2027Q1"＝新池。
# 切換須 JW 簽核；乾跑（RADAR_DRY_RUN=1）可用環境變數 RADAR_POOL_SCHEME 試跑，正式執行一律忽略該變數。
RADAR_POOL_SCHEME = "2027Q1"
WATCHLIST_QUARTER = "2027Q1"         # 讀 watchlist/<季度>.json，每季換季時改
# 首頁季度航段條的節點（v3 §5.1、§十五；只供顯示，不影響選股）。每季換季時一起改
QUARTER_REVIEW_START = "2027-03-18"
QUARTER_MILESTONES = (("2027-01-11", "月營收刷新"), ("2027-02-11", "月營收刷新"), ("2027-03-10", "月營收刷新"),
                      ("2027-03-18", "檢討期開始"), ("2027-03-26", "JW 拍板"), ("2027-03-30", "預覽凍結"))

# B2 流動性
LIQ_MIN_LOTS = 1000                  # 20 日均量下限（張）P15／H5
LIQ_MIN_VALUE_NTD = 50_000_000       # 20 日均成交值下限（元）P15
LIQ_WINDOW = 20

# 季度精選 KEY_QUARTER（建表）
Q_TOP_N = 20                         # P7
Q_RESERVE_N = 10
Q_THEME_CAP = 5                      # P15
Q_SUBCAT_CAP = 2
Q_CANDIDATE_RS_TOP = 40              # v3 §4.2
Q_CANDIDATE_MAX = 60
QUARTER_SIGNAL_MODE = "live"         # P5；JW 12-14 拍板（Joe D1）：季度精選出正式訊號

# 題材輪動 KEY_THEME_LINE
THEME_LINE_LIVE = False              # B4／P8；JW 12-14 拍板（Joe D3）：維持影子訊號，轉正累積自 2027-01-04 起算
THEME_LINE_TOTAL_CAP = 8             # v3 §4.3
THEME_LINE_THEME_CAP = 3
THEME_LINE_SUBCAT_CAP = 2
THEME_BETA_THRESHOLD = 0.75          # 04 §2.5 建議值【待 H6–H8】
THEME_BETA_EXEMPT_GAP = 0.2
THEME_BETA_RELEASE_DAYS = 3

# 動能 KEY_MOMENTUM
MOMENTUM_CAP = 12                    # P9（截斷只作用於輸出卡片，記憶海以截斷前寫入，附錄 D-10）
MOMENTUM_BEAR_OFF = False            # B6／H2（12-19 定）

# 🌟 自選（JW 12-14 拍板 D-1：持倉不轉入；自選＝原彼神黃金 7 檔＋00923、00910，名單正本仍在 radar.py）
SELF_POOL_MAX = 12                   # §4.1，只警示不截斷

# ⏳ 事件窗口
EVENT_PRE_DAYS = 3                   # v3 §2.1
EVENT_POST_DAYS = 2

# B1 守門排除
X3_MIN_LISTING_DAYS = 120
X2_LOOKBACK = 60
X2_ZERO_STREAK = 3

# B8 API 預算
API_SOFT = 170
API_HARD = 195
BUILD_API_BUDGET = 190               # 建表腳本每次執行硬上限

# B1 X2b 處置股狀態快照（right_tech_spec.md §9、附錄 D-6）
#   JW 12-15 拍板：維持證交所／櫃買公開 OpenAPI 方案（免金鑰、零 FinMind），不採 stockwarden。
#   2027-01-02 JW 同意接線：雷達每日抓一次（factory/warehouse/status_source.py），寫本機
#   watchlist/status_2027Q1.json（schema status.v1，不進版控）。只標示，不改訊號。人工排除（X2c）先不做。
QC_STATUS_FETCH = True
QC_STATUS_TIMEOUT_SEC = 10           # 逾時或格式不符 → 不排除任何股票、記 warning（§9.2）
QC_STATUS_SOURCES = {
    "twse_punish": "https://openapi.twse.com.tw/v1/announcement/punish",          # 上市處置股（已實測 200）
    "tpex_disposal": "https://www.tpex.org.tw/openapi/v1/tpex_disposal_information",  # 上櫃處置股（已實測 200）
    "twse_change_trading": "https://openapi.twse.com.tw/v1/exchangeReport/TWT85U",    # 上市變更交易（12-24 實測 200）
    "tpex_cmode": "https://www.tpex.org.tw/openapi/v1/tpex_cmode",                    # 上櫃變更交易（12-24 實測 200）
}
QC_STATUS_BULLETINS = {   # 處置公告頁：補開放資料漏掉的「已公告、隔一個交易日才開始」
    "twse_punish": "https://www.twse.com.tw/rwd/zh/announcement/punish",
    "tpex_disposal": "https://www.tpex.org.tw/www/zh-tw/bulletin/disposal",
}
