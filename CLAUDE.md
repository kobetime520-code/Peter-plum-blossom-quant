# 彼夫有責戰情室 — Claude 協作記憶檔

> 最後更新：2027-01-01
> 負責人：Jeff（kobetime520@gmail.com）
> 版本：**V10 ／ 前端 V9.8 UI（魚池四層＋標記）**

---

## 📖 文件分工（單一事實來源）

| 文件 | 定位 |
|---|---|
| **`CLAUDE.md`（本檔）** | **規格唯一事實來源**：魚池設定、強勢評分、技術架構、排程、前端主題、版本日誌 |
| `README.md` | 對外簡介與導引，規格一律連回本檔，不重複載明 |
| `docs/00_INDEX.md` | 知識庫檔案位置索引；成員 SKILL 版本以各 SKILL 檔尾自述為準，索引不複製版本號 |
| `docs/05_Team_stock/*_SKILL.md` | 各成員角色設定正本（含自身版本宣告） |
| `AGENTS.md` | Codex 用協作記憶檔，由 `tools/sync_agents_md.py` 自正本**整份自動產生**（換名規則見工具檔頭），**不要手改**；正本有任何修改後執行 `python tools/sync_agents_md.py`，`tests/run_all.py` 會檢查兩檔是否同步（2026-12-13 建立） |

> 規格若有異動，只改本檔；其他文件僅在「位置／連結」變動時才需同步。此規則於 2026-08-01（C1）建立，用以根除同一事實散在三處造成的漂移。

---

## 🎯 專案核心目標

建立一套台股**自動選股與監控系統**，以量化模型搭配三大法人籌碼，每日掃描股票池、輸出操作訊號，協助 Jeff 做出進出場決策。

---

## 📁 工作資料夾結構（2026-07-04 校正，檔案已集中至根目錄）

| 路徑 | 說明 |
|---|---|
| `radar.py` | 核心雷達掃描程式（正式版，根目錄） |
| `moly.py` / `git_sync.py` | 本地主算入口 / **全系統唯一推送實作**（預設 5 個戰報檔，可帶 files 參數；`.git_sync.lock` 互斥，2026-08-01 D1；push 退避重試 4 次。**V1.7（V9.9）起每一筆交付都要有獨立核准，滯留 commit 不再自動帶走；沒有橋接設定檔就完全不送**，未交付內容另存於 `.git/dreamstock-sync/outbox`） |
| `delivery_port.py` / `gate_rules.py` / `recovery.py` | 交付元件（V9.9）：送出與查詢介面、核准規則、中斷後的恢復檢查 |
| `delivery_bridge.py` / `gate_mailbox.py` | 正式橋接的**產出端這一半**（V9.9）：把戰報送去核對、把提交交給交付端，都經由共用資料夾，**本身沒有推送能力也沒有金鑰**。真正推上 GitHub 的交付端、核對端與簽核工具裝在另一個 Windows 帳號，不在本倉庫。設定檔預設 `%PROGRAMDATA%\DreamStock\bridge.json`（環境變數 `DREAMSTOCK_BRIDGE_CONFIG` 可改） |
| `aftersales/` / `signal_backtest_report.json` | V9.9 歷史訊號回測（離線；`price_cache.py` 才會連網下載股價）；判讀見 `docs/05_Team_stock/V10_藍圖/06_V9.9_回測報告.md` |
| `log_setup.py` | 三支排程執行器共用的輪替 logger（單檔 2 MB、保留 3 份，2026-08-01 E1） |
| `plum_blossom_data.json` | 每日選股戰報（根目錄） |
| `ocean_history.json` | 記憶海（根目錄，**真·僅追加**，2026-08-01 A1 修正；V9.6 起每筆另存命中日 `dates`） |
| `log_report.json` / `backtest_report.json` / `grace_theme_data.json` | 維運日誌 / 週回測 / Grace 題材 |
| `push_status.json` | 推送狀態 sidecar（**本機專有、不進版控**，2026-08-01 E5；帶 `last_update` 供時效比對） |
| `index.html` / `grace.html` / `mengong.html` | 前端展示頁面（根目錄） |
| `backtest_run.py` / `grace_run.py` / `mengong_auto.py` | 排程執行器（回測 / 題材 / 孟恭） |
| `tests/` | 離線回歸測試（`run_all.py` 為批次入口；`manual_*.py` 需連網，不入批次，2026-08-01 D3）；`fixtures/golden_v98.json` 為 V9.8 P0 黃金樣本（重構前凍結，**不可以重構後的程式重建**） |
| `factory/` | **V9.8 零行為重構**（2026-12-11）：18 個純函式自 `radar.py` 搬入 —— `config.py`（門檻常數正本：`MIN_VALID_*`、`TIGER_WINDOW_DAYS`／`TIGER_MIN_HITS`、`JIEFU_RISK_BUDGET`／`JIEFU_SIGNAL_VOLRATIO`）、`warehouse/`、`line/`（指標、評分、A1/A2、姊夫、題材標籤、展示池）、`qc/`（空跑保護、停牌守門）、`shipping/`（記憶海）；`radar.py` 仍是進入點並同名再匯出，`radar.xxx` 用法不變。**名單類常數仍以 `radar.py` 為正本**（F1 待 JW 決策） |
| `premarket.py` / `premarket_brief.json` | **V9.8 盤前 08:00 選股班**（2026-12-11，B5）：唯讀戰報與記憶海，只排序戰術層主身分的「買入加碼」卡＋確認＋警示，**不產生新買入、不改寫戰報與記憶海**；輸出獨立檔 `premarket_brief.json` 並經 `git_sync` 推送；FinMind 0 次（只抓 yfinance 隔夜 ^SOX／^IXIC／TSM）。**V9.9 起**：交易日曆讀不到、有壞資料或沒涵蓋所需年度 → 不產出（退出 1）；休市 → 不產出（退出 0）；戰報格式不是本版認得的 → 不產出、不覆寫（退出 1）。日曆位置可用環境變數 `DREAMSTOCK_HOLIDAY_FILE` 指定，預設 `C:\Moly\holidays.txt`。**PM-1.2 起**：美股漲跌只比最近兩個美股交易日的收盤，缺任一天就標「資料不完整」，不計算漲跌、不發費半警示；美股休市日寫在 `US_HOLIDAYS`，每年底補下一年。`index.html` 首頁「今日盤前」區塊讀這個檔 |
| `tools/` | 一次性維運工具（`backfill_ocean_dates.py`：記憶海 `dates` 自 git 歷史回補，V9.6；預設預演、`--apply` 才寫檔） |
| `_archive/` | 已停用檔案歸檔（附 README 逐檔記錄停用原因，2026-08-01 E2）；**內容一律不要直接執行** |
| `finmind_cache.json` 等 `*_cache.json` | 本地快取（不推送） |
| `C:\Moly\`（倉庫外） | 排程進入點：**`run_hidden.pyw`（無視窗啟動器，五支排程共用，2026-09-30）**、`moly_start.ps1`（含交易日判斷）、`premarket_start.ps1`（2026-12-11；交易日判斷、過 09:00 補跑即跳過、獨立 `premarket_ps.log`）、`backtest_start.ps1`、`grace_start.ps1`（2026-12-05 起寫獨立 `grace_ps.log`，避開週六與回測搶 `moly_ps.log`）、`holidays.txt`（證交所休市日）、`norton_root.pem`、`task_backup_20260930\`（改啟動器前的排程 XML 備份） |
| `.github/workflows/manual_radar_update.yml` | GitHub Actions 手動備援（僅 workflow_dispatch，無 cron） |

---

## 🤖 自動排程（本機工作排程器，2026-07-04 新機移轉後）

> 架構為方案 B 本地主算：重度運算在本機執行，GitHub 僅展示戰報。排程任務設定為「使用者登入時執行」，排程時刻須保持開機且 User 帳號登入。
>
> **五支排程的動作一律經無視窗啟動器**（2026-09-30）：`pythonw.exe "C:\Moly\run_hidden.pyw" <原指令>`。勿改回 `powershell -WindowStyle Hidden` 或直接 `cmd.exe /c` —— Windows 11 由 Windows Terminal 接管主控台後，「隱藏」實為最小化在工作列，視窗一被關掉整串程序就以 `0xC000013A`（3221225786）結束。新增或重建排程（含換機）須沿用此啟動器。

| 任務名稱 | 時間（台灣） | 執行內容 |
|---|---|---|
| `Moly-Daily` | 週一～五 20:39 | `C:\Moly\moly_start.ps1` → radar.py 掃描 + git_sync 推送 |
| `Moly-GraceDaily` | 每日 06:00 | `C:\Moly\grace_start.ps1` → grace_theme_gen.py 題材更新 |
| `Moly-BacktestWeekly` | 週六 06:00 | `C:\Moly\backtest_start.ps1` → backtest_generator.py 週回測 |
| `MengongAuto_Daily` | 每日 21:00 | `mengong_auto_run.bat` → 孟恭道路指引彙整（無需 API）；**週日另補歷史航跡典藏庫 `mengong_logs.json`**（V2.2，2026-12-13；V2.3 起典藏失敗回退出碼 21「部分完成」） |
| `Moly-PreMarket` | 週一～五 08:00 | `C:\Moly\premarket_start.ps1` → premarket.py 盤前班（B5 只排序／確認／警示，FinMind 0 次；2026-12-11 新增） |

手動備援：GitHub Actions 頁面觸發 `manual_radar_update.yml`（workflow_dispatch）。

> 📝 **Claude 桌面 App 排程（非 Windows 工作排程器）**：`mengong-weekly-notes`（每週日 22:00，2026-12-13 建立，Auto 模式）—— 為 `mengong_logs.json` 中 `auto: true` 的條目依第三方收聽筆記（pathfindernote.substack.com 等）改寫 type／sentiment／emotion／tags／tldr／action 並附 `ref`，經 `git_sync` 只推該檔；筆記未出的集數保留自動條目、下週重試。**需 App 開啟且電腦醒著**，錯過則於下次開 App 時補跑。任務檔：`%USERPROFILE%\.claude\scheduled-tasks\mengong-weekly-notes\SKILL.md`。

---

## 🐠 魚池設定（Pool Settings）

| 魚池名稱 | 說明 | 目前股票數 |
|---|---|---|
| 🔥 姊夫爆發小魚池 | **貴金屬 ETF 戰術池**（V9.3 起：動態篩選全數移除，改固定 4 檔 — 00635U 黃金期貨、00708L 黃金正2、00674R 黃金反1、00738U 白銀期貨；009828 中信台日韓PCB 2026-10-02 加入、**2026-12-11 依 V10 藍圖 D6 移出**；停損停利依商品分級：原型／反向 −7%/+8%、正2倍槓桿 −10%/+12%；訊號採技術雙確認） | 4 支（固定） |
| 🍁 楓大永動魚池 | 穩定動能股（2308、00923、00910、2327、1785、2344、6155、4532） | 8 支 |
| 🌟 彼神黃金魚池 | 核心精選股（2484、3221、8182、8289、3042、3675、4716） | 7 支 |
| 🔭 測試員觀察水域 | 觀察中候選股（5289、5292、4749、6770、8299、3673、5425、6224、3707、3016、5274、6270、6667、3706） | 14 支 |
| 🐅 三日成猛虎水池 | 當日汪洋命中且**近 28 天**記憶海出現 ≥ 3 次自動晉升（V9.6 滑動窗口；精銳上限 8 支，V8.8） | 動態（≤8 支） |
| 🌊 汪洋大魚 | 全市場掃描後通過四關粗篩 + A1／A2 雙閘門的強勢股（依強勢評分排序） | 動態 |
| 🃏 被動卡娃魚池 | **display-only 純展示**：被動元件觀察名單，分三層 Tier；不參與篩選、不影響猛虎池晉升、不計入儀表板多空／健康度統計 | 13 支 |
| 🔗 題材觀察池（V9.7） | **display-only 純展示**，規格同被動卡娃；六大題材（下表），輸出至戰報頂層 `theme_watch`（不在 `pools` 內），供 `grace.html` 題材鏈使用 | 55 支 |

> 🐅 猛虎池條件：當日汪洋大魚命中，且 `ocean_history.json`（根目錄）的 `dates` 落在近 `TIGER_WINDOW_DAYS`＝28 個日曆天內 ≥ `TIGER_MIN_HITS`＝3 次（V9.6；舊版看累計 `count` 只增不減，2026-10-16 已有 57% 達標而失去鑑別度）。窗口只在讀取端計算；該檔為**真·僅追加**，未命中股原樣保留，`count`／`last_date` 照舊累計（V9.2 / 2026-08-01 A1 修正）。猛虎卡片必為「買入加碼」，因汪洋入池即以此為條件，**不是獨立訊號**。
>
> 🃏 被動卡娃分層（`PASSIVE_KAWA_TIERS`）：**Tier 1 核心** 6173 信昌電、3026 禾伸堂、2492 華新科｜**Tier 2 主力** 6175 立敦、2472 立隆電、2327 國巨、2375 凱美、6449 鈺邦、8042 金山電、8163 達方｜**Tier 3 衛星** 3090 日電貿、3537 堡達、6432 今展科。
>
> 🔗 題材觀察池（`THEME_WATCH`，V9.7）：**CCL/PCB/玻纖布/樹脂** CCL 2383 台光電、6274 台燿、6213 聯茂｜PCB 2368 金像電、3037 欣興、8046 南電、3044 健鼎｜玻纖布 1802 台玻、1815 富喬、5340 建榮、5475 德宏｜高頻樹脂 4722 國精化、4764 雙鍵 ／ **記憶體/HDD** 記憶體 2408 南亞科、2344 華邦電、2337 旺宏、8299 群聯、3260 威剛｜HDD 3060 銘異、2236 百達-KY、4545 銘鈺、1586 和勤 ／ **封測** 封裝 3711 日月光投控、6239 力成、6147 頎邦、8150 南茂、3374 精材｜測試 2449 京元電子、3264 欣銓、6257 矽格 ／ **散熱/電源** 散熱 3017 奇鋐、3324 雙鴻、3653 健策、6230 尼得科超眾｜電源 2308 台達電、2301 光寶科、6409 旭隼、3015 全漢 ／ **資安/軟體** 資安 6690 安碁資訊、2471 資通、7765 中華資安、3029 零壹、6214 精誠｜軟體服務 5203 訊連、2453 凌群、4953 緯致、6148 驊宏資 ／ **特用化學** 半導體特化 1773 勝一、4755 三福化、4772 台特化、4749 新應材、1727 中華化｜電子材料 5234 達興材料、1711 永光、4716 大立（2026-10-20 加入）。
>
> 🏗️ **V9.8 四層＋標記**（2026-12-10）：分層正本為 `radar.py` `POOL_LAYERS`／`POOL_PRIORITY`／`POOL_DISPLAY_NAMES` — 核心（楓大、彼神黃金）／戰術（題材觀察池、被動卡娃、汪洋）／避險（姊夫）／觀察（測試員，前端顯示「🔭 題材候補區」）／標記（猛虎，不競逐主身分）。跨池主身分序 避險＞核心＞題材＞汪洋＞候補，由 `_assign_primary_pool` 寫入每張卡片 `primary_pool`；汪洋卡另有 `persistence_badge`（28 天窗口命中次數）；戰報頂層新增 `pool_meta`。**`pools` 鍵名、名單、訊號、多空統計皆未改**。新增輸出池鍵須先補 `POOL_LAYERS`，否則 import 即報錯。
>
> 📍 名單正本在 `radar.py` 的 `POOL_SETTINGS`、`PASSIVE_KAWA_TIERS` 與 `THEME_WATCH`（V9.7）；此表於 2026-08-01 對齊程式實況，日後改名單請同步兩處。V9.8 重構後門檻常數（猛虎窗口、空跑保護、姊夫風控門檻）改在 `factory/config.py`。

---

## ⚙️ 技術架構

### 資料來源
- **FinMind API**（主力精濾）：帳號 PeterJeff0226，綁定 kobetime520@gmail.com
- **Yahoo Finance yfinance**（全市場粗篩，批量下載每次 150 檔）

### 混合引擎流程（V8.5 骨幹 + V8.8 第四關 + V9.0 雙閘門）
```
Yahoo Finance 全市場批量粗篩（chunk=150）
  ↓ 🛡️ 空跑保護（V9.4）：有效股價 < 100 檔或覆蓋率 < 30% → 中止，不覆寫戰報、不推送
  ↓ 第一關：成交量 ≥ 2,000 張
  ↓ 第二關：收盤價 > MA30
  ↓ 第三關：收盤價 ≥ MA5（前置預篩，省 FinMind API）
  ↓ 第四關：量比 ≥ 1.2（V8.8 縮圈）
FinMind 法人籌碼細部製卡
  ↓ A1 籌碼方向閘門：合計淨買超 > 0 外，須外資或投信至少一方同向買超（剔除假合計正，V9.0）
  ↓ A2 追高防護：RSI < 上限（多頭 80／中性 75／空頭 70，V9.0）
  ↓ 動作訊號判斷 + 強勢評分（0–100 分）+ ATR×2 動態停損（V8.9）
  ↓ ⏸️ 停牌／資料落後守門（V9.5）：當日量 0 或 price_date 落後全市場最新交易日（眾數）→ 強制靜候觀察 + data_note（汪洋／魚池含姊夫 ETF／被動卡娃皆適用）
輸出至 plum_blossom_data.json（汪洋大魚依強勢評分排序）
```

> 🔥 姊夫爆發小魚池自 **V9.3 起不再參與上述流程**：改為 4 檔貴金屬期貨 ETF 固定池，直接進魚池監控段（每檔 1~2 次 FinMind API）。停損停利依商品槓桿分級、動作訊號改純技術雙確認（`close ≥ MA5` 且 `vol_ratio ≥ 1.0`），因期貨 ETF 法人買賣以自營商避險造市為主、沿用法人條件會失真；該池亦排除於全域多空比統計外（反向 ETF 的「買入加碼」語意與個股相反）。

### 核心功能
- **本地快取**：`finmind_cache.json` 避免重複呼叫 API
- **API 計數器**：`_api_calls_count` 精確計算（快取命中不計）
- **粗篩門檻**：成交量 ≥ **2,000 張**（縮圈戰術）
- **MA5 前置預篩**：收盤低於 MA5 直接攔截，大幅省 API
- **強勢評分**：三維度評分（技術面40+量能面25+籌碼面35=100分）
- **籌碼分級標籤**：chip_signal（雙買/投信單買/外資單買/無買）、inst_grade（S/A/B/C/X 級）

### 核心指標

| 指標 | 說明 |
|---|---|
| Close / Volume | 收盤價 / 成交量（單位：張） |
| MA5 / MA10 / MA30 | 移動平均線 |
| RSI14 | 14 日 RSI（**簡單平均 SMA**：`rolling(14).mean()`；舊文件誤寫 Wilder，2026-12-11 依 V10 藍圖 C6 更正，改 Wilder 列 V9.9 評估） |
| vol_ratio | 量比 = 當日量 / 5 日均量 |
| bull_align | 多頭排列：MA5 > MA10 > MA30 |
| trend_quality | 3/5/8 趨勢品質（STRONG / HEALTHY / WATCH / WEAK，V8.8） |
| ma5_breakout_day | 站上 MA5 天數（V8.7；搭配 breakout_label、ma5_above_ma10_days） |
| inst_buy / foreign_buy / trust_buy | 三大法人 30 日買賣超（合計 / 外資 / 投信） |
| chip_signal / inst_grade | 籌碼分級標籤（雙買・投信單買・外資單買・無買 / S・A・B・C・X 級） |
| 目標價 | 收盤 × 1.5 |
| 停損價 | ATR×2 動態停損（護欄 −6%～−15%，V8.9 起取代固定 ×0.9；姊夫 ETF 池另用分級固定值 −7%／−10%） |

### 動作訊號邏輯
```python
action = "買入加碼" if close_price >= ma5 and inst_buy_30d > 0 else "靜候觀察"
```

### 強勢評分（strength_score，0–100 分）
汪洋大魚依此分數由高到低排序：

**技術面（最高 40 分）**
- 均線排列：多頭排列(MA5>MA10>MA30) +15 / MA5>MA30 +8 / 收盤>MA30 +3
- RSI 區間：50–70 +15 / 40–50 +8 / >70(超買) +5 / 30–40 +2
- 收盤偏離MA5：≥3% +10 / ≥1% +7 / ≥0% +4

**量能面（最高 25 分）**
- 量比：≥2.0 +15 / ≥1.5 +12 / ≥1.0 +8 / ≥0.7 +4
- 成交量：≥10000張 +10 / ≥5000張 +8 / ≥3000張 +6 / ≥2000張 +4

**籌碼面（最高 35 分）**
- 法人組合：外資+投信雙買 +15 / 投信單買 +10 / 外資單買 +7
- 強度等級：S級(≥5000張) +20 / A級(≥1000張) +15 / B級(≥500張) +10 / C級(>0張) +5

> 大盤環境過濾（V8.9）：^TWII vs MA60 三段式，空頭時以 `_SCORE_FACTOR` 對評分降權並縮倉。**^TWII 抓取失敗（或不足 65 筆）時預設「中性」門檻**（2500 張／量比 1.35／折扣 0.92／RSI 上限 75；2026-12-11 V10 藍圖 C7 起，原為最寬鬆的多頭）。

---

## 🎨 前端主題（V9.8 UI：KF-V2 ＋ TIDE POP）

> 2026-12-11 依 V10 藍圖 F5 補登。下表為現行；V9.2 的「極光玻璃／粉紅泡泡糖」雙主題已於 2026-12-06 由 KF-V2 取代（commit `2a5f9a2`），僅存於版本日誌。

| 層 | 頁面 | 說明 |
|---|---|---|
| 黑潮視覺語言 v2（**KF-V2**，2026-12-06） | `index.html`、`grace.html` | Kuroshio Fleet 共用樣式（與站台 test.engine 同源）；**夜航**（深海底，預設）／**日航**（海圖紙底）兩模式 |
| 洋流潮感層 **TIDE POP**（2026-12-10） | 疊在 KF-V2 之後 | 四色洋流光斑、極光頁首＋浪緣、玻璃膠囊、Noto Sans TC 900 漸層大標；**刻意偏離 KF-V2 §12 動態守則**，`prefers-reduced-motion` 時全部靜止。index↔grace 共用段逐字相同，**改一邊須同步另一邊** |
| TIDE POP 微互動（2026-12-11，方案 A） | `index.html` | 捲入浮現、評分條成長、數字滾動、排序 FLIP、點擊漣漪；只在 `html.tp-ia` 生效 |
| `tp-skin`（2026-12-10） | `mengong.html`、`warroom.html`（`stellar_blueprint.html` 2026-12-13 下架） | 兩頁各自內嵌、逐字相同的 `<style id="tp-skin">`，靠 body `tp-day`／`tp-night` 區分；統一頁首 `.tp-band`；**無日航／夜航切換** |

> 日航／夜航切換：`?theme=day|night` 參數優先，其次 localStorage `kf-theme`（與站台共用），最後跟隨系統（未表態＝夜航）。日航沿用舊值 `data-theme="light-ocean"`（已列為別名）。
>
> ⚠️ **V10 前端決策（F6，2026-12-11 JW 拍板）**：V10 工廠頁將**取代首頁 `index.html`**（原建議另開分頁），排程 V10.0＝2026-12-30；切換前須保留舊版入口或回滾方式。

---

## 📊 最新戰情快照（2026-08-01 16:45）

> ⚠️ 此表為人工留痕，**不是即時值**。即時數據一律以 `log_report.json`（維運）與 `plum_blossom_data.json`（戰報）為準，或直接開 `index.html`。

| 項目 | 數值 |
|---|---|
| 最後更新時間 | 2026/08/01 16:45（A3 補跑 7/31 空窗） |
| FinMind API 消耗 | 64 次（處理 65 檔、快取命中 10） |
| 大盤環境 | 🔴 空頭（加權 43,119.75 vs MA60 44,089.08，乖離 −2.2%，score_factor 0.85、rsi_ceiling 70） |
| 🐅 猛虎池活躍股 | 8 支（滿編，全數「買入加碼」） |
| 🌊 汪洋大魚掃出 | 16 支 |
| 記憶海股票總數 | 246 支（真·僅追加生效後） |
| 猛虎等級（≥3 次） | 70 支（經精銳上限取前 8 支入池） |

---

## 📅 每日作業 SOP（半自動流程）

### 自動段（本機工作排程器負責）
- 每週一～五 **20:39** 台灣時間，自動執行雷達掃描並推回 GitHub（另有每日 06:00 Grace、週六 06:00 回測、每日 21:00 孟恭、週一～五 08:00 盤前班）
- 執行狀態可用 `排程進度看板.bat`（或 `schedule_progress.ps1 -Watch`）查看

### 人工段（Jeff 每日確認）
- **早盤前（08:30）**：開啟 `index.html` 查看前日掃描結果
- **盤中（09:00-13:30）**：按訊號操作，重點看猛虎池 + 汪洋大魚的「買入加碼」
- **收盤後（14:30）**：核對走勢，記錄結果
- **每週一次**：檢視魚池名單，評估是否調整個股

---

## 👥 Team Stock 成員 SKILL 索引

> SKILL 檔位置：`docs/05_Team_stock/[姓名]_SKILL.md`
> 呼叫方式：直接告訴 Claude「請用 Peter 身份」或「切換到 Eric 模式」即可啟動對應角色

### 指揮層

| 成員 | 職稱 | 核心任務 | SKILL 檔 |
|------|------|----------|----------|
| **Peter** | 投資執行長 & 策略長 | 戰略決策、KPI 監督、跨域協調，對 JW 負責 | `Peter_SKILL.md` |

### 運營層

| 成員 | 職稱 | 核心任務 | SKILL 檔 |
|------|------|----------|----------|
| **Maple** | 投資採購及財務長 | 資金管理、交易執行、成本控制 | `Maple_SKILL.md` |
| **Moly** | 投資排程營運長 | 本地排程（`C:\Moly\moly_start.ps1`）、radar.py 執行、Git 推送 | `Moly_SKILL.md` |
| **Right** | 投資研發長 | 量化架構設計、演算法優化、FinMind API 降載策略 | `Right_SKILL.md` |
| **Left** | 投資程設助理 | Git 版控、Bug 修復、index.html UI 調整（Right 的執行者） | `Left_SKILL.md` |
| **Zoey** | 投資行銷創意長 | Dashboard 2.0 視覺設計（Chart.js）、響應式 UI | `Zoey_SKILL.md` |

### 研究員團隊

| 成員 | 職稱 | 負責魚池 | 核心任務 | SKILL 檔 |
|------|------|----------|----------|----------|
| **Tim** | 基本面研究員 | 🍁楓大永動、🌟彼神黃金 | ROE/自由現金流/護城河評估（每季財報後） | `Tim_SKILL.md` |
| **Grace** | 題材面研究員 | 🔥姊夫爆發（貴金屬 ETF）、🔭測試員觀察 | 市場熱點、產業趨勢、短線催化劑分析 | `Grace_SKILL.md` |
| **Joe** | 技術面研究員 | 🌊汪洋大魚、🐅三日猛虎、🔥姊夫 ETF 池 | MA5/MA30 趨勢判讀、停利×1.5／ATR×2 動態停損、姊夫 ETF 池分級風控與技術訊號 | `Joe_SKILL.md` |
| **Eric** | 籌碼分析研究員 | 所有魚池（除汪洋大魚、姊夫 ETF 池） | 三大法人買賣超、融資券比率預警 | `Eric_SKILL.md` |

### 魚池 × 成員對應速查

| 魚池 | 主責研究員 |
|------|-----------|
| 🔥 姊夫爆發小魚池 | Joe（技術訊號與分級停損停利）、Grace（貴金屬題材）｜V9.3 起為 ETF 池，Eric 籌碼條件已移除 |
| 🍁 楓大永動魚池 | Tim（基本面）、Eric（籌碼） |
| 🌟 彼神黃金魚池 | Tim（基本面）、Eric（籌碼） |
| 🔭 測試員觀察水域 | Grace（題材）、Eric（籌碼） |
| 🐅 三日成猛虎水池 | Joe（技術）、Eric（籌碼） |
| 🌊 汪洋大魚 | Joe（技術）★ 唯一負責 |
| 🃏 被動卡娃魚池 | Grace（被動元件題材，對應 `grace.html`）★ 純展示池，不進篩選 |

### 🔌 已安裝 Skills（2026-05-25 新增）

> 正本在工作區全域目錄 `C:\AIworkplace\.claude\skills\[skill 名]\SKILL.md`（非本 repo 內的 `skills/`）。**但該目錄在本倉庫開啟的工作階段不會被載入**（2026-09-12 實測：可用清單查無下列 4 個），故另複製一份至使用者層 `%USERPROFILE%\.claude\skills\` 供實際載入；**改正本後須同步使用者層副本**。

| Skill | 主責成員 | 功能摘要 |
|---|---|---|
| `llm-cost-optimizer` | Right | FinMind API 降載三劍客的系統化成本工程支援；目標 < 200 次/執行 |
| `karpathy-coder` | Left | 4 大 coding 原則（動手前先思考、簡單優先、外科手術修改、目標驅動）；commit 前品質守門 |
| `statistical-analyst` | Eric、Joe | 假設檢定、A/B 分析、樣本量計算；驗證選股訊號與指標改版效益 |
| `data-quality-auditor` | Eric、Moly | 資料品質稽核（DQS 0–100）；每日確認 JSON 輸出格式健康度 |
| `pdf` / `xlsx` / `deep-research`（內建） | Tim | 基本面健檢工具鏈：PDF 財報抽取／OCR、Excel 健檢追蹤表、護城河多來源交叉驗證（詳見 `docs/05_Team_stock/Tim_SKILL.md`「可用 Skills 清單」） |

### 溝通通則（全員適用）

- 禁止使用第一人稱（我、我的）與第二人稱（你、你的）
- 以「JW」或「使用者」稱呼對方
- 所有回應預設**繁體中文**

---

## 🔄 常見協作任務

1. **更新選股模型邏輯**（調整進出場條件、新增指標 → `radar.py`）
2. **維護魚池名單**（新增/移除個股，修改 `radar.py` → `POOL_SETTINGS`；被動卡娃池為 `PASSIVE_KAWA_TIERS`）
3. **分析每日戰情資料**（解讀 `plum_blossom_data.json`）
4. **升版 radar.py**（V9.x → V9.y，Plan Mode 規劃 → JW 授權 → 直接改正式版）
5. **優化前端展示**（直接改 `index.html`／`grace.html`／`mengong.html`）
6. **維護手動備援**（`.github/workflows/manual_radar_update.yml`，僅 `workflow_dispatch`）
7. **排查排程異常**（`排程進度看板.bat`／`moly_ps.log`／`radar_run.log`；結果碼 `3221225786`＝`0xC000013A` 代表主控台被關閉或外部終止，先查排程動作是否仍為 `run_hidden.pyw`；戰報未產出時以 `python moly.py` 補跑，不經排程器）
8. **跑回歸測試**（改動 `radar.py`／`factory/` 閘門邏輯後執行 `python tests/run_all.py`，全離線、零 API；含 V9.8 黃金樣本與盤前班）
9. **手動補推**（`python git_sync.py`＝5 個戰報檔；`python git_sync.py <檔名>`＝指定檔案；V1.7 起沒有核准票就不送，也不會自動帶走滯留 commit。退出碼 20＝已產出、交付未完成：**勿重跑產生程式**，等核准後再執行。例行戰報由核對端自動核對後簽核，被擋下的原因看 `python delivery_bridge.py status` 與同步輸出；上次沒送出的提交、程式與網頁改動，先 `python delivery_bridge.py draft-commits` 產生草稿，**JW 在交付帳號簽核後**再 `python delivery_bridge.py release`）

---

## 📌 協作規範

- 版本號格式：`V[主版本].[次版本]`（目前為 **V10**，前端 **V9.8 UI**）
- 工作流程：**Plan Mode 規劃 → JW 授權 → 直接改正式版**（沙盒資料夾 `radar test/`、`index test/` 已於 2026-05-17 廢止並移除）
- 規格文件單一事實來源為本檔，`README.md` 與 `docs/00_INDEX.md` 只作導引（見「📖 文件分工」）
- `ocean_history.json`（根目錄）**真·僅追加**：以既有累計為基底，當日未命中股原樣保留；筆數縮水即不覆寫
- **推送一律走 `git_sync.py`**（2026-08-01 D1 收斂後為唯一實作），勿在任何腳本內自行 `git add/commit/push`——會繞過 stash 防呆、rebase 衝突處理、推送重試與 `.git_sync.lock` 互斥，重蹈孟恭旁路的覆轍
- **改動 `radar.py`／`factory/` 閘門邏輯或 `git_sync.py` 推送流程後須跑 `python tests/run_all.py`**（離線、零 API、不碰 GitHub），並視情況補測試
- 程式、戰報、快取、前端頁面位於**專案根目錄**（2026-07-04 起集中）；例外為 `tests/`（回歸測試）與 `_archive/`（停用檔歸檔），皆 2026-08-01 建立
- FinMind API token 以環境變數傳入，不寫入程式碼；日誌目前仍會落明文 token（**JW 決議接受風險、不處置**，自保方式為日誌不外傳）

---

## 🧠 Jeff 的操作偏好與背景

- 偏好**量化 + 籌碼面**雙重驗證
- 關注**三大法人動向**（外資、投信為主要訊號）
- 用語習慣：魚池、戰情室、彼夫有責、記憶海、梅花選股
- 工作語言：**繁體中文**
- 目標：打造可長期自動運作的選股機器，減少人工判斷

---

## 📝 版本更新日誌

> 依日期**降序**排列（最新在最上）；同日多筆依當日執行先後排列。新增紀錄請放在對應日期的位置，勿追加到表尾。

| 日期 | 版本 | 說明 |
|---|---|---|
| 2027-01-02 | V10 | **每日處置股查核與 2027Q1 事件檔**（JW 01-02 選「同意，先不做人工排除」；**上線前正式版不含本項**）：① 新增 `factory/warehouse/status_source.py`，雷達開始時抓證交所、櫃買中心的處置與變更交易（`QC_STATUS_FETCH=True`，FinMind 0 次），寫本機 `watchlist/status_2027Q1.json`（只在當天有效、不進版控）；② 開放資料會漏掉「已公告、隔一個交易日才開始處置」的股票（實測 6541、6733），所以加查兩個交易所的處置公告頁；③ 任一來源查不到，該市場仍列未查核，不當成沒事；命中只加 `risk_flags`，**不改訊號**；④ 新增 `watchlist/events_2027Q1.json`，7 筆事件附出處，只警示；⑤ 人工排除（X2c）先不做，戰報仍會列為未查核；⑥ 新增 `tests/test_status_source.py` |
| 2027-01-01 | V10 | **內部版本值由 V9.9 改為 V10**（JW 01-01 選定 V10，與網頁字樣一致；**須與核對端同時上線，上線前正式版仍為 V9.9**）：`radar.py` 的 `RADAR_VERSION` 改為 `V10`，戰報與盤前簡報的 `engine_version` 隨之改變；選股規則、名單、訊號與評分不變，戰報格式 `schema_version`（10.0-pools）不變。交付端以這個值比對交易日曆、入口核准與內容核准，改 `radar.py` 也會使現行啟用核准失效，因此核准文件須由 JW 重新簽核後才能上線 |
| 2026-12-24 | V9.9 | **首頁「今日盤前」區塊＋盤前美股漲跌修正**（JW 12-24 看過預覽後核准）：① **修正（PM-1.1 → PM-1.2）**：12-24 08:00 Yahoo 缺 12-22 收盤，`fetch_overnight()` 用 `dropna()` 丟掉那天，把兩天的漲跌當成一天，費半 +1.75% 誤報成 −2.91%，4 檔多掛了警示。改為只比最近兩個美股交易日，缺任一天就列為資料不完整，不計算漲跌、不發費半警示；簡報的 `overnight` 新增 `complete`、`missing` 兩欄，格式名稱與既有欄位不變。② **首頁**：`index.html` 新增「今日盤前」區塊，顯示今天有沒有更新、美股漲跌、開盤留意與沒有警示兩組清單；開盤日 13:30 前展開，其餘時間收合；純展示，不計入 KPI、多空與健康度。③ 選股規則、名單、訊號與評分不變；FinMind 0 次；`tests/test_premarket.py` 補 11 項斷言 |
| 2026-12-23 | V9.9 | **歷史訊號回測＋同步修正**（JW 12-23 核准範圍與凍結；**凍結不等於已發布**，發布另行核准）：① **回測**：新增 `aftersales/signal_backtest.py`，用 2026-07-07～12-11 的 108 個訊號日、3,688 筆歷史戰報訊號檢驗 H1～H9；沒有任何一題達到可改規則的門檻，JW 裁定**選股規則全部不改**（判讀見 `docs/05_Team_stock/V10_藍圖/06_V9.9_回測報告.md`）；加權指數或 0050 缺交易日時停止計算、不產出報告。② **同步 V1.7**：交付改為逐筆核准，產出與交付的退出碼分開（3＝未產出、20＝已產出未交付）；正式橋接採「同一台電腦、另開 Windows 帳號」（JW 12-23 選定）：例行戰報由程式核對後自動簽核，補送、更正、全停與啟用新版由 JW 簽；本倉庫只含產出端接頭，沒有設定檔時不會送出任何東西。③ **孟恭 V2.3**：典藏庫更新失敗回「部分完成」（21），寫檔改為原子改名。④ **盤前班 PM-1.1**：日曆不可用、休市、戰報格式不符都不產出。⑤ `tests/test_git_sync.py` 依 V1.7 改寫（不再推送），新增 `tests/test_delivery_bridge.py`；離線測試一律指向不存在的橋接設定檔，不會連到正式交付端。2027Q1 新魚池不在本版 |
| 2026-12-13 | V9.8 UI | **戰情室 PWA 化（可安裝成手機 APP）**（JW 指示「先做戰情室」）：純外殼、資料邏輯零改動、零 API。① 新增 `pwa/`（`manifest.webmanifest`＝名稱「彼夫有責戰情室」／短名「戰情室」、standalone、黑潮藍 `#0b2a4a`、捷徑：題材鏈／晨報／孟恭；`pwa.js`＝註冊 service worker＋斷線時底部「📴 離線中」提示；圖示 192／512／maskable／apple-touch，黑潮藍底＋印章紅「彼」章）。② 根目錄 `sw.js`（必須在根目錄才管得到整站）：同源請求**網路優先**——有網路一律拿最新戰報，斷線才退回上次快取；戰報 JSON 的 `?t=` 防快取參數在存快取時去掉，離線才找得到；Google 字型與 CDN 函式庫改「先用快取、背景更新」；外部行情 API 不攔截。改 `sw.js` 時須把 `VERSION` 加一，舊快取才會清掉。③ `index.html`／`grace.html`／`warroom.html`／`mengong.html` 的 `<head>` 各加同一段 PWA 標籤（manifest、theme-color、apple-touch-icon、`pwa/pwa.js`），不在 index↔grace 共用段內。④ **自動更新**：APP 就是 GitHub Pages 網頁，排程推送後下次打開即為新戰報，不需重裝；主機關機則顯示上一輪資料（既有「資料已逾 24h」警示照常作用）。⑤ 驗證：本機預覽 service worker 啟用、10 個外殼檔與 4 個戰報 JSON 入快取；**關掉本機伺服器後重新整理仍完整渲染（55 張卡、雷達更新 12/11 20:39）**、無 console 錯誤；行動版 375px 正常。⑥ 未驗：實機（Android／iPhone）加到主畫面、GitHub Pages 線上安裝提示。主動推播未做，沿用 LINE。 |
| 2026-12-13 | — | **孟恭歷史航跡典藏庫改週更**（JW 指示「mengong_logs.json 定期一週更新一次」）：該檔原為手動維護、停在 2026-05-23（EP664）。`mengong_auto.py` V2.1 → **V2.2**：沿用 `MengongAuto_Daily`（不新增排程），**週日 21:00** 把 RSS 最新 8 集中典藏庫沒有的集數補成自動條目（`auto: true`），與每日彙整同一次 `git_sync` 推送；`--logs` 可手動強制。規則：既有條目以 id 為鍵**永不覆寫**（人工改寫自動條目後也不會被蓋回）；主題比對只取標題＋描述第一行金句（業配常含「風險控管」等字會誤命中）；多空與情緒溫度無從判讀，留空不猜；典藏庫出錯不拖垮每日彙整推送。`mengong.html`：自動條目顯示「🤖 自動」徽章、無情緒值時隱藏溫度計、集數標題連到原影片、截止日提示改為週更說明。新增 `tests/test_mengong_logs.py`（15 項）入 `run_all.py`，8 組全過；以 12-12 RSS 離線預演新增 EP715～EP722 共 8 集，8 集金句皆未命中主題規則（摘要為「未經人工判讀」）。**限制**：RSS 只給最新 8 集，EP665～EP714 空窗補不回來；自動條目內容只是線索，需人工補註才有判讀價值。首次實跑為 12-13（日）21:00。 |
| 2026-12-13 | — | **AGENTS.md 納入版控＋同步規則**（JW 指示）：AGENTS.md（Codex 用協作記憶檔）原停在 2026-10-20 的 V9.7 且未進版控，改由正本整份產生並推上 main（`d4793a2`）。新增 `tools/sync_agents_md.py`（沿用首版手工換名規則；`--check` 只比對）；`tests/run_all.py` 加入「AGENTS.md 同步」一組，正本改了沒同步即失敗；「📖 文件分工」表補列 AGENTS.md。 |
| 2026-12-13 | — | **下架深海戰術藍圖 `stellar_blueprint.html`**（JW 指示）：頁面不讀戰報、與選股系統脫鉤；唯一動態功能「聲納掃描」靠公開 CORS 代理抓 Yahoo，12-13 本機實測兩個代理皆失效（corsproxy.io 401 需 API key、allorigins.win 520）。曾列 V9.9 候選「型態偵測移至 radar 端」，JW 改決下架、之後另想新創意。`git mv` 至 `_archive/`（README 記停用原因）；`index.html` 移除分頁入口按鈕（版本歷程舊文字保留）；tp-skin 由三頁同步改為 mengong／warroom 兩頁；Joe／Left／Zoey SKILL 移除頁面引用（雙頂／雙底型態知識保留於 Joe）；V10 藍圖候選項標記撤銷。GitHub Pages 該網址推送後成 404。 |
| 2026-12-11 | V9.8 | **V10 藍圖 16 項拍板後的四項落地**（JW 12-11 晚拍板、指示「四件一起做」；拍板全文見 `docs/05_Team_stock/V10_藍圖/00_V10_藍圖總覽.md` §5.0）：① **C7 ^TWII 失敗預設改中性**：`_calc_market_regime` 的 default 由多頭（2000／1.2／1.00／80）改為中性（2500／1.35／0.92／75），note 改「套用中性門檻」；只在 ^TWII 抓取失敗或不足 65 筆時生效，正常日零影響。② **D6 009828 移出姊夫池**：`POOL_SETTINGS` 與 `JIEFU_ETF_PARAMS` 刪除 009828，姊夫池 5 → 4 檔（純貴金屬），每日少 1～2 次 FinMind；009828 不再出現在戰報任何魚池（「改列 CCL/PCB 參考 ETF」尚未實作，題材池目前只收個股）。index.html 池說明、`Joe_SKILL.md` 參數表、`Grace_SKILL.md`、`docs/05_Team_stock/README.md` 同步。③ **C6 RSI 文件更正**：核心指標表由「Wilder 平均法」改為實況「簡單平均 SMA」，程式未動；改 Wilder 列 V9.9 評估。④ **F5 前端主題章節補登**：改寫為 KF-V2＋TIDE POP 現況，並註記 F6「V10 頁取代首頁」決策。⑤ **驗證**：`run_all.py` 4 組全過 —— gates 197 → **195 項**（009828 移除使迴圈式斷言少 3 項：參數齊全、停損區間、主身分；新增「009828 不在任何魚池」1 項；^TWII 兩項改斷言中性）＋git_sync 22＋盤前班 33＋黃金樣本 **1509/1509 未重建**（_calc_market_regime 不在樣本內；009828 案例以凍結卡片輸入，結果不變）。⑥ **未驗**：首次實跑為 12-14（一）20:39 Moly-Daily。 |
| 2026-12-11 | V9.8 UI | **index.html 方案 A 微互動**（JW 指示，三方案中先做 A；B 資訊下鑽、C 操作台待議）：於 TIDE POP 層之後加一段樣式與一段腳本，資料邏輯不動、零 API。① 卡片與緊湊列**捲入畫面才浮現**（IntersectionObserver，同批錯開 45ms、上限 270ms；收合的魚池展開時才觸發；進場用 `animation … backwards`，不干擾既有 hover 微浮）；② 強勢評分條由 0 長到分數、評分數字滾動（卡片加 `.tp-num[data-v]`）；③ 頂部 KPI 三數字滾動（`tpCountUp`）；④ 排序切換時卡片從舊位置**滑到新位置**（FLIP，`tpFlip`；卡片與緊湊列加 `data-flip=股票代碼`，只量 `.grid-container` 直接子層）；⑤ 卡片、膠囊按鈕、緊湊列、魚池導覽的**點擊漣漪**（另掛 `.tp-ripple-host`，不改元素 overflow，避免裁到猛虎倒數徽章）。全部效果只在 `html.tp-ia`（未要求減少動態且支援 IntersectionObserver）時生效，JS 失敗或 reduced-motion 時畫面與改版前相同。驗證：本機預覽桌機／行動版（375px，無橫向捲動）、兩主題、緊湊列表展開內卡、連續排序後卡片全數可見、漣漪自動清除、無 console 錯誤。grace.html 未同步（共用段未動，無須同步）。 |
| 2026-12-11 | V9.8 | **V9.8 其餘三項：P0 黃金樣本＋factory/ 零行為重構＋盤前 08:00 選股班**（JW 12-10 23:10 授權直接上 main，B5 視同拍板；Moly 08:00 開工）：① **P0**（`4fd13a0`）：重構前以 `1dc2044` radar.py 對凍結輸入（固定種子合成 K 線 24 組、`finmind_cache.json` 既有法人資料、12-10 戰報全部卡片、記憶海前 200 筆）算出 1,509 案例／23 個函式期望輸出，存 `tests/fixtures/golden_v98.json`；`tests/test_golden_sample.py` 比對「既有欄位含型別 100% 一致、只允許新增欄位、例外型別一致」，已入 `run_all.py`；變異測試確認改值與刪欄位皆會被攔下、加欄位放行。② **factory/**（`9898789`）：依 02_Right §2.4 將 18 個純函式搬入 `factory/`（config／warehouse／line／qc／shipping），以 AST 取原文逐字搬移：14 個本體逐字相同；`_theme_watch_sids`、`_apply_jiefu_risk_params`、`_apply_jiefu_etf_signal`、`_get_theme_tag` 4 個只把名單全域名稱改為參數，由 `radar.py` 同名包裝傳入 —— **名單類常數（POOL_SETTINGS、THEME_WATCH、JIEFU_ETF_PARAMS、PASSIVE_KAWA_TIERS、_THEME_GROUP_TAGS）刻意留在 radar.py**（F1「名單正本遷 config」尚待 JW 決策）；門檻常數移至 `factory/config.py`。`main()`、`calculate_stock_data` 等未搬函式與 `1dc2044` 逐字相同，舊版所有頂層名稱仍可由 `radar.xxx` 取用；`radar.py` 1,937 → 1,421 行，開頭補 `sys.path` 以利從任意 cwd 匯入。③ **盤前班**（`3e73d10`）：新增 `premarket.py`，只讀 `plum_blossom_data.json`／`ocean_history.json`，輸出 `premarket_brief.json`；依 04_Peter §4 三班參與表只排序戰術層（題材觀察池、被動卡娃、汪洋）主身分的買入加碼卡（強勢評分→28 天持續性→量比），核心／避險層買入卡列 `excluded`、觀察層不參與；確認戰報基準日是否為前一交易日（讀 `holidays.txt`）；警示＝接近停損（<3%）、高於甜蜜區上緣（>3%）勿追高、RSI≥75、費半前夜 ≤−2%（**門檻為暫定值，只影響提示文字**）。action 原樣抄錄，FinMind 0 次（yfinance 隔夜 3 檔）。新排程 `Moly-PreMarket`（一～五 08:00，經 `run_hidden.pyw`，StartWhenAvailable、限時 30 分），`C:\Moly\premarket_start.ps1` 比照 moly_start 交易日判斷、過 09:00 補跑即跳過、寫獨立 `premarket_ps.log`、python 未執行或結束碼為空回 1。④ **驗證**：`run_all.py` 4 組全過 —— gates 197＋git_sync 22＋黃金樣本 1509/1509＋盤前班 33 項；`Start-ScheduledTask Moly-PreMarket` 08:11 實測結果碼 0、排序 23 檔（維持 6／警示 17，費半前夜 −4.69%）、排除 7 檔、推送 `e791b01`。⑤ **未驗／風險**：重構後的 radar.py 尚未實際連網全跑（首次為 12-11 20:39 `Moly-Daily`，同時是 V9.8 四層＋標記首次排程實跑）；`schedule_progress.ps1` 看板尚未列入 Moly-PreMarket；盤前班尚無前端頁面讀取 `premarket_brief.json`。 |
| 2026-12-10 | V9.8 UI | **三分頁同步洋流潮感外皮 TIDE POP SKIN**（JW 指示）：`mengong.html`／`stellar_blueprint.html`（Tailwind 淺色）與 `warroom.html`（自帶極光深色）原本各自一套樣式、無 KF-V2，故不搬 index 的覆寫層，改各頁 `<head>` 加同一段 `<style id="tp-skin">`（三頁逐字相同，頁別差異只在 body 的 `tp-day`／`tp-night` 與末段「頁別覆寫」）：① 頂端新增統一品牌頁首 `.tp-band`（洋流章＋「彼」漸層章＋彼夫有責戰情室／子頁名＋「← 返回戰情室」膠囊，極光漸層＋流動浪緣），取代各頁原本的返回連結（孟恭 nav 內連結、藍圖固定左上按鈕、抱爆報 `.back-link` 已移除，`.back-link` 樣式保留未刪）；② 背景加洋流光斑 `.tp-ocean`；③ 頁別：孟恭 nav 改玻璃吸頂、`.navy-card` 玻璃圓角、AI 彙整框改品牌漸層、區塊標題漸層字、篩選鈕選中漸層；藍圖 h1 漸層字；抱爆報 h1 漸層字＋分析師卡陰影與 hover 微浮。資料邏輯、React 元件、JS 一律未動；`prefers-reduced-motion` 時靜止。驗證：三頁桌機與行動版（375px）實測不跑版、無 console 錯誤；三頁未有日航／夜航切換（沿用各頁原本明暗）。 |
| 2026-12-10 | V9.8 UI | **index.html「洋流潮感 TIDE POP」換膚**（JW 指示「太僵硬、不夠品牌感，要更接近 Z 世代洋流氛圍」，Zoey 設計）：於 KF-V2 樣式末端疊加只作用於 index.html 的覆寫層，結構／id／資料邏輯不動、零 API。① 背景改四色洋流光斑（青／藍／紫／粉）緩慢漂移＋泡泡顆粒；頁首改極光漸層並加流動浪緣；② 大標改 Noto Sans TC 900 漸層字（`--f-d` 改無襯線，字型連結補 900 字重）；狀態列、公告、搜尋框、按鈕、分段切換改玻璃膠囊；KPI 改四顆玻璃泡泡卡；魚池導覽改浮動玻璃膠囊列（選中為漸層實底）；個股卡 18px 圓角玻璃＋hover 微浮，買入卡改三色漸層框＋外光暈，買入按鈕改梅紅→紫漸層（白字對比 ≥5.3）。③ 順修：`html,body` 的 `overflow-x:hidden` 使 body 成為捲動容器、魚池導覽 sticky 失效（改版前即存在），改 `overflow-x:clip` 恢復吸頂。④ **刻意偏離 KF-V2 §12 動態守則**（允許背景漂移、浪緣、hover 微浮與玻璃陰影），`prefers-reduced-motion` 時全數靜止；站台仍為 KF-V2，尚未同步。⑤ 驗證：本機預覽夜航／日航、桌機／行動版（375px）實測可讀不跑版、無 console 錯誤。同日 **`grace.html` 同步**（JW 指示）：共用段（Token、背景、頁首、日誌頭、膠囊按鈕、區塊標、頁尾）與 index.html 逐字相同，**改一邊須同步另一邊**；另加 grace 專屬覆寫 — 題材總覽與港口條目改玻璃圓角卡、成鏈港口改青→紫→粉漸層框、熱度條漸層、主題鏈連線改流動漸層、航線帳本改漸層軸線、連動矩陣圓角格、深度專題玻璃卡；兩主題與行動版實測正常、無 console 錯誤。 |
| 2026-12-10 | V9.8 | **魚池分類「四層＋標記」**（V10 藍圖 A1～A3，JW 12-10 拍板；A4 定案 V9.8 自 12-10 開工；規格正本 `docs/05_Team_stock/V10_藍圖/04_Peter_魚池重設計.md` §3.9）：① `radar.py` 新增 `POOL_LAYERS`／`POOL_PRIORITY`／`POOL_DISPLAY_NAMES`（不改 `POOL_SETTINGS` 結構），import 時斷言每個輸出池鍵皆有分層；新增純函式 `_assign_primary_pool`（跨池主身分：避險＞核心＞題材＞汪洋＞候補，猛虎為標記不競逐，未設層池鍵報錯）、`_persistence_badge`／`_window_hits`（與猛虎晉升同口徑的 28 天窗口次數）、`_build_pool_meta`；戰報新增頂層 `pool_meta`、卡片 `primary_pool`、汪洋卡 `persistence_badge`。**訊號、名單、`pools` 鍵名、`dashboard_stats`、猛虎輸出一律不變**，零 API。② `index.html`：魚池依核心→戰術→避險→觀察→標記分組並加層標題；測試員顯示「題材候補區」（讀 `pool_meta.display_name`，舊戰報退回原名）；猛虎改預設收合；卡片加「持續性 n 次」與非主身分處「主身分：○○」徽章；版本徽章、航行公告、頁尾、規則說明升 V9.8。③ **驗證**：`tests/test_gates.py` 新增 ⑬ 段 32 項（2308／2344／2327→楓大、4716→彼神黃金、4749／8299→題材、姊夫 ETF→姊夫、冪等、未設層報錯、徽章窗口邊界），gates 165 → **197 項**＋git_sync 22 項全過；以 12-10 實際戰報離線套用，既有欄位逐欄一致（只多新增欄位）；`grace_theme_gen.py` 新舊戰報產出完全相同；瀏覽器實測新／舊戰報皆正常渲染、兩主題無 console 錯誤。未驗：`backtest_generator.py`（需連網，僅讀既有欄位）。|
| 2026-12-05 | — | **index.html 子類標籤專屬配色**（JW 指示）：`themeTypeMap` 補 14 個子類標籤（正本 `radar.py` `_THEME_GROUP_TAGS`，鍵值以程式比對一致），CSS 依大題材分 6 色 — CCL/PCB/玻纖布/樹脂 橘、記憶體/HDD 青綠、封測 長春花藍、散熱/電源 珊瑚紅、資安/軟體 萊姆、特用化學 洋紅，子類以 emoji 區分。泡泡糖版另給深色系；原 5 色（AI／半導體／生技／航運／綠能）在淺底對比只有 1.1～1.8，一併補淺色版覆寫。對比度以 WCAG 公式實算（標籤底色疊加後）：極光 ≥5.4、泡泡糖 ≥4.5，皆過 AA；瀏覽器實測兩主題 computed color 正確。 |
| 2026-12-05 | — | **Grace 週六漏跑修正（假成功）**（JW 指示）：① **現象**：11/7、11/14、11/21、11/28、12/5 每逢週六 `Moly-GraceDaily` 結果碼皆為 0，但 `moly.log` 無任何 [Grace] 紀錄、`grace_theme_data.json` 未更新（12/5 停在基準日 12-03）；平日與週日正常。② **根因（實測重現）**：週六 06:00 與 `Moly-BacktestWeekly` 同時觸發，兩支 `*_start.ps1` 都以 `*>>` 寫同一個 `moly_ps.log`；回測先佔住檔案 → Grace 端 Out-File 開檔失敗 → **python 根本沒執行**，`$LASTEXITCODE` 為空而 `exit` 回 0，排程器記成成功。③ **修法**（`C:\Moly\grace_start.ps1`，原檔備份 `grace_start.ps1.bak_20261205`）：改寫獨立日誌 `grace_ps.log`（已被 `*.log` 忽略、不進版控）；執行前清空 `$LASTEXITCODE`，python 未執行或結束碼為空即 `exit 1`。以佔住日誌模擬撞檔，`-File` 模式回 1 ✅。看板只讀 `moly.log`／`radar_run.log`，無須改。④ **補跑**：`Start-ScheduledTask Moly-GraceDaily` 09:15 完成、結果碼 0、基準日 2026-12-04、推送 `1072c02`。殘留：`backtest_start.ps1`／`moly_start.ps1` 仍有同樣的「開檔失敗回 0」寫法，但目前無撞時段。 |
| 2026-12-05 | — | **題材觀察池 theme_tag 全面改依子類指定**（JW 指示檢查其他題材）：盤點其餘五大題材 42 檔，22 檔顯示「📌 其他」（產業別多為「電子工業／電子零組件業」大類，比對不到關鍵字），5 檔誤標（勝一、三福化、中華化、永光因「化學生技醫療」被標成生技醫療；台達電被標成半導體）。`radar.py` 由逐組列舉改為 `_THEME_GROUP_TAGS`（14 個子類 → 標籤）自動展開成 `_THEME_TAG_BY_SID`，55 檔全數改用子類標籤；新增子類未補標籤時 import 即報錯，避免再漏。**跨池影響**：成分股在其他魚池的卡片標籤一併改變 — 楓大 2308（半導體→🔌 電源）、2344（半導體→💾 記憶體）；彼神 4716（半導體→🧫 電子材料）；測試員 4749（半導體→⚗️ 半導體特化）、8299（半導體→💾 記憶體）；汪洋／猛虎當日的 3029（軟體/遊戲→🛡️ 資安）、2453（其他→💻 軟體服務）。純顯示、零 API，篩選與評分不受影響；`tests/run_all.py` 全過。 |
| 2026-12-05 | — | **theme_tag 補 CCL 銅箔基板＋PCB 載板**（JW 指示）：`_THEME_TAG_BY_SID` 加入 `THEME_WATCH`「CCL 銅箔基板」組（2383 台光電、6274 台燿、6213 聯茂），產業別「電子零組件業」比對不到關鍵字，原顯示「📌 其他」，改為「🧱 CCL 銅箔基板」；純顯示、零 API，`tests/run_all.py` 全過。同日追加 PCB 載板組（2368 金像電、3037 欣興、8046 南電、3044 健鼎，原全為「📌 其他」）改為「🟩 PCB 載板」。 |
| 2026-12-04 | — | **2027 年度切換 P0＋年度計畫**（JW 指示）：① `C:\Moly\holidays.txt` 補入證交所 116 年開休市日期表的 19 個平日休市日（封關 2/1、2/2–2/3 僅結算交割、2/11 開紅盤、12/31 元旦補假），以 `moly_start.ps1` 同一解析式驗證；原檔備份 `holidays.txt.bak_20261204`（倉庫外）。② `radar.py` 新增 `_THEME_TAG_BY_SID`，玻纖布四檔（1802／1815／5340／5475）的 `theme_tag` 由「📌 其他」改為「🧵 玻纖布」（產業別為玻璃陶瓷／電子零組件業，關鍵字比對不到；名單取自 `THEME_WATCH`，不另寫一份）；`_get_theme_tag` 加 `sid` 參數，三處呼叫點同步；純顯示、零 API，`tests/run_all.py` 全過。③ 新增 `docs/05_Team_stock/2027_台股投資計畫.md`（季度路線圖、組合風控方向、資金框架、待 JW 拍板 5 項）。猛虎跨日留任 JW 決議延到 Q1（待訊號回測）。同日追加：4722／4764 高頻樹脂原誤標「💊 生技醫療」（產業別「化學生技醫療」命中「醫療」），同法改為「🧪 高頻樹脂」；同產業別的非題材股（如 4743）不受影響。 |
| 2026-11-22 | — | **Tim SKILL 對齊 V9.7**（P0 深度盤點、JW 指示）：`Tim_SKILL.md` V2.2 → **V2.3**，名單註記由「V8.9 已更新」改為對齊 V9.7（楓大 8／彼神 7 與 `POOL_SETTINGS` 核對一致），補 2026-09-21 楓大新增 4532；新增「V9.0–V9.7 引擎對齊摘要」— V9.5 停牌守門旗標納入健檢風險訊號、V9.4 空跑保護下先確認戰報日期、A1／A2 與猛虎窗口不影響楓大彼神、姊夫 ETF 池／被動卡娃／題材觀察池不在健檢範圍、跨池重複個股（2308／2327／2344／4716）以魚池身分為準。`.claude\agents\tim.md` 描述與 SKILL 版本引用同步。Team Stock 成員 SKILL 至此 8 人對齊 V9.7（Peter／Maple SKILL 內容不涉引擎規則，未加版本註記）。仍未處理：claude.ai 帳號上的 Team Stock 個人 skill 仍寫 V9.2（本機無檔，須手動）。 |
| 2026-10-23 | — | **成員 SKILL 與 agent 定義檔對齊 V9.7**（JW 指示）：六位 Team Stock 成員自述由 V9.3／V9.2 升至 V9.7 — Eric V1.5（V9.5 停牌守門旗標納入籌碼解讀前置檢查、V9.7 題材池列為非監控範圍）、Grace V2.6（V9.7 六大題材觀察池、grace_theme_gen V2.0 熱度三態與自適應連動門檻、grace.html 題材區塊鏈）、Joe V2.6（V9.6 猛虎 28 天滑動窗口、V9.5 守門後的訊號解讀紀律）、Right V2.5（V9.4 空跑保護、V9.5 守門純函式、V9.6 記憶海 dates、V9.7 題材池 API 預算）、Left V2.5（V9.7 UI 落地、gates 165 項測試紀律、git_sync V1.4 推送紀律）、Zoey V2.5（V9.7 UI 版面與 V9.5／V9.6 卡片徽章）；每份新增「V9.4–V9.7 引擎對齊摘要」段落。`.claude\agents\` 六個 agent 檔同步版本註記與 SKILL 版本引用。同日另將方法論工具包 `Zoey_war-room-designer_SKILL.md` 與其全域安裝副本（`.claude\skills\war-room-designer\`）對齊 V9.7 UI：frontmatter `aligns_with`／`updated`、Phase 0 頁面與資料源（補 mengong.html、grace_theme_data.json、display-only 不計入統計）、Phase 2 新增題材熱度與連動列（grace.html 不載 Chart.js、走手寫 SVG）、Phase 3 `data_note` 橘色提示列語意、Phase 4 reduced-motion 與淺色 12px 小字對比自檢、新增「凍結資料當現行值」風險旗標；兩份寫入後逐字比對一致。 |
| 2026-10-23 | — | **待處理清單 B01–B07 收尾**（Magic Lab 盤點、JW 指示）：① 四個專案 skill（data-quality-auditor／karpathy-coder／llm-cost-optimizer／statistical-analyst）由「對齊 radar.py V9.0」升至 V9.7，專案正本與使用者層副本（%USERPROFILE%\.claude\skills）同步寫入、逐字一致；各補「V9.4–V9.7 對齊要點」段落，llm-cost-optimizer 的 L2 快取由誤植的 DuckDB 更正為 radar.py 實際的 JSON 快取（finmind_cache／TaiwanStockInfo／stock_result_cache／yf_info_cache）。② README.md 檔首升 V9.7／V9.7 UI，補 run_hidden.pyw 與 tests/。③ Moly_SKILL V2.2 → **V2.3**：補 run_hidden.pyw 無視窗啟動器、git_sync V1.4 推送自癒、V9.4 Failed-NoData 狀態判讀、排程異常排查表；API 評估基準由「< 300 優良」校正為對齊引擎目標 < 200；修正「只要同步」指令原寫手動 git push（違反唯一推送規則）。④ .claude\agents\oscar.md 描述補 OSAT 封測週報。未處理：claude.ai 帳號上的 10 個 Team Stock 個人 skill 仍寫 V9.2（本機無檔，須手動）；pid-planner-toolkit 與選情儀表板尚未指定負責成員。 |
| 2026-10-20 | — | **🔗 題材觀察池新增 4716 大立**（JW 指示，54 → 55 檔，2026-10-20 20:39 排程起生效）：`radar.py` `THEME_WATCH`「特用化學 → 電子材料」追加 `"4716"`（與達興材料、永光同組；轉型主軸為導電高分子水性分散液切入固態電容，同日已列入 `grace.html` 個股轉型深度專題）。4716 已在 🌟 彼神黃金魚池，法人資料走快取、**零額外 API**。仍為 display-only，不影響篩選與猛虎晉升。 |
| 2026-10-19 | V9.7 | **六大題材觀察＋Grace 題材鏈**（JW 指示，Peter／Grace 規劃、Zoey 版面）：① **題材**：在被動元件之外新增 `THEME_WATCH` 六大題材 54 檔（CCL/PCB/玻纖布/樹脂、記憶體/HDD、封測、散熱/電源、資安/軟體、特用化學；代碼與上市櫃別以 FinMind `TaiwanStockInfo` 核對，成分股參考媒體／券商題材整理，HDD 與樹脂族群較小、名單可再調）。規格同被動卡娃：display-only、不參與篩選、不影響猛虎晉升、不計入儀表板統計，套停牌守門；輸出至戰報**頂層 `theme_watch`**（刻意不放進 `pools`，index.html 魚池渲染與統計零影響）。題材卡與被動卡娃卡另存 `closes_21d`。每檔 1 次 FinMind 法人 API，與既有魚池重疊者走快取，首跑約 +50 次（仍 < 200）。② **Grace V2.0**（`grace_theme_gen.py`）：題材熱度＝站上 MA5 比例＋5 日報酬＋平均評分 → 升溫（廣度≥60% 且 5 日報酬>0）／降溫（廣度≤30% 且 5 日報酬<0）／盤整；題材連動＝近 20 日題材等權日報酬 Pearson 相關，**門檻自適應** ρ ≥ max(0.6, 當日兩兩平均 ρ＋0.15)（大盤齊漲齊跌時自動拉高），雙方非降溫即相連。原設計「扣除全題材平均」的殘差相關因只有 7 個題材而系統性偏負（10/19 實測最高 0.32、原始相關 0.04～0.68），鏈幾乎不可能成立，首跑後改掉，連通且含升溫題材者成「主題鏈」；區塊雜湊串接前一區塊（呈現用）。舊欄位 `tiers`／`stat`／`theme_overview` 保留；來源戰報無 `theme_watch` 時只產被動元件。③ **前端**：`grace.html` 全面改版為「題材區塊鏈」（置頂主題鏈橫向串接＋全題材垂直帳本＋連動矩陣，太空星空＋三層海浪，行動版改直向串接、尊重 reduced-motion）；個股轉型深度專題原樣保留。`index.html` 版本徽章／系統橫幅／頁尾升 V9.7，分頁入口改名「🔗 彼神題材鏈」。④ **測試**：`tests/test_gates.py` 新增 ⑫ 段 37 項（名單結構、`_recent_closes`、熱度三態、自適應門檻、成鏈條件、題材指數、雜湊串接），gates 128 → **165 項**＋git_sync 22 項全過。⑤ 限制：題材背景文字為規則式產業敘述、非即時新聞；連動以 20 日報酬計算，樣本短、僅作題材輪動參考【資料不足：未做回測】。 |
| 2026-10-18 | V9.5 | **停牌／資料落後守門：修補 6173 假「買入加碼」**（Peter 週報發現，JW 授權）：① **事件**：🃏 被動卡娃池 6173 信昌電 10/14～10/16 戰報為「買入加碼」，`grace_theme_data.json` 跟著列為買入加碼。② **停牌原因**：信昌電辦理 6% 現金減資，舊股 10/6 為最後交易日、**10/7～10/16 停止買賣**，換股基準日 10/16，**新股 10/19 恢復上櫃買賣**，每股退還 0.6 元（10/23 發放）；非營運異常（來源：鉅亨網、TVBS 等媒體報導，未核對公司公告原文）。③ **機制**（git 歷史逐日回放）：Yahoo 對停牌期補「收盤凍結 302.13、量 0」的列，price_date 落後 1～3 日；5 日後 MA5 = 收盤，`close ≥ MA5` 恆成立，加上 30 日法人 +4194 > 0，全局訊號翻成買入加碼（vol_ratio 1.0 為 5 日均量 0 時的預設值）。同類樣本：10/01 🌊 汪洋 2323、08/27 汪洋 1563 皆 price_date 落後一天仍以買入加碼入池、計入記憶海。④ **修法**：新增純函式 `_latest_trade_date(valid_dfs)`（全市場最後一列日期取**眾數**，不取 max 以免單檔異常未來日期誤殺全市場）與 `_apply_trading_halt_guard(s_data, latest_trade_date)`（當日 `volume == 0`，或 `price_date` 落後最新交易日 → 強制「靜候觀察」，寫入 `data_note`「⏸️ 停牌／無成交，訊號暫停」或「股價資料停在…落後…」與 `signal_paused`；「無資料」卡原樣返回；評分、停損欄位不動）。三處呼叫點：汪洋大魚市場掃描（action 判斷前，攔截數 `yf_skipped_stale` 併入日誌，攔下者不入汪洋、不計記憶海）、魚池監控段（姊夫 `_apply_jiefu_etf_signal` 之後）、被動卡娃段。A1／A2 閘門與強勢評分未改。⑤ **前端**：版本徽章與 system-alert 升 V9.5；卡片於動作框上方顯示 `data_note` 橘色提示；規則說明區補 V9.5 一行。⑥ **測試**：`tests/test_gates.py` 新增 ⑨ 段 19 項（6173 實況重現、2323 日期落後、正常卡不誤殺、比眾數新的日期不誤殺、冪等、無資料卡、最新交易日未知、姊夫 ETF 訊號後覆寫、眾數抗離群），離線合計 89 ＋ 22 ＝ 111 → **108 ＋ 22 ＝ 130 項全過**。以 10/16 實際戰報回放：買入加碼 50 → 49，僅 6173 被改判。⑦ **殘留風險**：6173 於 10/19 復牌，減資後參考價約 (302.13−0.6)/0.94 ≈ 320.8；若 Yahoo 未還原歷史價，MA5／MA30 會被跳空拉扯而出現假突破，本守門擋不到（當日有量、日期正常），復牌後須觀察。 |
| 2026-10-18 | V9.6 | **🐅 猛虎晉升改 28 天滑動窗口**（Peter 週報發現、Right 規劃、JW 授權）：① **問題**：記憶海 `count` 只增不減，2026-10-16 共 660 支中 count≥3 有 374 支（56.7%），已逼近 A2 判定的「77% 等同失效」；猛虎池幾乎就是當日汪洋評分前 8 名（重疊 80%）。② **回放**（git 歷史 70 個掃描日 07-07～10-16，評估 08-05～10-16 共 50 日，收盤價以 yfinance 取得、零 FinMind）：重建的累計值與實際檔案完全一致，現狀猛虎成員吻合率 100%。比較 7 案（現狀／近 10、15、20 日≥3／連 3 日／近 5 日≥3／近 10 日≥5）後選 **A20**：全體達標比例 56.7% → 26.7%（回到 A2「28% 具鑑別度」水準），合格占當日汪洋 65% → 50%，與汪洋前 8 重疊 80% → 69%，滿編日數 47/50 不變；連 3 日、近 10 日≥5 會頻繁空池。③ **回放的誠實結論**：各案 5／10 日報酬差距都在 ±1 個標準誤內（5 日標準誤約 ±0.5 個百分點），出現次數分層也無單調關係 —— 本次改版只恢復門檻語意，**不宣稱提升報酬**【資料不足：50 日、以多頭為主】。日換手率各案皆約 74～81%，是結構問題（昨日猛虎僅約 30% 今日仍在汪洋，而晉升只取當日命中股），門檻改不動；跨日留任需保留非當日命中股，最壞每日 +8 次 FinMind，另案由 JW 決議。④ **實作**：`radar.py` 新增 `TIGER_WINDOW_DAYS = 28`（判定與 20 個掃描日窗口只差 1.1%，且不受排程漏跑影響）、`TIGER_MIN_HITS = 3`；`merge_ocean_history` 每筆另存 `dates`（只追加、去重），晉升改看窗口內次數；`count`／`last_date` 照舊累計，缺 `dates` 的舊格式退回累計判斷；`promoted ⊆ 當日命中`，API 呼叫數不變。⑤ **資料回補**：新增 `tools/backfill_ocean_dates.py`，自 git 歷史 74 個版本彙整每支的 `last_date` 作為命中日，660 支全數通過 `len(dates) == count` 校驗（不一致 0）；只新增欄位，筆數與累計值不動。回補後 10/16 窗口達標 141 支（21.4%）。檔案因逐日清單由 44 KB 增至 116 KB。⑥ **前端**：`index.html` 猛虎倒數徽章改用 28 天窗口次數（有 `dates` 時），本機預覽實測 141 支達標、無 console 錯誤。⑦ **測試**：`tests/test_gates.py` 新增 ⑩ 窗口晉升（窗口邊界 today−27 計入／−28 不計入、Date-Lock、真·僅追加、舊格式退回、promoted ⊆ 當日命中）與 ⑪ 回補工具兩段，`run_all.py` 全過（gates 128 項＋git_sync 22 項）。同日另有 V9.5 停牌守門（6173 案）。 |
| 2026-10-11 | — | **🌟 彼神黃金魚池新增 4716 大立**（JW 指示，6 → 7 支，2026-10-12 20:39 排程起生效）：`radar.py` `POOL_SETTINGS` 追加 `"4716"`（FinMind 快取確認為上櫃 tpex、名稱大立）；本檔魚池表與 `Tim_SKILL.md` 檔數同步。 |
| 2026-10-02 | — | **🔥 姊夫爆發小魚池新增 009828 中信台日韓PCB**（JW 指示，4 → 5 支）：`radar.py` `JIEFU_ETF_PARAMS` 追加 009828（類型原型、多方、1 倍，停損停利 −7%／+8%、建議部位 29,000 元），`POOL_SETTINGS` 同步；訊號沿用池內技術雙確認，並排除於全域多空比。⚠️ 此檔為**股票型產業 ETF、非貴金屬**，池定位由「貴金屬 ETF 戰術池」擴為「ETF 戰術池」；2026-09-02 上市，未滿 30 個交易日前 Yahoo 回傳筆數不足，會走 FinMind 股價補抓（每日多 1 次 API），MA30／突破天數以收盤價代入或歸零，約 10 月中後自動恢復正常。index.html 池說明、`Joe_SKILL.md` 參數表、`Grace_SKILL.md` 池描述同步。 |
| 2026-09-30 | — | **排程改無視窗啟動：根除 `0xC000013A` 中斷**（20:39 Moly-Daily 失敗排查）：① **現象**：radar 於 20:39:01 正常啟動，下載至第 4 批（451~600 檔，最後寫檔 20:46:17）時 powershell／moly.py／radar.py 三層同時結束，`moly.log` 無「任務結束」，工作排程器結果碼 **3221225786（`0xC000013A`）**，當日戰報未產出。與網路、GitHub、前一日 git_sync V1.4 皆無關（尚未走到推送）。② **根因（實測重現）**：Windows 11「預設終端機＝由 Windows 決定」會讓 Windows Terminal 接管新主控台；排程的 `powershell -WindowStyle Hidden` 是「先開視窗再隱藏」，接管後實為**可見＋最小化**的 Windows Terminal 視窗，掛在工作列。以相同方式啟動三層測試程序並對其視窗送 `WM_CLOSE`，powershell 結束碼即為 3221225786、子程序全滅，與事件完全一致。目前的 WindowsTerminal.exe 於 20:47:52（開啟排程進度看板時）才啟動，代表排程視窗在此之前已被關閉（否則看板會併入既有程序）。③ **已排除**：電池（桌機）、關機／睡眠／登出（System 事件 20:30–20:55 僅截圖工具紀錄）、`RunOnlyIfIdle`（未設）、看板程式（唯讀，無終止指令）。關閉者無紀錄可查（TaskScheduler Operational 記錄未啟用）【資料不足】。2026-07-10 同碼事件當時歸因於防毒服務，看板為 07-09 建立，研判很可能同因（無法回頭驗證）。④ **修法**：新增 `C:\Moly\run_hidden.pyw`（`pythonw.exe` 無主控台，再以 `CREATE_NO_WINDOW` 執行子程序 —— 沒有任何可關閉的視窗；結束碼原樣傳回），四支排程動作改為 `pythonw.exe "C:\Moly\run_hidden.pyw" <原指令>`，觸發條件未動；原設定匯出備份於 `C:\Moly\task_backup_20260930\`。孟恭原為 `cmd.exe /c`（連隱藏都沒有，每日 21:00 直接跳視窗）一併改善。不採 `conhost --headless`：實測無視窗但結束碼一律回 0（子程序 exit 7 → 0），會讓看板把失敗顯示為成功。⑤ **驗證**：啟動器離線三測（`powershell -File` 中文輸出以 `*>>` 重導 → 仍為 UTF-16 LE、結束碼 5；`cmd /c` 含空白路徑 → 結束碼 9；大數值結束碼 3221225786 原樣傳回），執行中多出視窗數皆為 0；再以 `Start-ScheduledTask Moly-GraceDaily` 走真實排程器路徑：5 秒完成、結果碼 0、無新增視窗、`moly_ps.log` 編碼正常、推送成功（`cff411f`，Grace 基準日 2026-09-30）。⑥ **當日補救**：以 `python moly.py` 補跑（21:21 → 22:03，1987 檔有效股價、API 181 次、push 第 1 次成功，`ad4e32a`）；孟恭 21:00 於改設定前正常執行。耗時 42 分仍屬 yfinance 端緩慢（連兩日），另案觀察。 |
| 2026-09-29 | — | **推送失敗自癒：git_sync V1.3 → V1.4**（21:17 Moly-Daily 推送失敗排查）：① **直接原因**（外部）：`git push` 兩次（21:17:25／21:17:42）皆遭 GitHub 回 `remote: Internal Server Error`（`[remote rejected] main -> main`，附 Request ID），同輪 `pull --rebase` 成功，排除網路、認證、衝突與推送鎖；GitHub 狀態頁該時段無公告事故，研判為未公告的短暫 5xx。戰報 commit `68aaa06` 滯留本機。② **潛在缺陷**（本系統）：依告警執行 `python git_sync.py` 補推，因「無新變更」直接 `return True` 並印出「資料與雲端一致」——**實測 exit 0 但完全未推**，本機仍領先 origin 1 筆。文件記載的補推指令在此情境下失效，且之後任何無新變更的排程也不會帶走滯留 commit。本次以 `git pull --rebase && git push origin main` 完成補推。③ **修法**：(a) 無新變更時改查 `origin/main..HEAD` 領先數，有滯留 commit 就繼續 `pull --rebase → push`，真的無事可做才略過 —— 推送失敗由「需人工補推」變為**任一後續排程（孟恭 21:00／Grace 06:00／隔日 radar）自動帶走**；(b) push 重試由 2 次／間隔 15 秒改為 **4 次／退避 15→45→90 秒**（常數 `PUSH_RETRY_DELAYS`），涵蓋短暫 5xx；(c) 持鎖最壞時間 510 秒，壓在陳舊鎖門檻 600 秒內，避免等待方誤回收仍在使用中的鎖；`radar.py` 的 `SYNC_TIMEOUT_SECONDS` 360 → **720 秒**（等鎖 180 ＋ 持鎖 510 ＝ 690），否則會把仍在重試的推送砍掉。④ **測試**：新增 `tests/test_git_sync.py`（**22 項**，以暫存 bare repo 當 origin、pre-receive hook 模擬 GitHub 500，全程不碰 GitHub），涵蓋滯留補推、無事不誤推、既有 commit 回歸、2 次拒收後重試成功、重試耗盡後由下一支排程自癒、逾時預算三方一致；並以 commit 前的 V1.3 反跑確認①④兩段**如預期失敗**。已納入 `run_all.py`，離線合計 89 ＋ 22 ＝ **111 項全過**。⑤ 附帶觀察：本輪耗時 38 分（平常約 13 分），快取時間戳顯示 yfinance 全市場下載耗 36.5 分（平常約 11 分）、FinMind 僅約 2 分，屬 Yahoo 端緩慢；取得 1986 檔有效股價，空跑保護正確放行，與推送失敗無關。已知限制：推送重試期間最長持鎖約 8.5 分，若恰逢孟恭 21:00 等鎖（上限 180 秒）會逾時略過，孟恭資料順延至隔日更新。 |
| 2026-09-21 | — | **🍁 楓大永動魚池新增 4532 瑞智**（JW 指示，7 → 8 支，2026-09-22 20:39 排程起生效）：`radar.py` `POOL_SETTINGS` 追加 `"4532"`（FinMind 確認為上市 twse、名稱瑞智）；本檔魚池表與 `Tim_SKILL.md` 檔數同步。離線測試 89 項全過。 |
| 2026-09-17 | V9.4 | **全市場空跑保護＋Grace 拒吃壞戰報**（2026-09-17 執行後稽核）：① 事故重現 —— 2026-09-16 20:57 那輪（機器剛喚醒、網路未就緒）yfinance 全市場下載 **0 檔成功**，但 `radar.py` 取得 `valid_dfs` 後無任何數量判斷，仍走 `force_show` 產出全「無資料」卡片：五池 `price_date` 全為 `0000-00-00`、汪洋大魚 0 支、🐅 猛虎池整個池從輸出消失、`market_regime` 註記「^TWII 資料抓取失敗」，`log_report` 卻回報 **`Success`**，戰報照常覆寫並推上 GitHub（`3c188c7`）。記憶海因既有護欄未受損（535 支原樣保留 ✅）。② 污染擴散 —— 隔日 06:30 的 Grace 讀到這份壞檔，`grace_theme_data.json` 的 `source_price_date` 變 `0000-00-00`、13 檔題材持續性全評「低」，grace.html 掛著錯誤資料直到人工發現。③ **上游修法**：新增純函式 `is_market_data_sufficient(valid_count, target_count)` 與常數 `MIN_VALID_DFS`（100 檔）／`MIN_VALID_DFS_RATIO`（30%），於下載完成、進入雷達濾網「之前」攔截；觸發時中止並保留前一輪戰報、不更新記憶海、不推送，`log_report` 狀態改 **`Failed-NoData`** 供看板與 `moly.py` 告警。門檻刻意取寬（正常執行覆蓋率約 78%，2026-09-17 為 1985/2543），只擋「明顯整批失敗」，不誤殺部分抓不到的常態。④ **下游第二道防線**：`grace_theme_gen.py` 升 V1.1，新增 `_is_plum_usable(passive)`，來源戰報全數 `price_date` 為 `0000-00-00` 或 `close` 全為「無資料」時保留既有題材檔不覆寫；僅部分個股缺漏則照常放行，不因單檔誤殺整份題材。⑤ **測試**：`tests/test_gates.py` 新增 ⑦⑧ 兩段，離線斷言 75 → **89 項全過**（含以 0/2543 重現事故、以 1985/2543 確認不誤殺、兩個門檻的邊界值）。⑥ 線上資料修復：以 9/17 正確戰報重生 `grace_theme_data.json`（基準日 2026-09-17、高0/中2/低11）。 |
| 2026-08-22 | V9.3 | **姊夫爆發小魚池重新設計：動態個股篩選 → 貴金屬期貨 ETF 固定池**（JW 決議）：① **移除全部 5 道 V9.2 條件**（inst_grade S/A、trend_quality STRONG/HEALTHY、ma5_breakout_day 1~3 日、金融傳產排除、融資 10 日遽增閘門）與 `_select_jiefu_pool`／`_is_excluded_industry`／`_check_margin_not_surging` 三個函式及 `JIEFU_EXCLUDED_INDUSTRIES`（無死碼殘留，測試以 `hasattr` 斷言）。改因回放 34 個掃描日（V9.2 上線 07-07～08-21）**19 日掛零（56%）**，滿編僅 3 日；瓶頸歸因為條件② 趨勢品質（08-21 當日 S/A 39 支 → 僅 7 支通過，STRONG 掛零）與條件③ 突破 1~3 日的交集過窄——② 要求收盤連續 5~8 日站上 MA5、③ 要求 MA5 剛上穿 MA30 僅 1~3 日，實務上只有急拉股同時成立。② **名單改固定 4 檔**：00635U 黃金期貨、00708L 黃金正2、00674R 黃金反1、00738U 白銀期貨（正本 `JIEFU_ETF_PARAMS`，改名單只動這一處）；四檔皆實測 FinMind 有完整日線（不在 `pure_stocks` 全市場掃描名單內，走雙重火力補抓）。③ **停損停利依商品槓桿分級**（`_apply_jiefu_risk_params` 改寫）：原型／反向 −7%／+8%，正2倍槓桿 −10%／+12%（−7% 對 2 倍商品等於標的跌 3.5% 即出場，過緊）；建議部位由曝險金額 ÷ 停損幅度反推自動縮放（29,000／20,000 元）。④ **動作訊號改純技術雙確認**（新增 `_apply_jiefu_etf_signal`）：`close ≥ MA5` 且 `vol_ratio ≥ 1.0`，取代全局的 `inst_buy_30d > 0`——實測四檔法人資料以 `Dealer_Hedging`（自營避險造市）為主，不代表看多看空；卡片附 `action_basis`／`chip_note` 說明，反向 ETF 另加 `signal_direction_note`「訊號成立＝偏向金價下跌方向」避免誤讀。⑤ **儀表板統計**：姊夫池排除於全域多空比（`_global_ratio_exclude`），因反向 ETF 的「買入加碼」與個股語意相反；池內健康度（`pool_buy_stats`）保留。⑥ **前端**：卡片新增商品類型徽章（原型／正2倍槓桿／反向1倍）、風險說明框、非買入卡片補顯示停損停利列；池說明與版本日誌同步。⑦ **測試**：`tests/test_gates.py` ③④⑤ 三段改寫，75 項離線斷言全過（原 57 項含融資閘門測試已隨函式移除）。前端以本機 mock 資料實測渲染四張卡片正確、無 console 錯誤。 |
| 2026-08-01 | — | **記憶海僅追加修正與回補（稽核 A1／A2／A3，對應發現 F-01／F-02）**：① **A1**（`244b1ca`）`new_history` 改以既有累計正規化複製為基底，只更新命中股的 `count`／`last_date`，未命中者原樣保留；向下相容（V6 純 int）改為對整份歷史生效；防清空護欄由「當日 0 檔才保留」升級為「**筆數縮水即不覆寫**」。猛虎晉升觸發範圍刻意維持只從當日命中股，避免拉入無當日股價個股觸發雙重火力補抓、推高 API。27 項離線斷言全過。② **A2**（`a8584b8`）記憶海回補採 W4 窗口（V9.2 上線 07-07～07-30，18 個掃描日），3 支 → 241 支；不採全歷史（80 天窗口 870 支中 671 支達 count≥3＝77%，門檻等同失效），W4 為 28% 仍具鑑別度；回放排除 7 筆非掃描 commit，7/10 由誤採的重建檔 56 支修正回當日實際 34 支。③ **A3**（`6f5a424`）補跑 7/31 空窗：以 `FORCE_RUN=true` 走完整生產路徑，12 分 15 秒、API 64 次、`push_status OK`。生產驗證：當日命中 16 支，舊邏輯會把記憶海砍到 16 支，實際 241 → **246 支**，count≥3 者 68 → 70 支，猛虎池 0 → **8 支滿編且全數「買入加碼」**。④ F-02 根因更正：非 DNS 中斷，而是**掃描中途機器重啟**（`0x40010004` DBG_TERMINATE_PROCESS，事件記錄 20:51:29 關機／20:51:55 開機），與 7/10 的 `0xC000013A` 同屬「掃描執行中機器被關掉」，程式面無法防堵（殘留風險）。 |
| 2026-08-01 | — | **文件單一事實來源建立（稽核 C1，對應發現 F-06／F-04）**：魚池設定、強勢評分、技術架構、排程、前端主題五段規格集中於本檔，新增「📖 文件分工」章節載明規則；`README.md` 刪除上述重複段落，改為簡介＋導引＋連回本檔；`docs/00_INDEX.md` 移除成員 SKILL 版本號硬編欄位，改以「版本以各 SKILL 檔尾自述為準」指向正本，根除索引與檔案版本漂移。併入 README 專有且較新的事實：流程圖補第四關量比與 A1／A2 雙閘門、核心指標改表格並補 trend_quality／ma5_breakout_day、停損價由過期的「收盤 × 0.9」更正為 ATR×2 動態停損、猛虎池補精銳上限 8 支、記憶海路徑由 `history/ocean_history.json` 更正為根目錄、新增前端雙主題章節。 |
| 2026-08-01 | — | **版本日誌重排與過期路徑校正（稽核 C3，對應發現 F-07／F-08）**：① 版本日誌表由亂序（6 月與 7 月交錯、07-09 排在 07-10 之後）改為**依日期降序**，同日多筆依當日執行先後排列；② 「常見協作任務」路徑校正至根目錄（`radar/radar.py`→`radar.py`、`V7 daily json/`→根目錄、`auto radar yml/auto_radar.yml`→`.github/workflows/manual_radar_update.yml`），並補「維護手動備援」「排查排程異常」兩項；③ 「協作規範」移除已廢止的 `*test` 沙盒流程敘述，改載明 Plan Mode → JW 授權 → 直接正式版，記憶海路徑與真·僅追加語意同步；④ 每日 SOP 移除不存在的 `每日作業SOP.html` 引用、`index/index.html`→`index.html`、補排程看板；⑤ 「最新戰情快照」由 2026-04-28 更新至 08-01 實測值並註明非即時值；⑥ 成員索引 Moly 的 `moly_start.bat` 改為 `C:\Moly\moly_start.ps1`、Joe 的「停損×0.9」改為 ATR×2 動態停損。 |
| 2026-08-01 | — | **魚池表對齊 radar.py 實況**（C3 施工中發現的新漂移，F-06 殘留；以程式為準）：🍁 楓大永動 `6485` → **`6155`**；🌟 彼神黃金移除 `3028`、補 `3675`；🔭 測試員觀察由 8 支修正為**實際 14 支**（移除 `1711`／`3675`，補 `5425`、`6224`、`3707`、`3016`、`5274`、`6270`、`6667`、`3706`）；補列文件從未記載的 **🃏 被動卡娃魚池**（`PASSIVE_KAWA_TIERS`，display-only 13 支，分 Tier 1 核心／Tier 2 主力／Tier 3 衛星，不參與篩選、不影響猛虎晉升、不計入多空統計），並加入魚池 × 成員速查表。表下加註「名單正本在 `radar.py`，改名單須同步兩處」。 |
| 2026-08-01 | — | **啟動橫幅版本號同步（稽核 C4，對應發現 F-05）**：`radar.py` 啟動橫幅長期停在 V8.9（未列 V9.0 雙閘門與 V9.2 姊夫池動態引擎），導致日誌／看板無法據以判斷執行版本。修法不只改字串，另新增模組常數 `RADAR_VERSION`／`RADAR_VERSION_NOTE` 集中管理，啟動橫幅與完成訊息（原「V8.9 儀表板數據」）改引用同一常數，升版只需改一行，根除「兩處各自寫死而落後」的復發路徑。檔頭註解原已為 V9.2，無須更動。已過 `py_compile` 與橫幅實際輸出驗證。 |
| 2026-08-01 | — | **推送流程收斂 + push_status 移出戰報檔（稽核 D1／E5，對應發現 F-09／F-15）**：兩項合併處理，因為 E5 使 `log_report.json` 恆為 dirty、逼 `git_sync` 每次都走 stash／pull／pop，而 D1 的旁路又在同一時間窗競用 repo。① **D1**：`mengong_auto.py` 移除自帶的 `git add/commit/push`，改呼叫 `git_sync.sync_to_github(files=..., commit_msg=...)`；`git_sync` 參數化（V1.2 → V1.3）並新增 `.git_sync.lock` 互斥鎖（等待上限 180 秒、陳舊鎖 10 分鐘自動回收），孟恭 21:00 與 radar 20:39～21:25 的時間窗重疊改為明確排隊；衝突處理的 `checkout --theirs` 目標改為本次傳入的檔案，不再寫死 `SYNC_FILES`。**推送時機不變**，孟恭資料仍於 21:00 當下上線（若改採「只產檔、交給白名單」會延到隔天、週末不上線，故不採）。② **E5**：`push_status` 原本在 `git_sync` 提交「之後」才回寫 `log_report.json`，使 GitHub 上的值永遠慢一輪，且工作區每次執行後恆為 dirty。實測 `index.html` **未讀此欄位**，讀取者僅 `moly.py`／`schedule_progress.ps1`／`tests/verify_v89.py` 三個本機端，故整欄移至 `push_status.json`（gitignored），並帶 `last_update` 供時效比對；`moly.py` 讀取失敗不再樂觀回傳 OK，改回 `UNKNOWN` 觸發告警。③ 順帶修復 `git_sync` 的無變更誤判：工作區有其他未暫存變動時 git 回「no changes added to commit」而非「nothing to commit」，舊字串比對漏接會把無變更誤判為推送失敗；改以 `git diff --cached --quiet` 明確判定。此瑕疵原被 `log_report.json` 恆 dirty 遮蔽，E5 讓工作區恢復乾淨後才會踩到。驗證：推送鎖三情境實測、無變更路徑回傳 True 不產生 commit、`push_status` 四種偵測路徑（正常／非本輪殘留／FAILED／檔案不存在）全對。 |
| 2026-08-01 | — | **建立 `tests/` 並補 V9.x 閘門離線回歸測試（稽核 D3，對應發現 F-11）**：三支測試腳本原散在根目錄且被 `.gitignore` 逐檔排除，V9.0～V9.2 的四道新閘門完全沒有版控中的自動化保護。① 建立 `tests/` 納入版控，既有三支移入並依是否需連網分流（`manual_atr_stop.py`／`manual_market_regime.py` 需 yfinance，不入批次；`verify_v89.py` 離線，補 `chdir` 修正相對路徑）；② 新增 `tests/test_gates.py`（**57 項離線斷言**，零 API、零網路）涵蓋 A1 籌碼方向閘門、A2 追高防護、記憶海真·僅追加與防縮水護欄、姊夫池動態篩選與排序、−7%／+8% 停損停利、融資閘門容錯放行、大盤三段式與 `rsi_ceiling`；③ 新增 `tests/run_all.py` 批次入口。為使最高風險邏輯可測，將兩段 inline 碼**原地抽為純函式（判斷條件一字未改）**：`_passes_ocean_gates(s_data, rsi_ceiling)` 與 `merge_ocean_history(history, hits, today)`。抽取等價性以 25,000 組隨機輸入對「抽取前原始碼逐字重現版」比對，**差異 0 筆**。 |
| 2026-08-01 | — | **日誌自動輪替（稽核 E1，對應發現 F-12）**：`moly.py`／`grace_run.py`／`backtest_run.py` 三支排程執行器各自以 `FileHandler(mode='a')` 寫同一支 `moly.log`，完全沒有輪替、只能單向成長；過去兩次歸檔（07-04、07-09）都是編碼修復時順手做的人工動作。新增 `log_setup.py`（`RotatingFileHandler`，單檔 2 MB、保留 3 份、`delay=True`），三支共用同一份設定避免再度漂移；`mengong_auto_run.bat` 另加大小檢查（該日誌由 `.bat` 的 `>>` 重導產生、檔案由 cmd 持有，Python 端無法輪替），並以子程序取得檔案大小，避開「在 `if` 區塊內取用同區塊剛設定的變數」需延遲展開的 batch 陷阱。**不在此次範圍**：`moly_ps.log` 由倉庫外的 `C:\Moly\moly_start.ps1` 重導產生，另案處理。已知限制：週六 06:00 兩支排程同時觸發、同寫 `moly.log`，Windows 檔案鎖可能使該次 rollover 失敗（僅影響輪替，不影響寫入）。 |
| 2026-08-01 | — | **停用檔歸檔與殘留清理（稽核 E2／E3，對應發現 F-13）**：建立 `_archive/` 並附 README 逐檔記錄停用原因，**一律 `git mv`、不做實體刪除**。歸檔 8 檔：`moly_start.bat`（已被 `C:\Moly\moly_start.ps1` 取代，且無交易日判斷、誤用會在假日產出無效戰報）、`mengong_summary.py`（功能已併入 `mengong_auto.py`）、`setup_mengong_schedule.bat`、`MengongAuto_Daily.xml`、兩支 legacy log、`institutional_investors_test.csv`（`finmind_gateway testing/` 唯一殘留檔，實測為**未追蹤**而非稽核所載的已追蹤，父層兩級空殼目錄一併移除）、`yongguang_transcript.txt`。清除殘留：`docs/05_Team_stock/晨報/desktop.ini`（`git rm --cached`＋移除空目錄）、`__pycache__/`、`.claude/worktrees/`（`git worktree list` 確認未註冊、0 檔案）。連帶修正引用：`mengong.html` 五處 `mengong_summary.py` 文案、`Moly_SKILL.md` 兩處殘留的 `moly_start.bat`（C3 當時只改到本檔成員索引，SKILL 正本仍是舊值）。 |
| 2026-08-01 | — | **Zoey 雙 SKILL 明確分工＋凍結資料標註（稽核 D2／E4，對應發現 F-10／F-14）**：① **D2**：Zoey 兩份 SKILL **刻意不合併** —— `Zoey_SKILL.md` 是角色人格正本（誰在做、以什麼立場做），`Zoey_war-room-designer_SKILL.md` 是視覺設計方法論工具包（用什麼流程做）且已獨立安裝為全域 skill（`C:\AIworkplace\.claude\skills\war-room-designer\`），合併會破壞該安裝。兩檔檔首互指並各自載明觸發條件，`docs/00_INDEX.md` 補說明；同時校正工具包內落後的 V9.1 字串 4 處為 V9.2 UI 雙主題並**同步全域安裝副本**（本次漂移正是兩邊未同步所致，故加註「修改後須同步副本」）。② **E4**：兩份已凍結的手動資料前端仍當現行資料呈現 —— `grace.html` 個股轉型深度專題取既有 `last_updated`（2026-06-27）、`mengong.html` 歷史航跡典藏庫因陣列無 metadata 改取資料中最新 `date`（2026.05.23），皆標示「手動維護 · 資料截至 …（不隨排程更新）」。兩頁以瀏覽器實測渲染正確、無 console 錯誤。 |
| 2026-07-13 | V9.2 UI | **粉色海洋版換膚「粉紅泡泡糖・莓果馬卡龍」**（Zoey 配色，純前端、零 API 影響，僅動 `[data-theme="light-ocean"]` 變數與連動處，極光玻璃版與版面邏輯不變）：背景由 V9.2「深藍夜幕底」改為淺色泡泡糖粉底（`linear-gradient #FFF0F6→#FFD6E7→#F4A6C8` ＋莓紅／薰衣草／蜜桃三色 radial 光暈）；文字改深色系確保淺底可讀 — `--text-main #4B1528`（對比 12.94）、`--text-muted #993556`（6.20）；主強調 `--neon-cyan #B83A63`（莓粉，4.85）、`--neon-gold #8A5807`（深金，5.33）皆加深至過 WCAG AA 4.5（含 12px 小字）；買入綠 `#3B6D11`（5.50）／停損紅 `#C0392B`（4.82）語意色保留；面板改白粉半透明玻璃感；淺底關閉星空層 `body::before`（白星點不可見）；neon-cyan 加深後 `.version-badge`／active nav 徽章改白字維持對比。同步更新切換鈕文字「🌸 切換粉紅泡泡糖版」與 V9.2 UI 說明。全數對比度以程式化計算＋新建元素套變數實測確認（AA 全過）。 |
| 2026-07-11 | — | **名冊與 SKILL 版本同步稽核**（29 位 agent 全數註冊正常、16 個 skill 掛載正常）：Team Stock 5 人 SKILL 對齊 V9.2 — Eric V1.3（姊夫池融資 10 日遽增風控閘門）、Right V2.3（姊夫池動態篩選架構）、Joe V2.4（姊夫池專屬停損停利 −7%/+8% + suggested_position）、Zoey V2.4（V9.2 UI 極光玻璃／泡泡糖波浪雙主題，修正檔內 V8.9 徽章殘留）、Left V2.4（V9.2 UI 雙主題維護）；Tim V2.2 footer 補記名單同步日期（2026-07-11）；`.claude\agents\` 對應 5 檔版本宣告同步；本檔魚池表姊夫池改動態篩選描述、協作規範版本更新至 V9.2。 |
| 2026-07-10 | — | **Moly-Daily 失敗排查 + 記憶海防清空護欄**：① 排程 20:39 失敗排查：回傳碼 0xC000013A（外部強制終止，非程式錯誤；同時段 nordsec-threatprotection-service 異常終止 2 次為最可疑源），手動重跑 radar.py 完整成功不可重現，戰報以手動重跑弭平 ② 定位記憶海清空根因：7/9 汪洋大魚合法掃出 0 支 → radar.py `new_history` 僅保留今日出現股票 → 整檔被 `{}` 覆寫（7/4 SSL 事件洗空為同一機制），與「僅追加」設計矛盾 ③ radar.py 加防清空護欄：汪洋 0 支時保留舊記憶海不覆寫 ④ 記憶海資料修復：以 7/8 版本(d7ca0aa)為基準套用今日掃描合併重建（56 支，count≥3 猛虎候選 7 支：1909=6、1216/2889/4114/2637=4、2369/2601=3）⑤ **看板即時進度來源修正**：radar.py 的 stdout 由 moly.py 導向 `radar_run.log`（非 `moly_ps.log`，後者僅含 logger 與 git_sync 輸出），看板執行中改讀前者；moly.py 子程序環境加 `PYTHONUNBUFFERED=1`（實測：未設時執行中檔案為 0 bytes、8KB 區塊緩衝至結束才 flush，故看板看不到逐批進度，且行程遭強制終止時輸出全失 — 這正是今日 radar_run.log 為 0 bytes 的原因，該檔無法用於判定死亡時點）。 |
| 2026-07-09 | — | **排程進度看板 + 日誌編碼修復**：① 新增 `schedule_progress.ps1`（前景終端機看板：四排程狀態／戰報檔新鮮度／log_report 摘要／日誌尾行；`-Watch` 即時刷新、Ctrl+C 離開）與 `排程進度看板.bat`（雙擊啟動，非背景作業）② 修復 `C:\Moly\` 三支啟動腳本（moly/grace/backtest_start.ps1）`*>>` 重導向編碼：Python 輸出前加 `[Console]::OutputEncoding=UTF8`，中文不再於寫檔前經 CP950 損毀（修復後 `moly_ps.log` 為 UTF-16 LE 含 BOM，讀取靠 BOM 自動偵測）③ 受損舊檔歸檔 `moly_ps_legacy_20260709.log` ④ 看板日誌雙軌（2026-07-10 修正即時來源為 `radar_run.log`，見下列）；孟恭監看目標為 `mengong_summary.json`。 |
| 2026-07-07 | V9.2 | **姊夫爆發小魚池改造**（Right架構+Joe停損停利+Eric籌碼閘門，短線精銳池）：固定5檔清單 → 動態篩選（`_select_jiefu_pool`，複用汪洋大魚 market_pool，零額外API）：inst_grade S/A（法人30日買超≥1000）+ trend_quality STRONG/HEALTHY（趨勢向上）+ ma5_breakout_day 1~3日（剛站上均線）+ 剔除金融/傳產（`JIEFU_EXCLUDED_INDUSTRIES`），取strength_score前8檔。停損停利改專屬固定 -7%/+8%（`_apply_jiefu_risk_params`，取代全局ATR動態停損，僅作用此池）；新增建議部位欄位 `suggested_position`（10萬本金、單筆2%曝險反推，固定約2.9萬）；新增融資10日遽增風控閘門 `_check_margin_not_surging`（FinMind `TaiwanStockMarginPurchaseShortSale`，增幅≥30%剔除，無資料/API異常預設放行不誤殺）。董監持股：評估 wespai（stock.wespai.com/pick）爬蟲整合，因robots.txt缺失、頁面穩定性未驗證，**JW決議暫緩**，改留 `director_holding_note` 人工複核提示欄位。已通過 `py_compile` 與10項離線邏輯自測（閘門/排序/防禦性容錯）。 |
| 2026-07-06 | — | **Tim SKILL 升 V2.2 + Skills 綁定**：Tim_SKILL.md 新增「可用 Skills 清單」章節（核心：pdf/xlsx/deep-research；進階：pulse/docx/metrics-review；附使用原則）；「已安裝 Skills」表補列 Tim 基本面健檢工具鏈，專案記憶檔留痕。 |
| 2026-07-05 | — | **Team Stock 7 人 SKILL 升版**（對齊 V9.0/V9.1 + 新增工作連結章節）：Right V2.2（A1/A2 雙閘門+大盤環境過濾）、Joe V2.3（ATR×2 動態停損+A2 RSI 上限）、Eric V1.2（A1 籌碼方向閘門）、Grace V2.4（grace.html 題材分頁工作流）、Left V2.3（+grace 分頁、根目錄路徑、V9.1 UI 實作紀錄）、Zoey V2.3（V9.1 P1–P4 排列優化規劃）、Moly V2.2（新機移轉、四項排程、Norton SSL 維運知識）。每份 SKILL 新增「工作連結」表，綁定成員專業與實際檔案路徑。 |
| 2026-07-04 | — | **排程健檢與補整**：① Grace 由誤植的週日 07:00 改回舊機實際規格**每日 06:00**（Moly-GraceDaily）② 補註冊 MengongAuto_Daily（每日 21:00，移轉時遺漏）③ 手動補跑本週六回測弭平空窗 ④ 資料夾結構與排程章節校正至現況（檔案已集中根目錄、排程改本機工作排程器）⑤ Python313 加入使用者 PATH。 |
| 2026-07-04 | — | **新機移轉完成**：Moly 排程由舊機（wangj）移轉至新機（User）。首測三輪通過（第三輪與 7/3 基準完全一致）。修復兩項新機環境問題：① Norton 防毒 SSL 攔截（truststore + sitecustomize.py 修 requests；Norton 根憑證附加 certifi 修 yfinance/curl_cffi，備份 `C:\Moly\norton_root.pem`，**certifi 升級後需重附加**）② 記憶海遭失敗測試洗空，已自 git 還原 7/3 狀態。重建 `C:\Moly\` 三支啟動腳本（moly/backtest/grace_start.ps1，UTF-8 BOM）+ `holidays.txt`（2026 下半年證交所休市日）。註冊排程：Moly-Daily（一~五 20:39）、Moly-BacktestWeekly（六 06:00）、Moly-GraceWeekly（日 07:00）。ps1 重導向改寫 `moly_ps.log` 避免 UTF-16 污染；舊 moly.log 歸檔為 `moly_legacy_20260704.log`。 |
| 2026-07-04 | V9.1 UI | **index.html 排列優化 P1+P2**（Zoey 規劃，純前端、零 API 影響）：P1 資訊層級重排 — 區塊順序改為 Header→KPI→魚池導航→魚池主戰區→Dashboard→回測→公式橫幅→Moly 維運列；魚池順序改決策優先（猛虎→汪洋→黃金→爆發→永動→觀察→卡娃），由 `POOL_ORDER` 單一常數控制；導航列改 JS 依 POOL_ORDER 動態生成（根除與 displayOrder 順序漂移）；猛虎池預設展開；三張大型分頁入口卡縮為精簡按鈕列（`.subpage-nav`）。P2 池內排序升級 — sortStocks 新增「強勢評分」並設為預設；「買入加碼」卡片一律置頂（組內再依所選欄位排序）；排序選擇以 localStorage（`poolSort:魚池名`）跨日記憶。P3 卡片密度 — 新增「⚡ 緊湊列表」檢視切換（`viewMode` localStorage 記憶；一行一股：代碼｜股名｜現價｜評分｜籌碼｜動作；點列展開完整戰情卡；沿用產業族群／Tier 分組與排序邏輯；≤600px 自動隱藏籌碼欄）；卡片徽章雙列合併單列。P4 行動版動線 — 修復導航列 sticky 吸頂（V8.6 `position:relative` 圖層規則覆寫所致，抽離後恢復）；≤768px 分頁入口摺疊為 icon 圓鈕（title 保留全名）；行動版無 viewMode 記錄時預設緊湊列表（手動選擇優先）。 |
| 2026-06-08 | V9.0 | 汪洋大魚選股階段一（零新增 API，僅作用於汪洋大魚入池）：A1 籌碼方向閘門（合計淨買超>0 外，須外資或投信至少一方同向買超，剔除「假合計正」）；A2 追高防護 RSI 上限三段式（多頭<80／中性<75／空頭<70）。market_regime 新增 rsi_ceiling 欄位；戰報新增兩道關卡攔截統計（yf_skipped_chip / yf_skipped_rsi）。 |
| 2026-06-07 | V8.9 | 任務1：回測產生器 backtest_generator.py（5/30/126 勝率/報酬/超額，週六 06:00 排程）+ index 回測區塊復活；任務2：ATR×2 波動度動態停損（取代固定×0.9，護欄 -6%~-15%，新欄位 stop_loss_fixed/atr14/atr_pct/stop_loss_mode）；任務3：大盤環境過濾 ^TWII vs MA60 三段式（標記+縮倉+降權，_SCORE_FACTOR）；任務4：Grace 被動元件題材分頁 grace.html + grace_theme_gen.py（規則式本機產生，週日 07:00 排程）。新增排程 Moly-BacktestWeekly（週六）、Moly-GraceWeekly（週日）。 |
| 2026-05-21 | V8.8 | PLAN F：量比第四關（≥1.2）；PLAN G-v2：3/5/8 趨勢品質（trend_quality）；PLAN H：前日低分股預篩快取（stock_result_cache.json，TTL 24h）；PLAN I：突破天數加分；PLAN J：猛虎池精銳上限 8 支；強勢評分納入趨勢品質加分。 |
| 2026-05-17 | V8.7 | PLAN C：MA5 突破日數追蹤（ma5_breakout_day / breakout_label / ma5_above_ma10_days）；PLAN A：甜蜜點三段式（HIGH/MID/LOW sweet_confidence）；PLAN B：題材標籤 15 大擴充 + 英文關鍵字 + yf_info 7 日快取（yf_info_cache.json）；Bug-01 修復：price_date 欄位補齊；移除回測績效報告 UI（V8.4 區塊，Magic lab 重設計中）；工作流程升級：Plan Mode → JW 授權 → 直接正式版（棄用沙盒）。 |
| 2026-05-16 | — | 將 Team Stock 10 位成員 SKILL 索引正式套入 CLAUDE.md 工作室記憶（Peter/Maple/Moly/Right/Left/Zoey/Tim/Grace/Joe/Eric）。 |
| 2026-05-14 | V8.5 | 新增 MA10、RSI14（Wilder法）、量比（vol_ratio）、多頭排列（bull_align）；新增三維度強勢評分（0–100分）；新增籌碼分級標籤（chip_signal / inst_grade）；量能粗篩門檻提升至 2,000 張；汪洋大魚依強勢評分排序。 |
| 2026-05-01 | V7.5 | API 三劍客降載：① Yahoo MA5 前置預篩（攔截 65 支冗餘請求）② Yahoo 取代 FinMind 股價（市場掃描+魚池各省 1 call/股）③ TaiwanStockInfo 7 日獨立快取。實測 API 消耗：430 → 171 次（-60%）。Token 安全修復（env var）。 |
| 2026-04-28 | V7.4 | 新增本地快取機制、API 精確計數器、粗篩量能門檻提升至 1,500 張 |
| 2026-04-28 | — | 資料夾重組（daily json / history / auto radar yml）、建立每日 SOP |
| 2026-04-26 | V7.3 | 新增 FinMind 股價前處理標準化函數、雙重火力補抓機制 |

---

*此檔案由 Claude 與 Jeff 共同維護，請在每次重大協作後更新。*
