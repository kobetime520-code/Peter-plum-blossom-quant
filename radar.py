# ==========================================
# 靜水流深戰情室：核心監控與全域雷達 V9.7
# ==========================================
# V9.7 題材觀察擴充（2026-10-19 Peter／Grace，JW 指示）：
#   新增 THEME_WATCH 六大題材（CCL/PCB/玻纖布/樹脂、記憶體/HDD、封測、散熱/電源、
#     資安/軟體、特用化學），與被動卡娃同為 display-only：不參與篩選、不影響猛虎晉升、
#     不計入儀表板統計；輸出至 plum_blossom_data.json 頂層 theme_watch（不放進 pools）
#   題材卡與被動卡娃卡另存 closes_21d（近 21 日收盤），供 grace_theme_gen.py 算題材連動
#   每檔 1 次 FinMind 法人 API（股價走 Yahoo 全市場批次），首跑約 +50 次、仍 < 200
# ==========================================
# V9.6 猛虎晉升改滑動窗口（2026-10-18 Right，Peter 週報：累計 count 只增不減致門檻失效）：
#   記憶海每筆新增 dates（命中日清單，只追加）；晉升改為「當日命中且近 TIGER_WINDOW_DAYS(28)
#     天內出現 ≥ TIGER_MIN_HITS(3) 次」。count／last_date 照舊累計、向下相容；零新增 API
#   既有紀錄的 dates 由 tools/backfill_ocean_dates.py 自 git 歷史回補（len(dates)==count 校驗）
# ==========================================
# V9.5 停牌／資料落後守門（2026-10-18，6173 信昌電減資停牌假買訊）：
#   Yahoo 對停牌股補「收盤凍結、量 0」的列 → MA5 收斂成收盤價，close ≥ MA5 恆成立，
#     搭配 30 日法人買超 > 0 就翻成「買入加碼」
#   _apply_trading_halt_guard：當日量 0，或 price_date 落後全市場最新交易日
#     （_latest_trade_date 取眾數）→ 強制「靜候觀察」並寫入 data_note／signal_paused
#   套用於汪洋大魚市場掃描、魚池監控段（含姊夫 ETF 訊號之後）、被動卡娃段；
#     A1／A2 閘門與強勢評分不動
# ==========================================
# V9.3 姊夫爆發小魚池重新設計（動態個股篩選 → 貴金屬 ETF 固定池，JW 2026-08-22 決議）：
#   移除全部 5 道動態條件（inst_grade S/A、trend_quality、ma5_breakout_day、
#     產業排除、融資遽增閘門）與 _select_jiefu_pool／_is_excluded_industry／
#     _check_margin_not_surging 三個函式，改為固定 4 檔貴金屬期貨 ETF
#   成員：00635U 黃金期貨、00708L 黃金正2、00674R 黃金反1、00738U 白銀期貨
#     （009828 中信台日韓PCB 曾於 2026-10-02 加入；2026-12-11 JW 拍板 D6 移出，避險層只留貴金屬）
#   停損停利依商品分級（JIEFU_ETF_PARAMS）：原型／反向 -7%/+8%，正2倍槓桿 -10%/+12%
#   訊號改純技術判定（close ≥ MA5 且 量比 ≥ 1.0）—— ETF 法人資料為自營避險造市，
#     沿用 inst_buy_30d > 0 會失真；反向 ETF 另加註「訊號成立＝偏空方向」
# ==========================================
# V9.2 姊夫爆發小魚池改造（短線精銳池，複用 market_pool，Right/Joe/Eric 協作）—— 已於 V9.3 移除：
#   固定清單 → 動態篩選：inst_grade S/A（法人30日買超≥1000）
#     + trend_quality STRONG/HEALTHY（5日均線持續在上＋底部墊高）
#     + ma5_breakout_day 1~3日（剛站上均線）+ 剔除金融/傳產，取strength_score前8檔
#   停損停利改專屬 -7%/+8%（強制執行，取代全局ATR動態停損，僅作用於此池）
#   新增建議部位欄位（10萬本金、單筆2%曝險反推，固定約2.9萬）
#   新增融資10日遽增風控閘門（FinMind，增幅≥30%剔除；無資料/API異常預設放行）
#   董監持股：暫緩wespai爬蟲整合（JW決議先不做），保留人工複核提示欄位
# ==========================================
# V9.0 汪洋大魚選股階段一（零新增 API，僅作用於汪洋大魚入池）：
#   A1 籌碼方向閘門：合計淨買超>0 之外，須外資或投信至少一方同向買超（剔除假合計正）
#   A2 追高防護：RSI 上限三段式（多頭<80／中性<75／空頭<70），避免買在波段高點
#   market_regime 新增 rsi_ceiling 欄位；戰報新增兩道關卡攔截統計
# ==========================================
# V8.9 三大升級：
#   ⑧ 任務2：ATR×2 波動度動態停損（取代固定×0.9，護欄 -6%~-15%）
#      新欄位 stop_loss_fixed / atr14 / atr_pct / stop_loss_mode
#   ⑨ 任務3：大盤環境過濾（^TWII vs MA60 三段式）
#      多頭2000/1.2/×1.0、中性2500/1.35/×0.92、空頭3000/1.5/×0.85
#      作用：a 標記(market_regime) + b 縮倉(粗篩門檻) + c 降權(_SCORE_FACTOR)
#   （任務1 回測、任務4 Grace 題材分頁為獨立腳本，不在 radar.py）
# ==========================================
# V7.5 API 降載三劍客：
#   ① Yahoo MA5 前置預篩  → 市場掃描省 ~40% 呼叫
#   ② Yahoo 股價取代 FinMind（市場掃描 + 魚池）→ 每股節省 1 call
#   ③ TaiwanStockInfo 7 日快取 → 每週省 6 次
#   預估總降幅：430 → ~260 次（減少 ~40%）
# V8.6 選股法則升級（零 API 消耗）：
#   ④ theme_tag：產業題材標籤（Grace 規格，由 industry_category 對應）
#   ⑤ sweet_buy_low / sweet_buy_high：甜蜜買進區間（Joe 計算法，MA5/MA10 中間帶）
#   ⑥ first_target：第一停利點（close × 1.15，+15%）
#   ⑦ 圖片法則：量比價先，量增價漲確認做多，題材優先過濾
# ==========================================
import sys
import io

# 強制 UTF-8 輸出，防止 Windows CP950 終端對 emoji 拋 UnicodeEncodeError
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
else:
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

import yfinance as yf
import pandas as pd
import requests
import time
import json
import os
import subprocess
import logging
from datetime import datetime, timedelta
import warnings

warnings.filterwarnings('ignore')

# 🏭 V9.8 factory/ 零行為重構（2026-12-11，V10 藍圖 02_Right §2.4）：18 個純函式搬入 factory/，
#    本檔保留為進入點並以同名再匯出 —— 既有 `radar.xxx` 呼叫、tests 與排程指令一律不變。
#    名單類常數（POOL_SETTINGS、THEME_WATCH、JIEFU_ETF_PARAMS、PASSIVE_KAWA_TIERS、_THEME_GROUP_TAGS）仍以本檔為正本（F1 待 JW 決策）。
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from factory.warehouse.finmind_client import normalize_finmind_price_df
from factory.line.indicators import _calc_rsi14, _calc_atr14, _calc_ma5_breakout, _calc_trend_quality
from factory.line.scoring import _calc_technical_score, _calc_volume_score, _calc_chip_score
from factory.line.gates import _passes_ocean_gates
from factory.line.theme_tag import _THEME_MAP
from factory.line import theme_tag as _f_theme_tag
from factory.line.display_pools import _recent_closes
from factory.line import display_pools as _f_display_pools
from factory.line import jiefu as _f_jiefu
from factory.qc.market_guard import _latest_trade_date, is_market_data_sufficient
from factory.qc.halt_guard import _apply_trading_halt_guard
from factory.shipping.ocean import merge_ocean_history
from factory.line import pool_identity as _f_pool_identity
from factory.warehouse.paths import is_dry_run, out_path, in_path
logger = logging.getLogger('yfinance')
logger.setLevel(logging.CRITICAL)

# --- 1. 金鑰與設定區 ---
# 🆕 2026-08-01 稽核 C4：版本字串集中一處，避免啟動橫幅／完成訊息各自寫死而落後
#     （F-05：橫幅長期停在 V8.9，排錯時誤判執行版本）。升版只需改這一行。
RADAR_VERSION = "V9.9"
RADAR_VERSION_NOTE = "魚池四層＋標記分類 + 六大題材觀察 + 猛虎晉升28天窗口 + 停牌／資料落後守門 +全市場空跑保護 +姊夫池貴金屬ETF固定池 + A1/A2 雙閘門 + ATR 動態停損 + 大盤環境 + 記憶海真·僅追加"

# 🔐 V7.5 安全修正：Token 從環境變數讀取（不再硬碼）
FINMIND_TOKEN = os.environ.get("FINMIND_TOKEN", "")
HISTORY_FILE = "ocean_history.json"
CACHE_FILE = "finmind_cache.json"
INFO_CACHE_FILE = "finmind_info_cache.json"   # 🆕 V7.5：TaiwanStockInfo 獨立快取
RESULT_CACHE_FILE = "stock_result_cache.json" # 🆕 V8.8 PLAN H：前日低分股預篩快取（TTL 24h）
INFO_CACHE_EXPIRY_DAYS = 7                    # 🆕 V7.5：股票基本資料 7 天更新一次
CACHE_TTL_HOURS = 30                          # 🆕 V7.8：FinMind 快取有效期（30 小時，確保昨日資料今日仍可命中）
LOG_REPORT_FILE = "log_report.json"           # 🆕 V7.9：維運日誌輸出路徑（供 Zoey 儀表板讀取）
# 🆕 V9.2 稽核 E5：推送狀態改寫本機 sidecar，不再回寫 log_report.json。
#    原本 push_status 於 git_sync 提交「之後」才寫入 log_report.json，導致
#    ① GitHub 上的值永遠慢一輪 ② 工作區每次執行後恆為 dirty，使 git_sync
#    每一次啟動都被迫走 stash／pull／pop 路徑（該路徑曾有 stash 誤 pop 問題）。
#    實測 index.html 未讀此欄位，讀取者僅 moly.py／schedule_progress.ps1／
#    tests/verify_v89.py 三個本機端，故整欄移出推送檔。
PUSH_STATUS_FILE = "push_status.json"
# 退出碼分列產出與交付：3＝未產出戰報；20＝戰報已產出，但交付未完成（勿重跑本程式，以免覆蓋未交付內容）
EXIT_NOT_PRODUCED = 3
EXIT_DELIVERY_OPEN = 20
SYNC_TIMEOUT_SECONDS = 720                    # git_sync 子程序逾時（2026-09-29 由 360 上調）
#    預算：推送鎖等待 180 秒 ＋ git_sync V1.4 持鎖最壞約 510 秒
#    （pull 60 ＋ push 60×4 ＋ 退避 15/45/90 ＋ 其餘 git 指令 60）＝ 690 秒。
#    原 360 秒在 V1.4 加長 push 重試後會把仍在重試的推送砍掉，故一併上調；
#    tests/test_git_sync.py 以斷言守住此預算，改任一端都會被測試攔下。

# 🛡️ V9.4 全市場空跑保護門檻（2026-09-17 稽核）
#    2026-09-16 20:57 實例：機器剛喚醒、網路未就緒，yfinance 全市場下載 0 檔成功，
#    程式仍照常產出全「無資料」戰報（price_date 0000-00-00、汪洋 0 支、猛虎池消失）、
#    log_report 回報 Success 並推上 GitHub；隔日 06:00 的 Grace 再吃下這份壞檔，
#    grace_theme_data.json 的 source_price_date 變 0000-00-00、13 檔全評「低」。
#    門檻取寬鬆值（正常執行覆蓋率約 78%，如 2026-09-17 為 1985/2543），
#    僅攔截「明顯整批失敗」，避免誤殺部分股票抓不到的正常情境。
from factory.config import MIN_VALID_DFS  # 正本移至 factory/config.py（V9.8 重構）
from factory.config import MIN_VALID_DFS_RATIO  # 正本移至 factory/config.py（V9.8 重構）

# 🐅 V9.5 猛虎晉升改滑動窗口（2026-10-18 Right）
#    累計 count 只增不減，2026-10-16 記憶海 660 支中 count≥3 達 374 支（57%），
#    門檻已失去鑑別度（猛虎池 ≈ 汪洋大魚當日前 8 名）。改為「近 28 個日曆天
#    （約 20 個掃描日）內出現 ≥3 次」才晉升；回放 08-05～10-16 該比例降至 27%、
#    猛虎池滿編日數不變。窗口只在讀取端計算，記憶海仍真·僅追加（新增 dates 欄位）。
from factory.config import TIGER_WINDOW_DAYS  # 正本移至 factory/config.py（V9.8 重構）
from factory.config import TIGER_MIN_HITS  # 正本移至 factory/config.py（V9.8 重構）

# --- 2. 魚池設定區 ---
# 🆕 V9.3：姊夫爆發小魚池由 V9.2 動態篩選改回固定清單，成員為 4 檔貴金屬期貨 ETF
#    （009828 台日韓PCB 2026-10-02 加入、2026-12-11 V10 藍圖 D6 移出）
#    （名單與參數正本見 JIEFU_ETF_POOL／JIEFU_ETF_PARAMS）。不再依籌碼／趨勢動態填入。
POOL_SETTINGS = {
    "🔥 姊夫爆發小魚池": ["00635U", "00708L", "00674R", "00738U"],
    "🍁 楓大永動魚池": ["2308", "00923", "00910", "2327", "1785", "2344", "6155", "4532"],
    "🌟 彼神黃金魚池": ["2484", "3221", "8182", "8289", "3042", "3675", "4716"],
    "🔭 測試員觀察水域": ["5289", "5292", "4749", "6770", "8299", "3673", "5425", "6224", "3707", "3016", "5274", "6270", "6667", "3706"],
    "🐅 三日成猛虎水池": []
}

# --- 2-B. 被動卡娃魚池（display-only 純展示，不參與篩選，不影響汪洋大魚/猛虎池/儀表板統計）---
# 被動元件觀察名單，依強度分三層（Tier 1 核心 / Tier 2 主力 / Tier 3 衛星）
PASSIVE_KAWA_POOL_NAME = "🃏 被動卡娃魚池"
PASSIVE_KAWA_TIERS = {
    "Tier 1": ["6173", "3026", "2492"],                                  # 信昌電 / 禾伸堂 / 華新科
    "Tier 2": ["6175", "2472", "2327", "2375", "6449", "8042", "8163"],  # 立敦 / 立隆電 / 國巨 / 凱美(2375) / 鈺邦 / 金山電 / 達方
    "Tier 3": ["3090", "3537", "6432"],                                  # 日電貿 / 堡達 / 今展科
}

# --- 2-C. 🔗 V9.7 題材觀察池（display-only，與被動卡娃同規格；正本在此，改名單只動這裡）---
# 結構：題材名 → {"icon", "groups": {子類: [代碼...]}}；代碼可跨題材重複（法人資料有快取，不重複計 API）
# 名單於 2026-10-19 以 FinMind TaiwanStockInfo 核對代碼與上市櫃別；成分股選定依據見 CLAUDE.md V9.7
THEME_WATCH = {
    "CCL/PCB/玻纖布/樹脂": {"icon": "🧱", "groups": {
        "CCL 銅箔基板": ["2383", "6274", "6213"],          # 台光電 / 台燿 / 聯茂
        "PCB 載板":     ["2368", "3037", "8046", "3044"],  # 金像電 / 欣興 / 南電 / 健鼎
        "玻纖布":       ["1802", "1815", "5340", "5475"],  # 台玻 / 富喬 / 建榮 / 德宏
        "高頻樹脂":     ["4722", "4764"],                  # 國精化 / 雙鍵
    }},
    "記憶體/HDD": {"icon": "💾", "groups": {
        "記憶體": ["2408", "2344", "2337", "8299", "3260"],  # 南亞科 / 華邦電 / 旺宏 / 群聯 / 威剛
        "HDD 零組件": ["3060", "2236", "4545", "1586"],      # 銘異 / 百達-KY / 銘鈺 / 和勤
    }},
    "封測": {"icon": "🔬", "groups": {
        "封裝": ["3711", "6239", "6147", "8150", "3374"],  # 日月光投控 / 力成 / 頎邦 / 南茂 / 精材
        "測試": ["2449", "3264", "6257"],                  # 京元電子 / 欣銓 / 矽格
    }},
    "散熱/電源": {"icon": "🌀", "groups": {
        "散熱": ["3017", "3324", "3653", "6230"],  # 奇鋐 / 雙鴻 / 健策 / 尼得科超眾
        "電源": ["2308", "2301", "6409", "3015"],  # 台達電 / 光寶科 / 旭隼 / 全漢
    }},
    "資安/軟體": {"icon": "🛡️", "groups": {
        "資安": ["6690", "2471", "7765", "3029", "6214"],  # 安碁資訊 / 資通 / 中華資安 / 零壹 / 精誠
        "軟體服務": ["5203", "2453", "4953", "6148"],      # 訊連 / 凌群 / 緯致 / 驊宏資
    }},
    "特用化學": {"icon": "⚗️", "groups": {
        "半導體特化": ["1773", "4755", "4772", "4749", "1727"],  # 勝一 / 三福化 / 台特化 / 新應材 / 中華化
        "電子材料":   ["5234", "1711", "4716"],                  # 達興材料 / 永光 / 大立（導電高分子，2026-10-20 加入）
    }},
}


# --- 2-D. 🏗️ V9.8 魚池分類「四層＋標記」（2026-12-10 JW 拍板 V10 藍圖 A1～A3）---
#    規格正本：docs/05_Team_stock/V10_藍圖/04_Peter_魚池重設計.md §3.9。
#    只改分類定義與顯示：不改 POOL_SETTINGS 結構、pools 鍵名、名單、訊號與多空統計。
#    層：hedge 避險／core 核心／tactical 戰術／watch 觀察／tag 標記（不參與主身分）。
#    宣告順序＝同優先序時的勝出順序，也是前端分組內的排列順序。
THEME_WATCH_POOL_KEY = "theme_watch"   # 戰報頂層 theme_watch，非 pools 內的鍵
POOL_LAYERS = {
    "🔥 姊夫爆發小魚池": "hedge",
    "🍁 楓大永動魚池": "core",
    "🌟 彼神黃金魚池": "core",
    THEME_WATCH_POOL_KEY: "tactical",
    PASSIVE_KAWA_POOL_NAME: "tactical",
    "🌊 汪洋大魚": "tactical",
    "🔭 測試員觀察水域": "watch",
    "🐅 三日成猛虎水池": "tag",
}
# 跨池主身分優先序（A2）：避險 1 ＞ 核心 2 ＞ 題材 3 ＞ 汪洋 4 ＞ 候補 5；tag 不參與（None）
POOL_PRIORITY = {
    "🔥 姊夫爆發小魚池": 1,
    "🍁 楓大永動魚池": 2,
    "🌟 彼神黃金魚池": 2,
    THEME_WATCH_POOL_KEY: 3,
    PASSIVE_KAWA_POOL_NAME: 3,   # 被動元件＝題材主產線第七題材（V10 併入，V9.8 先比照題材序）
    "🌊 汪洋大魚": 4,
    "🔭 測試員觀察水域": 5,
    "🐅 三日成猛虎水池": None,
}
# 顯示名稱：pools 鍵名不動，前端改讀 pool_meta.display_name
POOL_DISPLAY_NAMES = {
    "🔭 測試員觀察水域": "🔭 題材候補區",
    THEME_WATCH_POOL_KEY: "🔗 題材觀察池",
}

_LAYERS_VALID = {"hedge", "core", "tactical", "watch", "tag"}
_pool_keys_expected = set(POOL_SETTINGS) | {PASSIVE_KAWA_POOL_NAME, "🌊 汪洋大魚", THEME_WATCH_POOL_KEY}
assert set(POOL_LAYERS) == _pool_keys_expected, \
    f"POOL_LAYERS 與輸出池鍵不一致：缺 {_pool_keys_expected - set(POOL_LAYERS)}、多 {set(POOL_LAYERS) - _pool_keys_expected}"
assert set(POOL_PRIORITY) == set(POOL_LAYERS), "POOL_PRIORITY 須與 POOL_LAYERS 同鍵"
assert set(POOL_LAYERS.values()) <= _LAYERS_VALID, f"POOL_LAYERS 含未知層：{set(POOL_LAYERS.values()) - _LAYERS_VALID}"
assert all((POOL_PRIORITY[k] is None) == (v == "tag") for k, v in POOL_LAYERS.items()), \
    "只有 tag 層的優先序可為 None"


def _build_pool_meta() -> dict:
    """V9.8：戰報頂層 pool_meta（{池鍵: {layer, display_name, priority}}），供前端分層與改名。
    本體見 factory/line/pool_identity.py build_pool_meta（2027Q1 L1 參數化，輸出不變）。"""
    return _f_pool_identity.build_pool_meta(POOL_LAYERS, POOL_PRIORITY, POOL_DISPLAY_NAMES)


def _assign_primary_pool(pools: dict, theme_watch: dict = None) -> dict:
    """
    🏗️ V9.8 跨池主身分（純函式邏輯、零 API；V10 藍圖 A2）。

    本體見 factory/line/pool_identity.py assign_primary_pool（2027Q1 L1 參數化，規則一字未改）；
    此處傳入本檔現行（V9.8）分層常數。L7 radar 整合時改傳 factory.pool_keys 新常數。
    pools 內出現 POOL_LAYERS 未定義的池鍵 → ValueError。回傳 {stock_id: 主身分池鍵或 None}。
    """
    return _f_pool_identity.assign_primary_pool(pools, theme_watch, POOL_LAYERS, POOL_PRIORITY,
                                                THEME_WATCH_POOL_KEY)


def _window_hits(entry, today_str: str) -> int:
    """V9.8：記憶海單筆在近 TIGER_WINDOW_DAYS 天的命中次數（與 merge_ocean_history 晉升判定同口徑）。"""
    if not isinstance(entry, dict):
        return int(entry or 0)
    if "dates" not in entry:
        return int(entry.get("count", 0))
    window_start = (datetime.strptime(today_str, "%Y-%m-%d")
                    - timedelta(days=TIGER_WINDOW_DAYS - 1)).strftime("%Y-%m-%d")
    return sum(1 for d in entry["dates"] if window_start <= d <= today_str)


def _persistence_badge(entry, today_str: str):
    """V9.8：汪洋卡持續性徽章（取代猛虎獨立池的過渡標記；不改猛虎晉升與輸出）。"""
    hits = _window_hits(entry, today_str)
    if hits <= 0:
        return None
    return {"hits": hits, "window_days": TIGER_WINDOW_DAYS,
            "qualified": hits >= TIGER_MIN_HITS,
            "label": f"🐅 持續性 {hits} 次"}


def _theme_watch_sids() -> list:
    """V9.7：THEME_WATCH 全部代碼（去重、保留首次出現順序）。本體見 factory/line/display_pools.py。"""
    return _f_display_pools._theme_watch_sids(THEME_WATCH)


# =====================================================================
# 🎯 V7.4 全域快取與 API 計數器
# =====================================================================
_finmind_cache: dict = {}
_api_calls_count: int = 0      # FinMind API 實際送出次數（快取未命中；重試每次都算）
_finmind_stop: str = ""        # 2027Q1：FinMind 回覆額度用盡（402）後本輪不再送出；空字串＝可送
_cache_hits_count: int = 0     # 🆕 V7.9：快取命中次數
_stocks_processed_count: int = 0  # 🆕 V7.9：成功處理的股票檔數
_SCORE_FACTOR: float = 1.0     # 🆕 V8.9 任務3：大盤環境降權因子（空頭縮手）


def _save_cache_to_disk():
    """🆕 V7.8：即時將記憶體快取寫入 finmind_cache.json（持久化）"""
    try:
        with open(out_path(CACHE_FILE), 'w', encoding='utf-8') as f:
            json.dump(_finmind_cache, f, ensure_ascii=False)
    except Exception:
        pass  # 寫盤失敗不中斷主流程


def _write_log_report(taiwan_time, stocks_processed=0, status="Success", *, report_sha256=None):
    """🆕 V7.9：產出維運日誌 log_report.json（供 Zoey 儀表板讀取）"""
    try:
        report = {
            "last_update": taiwan_time.strftime("%Y-%m-%d %H:%M:%S"),
            "api_usage_count": _api_calls_count,
            "stocks_processed": stocks_processed,
            "cache_hits": _cache_hits_count,
            "status": status,
        }
        if report_sha256 is not None:
            report["report_sha256"] = report_sha256
        with open(out_path(LOG_REPORT_FILE), 'w', encoding='utf-8') as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
        print(f"  - 📝 維運日誌已寫出：{out_path(LOG_REPORT_FILE)}")
    except Exception as e:
        if report_sha256 is not None:
            raise
        print(f"  - ⚠️ 維運日誌寫出失敗：{e}")


def _write_push_status(push_status, taiwan_time):
    """
    🆕 V9.2 稽核 E5：推送狀態寫入本機 sidecar（push_status.json，不進版控）。

    帶上與 log_report.json 相同的 last_update，供讀取端做時效比對 ——
    若兩者不一致，代表此檔為上一輪的殘留，不可當成本輪推送結果。
    """
    try:
        payload = {
            "push_status": push_status,
            "last_update": taiwan_time.strftime("%Y-%m-%d %H:%M:%S"),
            "checked_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        with open(out_path(PUSH_STATUS_FILE), 'w', encoding='utf-8') as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"  - ⚠️ 推送狀態寫出失敗：{e}")


def fetch_finmind(dataset, start_date, end_date, data_id, retries=2, allow=None):
    """
    發送 FinMind API 請求，內建本地快取機制。
    快取命中時直接回傳資料，不消耗 API 額度。
    快取 Key：{dataset}_{data_id}_{start_date}_{end_date}
    🆕 V7.7：重試邏輯完整封裝於函式內（retries=2），API 失敗或回傳非 success
             時自動等待 1 秒後重試，外部呼叫端無需再重複呼叫。
    2027Q1：allow(已送出次數) 於「每一次」送出前判斷（含重試），不放行就停；遇 402 本輪不再送。
             因此沒拿到資料時，回傳的空表 attrs["api_blocked"] 為 True。未給 allow＝舊池，行為不變。
    """
    global _finmind_cache, _api_calls_count, _cache_hits_count, _finmind_stop

    cache_key = f"{dataset}_{data_id}_{start_date}_{end_date}"

    # ── 快取命中：直接回傳，不計入 API 次數 ──
    if cache_key in _finmind_cache:
        try:
            entry = _finmind_cache[cache_key]
            # 🆕 V7.8：相容新格式 {ts, data} 與舊格式 list
            if isinstance(entry, dict) and "data" in entry:
                _cache_hits_count += 1  # 🆕 V7.9
                return pd.DataFrame(entry["data"])
            elif isinstance(entry, list):
                _cache_hits_count += 1  # 🆕 V7.9
                return pd.DataFrame(entry)
        except Exception:
            _finmind_cache.pop(cache_key, None)

    # ── 快取未命中：呼叫 API（含完整重試） ──
    url = "https://api.finmindtrade.com/api/v4/data"
    params = {
        "dataset": dataset,
        "data_id": data_id,
        "start_date": start_date,
        "end_date": end_date,
        "token": FINMIND_TOKEN,
    }
    blocked = False
    for attempt in range(retries + 1):
        if allow is not None and (_finmind_stop or not allow(_api_calls_count)):
            blocked = True
            break
        _api_calls_count += 1
        try:
            res = requests.get(url, params=params, timeout=15)
            if allow is not None and getattr(res, "status_code", None) == 402:
                _finmind_stop = "FinMind 回覆額度用盡（402）"
                print(f"  ⛔ {_finmind_stop}，本輪不再送出（已送 {_api_calls_count} 次）")
                blocked = True
                break
            res.raise_for_status()
            res_data = res.json()
            if res_data.get("msg") == "success":
                data_list = res_data.get("data", [])
                try:
                    # 🆕 V7.8：含時間戳的新格式，支援 TTL 清理
                    _finmind_cache[cache_key] = {
                        "ts": datetime.utcnow().isoformat(),
                        "data": data_list
                    }
                    _save_cache_to_disk()  # 🆕 V7.8：即時寫盤，防止中途中斷遺失快取
                except Exception:
                    pass
                return pd.DataFrame(data_list)
            else:
                # API 回傳非 success，等待後重試（不直接 break）
                if attempt < retries:
                    time.sleep(1)
        except requests.exceptions.RequestException as e:
            if attempt < retries:
                time.sleep(1)
            else:
                print(f"  ⚠️ [防禦機制觸發] {data_id} FinMind API 無回應，自動跳過（原因：{e}）")
    empty = pd.DataFrame()
    if blocked:
        empty.attrs["api_blocked"] = True
    return empty


# 🎯 雙重火力補抓機制 (Double-Tap Fallback)
def download_yf_data_single(sid, market_map, retries=3):
    m_type = str(market_map.get(str(sid), "")).lower()

    if "tpex" in m_type or "上櫃" in m_type or "otc" in m_type:
        primary_suffix, secondary_suffix = ".TWO", ".TW"
    else:
        primary_suffix, secondary_suffix = ".TW", ".TWO"

    for i in range(retries):
        for suffix in [primary_suffix, secondary_suffix]:
            try:
                df = yf.Ticker(f"{sid}{suffix}").history(period="60d")
                if not df.empty and 'Close' in df.columns:
                    df = df.dropna(subset=['Close', 'Volume'])
                    if not df.empty and len(df) >= 30:
                        return df
            except Exception:
                pass
        time.sleep(1.5)
    return pd.DataFrame()


def _calc_market_regime():
    """V8.9 任務3：大盤環境判定（^TWII vs MA60，三段式）。零 FinMind API（1 次 yfinance）。
    回傳 dict：regime / 燈號 / 門檻 / 折扣。
    抓取失敗 → 預設「中性」門檻（V10 藍圖 C7，2026-12-11 JW 拍板；原預設多頭為最寬鬆門檻）。
    """
    default = {
        "regime": "中性", "emoji": "🟡",
        "twii_close": 0, "twii_ma60": 0, "gap_pct": 0.0, "slope_up": False,
        "vol_threshold": 2500, "volratio_threshold": 1.35, "score_factor": 0.92,
        "rsi_ceiling": 75,
        "note": "^TWII 資料抓取失敗，套用中性門檻",
    }
    try:
        df = yf.Ticker("^TWII").history(period="6mo")
        if df is None or df.empty or len(df) < 65:
            return default
        close = df["Close"].astype(float)
        ma60_series = close.rolling(window=60).mean()
        twii_close = round(float(close.iloc[-1]), 2)
        ma60 = round(float(ma60_series.iloc[-1]), 2)
        ma60_5d = float(ma60_series.iloc[-6])
        slope_up = bool(ma60 > ma60_5d)
        gap_pct = round((twii_close / ma60 - 1) * 100, 2) if ma60 > 0 else 0.0

        if twii_close >= ma60:
            if slope_up:
                regime, emoji, vt, vr, sf, rc = "多頭", "🟢", 2000, 1.2, 1.00, 80
            else:
                regime, emoji, vt, vr, sf, rc = "中性", "🟡", 2500, 1.35, 0.92, 75
        else:
            regime, emoji, vt, vr, sf, rc = "空頭", "🔴", 3000, 1.5, 0.85, 70

        return {
            "regime": regime, "emoji": emoji,
            "twii_close": twii_close, "twii_ma60": ma60, "gap_pct": gap_pct,
            "slope_up": slope_up,
            "vol_threshold": vt, "volratio_threshold": vr, "score_factor": sf,
            "rsi_ceiling": rc,
            "note": f"{emoji} {regime}：加權 {twii_close} vs MA60 {ma60}（乖離 {gap_pct}%，MA60{'上彎' if slope_up else '下彎'}）",
        }
    except Exception:
        return default


# =====================================================================
# 🆕 V9.3 姊夫爆發小魚池：貴金屬期貨 ETF 固定池（取代 V9.2 動態選股引擎）
# =====================================================================
# 設計決議（JW 2026-08-22）：
#   ① 移除 V9.2 全部 5 道動態條件（inst_grade S/A、trend_quality STRONG/HEALTHY、
#      ma5_breakout_day 1~3 日、金融傳產排除、融資 10 日遽增閘門）。實測 34 個掃描日
#      中 19 日掛零（56%），主要卡在「趨勢已走 5~8 日」與「MA5 剛上穿 MA30 1~3 日」
#      兩條件的交集過窄，本池已失去每日可用性。
#   ② 改為固定 4 檔貴金屬期貨 ETF，恆定入池，不再有空池日。
#   ③ 停損停利依商品槓桿倍數分級（見 JIEFU_ETF_PARAMS），不再一律 -7%/+8%。
#   ④ 訊號改純技術判定：ETF 的法人買賣以自營商避險造市為主，
#      沿用 inst_buy_30d > 0 會失真，改用 close >= MA5 且 vol_ratio >= 1.0。
# =====================================================================

from factory.config import JIEFU_RISK_BUDGET  # 正本移至 factory/config.py（V9.8 重構）

# 名單與商品參數正本（改名單／改停損停利請只動這裡）
JIEFU_ETF_PARAMS = {
    "00635U": {
        "label": "黃金期貨ETF", "underlying": "黃金期貨", "kind": "原型",
        "direction": "多", "leverage": 1.0,
        "stop_pct": 0.07, "target_pct": 0.08,
        "note": "🟡 追蹤黃金期貨：想參與金價，但不是直接持有黃金（有期貨轉倉成本）",
    },
    "00708L": {
        "label": "黃金槓桿ETF", "underlying": "黃金期貨單日正向2倍", "kind": "槓桿",
        "direction": "多", "leverage": 2.0,
        "stop_pct": 0.10, "target_pct": 0.12,
        "note": "⚠️ 單日正向2倍：放大單日漲跌、每日重設，長抱有波動耗損，不宜當一般ETF理解",
    },
    "00674R": {
        "label": "黃金反向ETF", "underlying": "黃金期貨單日反向1倍", "kind": "反向",
        "direction": "空", "leverage": -1.0,
        "stop_pct": 0.07, "target_pct": 0.08,
        "note": "⚠️ 單日反向1倍：本ETF上漲代表金價下跌，訊號成立＝偏向金價下跌方向的策略交易",
    },
    "00738U": {
        "label": "白銀期貨ETF", "underlying": "白銀期貨", "kind": "原型",
        "direction": "多", "leverage": 1.0,
        "stop_pct": 0.07, "target_pct": 0.08,
        "note": "⚪ 追蹤白銀期貨：台股市場參與白銀行情的工具（白銀波動大於黃金）",
    },
    # 009828 中信台日韓PCB：2026-10-02 加入，2026-12-11 V10 藍圖 D6 拍板移出（股票型產業 ETF 不屬避險層）
}

JIEFU_ETF_POOL = list(JIEFU_ETF_PARAMS.keys())

# 訊號量比門檻：ETF 法人資料失真，改以價（站上 MA5）＋量（量比）雙確認
from factory.config import JIEFU_SIGNAL_VOLRATIO  # 正本移至 factory/config.py（V9.8 重構）


def _apply_jiefu_risk_params(s_data: dict) -> dict:
    """V9.3 姊夫池分級停損停利。本體見 factory/line/jiefu.py（名單 JIEFU_ETF_PARAMS 由此傳入）。"""
    return _f_jiefu._apply_jiefu_risk_params(s_data, JIEFU_ETF_PARAMS)


def _apply_jiefu_etf_signal(s_data: dict) -> dict:
    """V9.3 姊夫池技術雙確認訊號。本體見 factory/line/jiefu.py（名單 JIEFU_ETF_PARAMS 由此傳入）。"""
    return _f_jiefu._apply_jiefu_etf_signal(s_data, JIEFU_ETF_PARAMS)


# THEME_WATCH 成分股依「子類」指定標籤，優先於產業別關鍵字比對（2026-12-04～05）
#   產業別文字多為「電子工業／電子零組件業／化學生技醫療」等大類，關鍵字比對幾乎全落「📌 其他」，
#   或誤判（化學生技醫療 → 生技醫療、台達電 → 半導體）。2026-12-05 盤點 55 檔約 4 成標錯。
#   成分股若同時在其他魚池，該卡片標籤也一併改為子類標籤（同一檔股票標籤全系統一致）。
#   新增 THEME_WATCH 子類時須在此補標籤，否則 import 即報錯。
_THEME_GROUP_TAGS = {
    "CCL 銅箔基板": "🧱 CCL 銅箔基板",
    "PCB 載板":     "🟩 PCB 載板",
    "玻纖布":       "🧵 玻纖布",
    "高頻樹脂":     "🧪 高頻樹脂",
    "記憶體":       "💾 記憶體",
    "HDD 零組件":   "💽 HDD 零組件",
    "封裝":         "📦 封裝",
    "測試":         "🔎 測試",
    "散熱":         "🌀 散熱",
    "電源":         "🔌 電源",
    "資安":         "🛡️ 資安",
    "軟體服務":     "💻 軟體服務",
    "半導體特化":   "⚗️ 半導體特化",
    "電子材料":     "🧫 電子材料",
}
_THEME_TAG_BY_SID = {}
for _cfg in THEME_WATCH.values():
    for _group, _sids in _cfg["groups"].items():
        for _sid in _sids:
            _THEME_TAG_BY_SID.setdefault(_sid, _THEME_GROUP_TAGS[_group])

# 🧭 2027Q1 新魚池名單（只在 pool_scheme＝2027Q1 時使用；V9.9 輸出不讀）
#   自選＝原彼神黃金 7 檔＋00923、00910（JW 12-14 D-1）；被動元件改用產品子類（Grace §2.2，原 Tier 只供顯示）。
V10_SELF_POOL = POOL_SETTINGS["🌟 彼神黃金魚池"] + ["00923", "00910"]
PASSIVE_GROUPS = {
    "MLCC/電阻":     ["2327", "2492", "6173", "3026"],
    "電容":          ["2375", "2472", "8042", "6449", "6175"],
    "電感/磁性元件": ["6432", "3537", "8163"],
    "通路":          ["3090"],
}
_PASSIVE_GROUP_TAGS = {
    "MLCC/電阻": "🔩 MLCC/電阻", "電容": "🔋 電容",
    "電感/磁性元件": "🧲 電感/磁性", "通路": "🏬 被動元件通路",
}
_PASSIVE_TAG_BY_SID = {_sid: _PASSIVE_GROUP_TAGS[_g] for _g, _sids in PASSIVE_GROUPS.items() for _sid in _sids}
assert set(_PASSIVE_TAG_BY_SID) == {s for t in PASSIVE_KAWA_TIERS.values() for s in t}, "被動元件子類與 Tier 名單不一致"


def _v10_universe() -> dict:
    """2027Q1 題材宇宙 7 題材 68 檔：THEME_WATCH 六大題材＋被動元件。"""
    from factory.pool_keys import UNIVERSE_PASSIVE_THEME
    return {**THEME_WATCH, UNIVERSE_PASSIVE_THEME: {"icon": "🃏", "groups": PASSIVE_GROUPS}}


def _v10_theme_tag(sid: str, tag: str) -> str:
    """2027Q1 標籤：被動元件依代碼指定；關鍵字的「石英/被動元件」其餘視為石英元件（Grace G2／G3）。"""
    return _PASSIVE_TAG_BY_SID.get(sid) or ("💎 石英元件" if tag == "🔩 石英/被動元件" else tag)


def _get_theme_tag(industry: str, yf_industry: str = "", yf_sector: str = "", sid: str = "") -> str:
    """V8.7 Grace：題材標籤（代碼指定優先，其次關鍵字）。本體見 factory/line/theme_tag.py。"""
    return _f_theme_tag._get_theme_tag(industry, yf_industry, yf_sector, sid, _THEME_TAG_BY_SID)


def calculate_stock_data(sid, name, industry, df_prices, df_inst, force_show=False, yf_info=None):
    try:
        if df_prices is not None and not df_prices.empty:
            if 'Close' not in df_prices.columns:
                df_prices = normalize_finmind_price_df(df_prices)

        if df_prices is None or df_prices.empty or len(df_prices) < 2:
            if force_show:
                return {
                    "stock_id": sid, "stock_name": name, "industry": industry,
                    "close": "無資料", "volume": 0, "inst_buy": 0,
                    "foreign_buy": 0, "trust_buy": 0, "ma5": 0, "ma30": 0,
                    "action": "靜候觀察", "target_price": 0, "stop_loss": 0,
                    "stop_loss_fixed": 0, "atr14": 0, "atr_pct": 0.0, "stop_loss_mode": "N/A",
                    "ma10": 0, "rsi14": 50.0, "vol_ratio": 1.0, "bull_align": False,
                    "chip_signal": "無買", "inst_grade": "X", "strength_score": 0,
                    "first_target": 0, "sweet_buy_low": 0, "sweet_buy_high": 0,
                    "sweet_confidence": "LOW",
                    "theme_tag": _get_theme_tag(industry, sid=sid),
                    "ma5_breakout_day": 0, "breakout_label": "", "ma5_above_ma10_days": 0,
                    "price_date": "0000-00-00",
                }
            return None

        df_prices = df_prices.dropna(subset=['Close', 'Volume'])
        if df_prices.empty:
            return None

        latest = df_prices.iloc[-1]
        close_price = round(float(latest['Close']), 2)
        ma5 = round(float(df_prices['Close'].rolling(window=5).mean().iloc[-1]), 2) if len(df_prices) >= 5 else close_price
        ma30 = round(float(df_prices['Close'].rolling(window=30).mean().iloc[-1]), 2) if len(df_prices) >= 30 else close_price
        vol_lots = int(float(latest['Volume']) / 1000) if pd.notna(latest['Volume']) else 0

        # V8.5 新增技術指標（零 API 消耗，由 yfinance 資料計算）
        ma10 = round(float(df_prices['Close'].rolling(window=10).mean().iloc[-1]), 2) if len(df_prices) >= 10 else ma5
        vol_ma5 = df_prices['Volume'].rolling(window=5).mean().iloc[-1]
        vol_ratio = round(float(latest['Volume']) / float(vol_ma5), 2) if (pd.notna(vol_ma5) and vol_ma5 > 0) else 1.0
        rsi14 = _calc_rsi14(df_prices['Close'])
        bull_align = bool(ma5 > ma10 and ma10 > ma30)

        # 🆕 V8.7 Joe：MA5 突破日數追蹤（零 API）
        breakout_info = _calc_ma5_breakout(df_prices)
        ma5_breakout_day    = breakout_info["ma5_breakout_day"]
        breakout_label      = breakout_info["breakout_label"]
        ma5_above_ma10_days = breakout_info["ma5_above_ma10_days"]

        # 🆕 V8.8 PLAN G-v2：趨勢品質（零 API）
        trend_info       = _calc_trend_quality(df_prices)
        trend_quality    = trend_info["trend_quality"]
        above_ma5_streak = trend_info["above_ma5_streak"]
        low_guard_today  = trend_info["low_guard_today"]
        bottom_rising    = trend_info["bottom_rising"]

        # 🎯 V7.1 籌碼細分核心邏輯（完整保留）
        inst_buy_30d = 0
        foreign_buy_30d = 0
        trust_buy_30d = 0

        if not df_inst.empty:
            df_inst['net_buy'] = df_inst.get('buy', 0) - df_inst.get('sell', 0)
            inst_buy_30d = int(df_inst['net_buy'].sum() / 1000)

            if 'name' in df_inst.columns:
                mask_foreign = df_inst['name'].astype(str).str.contains('外資|外陸資|Foreign', case=False, na=False)
                mask_trust = df_inst['name'].astype(str).str.contains('投信|Investment_Trust|Trust', case=False, na=False)
                foreign_buy_30d = int(df_inst[mask_foreign]['net_buy'].sum() / 1000)
                trust_buy_30d = int(df_inst[mask_trust]['net_buy'].sum() / 1000)

        # V8.5 籌碼分級標籤
        chip_signal = (
            "雙買" if foreign_buy_30d > 0 and trust_buy_30d > 0
            else "投信單買" if trust_buy_30d > 0
            else "外資單買" if foreign_buy_30d > 0
            else "無買"
        )
        inst_grade = (
            "S" if inst_buy_30d >= 5000
            else "A" if inst_buy_30d >= 1000
            else "B" if inst_buy_30d >= 500
            else "C" if inst_buy_30d > 0
            else "X"
        )

        # V8.8 強勢評分（0-100，技術40 + 量能25 + 籌碼35 + 趨勢品質G最高12）
        trend_bonus = {"STRONG": 12, "HEALTHY": 8, "WATCH": 3, "WEAK": 0}.get(trend_quality, 0)
        strength_score = min(100,
            _calc_technical_score(close_price, ma5, ma10, ma30, rsi14)
            + _calc_volume_score(vol_lots, vol_ratio)
            + _calc_chip_score(inst_buy_30d, foreign_buy_30d, trust_buy_30d)
            + trend_bonus
        )

        # 🆕 V8.8 PLAN I：突破天數加分（最高 +8，min 封頂）
        breakout_bonus = (
            8 if ma5_breakout_day >= 8 else
            5 if ma5_breakout_day >= 5 else
            3 if ma5_breakout_day >= 3 else
            1 if ma5_breakout_day >= 1 else 0
        )
        strength_score = min(100, strength_score + breakout_bonus)

        # 🆕 V8.9 任務3：大盤環境降權（空頭/中性時 score×factor，抑制排序與猛虎晉升）
        strength_score = int(min(100, round(strength_score * _SCORE_FACTOR)))

        action = "買入加碼" if close_price >= ma5 and inst_buy_30d > 0 else "靜候觀察"

        # 🆕 V8.7 Joe：三段式甜蜜點（依 RSI + 量比動態調整）
        ma_top = max(ma5, ma10)
        if rsi14 >= 65 and vol_ratio >= 2.0:
            sweet_buy_low  = round(ma_top * 1.000, 2)
            sweet_buy_high = round(ma_top * 1.012, 2)
            sweet_confidence = "HIGH"
        elif rsi14 < 50 and vol_ratio < 1.0:
            sweet_buy_low  = round(ma_top * 0.982, 2)
            sweet_buy_high = round(ma_top * 1.000, 2)
            sweet_confidence = "LOW"
        else:
            sweet_buy_low  = round(ma_top * 0.992, 2)
            sweet_buy_high = round(ma_top * 1.008, 2)
            if 50 <= rsi14 <= 65 and vol_ratio >= 1.5 and bull_align:
                sweet_confidence = "HIGH"
            else:
                sweet_confidence = "MID"
        first_target = round(close_price * 1.15, 2)

        # 🆕 V8.9 任務2：波動度調整停損（ATR×2，取代固定 ×0.9；護欄 -6%~-15%）
        stop_loss_fixed = round(close_price * 0.9, 2)
        atr14, atr_mode = _calc_atr14(df_prices)
        if atr14 and atr14 > 0 and close_price > 0:
            raw_stop = close_price - 2.0 * atr14
            lower_bound = close_price * 0.85   # 最深 -15%
            upper_bound = close_price * 0.94   # 最淺 -6%
            stop_loss_val = round(min(upper_bound, max(lower_bound, raw_stop)), 2)
            stop_loss_mode = atr_mode
        else:
            stop_loss_val = stop_loss_fixed
            stop_loss_mode = "N/A"
        atr_pct = round(atr14 / close_price * 100, 2) if (atr14 and close_price > 0) else 0.0

        yf_ind = (yf_info or {}).get("industry", "")
        yf_sec = (yf_info or {}).get("sector", "")
        theme_tag = _get_theme_tag(industry, yf_ind, yf_sec, sid=sid)

        return {
            "stock_id": sid, "stock_name": name, "industry": industry,
            "close": close_price, "volume": vol_lots,
            "inst_buy": inst_buy_30d, "foreign_buy": foreign_buy_30d, "trust_buy": trust_buy_30d,
            "ma5": ma5, "ma30": ma30, "action": action,
            "target_price": round(close_price * 1.5, 2),
            "stop_loss": stop_loss_val,
            "stop_loss_fixed": stop_loss_fixed,
            "atr14": atr14,
            "atr_pct": atr_pct,
            "stop_loss_mode": stop_loss_mode,
            "first_target": first_target,
            "sweet_buy_low": sweet_buy_low,
            "sweet_buy_high": sweet_buy_high,
            "theme_tag": theme_tag,
            "ma10": ma10,
            "rsi14": rsi14,
            "vol_ratio": vol_ratio,
            "bull_align": bull_align,
            "chip_signal": chip_signal,
            "inst_grade": inst_grade,
            "strength_score": strength_score,
            "sweet_confidence":    sweet_confidence,
            "ma5_breakout_day":    ma5_breakout_day,
            "breakout_label":      breakout_label,
            "ma5_above_ma10_days": ma5_above_ma10_days,
            "trend_quality":       trend_quality,
            "above_ma5_streak":    above_ma5_streak,
            "low_guard_today":     low_guard_today,
            "bottom_rising":       bottom_rising,
            "price_date":          str(df_prices.index[-1])[:10],
        }
    except Exception:
        if force_show:
            return {
                "stock_id": sid, "stock_name": name, "industry": industry,
                "close": "計算異常", "volume": 0, "inst_buy": 0,
                "foreign_buy": 0, "trust_buy": 0, "ma5": 0, "ma30": 0,
                "action": "靜候觀察", "target_price": 0, "stop_loss": 0,
                "stop_loss_fixed": 0, "atr14": 0, "atr_pct": 0.0, "stop_loss_mode": "N/A",
                "ma10": 0, "rsi14": 50.0, "vol_ratio": 1.0, "bull_align": False,
                "chip_signal": "無買", "inst_grade": "X", "strength_score": 0,
                "first_target": 0, "sweet_buy_low": 0, "sweet_buy_high": 0,
                "sweet_confidence": "LOW",
                "theme_tag": _get_theme_tag(industry, sid=sid),
                "ma5_breakout_day": 0, "breakout_label": "", "ma5_above_ma10_days": 0,
                "trend_quality": "N/A", "above_ma5_streak": 0,
                "low_guard_today": False, "bottom_rising": False,
                "price_date": "0000-00-00",
            }
        return None


# =====================================================================
# 🧪 2027Q1 L2 乾跑模式（RADAR_DRY_RUN=1，right_tech_spec.md §7）
#    寫檔全改 RADAR_OUT_DIR（預設 _dryrun/<時間戳>/）；不寫記憶海（改 ocean_history.preview.json）、
#    不寫正式 finmind_cache.json／log_report.json、不呼叫 git_sync；結束時寫 dryrun_summary.json。
#    正式模式（未設變數）out_path／in_path 原樣回傳檔名，行為與 V9.8 相同。
# =====================================================================
DRYRUN_SUMMARY_FILE = "dryrun_summary.json"
OCEAN_PREVIEW_FILE = "ocean_history.preview.json"
_dry_started_at = ""
_dry_ocean_sha_before = ""


def _dry_ocean_source() -> str:
    """乾跑時被保護的正式記憶海路徑（RADAR_INPUT_DIR 下）。"""
    from factory.warehouse.paths import input_dir
    return os.path.join(input_dir(), HISTORY_FILE)


def _finish_dry_run(output, status, exit_code=0, latest_trade_date=""):
    """乾跑收尾：寫 dryrun_summary.json（不推送）。output 可為 None（中止於產出戰報前）。"""
    from factory.warehouse.paths import sha256_of
    from factory.shipping.dryrun_summary import build_dryrun_summary
    from factory import pool_keys as K
    layers = K.POOL_LAYERS if (output or {}).get("pool_scheme") == K.POOL_SCHEME else POOL_LAYERS
    summary = build_dryrun_summary(
        output,
        started_at=_dry_started_at,
        finished_at=(datetime.utcnow() + timedelta(hours=8)).strftime("%Y-%m-%d %H:%M:%S"),
        exit_code=exit_code, status=status,
        api_calls=_api_calls_count, cache_hits=_cache_hits_count,
        latest_trade_date=latest_trade_date,
        pool_layers=layers, legacy_membership=K.LEGACY_MEMBERSHIP,
        ocean_sha256_before=_dry_ocean_sha_before,
        ocean_sha256_after=sha256_of(_dry_ocean_source()),
        run_stats_keys={K.KEY_THEME_LINE: "theme_line", K.KEY_MOMENTUM: "momentum"},
        report_sha256=sha256_of(out_path("plum_blossom_data.json")))      # 戰報已先寫出；摘要記下它的雜湊
    try:
        with open(out_path(DRYRUN_SUMMARY_FILE), 'w', encoding='utf-8') as f:
            json.dump(summary, f, ensure_ascii=False, indent=2)
        print(f"  - 🧪 乾跑摘要已寫出：{out_path(DRYRUN_SUMMARY_FILE)}（不推送、不寫正式記憶海）")
    except Exception as e:
        print(f"  - ⚠️ 乾跑摘要寫出失敗：{e}")
    return summary


def _dashboard_signal_stats(pools, pool_scheme=None):
    """儀表板僅計正式卡。舊戰報卡沒有 signal_mode 時沿用原統計。"""
    from factory import pool_keys as K

    if pool_scheme == K.POOL_SCHEME:
        excluded = {K.KEY_MOMENTUM, K.KEY_RESERVE, K.KEY_MIGRATION, K.KEY_UNIVERSE}
        hedge = K.KEY_HEDGE
        default_mode = None
    elif pool_scheme is None:
        excluded = {K.LEGACY_KEY_OCEAN, K.LEGACY_KEY_KAWA}
        hedge = K.LEGACY_KEY_JIEFU
        default_mode = "live"
    else:
        raise ValueError(f"未知 pool_scheme: {pool_scheme!r}")

    ratio = {"buy": 0, "watch": 0}
    by_pool = {}
    for key, cards in pools.items():
        if key in excluded:
            continue
        live = [c for c in cards if c.get("signal_mode", default_mode) == "live"]
        if not live:
            continue
        buys = sum(c.get("action") == "買入加碼" for c in live)
        by_pool[key] = {"total": len(live), "buy": buys}
        if key != hedge:
            ratio["buy"] += buys
            ratio["watch"] += len(live) - buys
    return ratio, by_pool


def _publish_report(output, pools, market_pool, taiwan_time, latest_trade_date):
    """寫戰報、快取與日誌；乾跑寫摘要後結束，正式執行交給 git_sync。新舊池共用。
    market_pool 為未截斷的全市場命中清單（低分股快取以它為準）。"""
    global _stocks_processed_count
    _dry = is_dry_run()
    if _dry:
        output["dry_run"] = True
    report_digest = None
    if not _dry and output.get("pool_scheme") == "2027Q1":
        import hashlib
        raw = json.dumps(output, ensure_ascii=False, indent=2, allow_nan=False).replace("\n", os.linesep).encode()
        with open(out_path("plum_blossom_data.json"), "wb") as f:
            f.write(raw)
        report_digest = hashlib.sha256(raw).hexdigest()
    else:
        with open(out_path("plum_blossom_data.json"), 'w', encoding='utf-8') as f:
            json.dump(output, f, ensure_ascii=False, indent=2)

    _save_cache_to_disk()
    print(f"  - 💾 快取最終寫盤完成，共 {len(_finmind_cache)} 筆（下次執行可直接命中）")

    # 🆕 V8.8 PLAN H：寫入低分股預篩快取（供下次排程跳過 strength_score < 15 的個股）
    _ts_now = time.time()
    _new_result_cache = {
        s["stock_id"]: {"strength_score": s.get("strength_score", 0), "ts": _ts_now}
        for s in market_pool
    }
    try:
        with open(out_path(RESULT_CACHE_FILE), 'w', encoding='utf-8') as f:
            json.dump(_new_result_cache, f, ensure_ascii=False)
        print(f"  - 💾 低分股快取寫盤完成，共 {len(_new_result_cache)} 筆")
    except Exception:
        print("  - ⚠️ 低分股快取寫盤失敗（不影響主流程）")

    _stocks_processed_count = sum(len(v) for v in pools.values())

    stats, ratio = output["dashboard_stats"], output["dashboard_stats"]["action_ratio"]
    _write_log_report(taiwan_time, stocks_processed=_stocks_processed_count, status="Success",
                      **({"report_sha256": report_digest} if report_digest is not None else {}))

    print(f"\n🎉 掃描完成！本次共消耗 FinMind API {_api_calls_count} 次（快取命中 {_cache_hits_count} 次）")
    print(f"   {RADAR_VERSION} 儀表板數據：產業 {len(stats['industry_distribution'])} 類、魚池多空 {ratio['buy']}/{ratio['watch']}、處理 {_stocks_processed_count} 檔")

    # 🧪 乾跑：寫摘要後結束，不呼叫 git_sync、不寫 push_status
    if _dry:
        _finish_dry_run(output, "Success", latest_trade_date=latest_trade_date)
        return

    # 🆕 V7.9：本地執行時自動呼叫 git_sync.py 推送戰報
    if not os.environ.get("GITHUB_ACTIONS"):
        push_status = "OK"
        try:
            git_sync_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "git_sync.py")
            # 逾時需涵蓋 git_sync 的推送鎖等待（最多 180 秒）＋ 實際推送時間
            result = subprocess.run([sys.executable, git_sync_path, "--entry", "Daily"], check=False, timeout=SYNC_TIMEOUT_SECONDS)
            if result.returncode != 0:
                push_status = "FAILED"
                print(f"  ⚠️ 戰報已產出，交付未完成（git_sync.py 結束碼 {result.returncode}）；請勿重跑本程式，待獨立核准後接手")
        except subprocess.TimeoutExpired:
            push_status = "TIMEOUT"
            print(f"  ⚠️ git_sync.py 超過 {SYNC_TIMEOUT_SECONDS} 秒未完成，交付狀態不明；先做恢復檢查，勿重跑本程式")
        except Exception as e:
            push_status = "ERROR"
            print(f"  ⚠️ 戰報已產出，git_sync.py 呼叫失敗：{e}")
        _write_push_status(push_status, taiwan_time)
        return 0 if push_status == "OK" else EXIT_DELIVERY_OPEN


def _pool_scheme():
    """本次執行的魚池版本。正式執行只看 config；環境變數只在乾跑有效。"""
    from factory import config as C, pool_keys as K
    scheme = C.RADAR_POOL_SCHEME
    if is_dry_run():
        scheme = os.environ.get("RADAR_POOL_SCHEME") or scheme
    if scheme not in (None, K.POOL_SCHEME):
        raise ValueError(f"未知 RADAR_POOL_SCHEME：{scheme!r}")
    return scheme


def main():
    global _finmind_cache, _SCORE_FACTOR, _finmind_stop
    global _dry_started_at, _dry_ocean_sha_before

    _dry = is_dry_run()
    if _dry:
        from factory.warehouse.paths import sha256_of, out_dir, input_dir
        _dry_started_at = (datetime.utcnow() + timedelta(hours=8)).strftime("%Y-%m-%d %H:%M:%S")
        _dry_ocean_sha_before = sha256_of(_dry_ocean_source())
        print(f"🧪 乾跑模式：輸出 → {out_dir()}；唯讀輸入 ← {input_dir()}（不寫記憶海、不推送）")

    # 讀取手動強制執行標籤
    force_run_flag = os.environ.get("FORCE_RUN") == "true"

    # 🆕 V7.9：例假日檢查（台灣時間，週六=5、週日=6 自動跳出）
    _check_time = datetime.utcnow() + timedelta(hours=8)
    if _check_time.weekday() >= 5 and not _dry:   # 乾跑略過週末檢查（v3 §14）
        day_name = "週六" if _check_time.weekday() == 5 else "週日"
        if force_run_flag:
            print(f"⚠️ [例外狀況] 今日為 {day_name}（{_check_time.strftime('%Y-%m-%d')}），但偵測到指揮官強制執行指令，系統繞過休市檢查。")
            # 繼續往下執行，不 return
        else:
            print(f"📅 今日為 {day_name}（{_check_time.strftime('%Y-%m-%d')}），例假日不執行，Radar 休息。")
            _write_log_report(_check_time, status="Skipped-Holiday")
            return

    print(f"🌊 啟動彼夫有責戰情室 ({RADAR_VERSION}：{RADAR_VERSION_NOTE})...")

    # ── 載入本地快取（含 TTL 清理） ─────────────────────────────────────
    # 🆕 V7.8：啟動時自動清除超過 CACHE_TTL_HOURS 的過期資料
    try:
        if os.path.exists(in_path(CACHE_FILE)):
            with open(in_path(CACHE_FILE), 'r', encoding='utf-8') as f:
                raw_cache = json.load(f)
            cutoff = datetime.utcnow() - timedelta(hours=CACHE_TTL_HOURS)
            cleaned = {}
            for k, v in raw_cache.items():
                if isinstance(v, dict) and "ts" in v:
                    try:
                        if datetime.fromisoformat(v["ts"]) >= cutoff:
                            cleaned[k] = v
                    except Exception:
                        pass
                elif isinstance(v, list):
                    cleaned[k] = v  # 舊格式：保留，下次命中時自動升級格式
            _finmind_cache = cleaned
            expired = len(raw_cache) - len(cleaned)
            print(f"  - 📦 快取載入：{len(cleaned)} 筆有效（清除 {expired} 筆過期 >24h）")
        else:
            print("  - 📦 無現有快取，本次將從零建立")
    except Exception:
        _finmind_cache = {}
        print("  - ⚠️ 快取讀取失敗，使用空快取繼續執行")

    # 🆕 V8.8 PLAN H：載入前日低分股快取（TTL 24h）
    _result_cache: dict = {}
    try:
        if os.path.exists(in_path(RESULT_CACHE_FILE)):
            with open(in_path(RESULT_CACHE_FILE), 'r', encoding='utf-8') as f:
                _rc_raw = json.load(f)
            _cutoff_ts = time.time() - 86400  # 24 小時
            _result_cache = {k: v for k, v in _rc_raw.items()
                             if isinstance(v, dict) and v.get("ts", 0) >= _cutoff_ts}
            print(f"  - 📦 低分股快取：{len(_result_cache)} 筆有效（TTL 24h）")
    except Exception:
        _result_cache = {}

    taiwan_time = datetime.utcnow() + timedelta(hours=8)
    today_str = taiwan_time.strftime("%Y-%m-%d")
    start_30d = (taiwan_time - timedelta(days=45)).strftime("%Y-%m-%d")
    start_60d = (taiwan_time - timedelta(days=90)).strftime("%Y-%m-%d")

    # 🧭 2027Q1 新魚池（config.RADAR_POOL_SCHEME；None＝V9.9 舊池，以下所有 q1 分支皆不執行）
    q1 = None
    if _pool_scheme():
        from factory.line.report_2027q1 import Report2027Q1
        _finmind_stop = ""
        q1 = Report2027Q1(sys.modules[__name__], today_str)
        print(f"  - 🧭 魚池版本 2027Q1：季度名單 {'缺漏或無效，精選退回無訊號' if q1.wl['fallback'] else q1.wl['quarter']}")

    # 🆕 V8.9 任務3：大盤環境判定（^TWII vs MA60）→ 設定縮倉門檻與降權因子
    market_regime = _calc_market_regime()
    _SCORE_FACTOR = market_regime["score_factor"]
    VOL_THRESHOLD = market_regime["vol_threshold"]
    VOLRATIO_THRESHOLD = market_regime["volratio_threshold"]
    RSI_CEILING = market_regime.get("rsi_ceiling", 80)  # 🆕 V9.0 A2：追高防護上限（多頭80/中性75/空頭70）
    print(f"  - 🌡️ 大盤環境：{market_regime['note']}")
    print(f"       縮倉門檻 → 量能≥{VOL_THRESHOLD}張、量比≥{VOLRATIO_THRESHOLD}、RSI<{RSI_CEILING}、強勢評分×{_SCORE_FACTOR}")

    # =====================================================================
    # 🆕 V7.5 優化③：TaiwanStockInfo 7 日快取
    # =====================================================================
    df_info = None
    try:
        if os.path.exists(in_path(INFO_CACHE_FILE)):
            with open(in_path(INFO_CACHE_FILE), 'r', encoding='utf-8') as f:
                info_cache = json.load(f)
            cache_date_str = info_cache.get("date", "2000-01-01")
            cache_date = datetime.strptime(cache_date_str, "%Y-%m-%d")
            age_days = (taiwan_time - cache_date).days
            if age_days < INFO_CACHE_EXPIRY_DAYS:
                df_info = pd.DataFrame(info_cache.get("data", []))
                print(f"  - 📋 TaiwanStockInfo 使用 {age_days} 天前快取（{cache_date_str}，尚有效，省 1 API 次）")
    except Exception:
        pass

    if df_info is None or df_info.empty:
        print("  - 📋 TaiwanStockInfo 快取已過期或不存在，重新抓取...")
        df_info = fetch_finmind("TaiwanStockInfo", "2020-01-01", today_str, "", 
                                allow=(lambda used: q1.budget.allow(used, 1)) if q1 else None)
        if not df_info.empty:
            try:
                with open(out_path(INFO_CACHE_FILE), 'w', encoding='utf-8') as f:
                    json.dump({
                        "date": today_str,
                        "data": df_info.to_dict('records')
                    }, f, ensure_ascii=False)
                print(f"  - 💾 TaiwanStockInfo 已快取至 {INFO_CACHE_FILE}（7天內免抓）")
            except Exception:
                pass

    if df_info is None or df_info.empty:
        print("❌ 無法取得股票清單，終止執行")
        if _dry:
            _finish_dry_run(None, "Failed-NoInfo", exit_code=EXIT_NOT_PRODUCED)
        return EXIT_NOT_PRODUCED

    name_map = dict(zip(df_info['stock_id'].astype(str), df_info['stock_name']))
    industry_map = dict(zip(df_info['stock_id'].astype(str), df_info['industry_category']))
    market_map = dict(zip(df_info['stock_id'].astype(str), df_info['type']))

    # 🆕 V8.7 Grace：yfinance industry/sector 批量快取（7日更新，零 FinMind API）
    YF_INFO_CACHE_FILE = "yf_info_cache.json"
    yf_industry_map = {}
    yf_sector_map   = {}
    try:
        yf_info_cache = {}
        if os.path.exists(in_path(YF_INFO_CACHE_FILE)):
            with open(in_path(YF_INFO_CACHE_FILE), 'r', encoding='utf-8') as f:
                yf_info_cache = json.load(f)
            cache_age = (taiwan_time - datetime.strptime(
                yf_info_cache.get("date", "2000-01-01"), "%Y-%m-%d")).days
            if cache_age < 7:
                yf_industry_map = yf_info_cache.get("industry", {})
                yf_sector_map   = yf_info_cache.get("sector", {})
                print(f"  - 🏷️  yfinance info 快取命中（{cache_age}天前，省略重抓）")
            else:
                raise ValueError("快取過期")
        else:
            raise ValueError("無快取")
    except Exception:
        print("  - 🏷️  yfinance info 重新抓取（魚池核心股票）...")
        target_sids = list(set(sid for tickers in POOL_SETTINGS.values() for sid in tickers))
        for sid in target_sids[:60]:
            try:
                m_type = str(market_map.get(str(sid), "")).lower()
                suffix = ".TWO" if ("tpex" in m_type or "上櫃" in m_type or "otc" in m_type) else ".TW"
                info = yf.Ticker(f"{sid}{suffix}").info
                yf_industry_map[sid] = info.get("industry", "")
                yf_sector_map[sid]   = info.get("sector", "")
                time.sleep(0.1)
            except Exception:
                pass
        try:
            with open(out_path(YF_INFO_CACHE_FILE), 'w', encoding='utf-8') as f:
                json.dump({"date": today_str,
                           "industry": yf_industry_map,
                           "sector":   yf_sector_map}, f, ensure_ascii=False)
            print(f"  - 💾 yfinance info 快取寫出（{len(yf_industry_map)} 支）")
        except Exception:
            pass

    history = {}
    if os.path.exists(in_path(HISTORY_FILE)):
        with open(in_path(HISTORY_FILE), 'r', encoding='utf-8') as f:
            history = json.load(f)

    print("🚢 正在掃描全市場 (精準狙擊模式)...")
    pure_stocks = df_info[
        (df_info['stock_id'].str.len() == 4) &
        (df_info['stock_id'].str.isdigit()) &
        (~df_info['industry_category'].str.contains('ETF|受益憑證', na=False))
    ]
    market_sids = pure_stocks['stock_id'].tolist()

    core_sids = []
    for tickers in POOL_SETTINGS.values():
        core_sids.extend(tickers)

    # 🃏 被動卡娃魚池股票也需下載股價（純展示，不進市場掃描）
    passive_sids = [sid for tier_sids in PASSIVE_KAWA_TIERS.values() for sid in tier_sids]
    core_sids.extend(passive_sids)
    # 🔗 V9.7 題材觀察池同理（純展示，不進市場掃描）
    core_sids.extend(_theme_watch_sids())
    if q1:
        core_sids = q1.price_sids()

    all_sids = list(set(market_sids + core_sids))

    exact_tickers = []
    for sid in all_sids:
        m_type = str(market_map.get(str(sid), "")).lower()
        if "tpex" in m_type or "上櫃" in m_type or "otc" in m_type:
            exact_tickers.append(f"{sid}.TWO")
        else:
            exact_tickers.append(f"{sid}.TW")

    valid_dfs = {}
    missing_sids = []
    chunk_size = 150

    # =====================================================================
    # 🎯 Yahoo Finance 全市場粗篩段
    # =====================================================================
    print(f"  - ⚡ 啟動原生下載資料 (共 {len(exact_tickers)} 檔)...")
    for i in range(0, len(exact_tickers), chunk_size):
        chunk = exact_tickers[i:i + chunk_size]
        print(f"    📦 載入進度: {i+1} ~ {min(i+chunk_size, len(exact_tickers))} 檔...")
        try:
            data = yf.download(chunk, period="60d", progress=False, group_by='ticker', threads=False)

            if not data.empty:
                is_multi = isinstance(data.columns, pd.MultiIndex)
                for ticker in chunk:
                    sid = ticker.split(".")[0]
                    try:
                        if is_multi:
                            if ticker in data.columns.get_level_values(0):
                                df = data[ticker]
                            else:
                                df = pd.DataFrame()
                        else:
                            df = data if len(chunk) == 1 else pd.DataFrame()

                        if 'Close' in df.columns and 'Volume' in df.columns:
                            df = df.dropna(subset=['Close', 'Volume'])
                            if not df.empty and len(df) >= 30:
                                valid_dfs[sid] = df
                            else:
                                missing_sids.append(sid)
                        else:
                            missing_sids.append(sid)
                    except Exception:
                        missing_sids.append(sid)
            else:
                for ticker in chunk:
                    missing_sids.append(ticker.split(".")[0])
        except Exception:
            for ticker in chunk:
                missing_sids.append(ticker.split(".")[0])
        time.sleep(1.0)

    print(f"  - 🎯 下載完成！成功取得 {len(valid_dfs)} 檔有效股價，進入雷達濾網...")

    # 🛡️ V9.4：資料量不足即中止，不覆寫 plum_blossom_data.json、不推送
    _ok_data, _data_reason = is_market_data_sufficient(len(valid_dfs), len(exact_tickers))
    if not _ok_data:
        print("")
        print("=" * 60)
        print(f"❌ 【空跑保護觸發】{_data_reason}")
        print("   研判為網路／yfinance 整批失敗，本次中止：")
        print("   • 不覆寫 plum_blossom_data.json（保留前一輪戰報）")
        print("   • 不更新記憶海、不推送 GitHub")
        print("   • log_report 狀態改 Failed-NoData，看板與 moly.py 將據此告警")
        print("=" * 60)
        _write_log_report(taiwan_time, stocks_processed=0, status="Failed-NoData")
        if _dry:
            _finish_dry_run(None, "Failed-NoData", exit_code=EXIT_NOT_PRODUCED)
        return EXIT_NOT_PRODUCED

    # 🛡️ V9.5：全市場最新交易日（眾數），供停牌／資料落後守門比對
    latest_trade_date = _latest_trade_date(valid_dfs)
    print(f"  - 📅 全市場最新交易日：{latest_trade_date}（price_date 落後或當日量 0 → 訊號暫停）")

    # =====================================================================
    # 🎯 V7.5 混合引擎核心（市場掃描段）
    # =====================================================================
    market_pool = []
    added_market_sids = set()
    yf_skipped_ma5 = 0
    yf_skipped_volratio = 0
    yf_passed_filter = 0
    yf_skipped_chip = 0   # 🆕 V9.0 A1：籌碼方向閘門攔截數
    yf_skipped_rsi = 0    # 🆕 V9.0 A2：追高防護攔截數
    yf_skipped_stale = 0  # 🆕 V9.5：停牌／資料落後守門攔截數
    yf_skipped_vol = yf_skipped_ma30 = 0

    for sid in set(market_sids):
        # 🆕 V8.8 PLAN H：前日低分股預篩（strength_score < 15 直接略過）
        _cached_result = _result_cache.get(sid, {})
        if _cached_result.get("strength_score", 100) < 15:
            continue

        df_yf = valid_dfs.get(sid)
        if df_yf is None or df_yf.empty:
            continue
        if sid in added_market_sids:
            continue
        try:
            latest_yf = df_yf.iloc[-1]
            close_yf = float(latest_yf['Close'])
            vol_lots_yf = float(latest_yf['Volume']) / 1000

            # 第一關：量能門檻（V8.9 任務3：依大盤環境動態調整，多頭2000/中性2500/空頭3000）
            if vol_lots_yf < VOL_THRESHOLD:
                yf_skipped_vol += 1
                continue

            # 第二關：收盤 > MA30（趨勢確認）
            ma30_yf = float(df_yf['Close'].rolling(window=30).mean().iloc[-1])
            if close_yf <= ma30_yf:
                yf_skipped_ma30 += 1
                continue

            # 第三關：收盤 >= MA5（action 前置預判）
            ma5_yf = float(df_yf['Close'].rolling(window=5).mean().iloc[-1]) if len(df_yf) >= 5 else close_yf
            if close_yf < ma5_yf:
                yf_skipped_ma5 += 1
                continue

            # 🆕 V8.8 PLAN F + V8.9 任務3：第四關量比門檻（依大盤環境，多頭1.2/中性1.35/空頭1.5）
            vol_ma5_yf = float(df_yf['Volume'].rolling(window=5).mean().iloc[-1])
            vol_ratio_yf = float(df_yf['Volume'].iloc[-1]) / vol_ma5_yf if vol_ma5_yf > 0 else 1.0
            if vol_ratio_yf < VOLRATIO_THRESHOLD:
                yf_skipped_volratio += 1
                continue

            yf_passed_filter += 1
            if q1:
                df_i, blocked = q1.fetch_momentum(start_30d, sid)
                if blocked:   # 沒有籌碼資料就不能過 A1，不入池
                    continue
            else:
                df_i = fetch_finmind("TaiwanStockInstitutionalInvestorsBuySell", start_30d, today_str, sid)
            time.sleep(0.2)

            ind = industry_map.get(sid, "未知產業")
            s_data = calculate_stock_data(
                sid, name_map.get(sid, sid), ind, df_yf, df_i,
                yf_info={"industry": yf_industry_map.get(sid, ""),
                          "sector":   yf_sector_map.get(sid, "")})
            if s_data and s_data['action'] == "買入加碼":
                s_data = _apply_trading_halt_guard(s_data, latest_trade_date)
                if s_data.get("signal_paused"):
                    yf_skipped_stale += 1
                    continue
                ok_gate, gate_reason = _passes_ocean_gates(s_data, RSI_CEILING)
                if not ok_gate:
                    if gate_reason == "chip":
                        yf_skipped_chip += 1
                    else:
                        yf_skipped_rsi += 1
                    continue
                market_pool.append(s_data)
                added_market_sids.add(sid)
        except Exception:
            continue

    print(f"  - 📊 MA5 預篩：攔截 {yf_skipped_ma5} 支，量比第四關攔截 {yf_skipped_volratio} 支，{yf_passed_filter} 支進入籌碼精篩")
    print(f"  - 🆕 V9.0 籌碼方向閘門攔截 {yf_skipped_chip} 支、追高防護(RSI≥{RSI_CEILING})攔截 {yf_skipped_rsi} 支")
    print(f"  - 🆕 V9.5 停牌／資料落後守門攔截 {yf_skipped_stale} 支")

    # V8.5：汪洋大魚依強勢評分由高到低排序
    market_pool.sort(key=lambda x: x.get('strength_score', 0), reverse=True)

    # 🎯 V7 核心升級：Date-Lock 日期防呆機制與向下相容
    today_ocean_sids = [s['stock_id'] for s in market_pool]

    new_history, promoted_sids, guard = merge_ocean_history(history, today_ocean_sids, today_str)
    for sid in ([] if q1 else promoted_sids):   # 2027Q1 無猛虎池
        if sid not in POOL_SETTINGS["🐅 三日成猛虎水池"]:
            POOL_SETTINGS["🐅 三日成猛虎水池"].append(sid)

    # 🆕 V8.8 PLAN J：猛虎池精銳上限 8 支（依強勢評分排序）
    TIGER_MAX = 8
    if len(POOL_SETTINGS["🐅 三日成猛虎水池"]) > TIGER_MAX:
        _mpool_score = {r["stock_id"]: r.get("strength_score", 0) for r in market_pool}
        POOL_SETTINGS["🐅 三日成猛虎水池"] = sorted(
            POOL_SETTINGS["🐅 三日成猛虎水池"],
            key=lambda s: _mpool_score.get(s, 0),
            reverse=True
        )[:TIGER_MAX]
        print(f"  - 🐅 猛虎池縮圈：保留前 {TIGER_MAX} 支（依強勢評分）")

    # =====================================================================
    # 🆕 V9.3 姊夫爆發小魚池：貴金屬 ETF 固定池（V9.2 動態篩選已移除）
    # =====================================================================
    POOL_SETTINGS["🔥 姊夫爆發小魚池"] = list(JIEFU_ETF_POOL)
    if not q1:
        print(f"  - 🔥 姊夫魚池（V9.3 ETF固定池：貴金屬 4 檔）：{JIEFU_ETF_POOL}"
          f"｜停損停利依商品分級、訊號採技術雙確認（不吃法人條件）")

    if guard and guard[0] == "shrank":
        print(f"  - 🛡️ 記憶海異常縮水（{len(history)} → {guard[1]} 支）：維持原狀，不覆寫既有累計")
    elif guard and guard[0] == "empty_day":
        print(f"  - 🛡️ 汪洋大魚 0 支：記憶海保留既有累計 {len(new_history)} 支，本日無新增")

    # 🧪 乾跑：合併結果寫 ocean_history.preview.json，正式記憶海不動（G9 以 SHA-256 驗證）
    with open(out_path(OCEAN_PREVIEW_FILE if _dry else HISTORY_FILE), 'w', encoding='utf-8') as f:
        json.dump(new_history, f, ensure_ascii=False, indent=2)

    if q1:
        output = {
            "last_updated": taiwan_time.strftime("%Y/%m/%d %H:%M"),
            **q1.build(
                dfs=valid_dfs, latest=latest_trade_date, market_pool=market_pool, history=new_history,
                regime=market_regime, name_map=name_map, industry_map=industry_map, market_map=market_map,
                yf_ind=yf_industry_map, yf_sec=yf_sector_map, start_30d=start_30d, start_60d=start_60d,
                gates={"entered": yf_passed_filter,   # 通過四關粗篩、進入籌碼精篩的檔數
                       "coarse": {"vol": yf_skipped_vol, "ma30": yf_skipped_ma30, "ma5": yf_skipped_ma5,
                                  "volratio": yf_skipped_volratio},
                       "gates": {"chip": yf_skipped_chip, "rsi": yf_skipped_rsi, "stale": yf_skipped_stale}}),
            "api_cost_estimate": f"本次執行約消耗 {_api_calls_count} 次 FinMind API（快取節省不計入）",
        }
        return _publish_report(output, output["pools"], market_pool, taiwan_time, latest_trade_date)

    # =====================================================================
    # 🎯 V7.5 魚池監控段
    # =====================================================================
    final_data_structure = {}
    for pool_name, tickers in POOL_SETTINGS.items():
        if pool_name == "🐅 三日成猛虎水池" and not tickers:
            continue
        print(f"🔍 監控中: {pool_name}...")
        results = []
        seen_in_pool = set()
        for sid in tickers:
            if sid in seen_in_pool:
                continue

            df_price_to_use = valid_dfs.get(sid)
            if df_price_to_use is None or df_price_to_use.empty:
                print(f"      - Yahoo 未命中，啟動 {sid} 雙重火力補抓（Yahoo 備援）...")
                df_price_to_use = download_yf_data_single(sid, market_map)
                if df_price_to_use is None or df_price_to_use.empty:
                    print(f"      - Yahoo 備援失敗，改用 FinMind 股價（{sid}）...")
                    df_price_to_use = fetch_finmind("TaiwanStockPrice", start_60d, today_str, sid)

            df_i = fetch_finmind("TaiwanStockInstitutionalInvestorsBuySell", start_30d, today_str, sid)

            ind = industry_map.get(sid, "未分類")
            s_data = calculate_stock_data(
                sid, name_map.get(sid, sid), ind, df_price_to_use, df_i,
                force_show=True,
                yf_info={"industry": yf_industry_map.get(sid, ""),
                          "sector":   yf_sector_map.get(sid, "")})
            if s_data:
                if pool_name == "🔥 姊夫爆發小魚池":
                    s_data = _apply_jiefu_risk_params(s_data)
                    s_data = _apply_jiefu_etf_signal(s_data)
                s_data = _apply_trading_halt_guard(s_data, latest_trade_date)
                results.append(s_data)
                seen_in_pool.add(sid)
            time.sleep(0.5)
        final_data_structure[pool_name] = results

    # =====================================================================
    # 🃏 被動卡娃魚池（display-only：純展示被動元件觀察名單，分三層 Tier）
    #    不參與汪洋大魚篩選、不影響猛虎池晉升、不計入儀表板多空統計
    # =====================================================================
    passive_results = []
    print(f"🃏 監控中: {PASSIVE_KAWA_POOL_NAME}（被動元件觀察，純展示不篩選）...")
    for tier_name, tier_sids in PASSIVE_KAWA_TIERS.items():
        for sid in tier_sids:
            df_price_to_use = valid_dfs.get(sid)
            if df_price_to_use is None or df_price_to_use.empty:
                df_price_to_use = download_yf_data_single(sid, market_map)
                if df_price_to_use is None or df_price_to_use.empty:
                    df_price_to_use = fetch_finmind("TaiwanStockPrice", start_60d, today_str, sid)

            df_i = fetch_finmind("TaiwanStockInstitutionalInvestorsBuySell", start_30d, today_str, sid)

            ind = industry_map.get(sid, "被動元件")
            s_data = calculate_stock_data(
                sid, name_map.get(sid, sid), ind, df_price_to_use, df_i,
                force_show=True,
                yf_info={"industry": yf_industry_map.get(sid, ""),
                          "sector":   yf_sector_map.get(sid, "")})
            if s_data:
                s_data = _apply_trading_halt_guard(s_data, latest_trade_date)
                s_data["tier"] = tier_name
                s_data["closes_21d"] = _recent_closes(df_price_to_use)  # V9.7：供題材連動
                passive_results.append(s_data)
            time.sleep(0.5)
    final_data_structure[PASSIVE_KAWA_POOL_NAME] = passive_results

    # =====================================================================
    # 🔗 V9.7 題材觀察池（display-only，同被動卡娃規格；輸出至頂層 theme_watch）
    #    不放進 final_data_structure，故不影響魚池渲染、猛虎晉升與儀表板統計
    # =====================================================================
    theme_watch_out = {}
    _theme_card_memo = {}   # 同一代碼跨題材只算一次
    print(f"🔗 監控中: 題材觀察池 {len(THEME_WATCH)} 大題材（純展示不篩選）...")
    for theme_name, cfg in THEME_WATCH.items():
        cards = []
        for group_name, g_sids in cfg["groups"].items():
            for sid in g_sids:
                if sid not in _theme_card_memo:
                    df_price_to_use = valid_dfs.get(sid)
                    if df_price_to_use is None or df_price_to_use.empty:
                        df_price_to_use = download_yf_data_single(sid, market_map)
                        if df_price_to_use is None or df_price_to_use.empty:
                            df_price_to_use = fetch_finmind("TaiwanStockPrice", start_60d, today_str, sid)
                    df_i = fetch_finmind("TaiwanStockInstitutionalInvestorsBuySell", start_30d, today_str, sid)
                    ind = industry_map.get(sid, theme_name)
                    s_data = calculate_stock_data(
                        sid, name_map.get(sid, sid), ind, df_price_to_use, df_i,
                        force_show=True,
                        yf_info={"industry": yf_industry_map.get(sid, ""),
                                  "sector":   yf_sector_map.get(sid, "")})
                    if s_data:
                        s_data = _apply_trading_halt_guard(s_data, latest_trade_date)
                        s_data["closes_21d"] = _recent_closes(df_price_to_use)
                    _theme_card_memo[sid] = s_data
                    time.sleep(0.5)
                base = _theme_card_memo.get(sid)
                if base:
                    card = dict(base)
                    card["theme"] = theme_name
                    card["subcat"] = group_name
                    cards.append(card)
        theme_watch_out[theme_name] = {"icon": cfg["icon"], "stocks": cards}
    print(f"  - 🔗 題材觀察池完成：{len(_theme_card_memo)} 檔（{len(THEME_WATCH)} 大題材）")

    final_data_structure["🌊 汪洋大魚"] = market_pool

    # =====================================================================
    # 🏗️ V9.8 四層＋標記：持續性徽章與跨池主身分（只加欄位，不改訊號／名單／統計）
    # =====================================================================
    for s in market_pool:
        badge = _persistence_badge(new_history.get(s['stock_id']), today_str)
        if badge:
            s['persistence_badge'] = badge
    _primary = _assign_primary_pool(final_data_structure, theme_watch_out)
    print(f"  - 🏗️ V9.8 主身分歸屬完成：{len(_primary)} 檔（避險＞核心＞題材＞汪洋＞候補）")

    # =====================================================================
    # 🎯 V7.6 前端儀表板數據預計算
    # =====================================================================
    industry_counter = {}
    for s in market_pool:
        ind = s.get('industry', '未分類')
        industry_counter[ind] = industry_counter.get(ind, 0) + 1
    industry_dist = [{'industry': k, 'count': v}
                     for k, v in sorted(industry_counter.items(), key=lambda x: -x[1])[:12]]

    # 現行產出仍用舊池。Q1 建表接軌時由產出端明傳 pool_scheme。
    action_ratio, pool_buy_stats = _dashboard_signal_stats(final_data_structure)

    dashboard_stats = {
        'industry_distribution': industry_dist,
        'action_ratio': action_ratio,
        'pool_buy_stats': pool_buy_stats,
        'ocean_total': len(market_pool),
    }

    output = {
        "last_updated": taiwan_time.strftime("%Y/%m/%d %H:%M"),
        "api_cost_estimate": f"本次執行約消耗 {_api_calls_count} 次 FinMind API（快取節省不計入）",
        "market_regime": market_regime,
        "dashboard_stats": dashboard_stats,
        "pools": final_data_structure,
        "theme_watch": theme_watch_out,   # 🔗 V9.7 題材觀察池（display-only）
        "pool_meta": _build_pool_meta(),  # 🏗️ V9.8 四層＋標記（layer／display_name／priority）
    }
    return _publish_report(output, final_data_structure, market_pool, taiwan_time, latest_trade_date)


if __name__ == "__main__":
    sys.exit(main())
