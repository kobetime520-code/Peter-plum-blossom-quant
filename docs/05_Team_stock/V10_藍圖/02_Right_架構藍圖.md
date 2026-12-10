# 02｜Right 技術架構藍圖 — 彼夫有責－台股 AI 智能選股系統 · Final Factory Prototype · V10

> 撰寫：Right（投資研發長）｜日期：2026-12-08｜狀態：**草稿，待 JW 審閱第九節決策**
> 對齊基準：`radar.py` V9.7（1,811 行）、`git_sync.py` V1.4、`backtest_generator.py` V1.0、`grace_theme_gen.py` V2.0、`tests/run_all.py`（gates 165 項＋git_sync 22 項）
> 規格正本仍為 `CLAUDE.md`；本檔為設計草稿，任何條目落地前須走 **Plan Mode → JW 授權 → 直接改正式版**。
> 證據原則：行號、函式、數值皆於 2026-12-08 實際讀檔或讀 git 歷史取得；推估值標「估」，無法確認者標【資料不足】。

---

## 0. 一頁摘要

| 項目 | 結論 |
|---|---|
| 核心問題 | `radar.py` 單檔 1,811 行，`main()` 獨占 566 行（31%），原料、產線、品檢、出貨全部寫在同一函式；評分依賴可變全域 `_SCORE_FACTOR`，魚池名單 `POOL_SETTINGS` 執行中被改寫 |
| 已發現的規格漂移 | ① RSI 實作為簡單移動平均，非文件所載 Wilder 法 ② PLAN H 低分股快取實際從未生效 ③ A1／A2 攔截統計只印在日誌、未寫入戰報 ④ 大盤抓取失敗時預設「多頭」（最寬鬆門檻） |
| V10 拆分策略 | **漸進式「絞殺者」拆分**：`radar.py` 保留為進入點與再匯出外殼，純函式先搬（18 個可直接搬），再去全域化，最後才加新站點；不重寫 |
| 三個新模組 | (a) 歷史訊號回測 `aftersales/signal_backtest.py` (b) 組合風控 `assembly/portfolio.py` (c) 回饋校正 `aftersales/calibration.py` — **三者皆零 FinMind API** |
| API 預算 | 近 25 次執行 97～130 次；V10 新功能 +0 次；若 JW 核准猛虎跨日留任，最壞 +8 次 → 上限估 138 次，仍 < 200 |
| 最大風險 | 歷史訊號回測樣本短（V9.0 起約 106 個掃描日、V9.7 起 35 日），20 日報酬的獨立樣本極少，**多數分層結論可能不顯著**【資料不足】 |

---

## 1. V9.7 現況架構

### 1.1 現況資料流（依實際程式行號）

```
                         ┌──────────────── 本機工作排程器（run_hidden.pyw）────────────────┐
                         │ Moly-Daily 一~五 20:39 → moly_start.ps1 → moly.py → radar.py     │
                         └─────────────────────────────────────────────────────────────────┘
radar.py main()  L1244–1809（566 行，單一函式）
 │
 ├─ [原料] 快取載入 L1262–1300：finmind_cache(30h) / stock_result_cache(24h)
 ├─ [原料] _calc_market_regime() L455  ← yfinance ^TWII（失敗→預設「多頭」）
 │        └─ 改寫全域 _SCORE_FACTOR（L1310）
 ├─ [原料] TaiwanStockInfo 7 日快取 L1319–1354、yf_info 7 日快取 L1360–1395
 ├─ [原料] ocean_history.json 讀入 L1397
 ├─ [原料] Yahoo 全市場批次下載 chunk=150 L1436–1475（約 2,500 檔）
 │
 ├─ [品檢] is_market_data_sufficient() L897 → 不足即 Failed-NoData 中止 L1479
 ├─ [品檢] _latest_trade_date() L814（眾數）
 │
 ├─ [產線] 汪洋掃描迴圈 L1507–1568
 │        PLAN H 跳過 → 量能 → MA30 → MA5 → 量比（四關 inline，非函式）
 │        → fetch_finmind(法人) → calculate_stock_data() L1047（196 行）
 │        → _apply_trading_halt_guard() L833 → _passes_ocean_gates() L918
 ├─ [出貨①] merge_ocean_history() L935 → **寫 ocean_history.json L1609**（早於戰報）
 │        猛虎晉升：直接 append 進 POOL_SETTINGS（L1585）、上限 8 支
 │        姊夫池：覆寫 POOL_SETTINGS（L1600）
 ├─ [產線] 魚池監控迴圈 L1614–1650 ┐
 ├─ [產線] 被動卡娃迴圈 L1656–1680 ├─ 三段幾乎相同的「Yahoo→單檔Yahoo→FinMind股價」補抓＋法人＋製卡
 ├─ [產線] 題材觀察迴圈 L1689–1720 ┘
 ├─ [出貨②] dashboard_stats 預計算 L1726–1752 → **寫 plum_blossom_data.json L1765**
 ├─ [出貨③] stock_result_cache 寫盤 L1772、log_report L1789
 └─ [出貨④] subprocess → git_sync.py（V1.4，鎖＋退避重試）→ push_status.json
                                          │
     ┌────────────────────────────────────┴──────────────────────────────┐
     ▼                                   ▼                               ▼
index.html（1,836 行，讀 pools）   grace_theme_gen.py 06:00（讀 theme_watch    backtest_generator.py 週六
                                   ＋被動卡娃 closes_21d）                     （讀「當前成員」，持股回顧版）
```

### 1.2 結構問題清單（以行數／函式為證）

| # | 問題 | 證據 | 影響 |
|---|---|---|---|
| S1 | 單檔過大、main() 過長 | `radar.py` 1,811 行；`main()` L1244–1809 共 566 行；`calculate_stock_data` L1047–1242 共 196 行，混合 10 類職責（指標、籌碼、分級、評分、降權、動作、甜蜜點、停損、題材標籤、輸出組裝） | 任何改動都要讀整段；測試只能測已抽出的純函式 |
| S2 | 評分依賴可變全域 | `_SCORE_FACTOR` 於 L223 宣告、L1310 在 main 改寫、L1150 在 `calculate_stock_data` 內讀取 | 同一函式在不同呼叫時間給不同分數，無法單獨重現；回測無法重算歷史評分 |
| S3 | 名單常數在執行中被改寫 | `POOL_SETTINGS["🐅 三日成猛虎水池"].append()` L1585、姊夫池覆寫 L1600 | 「名單正本」與「當日池」混為一談；同一程序內二次呼叫 `main()` 結果會不同 |
| S4 | 粗篩四關未函式化 | L1523–1544 inline；量能／量比門檻來自 main 區域變數 | 四關無回歸測試（gates 165 項不含粗篩），閘門與資料下載耦合 |
| S5 | 三段重複的補抓製卡迴圈 | L1622–1640、L1659–1675、L1692–1712 邏輯幾乎相同 | 修一處漏兩處（V9.5 守門就需三處呼叫點） |
| S6 | 出貨順序非原子 | 記憶海 L1609 先寫，戰報 L1765 後寫；中間經魚池＋卡娃＋題材約 100 次 API 與 `time.sleep(0.5)` | 若中段被中斷（0xC000013A／0x40010004 曾發生），記憶海已記入當日，戰報仍是昨日；同日補跑時 `last_date==today` 不重複累計，但兩檔一度不一致 |
| S7 | 攔截統計未進戰報 | `yf_skipped_chip`／`yf_skipped_rsi`／`yf_skipped_stale` 僅 `print`（L1571–1573），`output` dict（L1756–1763）無此欄位 | CLAUDE.md V9.0 載明「戰報新增攔截統計」，實際不在 JSON，閘門效益無法事後量化 |
| S8 | PLAN H 低分股快取實際未生效 | 寫入端只存 `market_pool`（L1773–1776，即已通過閘門的高分股）；讀入端跳過 `< 15` 分者。2026-12-08 實測快取 6 筆、最低 65 分 | 「低分股略過」從未觸發；降載效益為 0，文件仍列為三劍客之一 |
| S9 | RSI 算法與規格不符 | `_calc_rsi14` L404 用 `rolling(14).mean()`（簡單平均）；CLAUDE.md 寫 Wilder 平均法 | A2 上限（70/75/80）是以 SMA 版 RSI 校的；改 Wilder 會改變攔截名單，須回測後決定，不可順手改 |
| S10 | 大盤失敗時預設最寬鬆 | `_calc_market_regime` default L457–463 為「多頭」、score_factor 1.0、rsi_ceiling 80 | ^TWII 抓不到時系統反而最積極；組合風控若依此判定會給最高曝險 |
| S11 | 戰報 schema 不穩定 | 猛虎池空池時整個鍵被略過（L1619 `continue`），2026-12-08 戰報即無猛虎鍵；`api_cost_estimate` 為字串 | 前端與下游須以「鍵可能不存在」防禦；回測回放要處理鍵缺漏 |
| S12 | 回測為持股回顧 | `backtest_generator.py` 檔頭自述「當前成員回顧，存在存活者偏誤」 | 無法回答「買入加碼訊號是否有超額報酬」（2027 計畫最大警訊） |

### 1.3 現況優點（V10 須保留）

| 項目 | 說明 |
|---|---|
| 純函式化已起步 | 稽核 D3 起，閘門、記憶海、守門、空跑保護皆為純函式，且有 25,000 組隨機等價驗證先例 |
| 推送單一實作 | `git_sync.py` V1.4 已收斂所有推送、具鎖與自癒，V10 **不動推送層** |
| 離線測試文化 | `tests/run_all.py` 零 API、零網路、不碰 GitHub |
| 展示池與篩選池隔離 | 被動卡娃／題材池 display-only，`theme_watch` 置於頂層不進 `pools` |

---

## 2. V10 目標架構：Final Factory 站點切分

### 2.1 工廠站點對照

```
 ┌─────────────┐   ┌──────────────────┐   ┌──────────────┐   ┌─────────────────┐   ┌──────────────┐
 │ ① 原料倉     │──▶│ ② 產線站          │──▶│ ③ 品檢站      │──▶│ ④ 組裝站（新）   │──▶│ ⑤ 出貨站      │
 │ warehouse/  │   │ line/            │   │ qc/          │   │ assembly/       │   │ shipping/    │
 │ Yahoo 批次   │   │ 粗篩四關→製卡     │   │ 空跑保護      │   │ 組合曝險上限     │   │ 戰報組裝      │
 │ FinMind+快取 │   │ A1/A2 閘門→評分   │   │ 停牌守門      │   │ 產業集中度上限   │   │ schema 驗證   │
 │ 股票清單     │   │ 魚池/卡娃/題材    │   │ 戰報 schema   │   │ 依大盤三段式     │   │ 原子寫檔      │
 │ 大盤 ^TWII   │   │                  │   │ 檢查（新）    │   │（建議，不下單）  │   │ git_sync.py   │
 └─────────────┘   └──────────────────┘   └──────────────┘   └─────────────────┘   └──────┬───────┘
        ▲                                                                                │
        │                        ┌──────────────────────────────────────┐                 │
        └────── 參數（JW 核准）───│ ⑥ 售後回饋（新）aftersales/            │◀── git 歷史戰報 ─┘
                                 │ 歷史訊號回測 → 校正建議 → JW 決策日誌   │
                                 └──────────────────────────────────────┘
```

### 2.2 目錄規劃（漸進式；`radar.py` 保留為進入點）

```
Team stock/
├─ radar.py                 # 進入點＋再匯出外殼（from factory.xxx import *），排程與測試路徑不變
├─ git_sync.py              # 不動（唯一推送實作）
├─ factory/
│  ├─ config.py             # 名單與門檻常數（POOL_SETTINGS、THEME_WATCH、JIEFU_ETF_PARAMS、TIGER_*、MIN_VALID_*）
│  ├─ params_v10.json       # 可校正參數（JW 核准後才改；含 approved_by／approved_at／evidence_ref）
│  ├─ warehouse/  finmind_client.py · yahoo_client.py · price_source.py · stock_info.py · regime_source.py
│  ├─ line/       indicators.py · scoring.py · coarse_filter.py · card.py · gates.py · jiefu.py · display_pools.py
│  ├─ qc/         market_guard.py · halt_guard.py · report_validator.py（新）
│  ├─ assembly/   portfolio.py（新）
│  ├─ shipping/   ocean.py · report_writer.py
│  └─ aftersales/ replay_loader.py（新）· signal_backtest.py（新）· calibration.py（新）
└─ tests/  run_all.py（擴充）· fixtures/（新：凍結的離線樣本）
```

### 2.3 站點模組職責與 I/O 契約

| 站點 | 模組 | 職責 | 輸入 | 輸出（契約） |
|---|---|---|---|---|
| ① 原料倉 | `warehouse/finmind_client.py` | FinMind 請求、30h 快取、重試、計數 | `dataset, start, end, data_id` | `DataFrame`；計數改為 `ApiMeter` 物件（`calls`, `hits`），取代 3 個全域變數 |
| ① | `warehouse/yahoo_client.py` | 全市場 chunk=150 批次、單檔備援 | `tickers[]` | `valid_dfs: {sid: DataFrame}`, `missing_sids[]` |
| ① | `warehouse/price_source.py` | 統一「Yahoo→單檔→FinMind 股價」補抓（取代 S5 三段重複） | `sid, valid_dfs, market_map` | `(df, source: "yf_batch"\|"yf_single"\|"finmind")` — 新增 `price_source` 欄位供品檢 |
| ① | `warehouse/regime_source.py` | 只負責抓 ^TWII 序列 | — | `Series` 或 `None` |
| ② 產線 | `line/indicators.py` | MA／RSI／ATR／突破日／趨勢品質 | `DataFrame` | 純數值 dict |
| ② | `line/regime.py`（含於 indicators 或獨立） | 三段式判定純函式 `classify_regime(series)` | `Series\|None` | `market_regime` dict（鍵同 V9.7，另加 `source_ok: bool`） |
| ② | `line/coarse_filter.py` | 粗篩四關純函式 `passes_coarse(df, th) -> (ok, reason)` | `df, {vol, volratio}` | `(bool, "vol"\|"ma30"\|"ma5"\|"volratio"\|"")` |
| ② | `line/scoring.py` | 三維度＋趨勢＋突破加分，**score_factor 改為參數** | 指標 dict、籌碼 dict、`score_factor` | `{strength_score, score_raw, score_parts{tech,vol,chip,trend,breakout}}` |
| ② | `line/card.py` | `build_card(...)`（原 `calculate_stock_data`，簽名加 `score_factor`） | 價格、法人、`score_factor` | V9.7 卡片 37 欄＋V10 新欄（見第 4 節） |
| ② | `line/gates.py` | A1／A2 | 卡片、`rsi_ceiling` | `(bool, "chip"\|"rsi"\|"")` |
| ② | `line/jiefu.py` | 姊夫 ETF 分級風控＋技術訊號 | 卡片 | 卡片（覆寫 action 等） |
| ② | `line/display_pools.py` | 被動卡娃＋題材觀察製卡（共用 price_source） | 名單、valid_dfs | `passive_cards[]`, `theme_watch{}` |
| ③ 品檢 | `qc/market_guard.py` | 空跑保護＋最新交易日眾數 | `valid_dfs, target_count` | `(ok, reason)`, `latest_trade_date` |
| ③ | `qc/halt_guard.py` | 停牌／資料落後守門 | 卡片、`latest_trade_date` | 卡片（`signal_paused`, `data_note`） |
| ③ | `qc/report_validator.py`（新） | 寫檔前 schema 與健康度檢查：必要鍵、`price_date` 非 0000、卡片數下限、數值型別 | 待出貨 `output` dict | `(ok, issues[])`；不 ok 不寫檔、`log_report.status="Failed-Validation"` |
| ④ 組裝 | `assembly/portfolio.py`（新） | 組合曝險與集中度 | 所有池的「買入加碼」卡、`market_regime`、`params.portfolio` | 頂層 `portfolio` 區塊＋卡片 `portfolio_status`（見 3.2） |
| ⑤ 出貨 | `shipping/ocean.py` | `merge_ocean_history`＋猛虎晉升（回傳新名單，**不改常數**） | `history, hits, today` | `(new_history, tiger_sids, guard)` |
| ⑤ | `shipping/report_writer.py` | 組裝 `output`、dashboard_stats、**暫存檔＋改名原子寫入**；記憶海與戰報一起在最後寫（修 S6） | 各站結果 | `plum_blossom_data.json`, `ocean_history.json`, `log_report.json` |
| ⑥ 售後 | `aftersales/*`（新） | 見 3.1、3.3 | git 歷史戰報、yfinance 收盤 | `signal_backtest_report.json`, `calibration_proposals.json` |

### 2.4 可直接搬遷的純函式（零行為變更）

| 函式 | 現址 | 目標 | 前提 |
|---|---|---|---|
| `_calc_rsi14`, `_calc_atr14`, `_calc_ma5_breakout`, `_calc_trend_quality` | L404, L417, L565, L618 | `line/indicators.py` | 無 |
| `_calc_technical_score`, `_calc_volume_score`, `_calc_chip_score` | L498, L524, L546 | `line/scoring.py` | 無 |
| `normalize_finmind_price_df` | L360 | `warehouse/finmind_client.py` | 無 |
| `_apply_jiefu_risk_params`, `_apply_jiefu_etf_signal` | L748, L783 | `line/jiefu.py` | 隨 `JIEFU_ETF_PARAMS` 移入 config |
| `_latest_trade_date`, `is_market_data_sufficient` | L814, L897 | `qc/market_guard.py` | 隨 `MIN_VALID_*` 移入 config |
| `_apply_trading_halt_guard` | L833 | `qc/halt_guard.py` | 無 |
| `_passes_ocean_gates` | L918 | `line/gates.py` | 無 |
| `merge_ocean_history` | L935 | `shipping/ocean.py` | 隨 `TIGER_*` 移入 config |
| `_get_theme_tag`, `_THEME_MAP`, `_THEME_GROUP_TAGS` 展開 | L863, L1010–1045 | `line/theme_tag.py` | 保留 import 時「子類未補標籤即報錯」檢查 |
| `_theme_watch_sids`, `_recent_closes` | L193, L204 | `line/display_pools.py` | 無 |

**不可直接搬（需先改簽名或拆分）**：`calculate_stock_data`（讀全域 `_SCORE_FACTOR`）、`fetch_finmind`（三個全域計數器）、`_calc_market_regime`（網路＋判定混合）、`main()`。

### 2.5 搬遷方式

1. 搬遷後 `radar.py` 以 `from factory.line.gates import _passes_ocean_gates` 等再匯出，**`tests/test_gates.py` 的 `radar.xxx` 引用與排程指令一律不動**。
2. 每搬一組即跑 `python tests/run_all.py`；涉及評分者另跑「搬遷前後等價比對」（沿用 D3 的 25,000 組隨機輸入法）。
3. 名單常數（`POOL_SETTINGS` 等）搬到 `factory/config.py` 後，CLAUDE.md「名單正本在 `radar.py`」一句須同步改寫（屬規格異動，由 JW 授權時一併處理）。

---

## 3. 三個新核心模組設計

### 3.1 (a) 歷史訊號回測 `aftersales/signal_backtest.py`

**目的**：回答 2027 計畫第一要務——「買入加碼」訊號是否有超額報酬；並作為猛虎跨日留任（JW 延到 Q1 的決策）的依據。

#### 資料來源與可用樣本（2026-12-08 實測 git 歷史）

| 區間 | `plum_blossom_data.json` 不同日期 commit 數 | 引擎規則 | 用途 |
|---|---|---|---|
| 2026-04-11 起（全部） | 177 日（216 commits） | V7.x～V9.7 混合 | 僅作描述統計，不混算 |
| 2026-07-07 起 | 106 日 | V9.2+（含 V9.0 A1/A2） | **主樣本** |
| 2026-10-19 起 | 35 日 | V9.7 | 僅供觀察，樣本不足推論 |

#### 流程

```
git log --format=%H -- plum_blossom_data.json
  → replay_loader：每個 commit 讀 git show <hash>:plum_blossom_data.json
  → 以卡片 price_date 眾數為「訊號日」；同一訊號日多個 commit 取最後一筆（補跑覆蓋）
  → 抽出 action=="買入加碼" 且 signal_paused!=True 的卡片（汪洋／猛虎／固定池分開標記；
     被動卡娃與題材池為 display-only，另列「對照組」不計入主結論）
  → yfinance 一次下載涉及代碼 + ^TWII + 0050（零 FinMind）
  → 進場價：訊號日 T+1 開盤（主）；T 日收盤（敏感度）
  → 報酬：持有 5 / 10 / 20 交易日；超額 = 個股報酬 − 同期 ^TWII（主）／0050（可交易基準）
  → 分層 → 顯著性 → signal_backtest_report.json
```

#### 分層維度

| 維度 | 值 | 來源欄位 |
|---|---|---|
| 大盤環境 | 多頭／中性／空頭 | `market_regime.regime` |
| 池別 | 汪洋、猛虎、楓大、彼神、測試員、姊夫（姊夫正反向分開） | `pools` 鍵 |
| 強勢評分 | 五分位（Q1～Q5） | `strength_score` |
| 籌碼 | 雙買／投信單買／外資單買 | `chip_signal` |
| 趨勢品質 | STRONG／HEALTHY／WATCH／WEAK | `trend_quality` |
| 引擎版本 | 依 commit 日期對照版本日誌切段 | 日期 → 版本表 |
| 猛虎專項 | 晉升當日 vs 晉升後第 N 日（仍持有假設） | `ocean_history.dates` |

#### 統計方法（交由 `statistical-analyst` skill 複核）

| 問題 | 處理 |
|---|---|
| 同日多檔訊號高度相關（齊漲齊跌） | 先做「日平均超額」時間序列，再檢定；不把個股當獨立樣本 |
| 持有期重疊（20 日持有、每日一筆） | Newey-West t 檢定，lag = h−1；另以區塊 bootstrap（區塊長 = h）求 95% 信賴區間 |
| 多重比較（數十個分層格） | Benjamini-Hochberg 校正，報告 q 值 |
| 下市／停牌缺價 | 記為缺失並報告缺失率；不以 0 填補 |
| 除權息／減資 | yfinance 調整後收盤；6173 類減資個案另列人工核對清單 |
| 最小樣本 | 分層格 n < 30（日數）只報描述統計、不出 p 值 |

#### 輸出 `signal_backtest_report.json`（草案）

| 鍵 | 型別 | 說明 |
|---|---|---|
| `generated_at`, `engine_range`, `sample_days`, `signal_count` | str/int | 樣本描述 |
| `entry_rule`, `benchmarks` | str/list | `"T+1 open"`、`["^TWII","0050"]` |
| `overall[h]` | obj | `n_days, n_signals, mean_ret, mean_excess, win_rate, nw_t, p, ci95` |
| `strata[dim][value][h]` | obj | 同上＋`q_bh` |
| `missing_rate`, `manual_review[]` | float/list | 資料品質 |
| `caveats[]` | list | 自動帶入樣本不足警語 |

**API 成本：0 次 FinMind**（yfinance 約 1 次批次下載，代碼數估 300–600 檔【資料不足：待回放統計】）。排程建議：週六 06:30（避開 06:00 回測與 Grace 的日誌搶檔問題），或僅手動執行。

### 3.2 (b) 組合風控層 `assembly/portfolio.py`

**定位**：只產出「建議組合」與「排除原因」，**不改變任何卡片的 `action`、不下單**；參數數值一律由 JW／Maple 決定（2027 計畫第六節 #2）。

#### 規則（依序套用）

| 步 | 規則 | 參數（`params_v10.json → portfolio`） | 預設值 |
|---|---|---|---|
| 1 | 候選 = 汪洋＋猛虎＋固定池中 `action=="買入加碼"` 且 `signal_paused!=True`；同一代碼跨池去重、保留來源池清單 | — | — |
| 2 | 姊夫 ETF 歸「避險層」，不與個股混算集中度 | `hedge_pools` | `["🔥 姊夫爆發小魚池"]` |
| 3 | 依 `strength_score` 排序 | — | — |
| 4 | 單檔權重 = min(單檔上限, 風險預算 ÷ 停損距離)；停損距離 = (close − stop_loss)/close（沿用 ATR×2） | `per_trade_risk_pct`, `single_name_cap_pct` | 【JW 決定】 |
| 5 | 產業集中度：同 `industry` 累計權重 ≤ 上限；超出者標 `sector_cap` | `sector_cap_pct` | 【JW 決定】 |
| 6 | 隱性集中：近 20 日報酬相關 ρ ≥ 門檻者視為同群，共用產業上限（解決彼神 5 檔石英元件同屬「電子零組件業」大類、產業別抓不出集中的問題） | `corr_cluster_rho` | 建議 0.8（待回測） |
| 7 | 總曝險上限依大盤三段式；`market_regime.source_ok=False` 時套「中性」而非「多頭」（修 S10） | `exposure_cap_pct{多頭,中性,空頭}` | 【JW 決定】 |
| 8 | 檔數上限 | `max_names` | 【JW 決定】 |

> 相關係數所需收盤序列：汪洋卡目前**未**存 `closes_21d`（只有卡娃與題材卡有）。V10 建議所有「買入加碼」卡補存 `closes_21d`，資料取自已下載的 `valid_dfs`，零 API；戰報增量估 6～20 檔 × 21 個數字，可忽略。

#### 輸出欄位草案

頂層 `portfolio`：

| 欄位 | 型別 | 範例 |
|---|---|---|
| `enabled` | bool | `true` |
| `params_version` | str | `"P-2027-01"`（對應 JW 核准紀錄） |
| `regime`, `regime_source_ok` | str, bool | `"空頭"`, `true` |
| `exposure_cap_pct` | float | 【JW 決定】 |
| `gross_exposure_pct`, `cash_pct` | float | 合計權重、保留現金 |
| `hedge_layer[]` | list | 姊夫池建議（沿用 `suggested_position`） |
| `positions[]` | list | `{stock_id, stock_name, source_pools[], weight_pct, risk_pct, stop_loss, industry, cluster_id}` |
| `rejected[]` | list | `{stock_id, reason: "sector_cap"\|"cluster_cap"\|"exposure_cap"\|"max_names"\|"missing_stop"}` |
| `concentration` | obj | `{top_industry, top_industry_pct, hhi, clusters:[{cluster_id, members[], weight_pct}]}` |

卡片新增：`portfolio_status`（`"納入"`／`"產業上限排除"`／`"相關群上限排除"`／`"總曝險上限排除"`／`"檔數上限排除"`／`"非候選"`）、`portfolio_weight_pct`。

**API 成本：0 次。**

### 3.3 (c) 回饋校正迴圈 `aftersales/calibration.py`

**鐵律：只產建議、永不自動生效。** 參數生效的唯一路徑是 JW 在決策日誌核准後，由 Left 修改 `factory/params_v10.json` 並走正常 commit。

```
signal_backtest_report.json ─▶ calibration.py ─▶ calibration_proposals.json（status: pending）
                                                     │
                                  Peter 週報引用 ─────┤
                                                     ▼
                                  JW 決策（docs/05_Team_stock/決策日誌/）
                                     ├─ 核准 → Left 改 params_v10.json（approved_by/at/evidence_ref）→ run_all → commit
                                     └─ 駁回 → proposals 標 rejected，冷卻 4 週不再提同參數
```

| 可校正參數（第一批） | 現值 | 正本位置 |
|---|---|---|
| A2 RSI 上限（多／中／空） | 80／75／70 | `_calc_market_regime` |
| 粗篩量能／量比門檻（多／中／空） | 2000/1.2、2500/1.35、3000/1.5 | 同上 |
| 空頭降權 `score_factor` | 1.00／0.92／0.85 | 同上 |
| 猛虎窗口與次數 | 28 天／3 次 | `TIGER_WINDOW_DAYS`, `TIGER_MIN_HITS` |
| 空頭期是否關閉汪洋買入（2027 計畫 #3） | 不關閉 | 新增布林參數 |
| 組合層各上限 | 未設 | `params_v10.json` |

| 防過擬合護欄 | 規則 |
|---|---|
| 樣本外驗證 | 前 70% 日期選參、後 30% 驗證；樣本外未維持方向即不提案 |
| 步幅限制 | 每次只動一個參數、只動一格（例：RSI 上限 ±5） |
| 顯著性門檻 | BH 校正後 q < 0.10 且效果量 > 交易成本估計（手續費＋稅，約 0.585% 來回，估）才提案 |
| 冷卻期 | 同一參數核准或駁回後 4 週內不再提 |
| 可追溯 | 每筆提案帶 `evidence_ref`（回測報告 hash＋分層路徑） |

`calibration_proposals.json` 每筆：`{id, param, current, proposed, direction, evidence{n_days, effect, ci95, q_bh, oos_effect}, rationale, status: pending|approved|rejected, decided_by, decided_at}`。

**API 成本：0 次。**

---

## 4. 戰報 schema V10 草案（`plum_blossom_data.json`）

**相容原則**：V9.7 全部鍵名、型別、位置不變；只**新增**欄位。`index.html`、`grace_theme_gen.py`、`backtest_generator.py`、`verify_v89.py` 不改也能讀。

### 4.1 頂層

| 欄位 | 狀態 | 型別 | 說明 |
|---|---|---|---|
| `last_updated`, `api_cost_estimate`, `market_regime`, `dashboard_stats`, `pools`, `theme_watch` | 保留 | — | V9.7 原樣 |
| `schema_version` | 新增 | str | `"10.0"` |
| `engine_version` | 新增 | str | 取自 `RADAR_VERSION` |
| `generated_at` | 新增 | str | ISO 8601＋08:00 |
| `latest_trade_date` | 新增 | str | 守門基準日（現只印在日誌） |
| `run_stats` | 新增 | obj | `{api_calls:int, cache_hits:int, yf_target:int, yf_valid:int, coarse:{vol,ma30,ma5,volratio}, gates:{chip,rsi,stale}, passed_to_finmind:int}`（修 S7） |
| `params_version` | 新增 | str | 對應 `params_v10.json` |
| `portfolio` | 新增 | obj | 見 3.2 |
| `qc` | 新增 | obj | `{validator_ok:bool, issues:[], price_source_counts:{yf_batch,yf_single,finmind}}` |
| `market_regime.source_ok` | 新增子鍵 | bool | ^TWII 是否抓取成功 |
| `pools["🐅 三日成猛虎水池"]` | 行為調整 | list | 空池時輸出 `[]` 而非省略鍵（修 S11；前端需確認空陣列渲染，交 Left 驗證） |

### 4.2 卡片層（新增，皆可選）

| 欄位 | 型別 | 說明 |
|---|---|---|
| `score_raw` | int | 降權前分數（回測可重算環境影響） |
| `score_parts` | obj | `{tech, vol, chip, trend, breakout}` |
| `score_factor` | float | 當日套用的降權因子 |
| `price_source` | str | `yf_batch`／`yf_single`／`finmind` |
| `closes_21d` | list | 擴及所有「買入加碼」卡（現僅卡娃／題材卡） |
| `portfolio_status`, `portfolio_weight_pct` | str, float | 見 3.2 |
| `signal_paused`, `data_note` | — | V9.5 已有，條件式存在，維持 |

### 4.3 新增輸出檔

| 檔案 | 產生者 | 版控 | 推送 |
|---|---|---|---|
| `signal_backtest_report.json` | `aftersales/signal_backtest.py` | 是 | 經 `git_sync.py <檔名>`，由 JW 決定是否上前端 |
| `calibration_proposals.json` | `aftersales/calibration.py` | 是 | 不推前端（內部決策用），【JW 決定】 |
| `factory/params_v10.json` | 人工（Left，JW 核准後） | 是 | 隨程式 commit |

---

## 5. FinMind API 預算評估（目標 < 200 次／執行）

### 5.1 現況基線（git 歷史 `log_report.json`，2026-11-04～12-08 共 25 次執行）

| 指標 | 數值 |
|---|---|
| 範圍 | 97～130 次 |
| 2026-12-08 | 110 次（快取命中 6、處理 53 檔） |
| 固定成本結構 | 固定池 34＋被動卡娃 13＋題材 55，去重後 **96 檔** × 1 次法人 ≈ 96 次（重疊者走快取） |
| 變動成本 | 汪洋粗篩通過檔數 × 1 次法人（空頭門檻 3000 張／量比 1.5 時較少） |
| 週期成本 | TaiwanStockInfo 每 7 日 1 次；FinMind 股價補抓（Yahoo 兩段皆失敗時） |

### 5.2 V10 增量

| 新功能 | FinMind 增量 | 其他成本 | 說明 |
|---|---|---|---|
| 模組拆分（Phase 1–2） | 0 | 0 | 行為不變 |
| `qc/report_validator.py` | 0 | 0 | 純檢查 |
| `run_stats`、`score_parts`、`closes_21d` 擴充 | 0 | 戰報增量估 < 10 KB（現 172 KB） | 取自既有記憶體資料 |
| 組合風控層 | 0 | 0 | 用卡片欄位與 `valid_dfs` |
| 歷史訊號回測 | 0 | yfinance 1 批次（週執行） | 不在 radar 執行路徑 |
| 回饋校正 | 0 | 0 | 離線 |
| 猛虎跨日留任（**若** JW 於 Q1 核准） | 最壞 +8 | — | 非當日命中股需補法人資料 |
| PLAN H 修正（若改為真正存低分股） | **負值**（省） | 快取檔變大 | 效益【資料不足：需統計粗篩通過但評分 < 15 的檔數】 |

| 情境 | 估計 |
|---|---|
| V10 一般日 | 97～130 次（與現況同） |
| V10 最壞（猛虎留任＋汪洋候選偏多） | 130＋8 ≈ **138 次** |
| 餘裕 | 約 62 次，可容納題材池再擴 50 檔左右 |

**降載建議（另案）**：題材池 55 檔法人資料為 display-only，可改「每週一、四更新」或改用 30 日彙總快取（TTL 由 30 小時延為 3 日），每日省約 40～50 次；會使展示卡籌碼欄延遲，屬取捨，【JW 決定】。

---

## 6. 測試策略

| 層 | 內容 | 性質 | 入口 |
|---|---|---|---|
| 既有回歸 | gates 165 項＋git_sync 22 項 | 離線 | `tests/run_all.py`（每一 Phase 必跑） |
| 等價比對 | 搬遷前後同輸入同輸出（沿用 D3：25,000 組隨機輸入；評分函式另以凍結樣本逐欄比對） | 離線 | `tests/test_refactor_equivalence.py`（新） |
| 黃金樣本 | `tests/fixtures/`：凍結 20～30 檔真實 60 日 K（CSV）＋對應法人 JSON（取自既有 `finmind_cache.json`，不新呼叫 API）；跑完整產線站產生卡片，比對 `golden_cards.json` | 離線 | `tests/test_golden_cards.py`（新） |
| 粗篩四關 | `passes_coarse` 邊界值（剛好 2000 張、close==MA30、close==MA5、量比==門檻） | 離線 | 併入 `test_gates.py` 新段 ⑬ |
| 組合風控 | 曝險上限、產業上限、相關群上限、`source_ok=False` 退中性、姊夫不混算、同代碼跨池去重、缺停損排除 | 離線 | `tests/test_portfolio.py`（新） |
| 訊號回測 | 以假歷史（手造 3 個 commit 的戰報＋手造價格序列）驗證進場日、報酬、超額、去重、缺價處理、NW t 值對照已知答案 | 離線 | `tests/test_signal_backtest.py`（新；git 讀取以暫存 repo 模擬，同 test_git_sync 作法） |
| 校正迴圈 | 確認任何輸入都**不會**寫 `params_v10.json`；步幅限制、冷卻期、樣本外否決 | 離線 | `tests/test_calibration.py`（新） |
| schema 相容 | V10 戰報以 V9.7 讀取端（`grace_theme_gen._is_plum_usable`、`verify_v89.py` 檢查項）讀取通過 | 離線 | `tests/test_schema_compat.py`（新） |
| 實彈驗證 | 僅在 JW 授權後，以 `Start-ScheduledTask` 走真實路徑一次（依「跑排程驗證程序」記憶） | 連網 | 手動，不入批次 |

---

## 7. 遷移與回滾計畫

### 7.1 分階段（每階段一個 commit 範圍、可獨立回退）

| 階段 | 內容 | 行為變更 | 建議版本號 | 時程（對齊 2027 計畫） |
|---|---|---|---|---|
| P0 | 建黃金樣本與等價測試；不動程式 | 無 | — | 2026-12 |
| P1 | 搬純函式（2.4 表）＋`config.py`；`radar.py` 再匯出 | 無 | V9.8 | 2027-01 |
| P2 | 去全域化（`score_factor` 參數化、`ApiMeter`、不改寫 `POOL_SETTINGS`）、`price_source` 合併三段迴圈、粗篩函式化 | 無（等價測試守住） | V9.8 | 2027-01 |
| P3 | 出貨原子化（記憶海與戰報最後一起寫）、`report_validator`、`run_stats`／`schema_version` 等新增欄位、猛虎空池輸出 `[]` | 僅失敗路徑與新增欄位 | V9.9 | 2027-02 |
| P4 | 歷史訊號回測（離線腳本，不進 radar 執行路徑） | 無（新檔） | V9.9 | Q1 |
| P5 | 組合風控層（`portfolio.enabled` 預設 false → JW 核准參數後開啟） | 新增建議欄位，action 不變 | **V10.0** | Q2 |
| P6 | 回饋校正迴圈 | 無（只產建議） | V10.1 | Q2–Q3 |

### 7.2 回滾

| 情境 | 回滾方式 | 注意 |
|---|---|---|
| P1／P2 等價測試失敗 | 不 commit；修到等價為止 | — |
| P1～P3 上線後異常 | `git revert <該階段 commit>`；`radar.py` 進入點未變，排程不需調整 | **`ocean_history.json` 的 `dates` 欄位不可遺失**：回退前確認目標版本仍含 V9.6 `merge_ocean_history`（依 V9.6 除錯手冊，猛虎相關回退以調 `TIGER_WINDOW_DAYS` 為主，勿整檔回退 radar.py） |
| P5 組合層異常 | `params_v10.json → portfolio.enabled=false`，免改程式 | 前端須能在 `portfolio` 缺席時正常渲染 |
| 新欄位破壞前端 | 欄位皆為新增，前端不讀即無影響；若有誤用，回退前端 commit | — |
| 資料檔 | 戰報、記憶海 schema 只增不改；回退程式不需回退資料 | `git_sync.py` 預設推 5 檔含 `ocean_history`，回退期間勿手動 `git add` |

---

## 8. 技術風險與【資料不足】項目

| # | 風險／不確定 | 等級 | 對策 |
|---|---|---|---|
| R1 | 回測樣本短：主樣本 106 日，20 日持有的不重疊期僅約 5 段；分層後多數格 n < 30 | 高 | 只對整體與大盤三段做推論；分層僅描述；2027 KPI「≥ 250 掃描日」達標前不據以關閉訊號 |
| R2 | 樣本期偏單一市況（12-08 空頭乖離 −12.31%，前期多頭為主） | 高 | 報告強制列出各環境日數；空頭格樣本不足時不提校正案 |
| R3 | 歷史戰報規則混版（V9.0～V9.7 閘門、猛虎窗口、姊夫池改制） | 中 | 依版本日誌切段；V9.3 前姊夫池與之後不可合併 |
| R4 | 存活者偏誤：下市股 yfinance 無資料 | 中 | 報告缺失率；缺失 > 5% 時人工查證【資料不足：實際缺失率待回放】 |
| R5 | yfinance 調整價與減資（6173 類）不一致 | 中 | 人工核對清單；減資事件個股另列 |
| R6 | 拆分過程引入行為差異 | 中 | 黃金樣本＋等價比對；P1／P2 不允許任何輸出差異 |
| R7 | RSI 改 Wilder（S9）會改變 A2 攔截名單 | 中 | V10 **不**順手改；列為校正迴圈候選，以回測決定 |
| R8 | PLAN H 修正（S8）可能誤跳過隔日轉強個股 | 低～中 | 先在回測中量化「前日 < 15 分、隔日入汪洋」的比例再決定【資料不足】 |
| R9 | 組合層「建議權重」被誤讀為下單指令 | 中 | 前端文案標示「風控建議・非交易指令」；Maple 負責資金規則語意 |
| R10 | 相關群上限依 20 日相關，齊漲齊跌期（Grace 實測題材相關 0.96–0.98）全市場同群 | 中 | 沿用 Grace 自適應門檻法：ρ 門檻 = max(0.8, 當日平均 ρ＋0.1)；齊漲期改看產業別 |
| R11 | `factory/` 套件化後 `pythonw` 排程的工作目錄與 import 路徑 | 低 | `radar.py` 開頭 `sys.path.insert(0, 檔案目錄)`；P1 完成即以 `Start-ScheduledTask` 實測一次（需 JW 授權） |
| R12 | 交易成本估計（手續費折扣、當沖稅率）因人而異 | 低 | 以參數輸入，預設值【資料不足：JW 實際費率】 |
| R13 | 回測週排程與週六 06:00 回測／Grace 搶 `moly_ps.log` 的同類問題 | 低 | 新排程寫獨立日誌、錯開時段（06:30） |

---

## 9. 待 JW 決策

| # | 決策 | 選項 | Right 建議 |
|---|---|---|---|
| D1 | 是否採「漸進式拆分」並同意版本號規劃（V9.8 重構 → V9.9 品檢與回測 → V10.0 組合層） | 採用／調整／不拆 | 採用；P0 黃金樣本先行 |
| D2 | 名單正本由 `radar.py` 遷至 `factory/config.py`（CLAUDE.md 規格文字需同步） | 遷移／維持 | P1 遷移，CLAUDE.md 同 commit 更新 |
| D3 | 歷史訊號回測的進場基準與比較基準 | T+1 開盤／T 收盤；^TWII／0050 | T+1 開盤為主、^TWII 為主基準、0050 為可交易對照 |
| D4 | 組合層參數：三段式總曝險上限、單一產業上限、單檔上限、單筆風險、檔數上限 | 數值 | 由 JW／Maple 填入；未填前 `portfolio.enabled=false` |
| D5 | ^TWII 抓取失敗時的預設環境（S10） | 維持「多頭」／改「中性」 | 改「中性」（只影響失敗路徑，需回歸測試 ⑥ 段同步改） |
| D6 | PLAN H 處置（S8） | 修正為真正存低分股／正式移除／維持 | 先量化後決定；短期在 CLAUDE.md 註記「目前未生效」 |
| D7 | RSI 算法（S9） | 維持 SMA 並改文件／改 Wilder 並重校 A2 | 先改文件為 SMA（與實況一致），Wilder 列入校正候選 |
| D8 | 猛虎空池時輸出 `[]`（S11） | 採用／維持省略 | 採用，Left 驗證前端 |
| D9 | `signal_backtest_report.json`、`calibration_proposals.json` 是否推上 GitHub 前端 | 推／不推 | 回測報告推（透明）、校正提案不推 |
| D10 | 題材池法人資料降頻（第 5.2 節降載建議） | 每日／每週兩次 | 現況未逼近上限，暫維持每日 |
| D11 | 猛虎跨日留任（2027 計畫 #1，已延到 Q1） | 待回測 | 以 P4 回測的「晉升後第 N 日」分層結果決定 |

---

*Right（投資研發長）草稿 V0.1，2026-12-08。本檔未修改任何程式、未呼叫 FinMind API、未執行 radar.py；所有程式行號以 2026-12-08 `radar.py`（1,811 行）為準，程式異動後行號會漂移。*
