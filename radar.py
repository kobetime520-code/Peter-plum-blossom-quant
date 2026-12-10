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
#     ＋ 009828 中信台日韓PCB（2026-10-02 JW 指示加入，股票型產業 ETF）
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
logger = logging.getLogger('yfinance')
logger.setLevel(logging.CRITICAL)

# --- 1. 金鑰與設定區 ---
# 🆕 2026-08-01 稽核 C4：版本字串集中一處，避免啟動橫幅／完成訊息各自寫死而落後
#     （F-05：橫幅長期停在 V8.9，排錯時誤判執行版本）。升版只需改這一行。
RADAR_VERSION = "V9.8"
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
MIN_VALID_DFS = 100                           # 有效股價檔數絕對下限
MIN_VALID_DFS_RATIO = 0.30                    # 有效股價佔下載目標的比例下限

# 🐅 V9.5 猛虎晉升改滑動窗口（2026-10-18 Right）
#    累計 count 只增不減，2026-10-16 記憶海 660 支中 count≥3 達 374 支（57%），
#    門檻已失去鑑別度（猛虎池 ≈ 汪洋大魚當日前 8 名）。改為「近 28 個日曆天
#    （約 20 個掃描日）內出現 ≥3 次」才晉升；回放 08-05～10-16 該比例降至 27%、
#    猛虎池滿編日數不變。窗口只在讀取端計算，記憶海仍真·僅追加（新增 dates 欄位）。
TIGER_WINDOW_DAYS = 28
TIGER_MIN_HITS = 3

# --- 2. 魚池設定區 ---
# 🆕 V9.3：姊夫爆發小魚池由 V9.2 動態篩選改回固定清單，成員為 4 檔貴金屬期貨 ETF
#    ＋ 009828 台日韓PCB（2026-10-02 加入）
#    （名單與參數正本見 JIEFU_ETF_POOL／JIEFU_ETF_PARAMS）。不再依籌碼／趨勢動態填入。
POOL_SETTINGS = {
    "🔥 姊夫爆發小魚池": ["00635U", "00708L", "00674R", "00738U", "009828"],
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
    """V9.8：戰報頂層 pool_meta（{池鍵: {layer, display_name, priority}}），供前端分層與改名。"""
    return {k: {"layer": layer,
                "display_name": POOL_DISPLAY_NAMES.get(k, k),
                "priority": POOL_PRIORITY[k]}
            for k, layer in POOL_LAYERS.items()}


def _assign_primary_pool(pools: dict, theme_watch: dict = None) -> dict:
    """
    🏗️ V9.8 跨池主身分（純函式邏輯、零 API；V10 藍圖 A2）。

    掃描 pools 各池與 theme_watch 全部卡片，每個代碼取 POOL_PRIORITY 最小（優先）者為主身分；
    同優先序依 POOL_LAYERS 宣告順序。tag 層（猛虎）不參與競逐，但其卡片同樣寫入結果。
    每張卡片（含非主身分卡）就地寫入 card["primary_pool"]＝主身分池鍵；
    只出現在 tag 層的代碼主身分為 None。重複呼叫結果相同（冪等）。

    pools 內出現 POOL_LAYERS 未定義的池鍵 → ValueError（新增魚池須先補分層）。
    回傳 {stock_id: 主身分池鍵或 None}。
    """
    order = list(POOL_LAYERS)
    sources = []   # (池鍵, 卡片清單)
    for pool_key, cards in (pools or {}).items():
        if pool_key not in POOL_LAYERS:
            raise ValueError(f"池鍵未設定分層（POOL_LAYERS）：{pool_key}")
        sources.append((pool_key, cards or []))
    for theme in (theme_watch or {}).values():
        sources.append((THEME_WATCH_POOL_KEY, (theme or {}).get("stocks", [])))

    best = {}   # sid -> (priority, 宣告序, 池鍵)
    for pool_key, cards in sources:
        pri = POOL_PRIORITY[pool_key]
        for card in cards:
            sid = card.get("stock_id") if isinstance(card, dict) else None
            if not sid:
                continue
            best.setdefault(sid, None)
            if pri is None:
                continue
            rank = (pri, order.index(pool_key))
            if best[sid] is None or rank < best[sid][:2]:
                best[sid] = (pri, order.index(pool_key), pool_key)

    primary = {sid: (v[2] if v else None) for sid, v in best.items()}
    for _, cards in sources:
        for card in cards:
            if isinstance(card, dict) and card.get("stock_id") in primary:
                card["primary_pool"] = primary[card["stock_id"]]
    return primary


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
    """V9.7：THEME_WATCH 全部代碼（去重、保留首次出現順序）。"""
    seen = []
    for cfg in THEME_WATCH.values():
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

# =====================================================================
# 🎯 V7.4 全域快取與 API 計數器
# =====================================================================
_finmind_cache: dict = {}
_api_calls_count: int = 0      # FinMind API 實際呼叫次數（快取未命中）
_cache_hits_count: int = 0     # 🆕 V7.9：快取命中次數
_stocks_processed_count: int = 0  # 🆕 V7.9：成功處理的股票檔數
_SCORE_FACTOR: float = 1.0     # 🆕 V8.9 任務3：大盤環境降權因子（空頭縮手）


def _save_cache_to_disk():
    """🆕 V7.8：即時將記憶體快取寫入 finmind_cache.json（持久化）"""
    try:
        with open(CACHE_FILE, 'w', encoding='utf-8') as f:
            json.dump(_finmind_cache, f, ensure_ascii=False)
    except Exception:
        pass  # 寫盤失敗不中斷主流程


def _write_log_report(taiwan_time, stocks_processed=0, status="Success"):
    """🆕 V7.9：產出維運日誌 log_report.json（供 Zoey 儀表板讀取）"""
    try:
        report = {
            "last_update": taiwan_time.strftime("%Y-%m-%d %H:%M:%S"),
            "api_usage_count": _api_calls_count,
            "stocks_processed": stocks_processed,
            "cache_hits": _cache_hits_count,
            "status": status,
        }
        with open(LOG_REPORT_FILE, 'w', encoding='utf-8') as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
        print(f"  - 📝 維運日誌已寫出：{LOG_REPORT_FILE}")
    except Exception as e:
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
        with open(PUSH_STATUS_FILE, 'w', encoding='utf-8') as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"  - ⚠️ 推送狀態寫出失敗：{e}")


def fetch_finmind(dataset, start_date, end_date, data_id, retries=2):
    """
    發送 FinMind API 請求，內建本地快取機制。
    快取命中時直接回傳資料，不消耗 API 額度。
    快取 Key：{dataset}_{data_id}_{start_date}_{end_date}
    🆕 V7.7：重試邏輯完整封裝於函式內（retries=2），API 失敗或回傳非 success
             時自動等待 1 秒後重試，外部呼叫端無需再重複呼叫。
    """
    global _finmind_cache, _api_calls_count, _cache_hits_count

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
    _api_calls_count += 1
    for attempt in range(retries + 1):
        try:
            res = requests.get(url, params=params, timeout=15)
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
    return pd.DataFrame()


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


# 🎯 V7.3 新增：FinMind 股價前處理標準化函數
def normalize_finmind_price_df(df_finmind):
    """
    將 FinMind TaiwanStockPrice 的欄位名稱標準化，
    使其與 calculate_stock_data 內部邏輯相容。
    """
    if df_finmind is None or df_finmind.empty:
        return pd.DataFrame()

    df = df_finmind.copy()
    rename_map = {}
    col_lower = {c.lower(): c for c in df.columns}

    for candidate in ['close', 'closing_price', 'Close']:
        if candidate.lower() in col_lower:
            rename_map[col_lower[candidate.lower()]] = 'Close'
            break

    for candidate in ['trading_volume', 'volume', 'Volume', 'Trading_Volume']:
        if candidate.lower() in col_lower:
            rename_map[col_lower[candidate.lower()]] = 'Volume'
            break

    if rename_map:
        df = df.rename(columns=rename_map)

    if 'date' in df.columns:
        df['date'] = pd.to_datetime(df['date'])
        df = df.set_index('date').sort_index()
    elif 'Date' in df.columns:
        df['Date'] = pd.to_datetime(df['Date'])
        df = df.set_index('Date').sort_index()

    if 'Close' in df.columns:
        df['Close'] = pd.to_numeric(df['Close'], errors='coerce')
    if 'Volume' in df.columns:
        df['Volume'] = pd.to_numeric(df['Volume'], errors='coerce')

    required_cols = [c for c in ['Close', 'Volume'] if c in df.columns]
    if required_cols:
        df = df.dropna(subset=required_cols)

    return df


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


def _calc_market_regime():
    """V8.9 任務3：大盤環境判定（^TWII vs MA60，三段式）。零 FinMind API（1 次 yfinance）。
    回傳 dict：regime / 燈號 / 門檻 / 折扣。抓取失敗 → 預設多頭正常門檻（不誤殺）。
    """
    default = {
        "regime": "多頭", "emoji": "🟢",
        "twii_close": 0, "twii_ma60": 0, "gap_pct": 0.0, "slope_up": True,
        "vol_threshold": 2000, "volratio_threshold": 1.2, "score_factor": 1.0,
        "rsi_ceiling": 80,
        "note": "^TWII 資料抓取失敗，套用多頭正常門檻",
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

JIEFU_RISK_BUDGET = 2000  # 單筆最大可承受虧損（10萬本金 × 2%）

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
    # 2026-10-02 JW 指示加入：非貴金屬，為股票型產業 ETF（2026-09-02 上市）
    "009828": {
        "label": "台日韓PCB ETF", "underlying": "台日韓 PCB 產業股票", "kind": "原型",
        "direction": "多", "leverage": 1.0,
        "stop_pct": 0.07, "target_pct": 0.08,
        "note": "🔵 股票型產業ETF（台日韓PCB）：與貴金屬無關，波動跟隨AI伺服器／PCB景氣；上市未滿30日前MA30以收盤價代入",
    },
}

JIEFU_ETF_POOL = list(JIEFU_ETF_PARAMS.keys())

# 訊號量比門檻：ETF 法人資料失真，改以價（站上 MA5）＋量（量比）雙確認
JIEFU_SIGNAL_VOLRATIO = 1.0


def _apply_jiefu_risk_params(s_data: dict) -> dict:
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
        cfg = JIEFU_ETF_PARAMS.get(sid, {})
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


def _apply_jiefu_etf_signal(s_data: dict) -> dict:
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
        cfg = JIEFU_ETF_PARAMS.get(sid, {})
        if cfg.get("direction") == "空":
            s_data["signal_direction_note"] = "🔻 訊號成立＝偏向金價下跌方向（本ETF與金價反向）"
        elif cfg:
            s_data["signal_direction_note"] = f"🔺 訊號成立＝偏向{cfg['underlying'].replace('單日正向2倍', '')}上漲方向"
    except Exception:
        pass
    return s_data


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


# =====================================================================
# 🆕 V8.7 Grace：擴充版題材對應表（含英文關鍵字，yfinance 相容）
# =====================================================================
_THEME_MAP = [
    (["CoWoS", "HBM", "Chiplet", "Advanced Package", "先進封裝", "異質整合",
      "AI", "人工智慧", "伺服器", "Server", "雲端", "Cloud",
      "資料中心", "Data Center", "網路通訊", "GB200", "Blackwell"], "🤖 AI/雲端"),
    (["半導體", "積體電路", "晶圓", "Wafer", "IC", "封測", "OSAT",
      "Foundry", "晶圓代工", "製程"], "🔬 半導體"),
    (["DRAM", "NAND", "Flash", "記憶體", "Memory", "SSD", "儲存"], "💾 記憶體"),
    (["石英", "Quartz", "晶振", "Oscillator", "諧振", "TCXO", "OCXO",
      "被動元件", "電容", "Capacitor", "電阻", "Resistor",
      "電感", "Inductor", "MLCC"], "🔩 石英/被動元件"),
    (["電動車", "EV", "Electric Vehicle", "電池", "Battery",
      "儲能", "Energy Storage", "新能源", "BMS", "充電"], "🚗 電動車/儲能"),
    (["衛星", "Satellite", "LEO", "Low Earth Orbit", "Starlink",
      "航太", "Aerospace", "天線", "Antenna"], "🛰️ 低軌衛星"),
    (["風電", "Wind", "太陽能", "Solar", "離岸風電", "Offshore",
      "光伏", "綠能", "再生能源", "Renewable"], "🌱 綠能"),
    (["面板", "Panel", "顯示器", "Display", "OLED", "光電",
      "Optoelectronics", "背光", "Backlight"], "📺 面板/光電"),
    (["生技", "Biotech", "醫療", "Medical", "製藥", "Pharma",
      "醫材", "Healthcare", "新藥", "臨床"], "💊 生技醫療"),
    (["金融", "Finance", "銀行", "Bank", "保險", "Insurance",
      "證券", "Securities", "投信", "資產管理"], "🏦 金融"),
    (["航運", "Shipping", "海運", "Marine", "空運", "Airline",
      "貨運", "Freight", "貨櫃", "Container"], "🚢 航運"),
    (["鋼鐵", "Steel", "金屬", "Metal", "原物料", "Commodity",
      "銅", "Copper", "鋁", "Aluminum"], "🏗️ 原物料"),
    (["軟體", "Software", "資訊服務", "IT Service", "遊戲", "Game",
      "SaaS", "雲端服務", "數位", "Digital"], "💻 軟體/遊戲"),
    (["網通", "Networking", "連接器", "Connector", "路由器", "Router",
      "交換器", "Switch", "光纖", "Fiber", "5G", "Wi-Fi"], "📡 網通/連接器"),
    (["ETF", "指數", "Index Fund", "基金"], "📊 ETF"),
]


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


def merge_ocean_history(history: dict, today_ocean_sids, today_str: str) -> tuple:
    """
    🛡️ 記憶海「真·僅追加」合併（2026-08-01 A1 修正；稽核 D3 由 main() 原地抽出，邏輯未變）。

    舊版以 new_history = {} 起手、只寫入當日命中股 → 等同每日整檔覆寫，
    與 CLAUDE.md「僅追加，不刪除歷史記錄」的設計矛盾；
    2026-07-09 加的「0 支不覆寫」護欄只擋得住當日完全掃不到，
    擋不住「當日只命中少數幾支」這個常態（實測 07-06 119 支 → 07-30 3 支），
    導致 count 無法累積、🐅 猛虎池長期近乎空池。
    改為：以既有累計為基底正規化複製，當日未命中者原樣保留。

    🐅 V9.6：每筆另存 dates（命中日清單，只追加），晉升改看近 TIGER_WINDOW_DAYS 天的
    命中次數；count／last_date 照舊累計，向下相容。缺 dates 的舊格式退回累計 count 判斷
    （既有 660 支已由 tools/backfill_ocean_dates.py 回補 dates）。

    回傳 (new_history, promoted_sids, guard)：
      promoted_sids — 當日命中且窗口內 ≥ TIGER_MIN_HITS 次者，供呼叫端晉升猛虎池
                      （刻意只從當日命中股取，避免拉入無當日股價個股觸發雙重火力補抓、推高 API）
      guard         — None／("shrank", 合併後筆數)／("empty_day", None)
                      "shrank" 時 new_history 已改回既有累計，故縮水後的筆數一併回傳供告警列印
    """
    new_history = {}
    for sid, old_data in history.items():
        if isinstance(old_data, int):          # 向下相容：V6 以前為純數字計數
            old_data = {"count": old_data, "last_date": ""}
        new_history[sid] = {
            "count": old_data.get("count", 0),
            "last_date": old_data.get("last_date", ""),
        }
        if "dates" in old_data:
            new_history[sid]["dates"] = list(old_data["dates"])

    window_start = (datetime.strptime(today_str, "%Y-%m-%d")
                    - timedelta(days=TIGER_WINDOW_DAYS - 1)).strftime("%Y-%m-%d")

    promoted_sids = []
    for sid in today_ocean_sids:
        is_new = sid not in new_history
        entry = new_history.get(sid, {"count": 0, "last_date": ""})

        if entry["last_date"] != today_str:
            entry["count"] += 1
        entry["last_date"] = today_str
        if is_new:
            entry["dates"] = []
        if "dates" in entry and today_str not in entry["dates"]:
            entry["dates"].append(today_str)
        new_history[sid] = entry

        if "dates" in entry:
            hits = sum(1 for d in entry["dates"] if window_start <= d <= today_str)
        else:
            hits = entry["count"]              # 舊格式（無逐日紀錄）退回累計判斷
        if hits >= TIGER_MIN_HITS:
            promoted_sids.append(sid)

    # 🛡️ 記憶海防縮水護欄（2026-08-01 強化）
    # 真·僅追加下 new_history 必為 history 的超集；一旦筆數變少即代表
    # 上游有非預期路徑（例外吞掉、資料格式異常等），寧可不寫也不洗掉累計。
    # 原「汪洋 0 支不覆寫」護欄已被此條涵蓋（0 支時 new_history == history）。
    guard = None
    if len(new_history) < len(history):
        guard = ("shrank", len(new_history))
        new_history = history
    elif not today_ocean_sids:
        guard = ("empty_day", None)

    return new_history, promoted_sids, guard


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


def _get_theme_tag(industry: str, yf_industry: str = "", yf_sector: str = "", sid: str = "") -> str:
    """V8.7 Grace：題材標籤對應（代碼指定優先，其次 yfinance industry/sector，備援 FinMind industry_category）"""
    if sid in _THEME_TAG_BY_SID:
        return _THEME_TAG_BY_SID[sid]
    combined = " ".join(filter(None, [industry, yf_industry, yf_sector]))
    if not combined.strip():
        return "📌 其他"
    for keywords, tag in _THEME_MAP:
        for kw in keywords:
            if kw.lower() in combined.lower():
                return tag
    return "📌 其他"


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


def main():
    global _finmind_cache, _api_calls_count, _cache_hits_count, _stocks_processed_count, _SCORE_FACTOR

    # 讀取手動強制執行標籤
    force_run_flag = os.environ.get("FORCE_RUN") == "true"

    # 🆕 V7.9：例假日檢查（台灣時間，週六=5、週日=6 自動跳出）
    _check_time = datetime.utcnow() + timedelta(hours=8)
    if _check_time.weekday() >= 5:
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
        if os.path.exists(CACHE_FILE):
            with open(CACHE_FILE, 'r', encoding='utf-8') as f:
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
        if os.path.exists(RESULT_CACHE_FILE):
            with open(RESULT_CACHE_FILE, 'r', encoding='utf-8') as f:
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
        if os.path.exists(INFO_CACHE_FILE):
            with open(INFO_CACHE_FILE, 'r', encoding='utf-8') as f:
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
        df_info = fetch_finmind("TaiwanStockInfo", "2020-01-01", today_str, "")
        if not df_info.empty:
            try:
                with open(INFO_CACHE_FILE, 'w', encoding='utf-8') as f:
                    json.dump({
                        "date": today_str,
                        "data": df_info.to_dict('records')
                    }, f, ensure_ascii=False)
                print(f"  - 💾 TaiwanStockInfo 已快取至 {INFO_CACHE_FILE}（7天內免抓）")
            except Exception:
                pass

    if df_info is None or df_info.empty:
        print("❌ 無法取得股票清單，終止執行")
        return

    name_map = dict(zip(df_info['stock_id'].astype(str), df_info['stock_name']))
    industry_map = dict(zip(df_info['stock_id'].astype(str), df_info['industry_category']))
    market_map = dict(zip(df_info['stock_id'].astype(str), df_info['type']))

    # 🆕 V8.7 Grace：yfinance industry/sector 批量快取（7日更新，零 FinMind API）
    YF_INFO_CACHE_FILE = "yf_info_cache.json"
    yf_industry_map = {}
    yf_sector_map   = {}
    try:
        yf_info_cache = {}
        if os.path.exists(YF_INFO_CACHE_FILE):
            with open(YF_INFO_CACHE_FILE, 'r', encoding='utf-8') as f:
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
            with open(YF_INFO_CACHE_FILE, 'w', encoding='utf-8') as f:
                json.dump({"date": today_str,
                           "industry": yf_industry_map,
                           "sector":   yf_sector_map}, f, ensure_ascii=False)
            print(f"  - 💾 yfinance info 快取寫出（{len(yf_industry_map)} 支）")
        except Exception:
            pass

    history = {}
    if os.path.exists(HISTORY_FILE):
        with open(HISTORY_FILE, 'r', encoding='utf-8') as f:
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
        return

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
                continue

            # 第二關：收盤 > MA30（趨勢確認）
            ma30_yf = float(df_yf['Close'].rolling(window=30).mean().iloc[-1])
            if close_yf <= ma30_yf:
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
    for sid in promoted_sids:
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
    print(f"  - 🔥 姊夫魚池（V9.3 ETF固定池：貴金屬4＋PCB 1）：{JIEFU_ETF_POOL}"
          f"｜停損停利依商品分級、訊號採技術雙確認（不吃法人條件）")

    if guard and guard[0] == "shrank":
        print(f"  - 🛡️ 記憶海異常縮水（{len(history)} → {guard[1]} 支）：維持原狀，不覆寫既有累計")
    elif guard and guard[0] == "empty_day":
        print(f"  - 🛡️ 汪洋大魚 0 支：記憶海保留既有累計 {len(new_history)} 支，本日無新增")

    with open(HISTORY_FILE, 'w', encoding='utf-8') as f:
        json.dump(new_history, f, ensure_ascii=False, indent=2)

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

    # 🃏 被動卡娃魚池為純展示池，與汪洋大魚一併排除於多空/健康度統計外
    _stats_exclude = {"🌊 汪洋大魚", PASSIVE_KAWA_POOL_NAME}
    # 🆕 V9.3：姊夫池已改為貴金屬 ETF（含反向 ETF），其「買入加碼」代表偏向金價下跌，
    #    與個股多空語意不同，故額外排除於全域多空比之外（池內健康度仍保留可看訊號數）。
    _global_ratio_exclude = _stats_exclude | {"🔥 姊夫爆發小魚池"}
    named_stocks = []
    for pname, pstocks in final_data_structure.items():
        if pname not in _global_ratio_exclude:
            named_stocks.extend(pstocks)
    buy_n = sum(1 for s in named_stocks if s.get('action') == '買入加碼')
    watch_n = len(named_stocks) - buy_n

    pool_buy_stats = {}
    for pname, pstocks in final_data_structure.items():
        if pstocks and pname not in _stats_exclude:
            buy_p = sum(1 for s in pstocks if s.get('action') == '買入加碼')
            pool_buy_stats[pname] = {'total': len(pstocks), 'buy': buy_p}

    dashboard_stats = {
        'industry_distribution': industry_dist,
        'action_ratio': {'buy': buy_n, 'watch': watch_n},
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
    with open("plum_blossom_data.json", 'w', encoding='utf-8') as f:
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
        with open(RESULT_CACHE_FILE, 'w', encoding='utf-8') as f:
            json.dump(_new_result_cache, f, ensure_ascii=False)
        print(f"  - 💾 低分股快取寫盤完成，共 {len(_new_result_cache)} 筆")
    except Exception:
        print("  - ⚠️ 低分股快取寫盤失敗（不影響主流程）")

    _stocks_processed_count = sum(len(v) for v in final_data_structure.values())

    _write_log_report(taiwan_time, stocks_processed=_stocks_processed_count, status="Success")

    print(f"\n🎉 掃描完成！本次共消耗 FinMind API {_api_calls_count} 次（快取命中 {_cache_hits_count} 次）")
    print(f"   {RADAR_VERSION} 儀表板數據：產業 {len(industry_dist)} 類、魚池多空 {buy_n}/{watch_n}、處理 {_stocks_processed_count} 檔")

    # 🆕 V7.9：本地執行時自動呼叫 git_sync.py 推送戰報
    if not os.environ.get("GITHUB_ACTIONS"):
        push_status = "OK"
        try:
            git_sync_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "git_sync.py")
            # 逾時需涵蓋 git_sync 的推送鎖等待（最多 180 秒）＋ 實際推送時間
            result = subprocess.run([sys.executable, git_sync_path], check=False, timeout=SYNC_TIMEOUT_SECONDS)
            if result.returncode != 0:
                push_status = "FAILED"
                print(f"  ⚠️ git_sync.py 結束碼：{result.returncode}，請手動確認推送")
        except subprocess.TimeoutExpired:
            push_status = "TIMEOUT"
            print(f"  ⚠️ git_sync.py 超過 {SYNC_TIMEOUT_SECONDS} 秒未完成，可能為網路異常，請手動執行推送")
        except Exception as e:
            push_status = "ERROR"
            print(f"  ⚠️ git_sync.py 呼叫失敗（不影響本次結果）：{e}")
        _write_push_status(push_status, taiwan_time)


if __name__ == "__main__":
    main()
