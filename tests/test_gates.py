"""
tests/test_gates.py — V9.x 選股閘門離線回歸測試（稽核 D3）

性質：純離線。不呼叫 FinMind、不連 yfinance、不讀寫戰報檔、不推送。
執行：python tests/run_all.py     （或 python tests/test_gates.py）

涵蓋範圍（皆為 V9.0～V9.2 新增、原本毫無自動化保護的邏輯）：
  ① A1 籌碼方向閘門 ＋ A2 追高防護     _passes_ocean_gates
  ② 記憶海真·僅追加 ＋ 防縮水護欄      merge_ocean_history
  ③ 姊夫池貴金屬 ETF 固定名單          JIEFU_ETF_POOL / JIEFU_ETF_PARAMS（V9.3）
  ④ 姊夫池分級停損停利與建議部位       _apply_jiefu_risk_params（V9.3）
  ⑤ 姊夫池 ETF 技術訊號與方向標註      _apply_jiefu_etf_signal（V9.3）
  ⑥ 大盤環境三段式與 rsi_ceiling       _calc_market_regime（以假資料替換 yfinance）
  ⑦ 全市場空跑保護                    is_market_data_sufficient（V9.4）
  ⑧ Grace 拒吃壞戰報                  grace_theme_gen._is_plum_usable（V9.4）
  ⑨ 停牌／資料落後守門                _apply_trading_halt_guard / _latest_trade_date（V9.5）
  ⑩ 猛虎晉升 28 天滑動窗口            merge_ocean_history（V9.6）
  ⑪ 記憶海 dates 回補工具             tools/backfill_ocean_dates.py（V9.6）
  ⑫ 題材觀察池與題材鏈                THEME_WATCH / _recent_closes / grace_theme_gen 熱度與連動（V9.7）
  ⑬ 魚池四層＋標記與跨池主身分        POOL_LAYERS / _assign_primary_pool / _persistence_badge（V9.8）
"""
import sys
import os

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pandas as pd
import radar

_checks = 0


def ok(cond, msg):
    global _checks
    _checks += 1
    if not cond:
        raise AssertionError(msg)
    print(f"  ✅ {msg}")


def section(title):
    print(f"\n── {title} " + "─" * max(0, 56 - len(title)))


# =====================================================================
# ① A1 籌碼方向閘門 ＋ A2 追高防護
# =====================================================================
def _stock(foreign=0, trust=0, rsi=50):
    return {"foreign_buy": foreign, "trust_buy": trust, "rsi14": rsi}


def test_ocean_gates():
    section("① A1 籌碼方向閘門 ＋ A2 追高防護")
    g = radar._passes_ocean_gates

    ok(g(_stock(foreign=500, trust=300), 80) == (True, ""), "外資投信雙買且 RSI 低於上限 → 通過")
    ok(g(_stock(foreign=500, trust=0), 80) == (True, ""), "外資單買 → 通過")
    ok(g(_stock(foreign=0, trust=500), 80) == (True, ""), "投信單買 → 通過")

    # A1 的核心價值：合計淨買超為正、但外資投信皆非買方（自營商撐起的「假合計正」）
    ok(g(_stock(foreign=0, trust=0), 80) == (False, "chip"), "外資投信皆未買（假合計正）→ A1 攔截")
    ok(g(_stock(foreign=-800, trust=-200), 80) == (False, "chip"), "外資投信雙賣 → A1 攔截")

    # A2 為 >=，恰好等於上限也要攔
    ok(g(_stock(foreign=500, rsi=80), 80) == (False, "rsi"), "RSI 等於上限 80 → A2 攔截（邊界）")
    ok(g(_stock(foreign=500, rsi=79.9), 80) == (True, ""), "RSI 79.9 低於上限 80 → 通過（邊界）")
    ok(g(_stock(foreign=500, rsi=72), 70) == (False, "rsi"), "空頭上限 70 下，RSI 72 → A2 攔截")
    ok(g(_stock(foreign=500, rsi=72), 80) == (True, ""), "同一支股票在多頭上限 80 下 → 通過（上限確實生效）")

    # 兩道閘門的先後：籌碼不合格時先被 A1 擋下，不應回報 rsi
    ok(g(_stock(foreign=0, trust=0, rsi=95), 80) == (False, "chip"), "籌碼與 RSI 同時不合格 → 歸因 A1（順序）")


# =====================================================================
# ② 記憶海真·僅追加 ＋ 防縮水護欄
# =====================================================================
def test_merge_ocean_history():
    section("② 記憶海真·僅追加 ＋ 防縮水護欄")
    m = radar.merge_ocean_history
    TODAY = "2026-08-01"

    # 核心：當日未命中者原樣保留 —— 舊版整檔覆寫的 bug（F-01）就死在這一條
    hist = {
        "1101": {"count": 5, "last_date": "2026-07-30"},
        "2330": {"count": 2, "last_date": "2026-07-31"},
    }
    new, promoted, guard = m(hist, ["2330"], TODAY)
    ok(len(new) == 2, "當日只命中 1 支，記憶海仍保有 2 筆（未命中者原樣保留）")
    ok(new["1101"] == {"count": 5, "last_date": "2026-07-30"}, "未命中股 1101 的 count/last_date 完全不變")
    ok(new["2330"]["count"] == 3 and new["2330"]["last_date"] == TODAY, "命中股 2330 累計 2→3 且日期更新")
    ok(promoted == ["2330"], "2330 達 count≥3 → 列入猛虎晉升")
    ok(guard is None, "正常情況無護欄觸發")

    # 同日重跑（補跑情境）不得重複累加
    new2, _, _ = m(new, ["2330"], TODAY)
    ok(new2["2330"]["count"] == 3, "同日重跑 2330 維持 3，不重複累加（Date-Lock）")

    # 新股票首次出現
    new3, promoted3, _ = m(hist, ["6173"], TODAY)
    ok(new3["6173"] == {"count": 1, "last_date": TODAY, "dates": [TODAY]},
       "首次出現的 6173 記為 count=1（V9.6 起新股一律帶 dates）")
    ok(promoted3 == [], "count=1 不晉升猛虎")
    ok(len(new3) == 3, "新股票為追加，不取代既有 2 筆")

    # 向下相容：V6 以前為純 int
    new4, _, _ = m({"1101": 4, "2330": 1}, ["1101"], TODAY)
    ok(new4["1101"] == {"count": 5, "last_date": TODAY}, "V6 純 int 格式的命中股正確轉換並累加")
    ok(new4["2330"] == {"count": 1, "last_date": ""}, "V6 純 int 格式的未命中股也完成正規化（整份生效）")

    # 空手日：0 支命中時保留既有累計
    new5, promoted5, guard5 = m(hist, [], TODAY)
    ok(new5 == hist and promoted5 == [], "汪洋 0 支 → 記憶海原樣保留、無晉升")
    ok(guard5 == ("empty_day", None), "空手日回報 empty_day 護欄")

    # 防縮水：即使上游異常導致合併結果變少，也不覆寫
    shrunk, _, guard6 = m(hist, ["2330"], TODAY)
    ok(guard6 is None, "正常合併不會觸發縮水護欄")
    big_hist = {str(i): {"count": 1, "last_date": ""} for i in range(10)}
    new7, _, guard7 = m(big_hist, [], TODAY)
    ok(len(new7) == 10, "10 筆歷史在空手日維持 10 筆")

    # 空歷史起步
    new8, _, guard8 = m({}, ["1101", "2330"], TODAY)
    ok(len(new8) == 2 and guard8 is None, "空歷史起步可正常寫入 2 筆")


# =====================================================================
# ③ 姊夫池貴金屬 ETF 固定名單（V9.3：V9.2 動態篩選已移除）
# =====================================================================
def test_jiefu_etf_pool():
    section("③ 姊夫池貴金屬 ETF 固定名單（V9.3）")
    ok(radar.JIEFU_ETF_POOL == ["00635U", "00708L", "00674R", "00738U"],
       f"名單為貴金屬 4 檔（009828 已於 2026-12-11 D6 移出）（實得 {radar.JIEFU_ETF_POOL}）")
    ok("009828" not in radar.JIEFU_ETF_PARAMS and
       all("009828" not in v for v in radar.POOL_SETTINGS.values()),
       "009828 不在姊夫參數表，也不在任何 POOL_SETTINGS 魚池（V10 藍圖 D6）")
    ok(radar.POOL_SETTINGS["🔥 姊夫爆發小魚池"] == radar.JIEFU_ETF_POOL,
       "POOL_SETTINGS 與 JIEFU_ETF_POOL 一致（不會出現空池日）")
    ok(list(radar.JIEFU_ETF_PARAMS.keys()) == radar.JIEFU_ETF_POOL,
       "參數表覆蓋全部成員，無漏設")

    for sid, cfg in radar.JIEFU_ETF_PARAMS.items():
        need = {"label", "underlying", "kind", "direction", "leverage",
                "stop_pct", "target_pct", "note"}
        ok(need <= set(cfg), f"{sid} 參數欄位齊全")
        ok(0 < cfg["stop_pct"] <= 0.15, f"{sid} 停損幅度在合理區間（{cfg['stop_pct']:.0%}）")

    ok(radar.JIEFU_ETF_PARAMS["00674R"]["direction"] == "空", "00674R 標記為反向（空方向）")
    ok(radar.JIEFU_ETF_PARAMS["00708L"]["leverage"] == 2.0, "00708L 標記為 2 倍槓桿")
    ok(radar.JIEFU_ETF_PARAMS["00708L"]["stop_pct"] > radar.JIEFU_ETF_PARAMS["00635U"]["stop_pct"],
       "槓桿商品停損幅度大於原型（避免被 2 倍波動頻繁掃出）")

    # V9.2 的動態篩選與融資閘門必須確實移除，避免死碼殘留
    for gone in ("_select_jiefu_pool", "_is_excluded_industry",
                 "_check_margin_not_surging", "JIEFU_EXCLUDED_INDUSTRIES"):
        ok(not hasattr(radar, gone), f"V9.2 殘留已移除：{gone}")


# =====================================================================
# ④ 姊夫池分級停損停利與建議部位
# =====================================================================
def test_jiefu_risk_params():
    section("④ 姊夫池分級停損停利（依商品槓桿倍數）")
    d = radar._apply_jiefu_risk_params(
        {"stock_id": "00635U", "close": 100.0, "stop_loss": 90.0, "stop_loss_mode": "ATR"})
    ok(d["stop_loss"] == 93.0, "原型 ETF 停損 = 收盤 ×0.93（−7%），覆蓋 ATR 動態停損")
    ok(d["target_price"] == 108.0 and d["first_target"] == 108.0, "原型 ETF 停利 = 收盤 ×1.08（+8%）")
    ok(d["stop_loss_mode"] == "JIEFU_ETF_7PCT", "停損模式標記為姊夫池 ETF 分級值")
    ok(d["suggested_position"] == 29000, "建議部位 = 2000/0.07 取千位 ≈ 29,000 元")
    ok(d["etf_kind"] == "原型" and d["etf_note"], "帶出商品類型與風險說明欄位")

    lev = radar._apply_jiefu_risk_params({"stock_id": "00708L", "close": 100.0})
    ok(lev["stop_loss"] == 90.0 and lev["target_price"] == 112.0, "槓桿 ETF 為 −10%／+12%")
    ok(lev["stop_loss_mode"] == "JIEFU_ETF_10PCT", "槓桿 ETF 停損模式標記正確")
    ok(lev["suggested_position"] == 20000, "停損放寬 → 建議部位自動縮小為 20,000 元")

    rev = radar._apply_jiefu_risk_params({"stock_id": "00674R", "close": 100.0})
    ok(rev["stop_loss"] == 93.0 and rev["etf_direction"] == "空", "反向 ETF 為 −7%／方向標記為空")

    # 防禦性容錯
    unknown = radar._apply_jiefu_risk_params({"stock_id": "9999", "close": 100.0})
    ok(unknown["stop_loss"] == 93.0 and "etf_note" not in unknown,
       "未知代號 → 採 7%／8% 預設，不寫入 ETF 說明欄位")
    bad = radar._apply_jiefu_risk_params({"stock_id": "00635U", "close": 0, "stop_loss": 90.0})
    ok(bad["stop_loss"] == 90.0 and "suggested_position" not in bad, "收盤價為 0 → 原樣返回，不覆寫")
    bad2 = radar._apply_jiefu_risk_params({"stock_id": "00635U", "stop_loss": 90.0})
    ok("suggested_position" not in bad2, "缺 close 欄位 → 原樣返回，不炸")


# =====================================================================
# ⑤ 姊夫池 ETF 技術訊號（取代失真的法人條件）
# =====================================================================
def test_jiefu_etf_signal():
    section("⑤ 姊夫池 ETF 技術訊號（close ≥ MA5 且 量比 ≥ 1.0）")
    buy = radar._apply_jiefu_etf_signal(
        {"stock_id": "00635U", "close": 47.0, "ma5": 46.0, "vol_ratio": 1.3, "inst_buy": -9999})
    ok(buy["action"] == "買入加碼", "站上 MA5 且量比達標 → 買入加碼（法人淨賣不影響）")
    ok("不採法人條件" in buy["action_basis"], "訊號依據欄位載明不採法人條件")
    ok("自營商避險" in buy["chip_note"], "附上 ETF 籌碼解讀說明")

    below = radar._apply_jiefu_etf_signal(
        {"stock_id": "00635U", "close": 45.0, "ma5": 46.0, "vol_ratio": 2.0, "inst_buy": 99999})
    ok(below["action"] == "靜候觀察", "跌破 MA5 → 靜候觀察（法人大買也不成立）")

    thin = radar._apply_jiefu_etf_signal(
        {"stock_id": "00635U", "close": 47.0, "ma5": 46.0, "vol_ratio": 0.9})
    ok(thin["action"] == "靜候觀察", "量比 0.9 < 1.0 → 靜候觀察")

    edge = radar._apply_jiefu_etf_signal(
        {"stock_id": "00635U", "close": 46.0, "ma5": 46.0, "vol_ratio": 1.0})
    ok(edge["action"] == "買入加碼", "收盤等於 MA5 且量比恰為 1.0 → 成立（邊界）")

    rev = radar._apply_jiefu_etf_signal(
        {"stock_id": "00674R", "close": 27.0, "ma5": 26.5, "vol_ratio": 1.5})
    ok("金價下跌" in rev["signal_direction_note"], "反向 ETF 訊號標註為偏空方向，避免誤讀成看多金價")

    fwd = radar._apply_jiefu_etf_signal(
        {"stock_id": "00738U", "close": 55.0, "ma5": 54.0, "vol_ratio": 1.5})
    ok("白銀期貨" in fwd["signal_direction_note"], "原型 ETF 標註對應標的方向")

    # 防禦性容錯
    miss = radar._apply_jiefu_etf_signal({"stock_id": "00635U", "close": 47.0})
    ok("action" not in miss, "缺 MA5 → 不覆寫 action，不炸")
    novr = radar._apply_jiefu_etf_signal({"stock_id": "00635U", "close": 47.0, "ma5": 46.0})
    ok(novr["action"] == "靜候觀察", "量比欄位缺漏 → 視為 0，保守判為靜候觀察")


# =====================================================================
# ⑥ 大盤環境三段式與 rsi_ceiling（以假資料替換 yfinance，全程離線）
# =====================================================================
class _FakeTicker:
    def __init__(self, values):
        self._values = values

    def history(self, *a, **k):
        return pd.DataFrame({"Close": [float(v) for v in self._values]})


class _FakeYF:
    def __init__(self, values):
        self._values = values

    def Ticker(self, *a, **k):
        return _FakeTicker(self._values)


# 期望值來自規格表，與 radar 實作各自獨立：
#   收盤 ≥ MA60 且 MA60 上彎 → 多頭（門檻 2000／1.2、折扣 1.00、RSI 上限 80）
#   收盤 ≥ MA60 且 MA60 下彎 → 中性（2500／1.35、0.92、75）
#   收盤 <  MA60             → 空頭（3000／1.5、0.85、70）
_REGIME_TABLE = {
    "多頭": (2000, 1.2, 1.00, 80),
    "中性": (2500, 1.35, 0.92, 75),
    "空頭": (3000, 1.5, 0.85, 70),
}

_FIXTURES = [
    ("多頭", [100 + i for i in range(70)]),                                  # 一路走高
    ("空頭", [300 - i * 2 for i in range(70)]),                              # 一路走低
    ("中性", [300 - i * 3 for i in range(60)] + [135 + i * 12 for i in range(10)]),  # 長空後急彈，MA60 仍下彎
]


def test_market_regime():
    section("⑥ 大盤環境三段式與 rsi_ceiling（離線假資料）")
    original = radar.yf
    seen = set()
    try:
        for expected, values in _FIXTURES:
            radar.yf = _FakeYF(values)
            r = radar._calc_market_regime()
            seen.add(r["regime"])
            ok(r["regime"] == expected, f"{expected} 情境判定正確（收盤 {r['twii_close']} vs MA60 {r['twii_ma60']}）")
            vt, vr, sf, rc = _REGIME_TABLE[expected]
            ok((r["vol_threshold"], r["volratio_threshold"], r["score_factor"], r["rsi_ceiling"]) == (vt, vr, sf, rc),
               f"{expected} 的量能 {vt}／量比 {vr}／折扣 {sf}／RSI 上限 {rc} 全部對齊")

        # 資料不足或抓取失敗一律回預設「中性」門檻（V10 藍圖 C7，2026-12-11 由多頭改中性）
        vt, vr, sf, rc = _REGIME_TABLE["中性"]
        radar.yf = _FakeYF([100] * 10)
        d = radar._calc_market_regime()
        ok(d["regime"] == "中性" and (d["vol_threshold"], d["volratio_threshold"], d["score_factor"], d["rsi_ceiling"]) == (vt, vr, sf, rc),
           "資料不足 65 筆 → 回預設中性門檻（2500／1.35／0.92／75）")

        class _Boom:
            def Ticker(self, *a, **k):
                raise RuntimeError("yfinance 異常")
        radar.yf = _Boom()
        d = radar._calc_market_regime()
        ok(d["regime"] == "中性" and d["rsi_ceiling"] == 75 and "失敗" in d["note"],
           "yfinance 拋例外 → 回預設中性門檻，note 註明抓取失敗")
    finally:
        radar.yf = original

    ok(seen == {"多頭", "中性", "空頭"}, "三種環境分支皆已實際走過（測資未失效）")


# =====================================================================
# ⑦ V9.4 全市場空跑保護（2026-09-17 稽核）
# =====================================================================
def test_market_data_guard():
    section("⑦ 全市場空跑保護（valid_dfs 數量／覆蓋率雙門檻）")

    ok(hasattr(radar, "is_market_data_sufficient"),
       "is_market_data_sufficient 已抽為純函式（可離線測試）")

    # 2026-09-16 實況：整批下載失敗
    good, why = radar.is_market_data_sufficient(0, 2543)
    ok(good is False and "絕對下限" in why, "0 檔有效股價 → 攔截（重現 2026-09-16 事故）")

    # 2026-09-17 實況：正常執行
    good, why = radar.is_market_data_sufficient(1985, 2543)
    ok(good is True and why == "", "1985/2543＝78% → 放行（2026-09-17 正常執行不誤殺）")

    # 絕對下限邊界
    ok(radar.is_market_data_sufficient(radar.MIN_VALID_DFS - 1, 200)[0] is False,
       f"{radar.MIN_VALID_DFS - 1} 檔（低於絕對下限 {radar.MIN_VALID_DFS}）→ 攔截")
    ok(radar.is_market_data_sufficient(radar.MIN_VALID_DFS, 200)[0] is True,
       f"{radar.MIN_VALID_DFS} 檔且覆蓋率 50% → 放行（邊界剛好成立）")

    # 覆蓋率下限邊界
    _target = 1000
    _at = int(_target * radar.MIN_VALID_DFS_RATIO)
    ok(radar.is_market_data_sufficient(_at, _target)[0] is True,
       f"覆蓋率恰為下限 {radar.MIN_VALID_DFS_RATIO:.0%} → 放行（邊界）")
    good, why = radar.is_market_data_sufficient(_at - 1, _target)
    ok(good is False and "覆蓋率" in why,
       f"覆蓋率低於 {radar.MIN_VALID_DFS_RATIO:.0%} 但檔數過關 → 仍攔截")

    # 市場清單取得失敗
    good, why = radar.is_market_data_sufficient(0, 0)
    ok(good is False and "清單為空" in why, "下載目標清單為空 → 攔截且原因可辨識")

    # 攔截時務必回報可辨識原因，供看板顯示
    ok(all(radar.is_market_data_sufficient(v, t)[1]
           for v, t in [(0, 2543), (10, 100), (200, 1000), (0, 0)]),
       "所有攔截情境皆附帶非空的原因字串")


def test_grace_source_guard():
    section("⑧ Grace 拒吃壞戰報（第二道防線）")

    import grace_theme_gen as gtg

    ok(hasattr(gtg, "_is_plum_usable"), "_is_plum_usable 已抽為純函式")

    bad = [{"stock_id": "6173", "close": "無資料", "price_date": "0000-00-00"},
           {"stock_id": "3026", "close": "無資料", "price_date": "0000-00-00"}]
    good, why = gtg._is_plum_usable(bad)
    ok(good is False and "0000-00-00" in why,
       "全數 price_date 0000-00-00 → 拒用（重現 2026-09-17 06:30 污染）")

    no_close = [{"stock_id": "6173", "close": "無資料", "price_date": "2026-09-16"}]
    good, why = gtg._is_plum_usable(no_close)
    ok(good is False and "close" in why, "price_date 正常但 close 全「無資料」→ 仍拒用")

    fine = [{"stock_id": "6173", "close": 123.5, "price_date": "2026-09-17"},
            {"stock_id": "3026", "close": 88.0, "price_date": "2026-09-17"}]
    ok(gtg._is_plum_usable(fine)[0] is True, "正常戰報 → 放行")

    mixed = [{"stock_id": "6173", "close": 123.5, "price_date": "2026-09-17"},
             {"stock_id": "3026", "close": "無資料", "price_date": "0000-00-00"}]
    ok(gtg._is_plum_usable(mixed)[0] is True,
       "僅部分個股缺資料 → 放行（不因單檔缺漏誤殺整份題材）")


# =====================================================================
# ⑨ V9.5 停牌／資料落後守門（2026-10-18，6173 信昌電減資停牌假買訊）
# =====================================================================
def _df_ending(date_str, n=3):
    idx = pd.date_range(end=date_str, periods=n, freq="D")
    return pd.DataFrame({"Close": [1.0] * n, "Volume": [1000.0] * n}, index=idx)


def test_trading_halt_guard():
    section("⑨ 停牌／資料落後守門（V9.5）")
    g = radar._apply_trading_halt_guard

    # 2026-10-16 戰報 6173 實況：減資停牌，收盤凍結、量 0、MA5 收斂成收盤價
    halted = g({"stock_id": "6173", "close": 302.13, "ma5": 302.13, "volume": 0,
                "inst_buy": 4194, "action": "買入加碼", "price_date": "2026-10-15",
                "strength_score": 47, "stop_loss": 278.61}, "2026-10-16")
    ok(halted["action"] == "靜候觀察", "6173 停牌（量 0、收盤凍結）→ 買入加碼翻為靜候觀察")
    ok("停牌" in halted["data_note"] and halted["signal_paused"] is True, "加註 data_note「停牌」且 signal_paused=True")
    ok(halted["strength_score"] == 47 and halted["stop_loss"] == 278.61, "評分與停損欄位不被改動")

    # 量 0 但日期正常（剛好與最新日同日）仍要攔
    zero_today = g({"close": 50.0, "volume": 0, "action": "買入加碼", "price_date": "2026-10-16"}, "2026-10-16")
    ok(zero_today["action"] == "靜候觀察", "量 0 即使日期為最新 → 仍靜候觀察")

    # 2026-10-01 汪洋 2323 實況：有量但 price_date 停在前一日
    stale = g({"stock_id": "2323", "close": 11.02, "volume": 12606, "action": "買入加碼",
               "price_date": "2026-09-30"}, "2026-10-01")
    ok(stale["action"] == "靜候觀察" and "落後" in stale["data_note"], "price_date 落後最新交易日 → 靜候觀察並註明落後")

    normal = g({"close": 100.0, "volume": 5000, "action": "買入加碼", "price_date": "2026-10-16"}, "2026-10-16")
    ok(normal["action"] == "買入加碼" and "data_note" not in normal and "signal_paused" not in normal,
       "量 > 0 且日期為最新 → 原樣保留，不加註")

    newer = g({"close": 100.0, "volume": 5000, "action": "買入加碼", "price_date": "2026-10-17"}, "2026-10-16")
    ok(newer["action"] == "買入加碼", "price_date 比眾數新（Yahoo 部分先更新）→ 不誤殺")

    wait = g({"close": 302.13, "volume": 0, "action": "靜候觀察", "price_date": "2026-10-08"}, "2026-10-13")
    ok(wait["action"] == "靜候觀察" and wait["signal_paused"] is True, "原為靜候觀察的停牌卡 → 維持靜候觀察並加註（冪等）")

    nodata = g({"close": "無資料", "volume": 0, "action": "靜候觀察", "price_date": "0000-00-00"}, "2026-10-16")
    ok("data_note" not in nodata, "「無資料」卡 → 原樣返回，不加註")

    no_latest = g({"close": 100.0, "volume": 5000, "action": "買入加碼", "price_date": "2026-09-30"}, None)
    ok(no_latest["action"] == "買入加碼", "最新交易日未知 → 只判量 0，不以日期誤殺")
    no_latest0 = g({"close": 100.0, "volume": 0, "action": "買入加碼", "price_date": "2026-09-30"}, None)
    ok(no_latest0["action"] == "靜候觀察", "最新交易日未知但量 0 → 仍攔截")

    # 姊夫 ETF：技術雙確認判為買入後，守門仍須覆寫
    etf = radar._apply_jiefu_etf_signal(
        {"stock_id": "00635U", "close": 47.0, "ma5": 46.0, "vol_ratio": 1.3, "volume": 0,
         "price_date": "2026-10-16"})
    ok(etf["action"] == "買入加碼", "（前提）ETF 技術雙確認先判為買入加碼")
    etf = g(etf, "2026-10-16")
    ok(etf["action"] == "靜候觀察", "姊夫 ETF 量 0 → 守門覆寫為靜候觀察（呼叫順序在 ETF 訊號之後）")

    # 最新交易日 = 眾數
    lt = radar._latest_trade_date
    dfs = {str(i): _df_ending("2026-10-16") for i in range(5)}
    dfs["6173"] = _df_ending("2026-10-15")
    ok(lt(dfs) == "2026-10-16", "最新交易日取眾數（落後的 6173 不影響）")
    dfs["9999"] = _df_ending("2026-12-31")
    ok(lt(dfs) == "2026-10-16", "單一檔異常未來日期不影響（不取 max）")
    ok(lt({}) is None, "無資料 → 回傳 None")
    ok(lt({"x": pd.DataFrame()}) is None, "全為空 DataFrame → 回傳 None")


# =====================================================================
# ⑩ V9.6 猛虎晉升滑動窗口（2026-10-18 Right，累計門檻膨脹失效）
# =====================================================================
def test_tiger_window():
    section("⑩ 猛虎晉升滑動窗口（V9.6）")
    m = radar.merge_ocean_history
    W, K = radar.TIGER_WINDOW_DAYS, radar.TIGER_MIN_HITS
    ok((W, K) == (28, 3), f"窗口 {W} 天、門檻 {K} 次（回放選定 A20 ≈ 28 日曆天）")
    TODAY = "2026-10-16"

    # 膨脹失效的典型：累計 6 次但都在一個多月前 → 窗口內僅今日 1 次
    hist = {"8050": {"count": 5, "last_date": "2026-08-20",
                     "dates": ["2026-08-04", "2026-08-05", "2026-08-06", "2026-08-19", "2026-08-20"]}}
    new, promoted, _ = m(hist, ["8050"], TODAY)
    ok(new["8050"]["count"] == 6 and new["8050"]["last_date"] == TODAY, "count／last_date 照舊累計（向下相容）")
    ok(new["8050"]["dates"][-1] == TODAY and len(new["8050"]["dates"]) == 6, "命中日追加至 dates")
    ok(promoted == [], "累計 6 次但窗口內僅 1 次 → 不晉升（舊邏輯會晉升）")

    # 窗口內 3 次 → 晉升
    hist2 = {"2330": {"count": 2, "last_date": "2026-10-10", "dates": ["2026-10-01", "2026-10-10"]}}
    _, promoted2, _ = m(hist2, ["2330"], TODAY)
    ok(promoted2 == ["2330"], "窗口內 2 次＋今日 1 次 = 3 → 晉升")

    # 邊界：today−27 計入、today−28 不計入
    in_edge = {"1101": {"count": 2, "last_date": "2026-10-10", "dates": ["2026-09-19", "2026-10-10"]}}
    out_edge = {"1101": {"count": 2, "last_date": "2026-10-10", "dates": ["2026-09-18", "2026-10-10"]}}
    ok(m(in_edge, ["1101"], TODAY)[1] == ["1101"], "today−27（09-19）落在窗口內 → 計入")
    ok(m(out_edge, ["1101"], TODAY)[1] == [], "today−28（09-18）落在窗口外 → 不計入")

    # 同日重跑：不重複追加日期、不重複累加
    again, _, _ = m(new, ["8050"], TODAY)
    ok(again["8050"]["dates"].count(TODAY) == 1 and again["8050"]["count"] == 6, "同日重跑不重複追加（Date-Lock）")

    # 真·僅追加：未命中股完全不動，且不污染輸入
    both = {"8050": dict(hist["8050"], dates=list(hist["8050"]["dates"])),
            "2330": dict(hist2["2330"], dates=list(hist2["2330"]["dates"]))}
    snap = json_copy(both)
    out, _, guard = m(both, ["2330"], TODAY)
    ok(out["8050"] == snap["8050"], "未命中股的 count／last_date／dates 原樣保留")
    ok(both == snap, "輸入的 history 未被就地修改（dates 為複本）")
    ok(guard is None and len(out) == 2, "筆數不變、無護欄觸發")

    # 舊格式（無 dates）退回累計判斷，且不會被半途補上不完整的 dates
    legacy, promoted_l, _ = m({"2603": {"count": 2, "last_date": "2026-07-01"}}, ["2603"], TODAY)
    ok(promoted_l == ["2603"] and "dates" not in legacy["2603"], "缺 dates 的舊紀錄 → 退回累計 count 判斷")

    # 晉升必為當日命中股的子集（API 約束：不拉入無當日股價個股）
    many = {s: {"count": 9, "last_date": "2026-10-15",
                "dates": ["2026-10-13", "2026-10-14", "2026-10-15"]} for s in ("A", "B", "C")}
    _, promoted_m, _ = m(many, ["B"], TODAY)
    ok(promoted_m == ["B"], "窗口內達標但今日未命中的 A／C 不晉升（promoted ⊆ 當日命中）")


def json_copy(obj):
    import json
    return json.loads(json.dumps(obj))


# =====================================================================
# ⑪ V9.6 記憶海 dates 回補工具（tools/backfill_ocean_dates.py）
# =====================================================================
def test_backfill_ocean_dates():
    section("⑪ 記憶海 dates 回補工具（V9.6）")
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))
    import backfill_ocean_dates as bf

    # 假 git 歷史：舊覆寫期（只留當日命中）→ 真·僅追加期
    snaps = [
        {"1101": {"count": 1, "last_date": "2026-07-01"}},                       # 窗口起點前，不計
        {"1101": {"count": 1, "last_date": "2026-07-07"}},
        {"1101": {"count": 2, "last_date": "2026-07-08"}, "2330": {"count": 1, "last_date": "2026-07-08"}},
        {"1101": {"count": 2, "last_date": "2026-07-08"}, "2330": {"count": 2, "last_date": "2026-07-09"}},
        {"1101": {"count": 3, "last_date": "2026-07-10"}, "2330": {"count": 2, "last_date": "2026-07-09"}},
    ]
    d = bf.collect_dates(snaps, since="2026-07-07")
    ok(d["1101"] == ["2026-07-07", "2026-07-08", "2026-07-10"], "逐版 last_date 彙整為命中日（起點前不計、去重排序）")
    ok(d["2330"] == ["2026-07-08", "2026-07-09"], "未命中的版本不重複計入")

    cur = {"1101": {"count": 3, "last_date": "2026-07-10"},
           "2330": {"count": 2, "last_date": "2026-07-09"},
           "2603": {"count": 4, "last_date": "2026-07-10"},                          # 重建不出 4 個日期
           "8050": {"count": 1, "last_date": "2026-07-10", "dates": ["2026-07-10"]}}  # 已回補過
    new, filled, mism = bf.apply_dates(cur, d)
    ok(new["1101"]["dates"] == d["1101"] and new["2330"]["dates"] == d["2330"], "len(dates)==count 者寫入 dates")
    ok(filled == 2 and mism == [("2603", 4, 0)], "不一致者只列出（2603：count 4 vs 0 個日期）")
    ok("dates" not in new["2603"] and new["2603"]["count"] == 4, "不一致者不寫 dates、不改 count")
    ok(new["8050"] == cur["8050"], "已有 dates 的紀錄原樣保留（可重複執行）")
    ok(len(new) == len(cur) and all(new[s]["count"] == cur[s]["count"] for s in cur), "筆數與 count 全數不變（只新增欄位）")


# =====================================================================
# ⑫ V9.7 題材觀察池與題材鏈
# =====================================================================
def _tcard(sid, closes, ma5=None, score=50, action="靜候觀察"):
    close = closes[-1] if closes else "無資料"
    return {"stock_id": sid, "close": close, "ma5": ma5 if ma5 is not None else close,
            "strength_score": score, "action": action, "closes_21d": closes,
            "price_date": "2026-10-19"}


def test_theme_watch():
    section("⑫ V9.7 題材觀察池與題材鏈")
    import grace_theme_gen as gtg

    # --- THEME_WATCH 名單結構 ---
    tw = radar.THEME_WATCH
    ok(len(tw) == 6, "THEME_WATCH 共 6 大題材")
    for name, cfg in tw.items():
        sids = [x for g in cfg["groups"].values() for x in g]
        ok(len(sids) == len(set(sids)), f"「{name}」題材內代碼不重複")
        ok(all(x.isdigit() and len(x) == 4 for x in sids), f"「{name}」代碼皆為 4 碼數字")
    all_sids = radar._theme_watch_sids()
    ok(len(all_sids) == len(set(all_sids)), "_theme_watch_sids 去重")
    ok(set(gtg.CHAIN_ORDER) == set(tw) | {gtg.PASSIVE_THEME}, "Grace 供應鏈順序涵蓋全部題材＋被動元件")

    # --- _recent_closes ---
    df = pd.DataFrame({"Close": [float(i) for i in range(1, 31)], "Volume": [1] * 30})
    ok(radar._recent_closes(df) == [float(i) for i in range(10, 31)], "_recent_closes 取近 21 日收盤")
    ok(radar._recent_closes(None) == [] and radar._recent_closes(pd.DataFrame()) == [], "_recent_closes 無資料回空清單")

    # --- 熱度 ---
    up = [100 + i for i in range(21)]
    down = [120 - i for i in range(21)]
    h_up = gtg._theme_heat([_tcard("A", up, ma5=up[-1] - 2), _tcard("B", up, ma5=up[-1] - 1)])
    ok(h_up["status"] == "升溫" and h_up["breadth"] == 1.0 and h_up["ret_5d"] > 0, "全數站上 MA5 且 5 日報酬為正 → 升溫")
    h_dn = gtg._theme_heat([_tcard("A", down, ma5=down[-1] + 2), _tcard("B", down, ma5=down[-1] + 1)])
    ok(h_dn["status"] == "降溫", "全數跌破 MA5 且 5 日報酬為負 → 降溫")
    h_na = gtg._theme_heat([_tcard("A", [])])
    ok(h_na["status"] == "盤整" and h_na["heat"] == 0, "無有效股價 → 盤整、heat 0，不拋例外")
    h_short = gtg._theme_heat([_tcard("A", [10, 11, 12])])
    ok(h_short["ret_5d"] is None and h_short["status"] == "盤整", "收盤筆數不足 → 報酬 None、判盤整")
    ok(0 <= h_up["heat"] <= 100 and 0 <= h_dn["heat"] <= 100, "heat 介於 0～100")

    # --- 連動：題材日報酬相關與自適應門檻 ---
    base = [0.01, -0.02, 0.015, -0.005, 0.02, -0.01, 0.005, 0.012, -0.018, 0.007,
            0.01, -0.02, 0.015, -0.005, 0.02, -0.01, 0.005, 0.012, -0.018, 0.007]
    anti = [-x for x in base]
    flat = [0.001 * ((i % 3) - 1) for i in range(20)]
    corr = gtg._correlation_matrix({"X": base, "Y": [x * 1.5 for x in base], "Z": anti, "W": flat})
    names, m = corr["names"], corr["matrix"]
    rxy = m[names.index("X")][names.index("Y")]
    rxz = m[names.index("X")][names.index("Z")]
    ok(rxy is not None and rxy > 0.9, f"同向題材高度相關（{rxy}）")
    ok(rxz is not None and rxz < 0, f"反向題材相關為負（{rxz}）")
    ok(all(m[i][i] == 1.0 for i in range(len(names))), "對角線為 1")
    short = gtg._correlation_matrix({"X": base[:5], "Y": base[:5]})
    ok(short["names"] == [], "日報酬不足 MIN_LINK_POINTS → 不計相關")
    thr, mean = gtg._link_threshold({"names": ["a", "b", "c"],
                                     "matrix": [[1, 0.2, 0.3], [0.2, 1, 0.1], [0.3, 0.1, 1]]})
    ok(thr == gtg.LINK_THRESHOLD and abs(mean - 0.2) < 1e-9, "兩兩平均相關低 → 門檻取絕對下限")
    thr2, _ = gtg._link_threshold({"names": ["a", "b", "c"],
                                   "matrix": [[1, 0.8, 0.85], [0.8, 1, 0.9], [0.85, 0.9, 1]]})
    ok(abs(thr2 - (0.85 + gtg.LINK_MARGIN)) < 1e-9, "大盤齊漲齊跌（平均 ρ 0.85）→ 門檻自動拉高至 1.0")
    ok(gtg._link_threshold({"names": [], "matrix": []}) == (gtg.LINK_THRESHOLD, None), "無相關資料 → 退回絕對下限")

    # --- 主題鏈 ---
    heat = {"X": {"status": "升溫", "heat": 70}, "Y": {"status": "盤整", "heat": 50},
            "Z": {"status": "升溫", "heat": 60}, "W": {"status": "盤整", "heat": 40}}
    chains = gtg._build_chains(heat, corr, threshold=0.5)
    xy = [c for c in chains if "X" in c["themes"]]
    ok(len(xy) == 1 and set(xy[0]["themes"]) == {"X", "Y"}, "升溫＋盤整且高相關 → 成一條鏈；反向題材不入同鏈")
    ok(all(l["corr"] >= 0.5 for c in chains for l in c["links"]), "鏈內每條連結相關皆 ≥ 門檻")
    heat2 = dict(heat, X={"status": "盤整", "heat": 70}, Z={"status": "盤整", "heat": 60})
    ok(gtg._build_chains(heat2, corr, threshold=0.5) == [], "鏈內無任何升溫題材 → 不成鏈")
    heat3 = dict(heat, Y={"status": "降溫", "heat": 20})
    ok(not any("X" in c["themes"] for c in gtg._build_chains(heat3, corr, threshold=0.5)),
       "相連的一方降溫 → 不相連")

    # --- 題材等權指數 ---
    idx = gtg._theme_index_returns([_tcard("A", up), _tcard("B", [100] * 21), _tcard("C", [1, 2])])
    ok(len(idx) == 20, "題材指數取近 20 日；收盤不足的個股略過")
    ok(abs(idx[-1] - (up[-1] / up[-2] - 1) / 2) < 1e-12, "題材指數為成分股日報酬等權平均")

    # --- 區塊雜湊串接 ---
    h1 = gtg._block_hash("0" * 10, "封測", "2026-10-19", 60)
    ok(h1 != gtg._block_hash("0" * 10, "封測", "2026-10-19", 61), "熱度變動即改變區塊雜湊")
    ok(len(h1) == 10, "區塊雜湊長度 10")


# =====================================================================
# ⑬ V9.8 魚池四層＋標記與跨池主身分
# =====================================================================
def _c(sid):
    return {"stock_id": sid, "action": "靜候觀察"}


def test_pool_layers():
    section("⑬ V9.8 魚池四層＋標記與跨池主身分")
    import copy
    pools = {k: [_c(s) for s in v] for k, v in radar.POOL_SETTINGS.items() if v}
    pools[radar.PASSIVE_KAWA_POOL_NAME] = [_c(s) for t in radar.PASSIVE_KAWA_TIERS.values() for s in t]
    pools["🌊 汪洋大魚"] = [_c("2308"), _c("9999"), _c("4749")]
    pools["🐅 三日成猛虎水池"] = [_c("9999")]
    theme_watch = {t: {"icon": c["icon"],
                       "stocks": [dict(_c(s), theme=t) for g in c["groups"].values() for s in g]}
                   for t, c in radar.THEME_WATCH.items()}
    snapshot = copy.deepcopy((pools, theme_watch))

    prim = radar._assign_primary_pool(pools, theme_watch)
    for sid in ("2308", "2344", "2327"):
        ok(prim[sid] == "🍁 楓大永動魚池", f"{sid} 跨楓大／題材 → 主身分楓大（核心＞題材）")
    ok(prim["4716"] == "🌟 彼神黃金魚池", "4716 跨彼神黃金／題材 → 主身分彼神黃金")
    for sid in ("4749", "8299"):
        ok(prim[sid] == radar.THEME_WATCH_POOL_KEY, f"{sid} 跨測試員／題材 → 主身分題材（題材＞候補）")
    ok(prim["4749"] != "🌊 汪洋大魚", "4749 同時汪洋命中 → 題材仍優先於汪洋")
    for sid in radar.JIEFU_ETF_POOL:
        ok(prim[sid] == "🔥 姊夫爆發小魚池", f"姊夫 ETF {sid} → 主身分姊夫（避險）")
    ok(prim["9999"] == "🌊 汪洋大魚", "汪洋＋猛虎 → 主身分汪洋（猛虎為標記不競逐）")
    ok(prim["6173"] == radar.PASSIVE_KAWA_POOL_NAME, "被動卡娃獨有個股 → 主身分被動卡娃")
    ok(prim["5289"] == "🔭 測試員觀察水域", "測試員獨有個股 → 主身分候補區")

    ok(all(c.get("primary_pool") == prim[c["stock_id"]] for cs in pools.values() for c in cs),
       "pools 每張卡片（含非主身分卡）都寫入 primary_pool")
    ok(all(c.get("primary_pool") == prim[c["stock_id"]] for t in theme_watch.values() for c in t["stocks"]),
       "theme_watch 每張卡片都寫入 primary_pool")
    ok(pools["🐅 三日成猛虎水池"][0]["primary_pool"] == "🌊 汪洋大魚", "猛虎卡沿用其汪洋卡的主身分")
    ok(radar._assign_primary_pool({"🐅 三日成猛虎水池": [_c("7777")]})["7777"] is None,
       "只在猛虎（tag）出現的代碼 → 主身分 None")

    strip = lambda o: [[{k: v for k, v in c.items() if k != "primary_pool"} for c in cs] for cs in o]
    ok(strip(pools.values()) == strip(snapshot[0].values()), "除 primary_pool 外卡片欄位一字未改（action 不動）")
    prim2 = radar._assign_primary_pool(pools, theme_watch)
    ok(prim2 == prim, "重複呼叫結果相同（冪等）")

    try:
        radar._assign_primary_pool({"🆕 未設層魚池": [_c("1234")]})
        ok(False, "未設層池鍵應報錯")
    except ValueError:
        ok(True, "pools 出現 POOL_LAYERS 未定義的池鍵 → ValueError")
    ok(radar._assign_primary_pool({}, None) == {}, "空輸入 → 空結果")

    meta = radar._build_pool_meta()
    ok(meta["🔭 測試員觀察水域"]["display_name"] == "🔭 題材候補區", "pool_meta：測試員顯示為題材候補區")
    ok(meta["🔭 測試員觀察水域"]["layer"] == "watch" and meta["🐅 三日成猛虎水池"]["layer"] == "tag",
       "pool_meta：測試員＝觀察層、猛虎＝標記")
    ok({k for k, v in meta.items() if v["layer"] == "core"} == {"🍁 楓大永動魚池", "🌟 彼神黃金魚池"},
       "pool_meta：核心層＝楓大＋彼神黃金")
    ok(meta["🔥 姊夫爆發小魚池"]["layer"] == "hedge", "pool_meta：姊夫＝避險層")
    ok(set(radar.POOL_SETTINGS) <= set(meta) and radar.PASSIVE_KAWA_POOL_NAME in meta and "🌊 汪洋大魚" in meta,
       "每個輸出池鍵都有分層")

    today = "2026-12-09"
    b = radar._persistence_badge({"count": 9, "last_date": today,
                                  "dates": ["2026-11-01", "2026-11-12", "2026-12-01", today]}, today)
    ok(b["hits"] == 3 and b["qualified"] and b["label"] == "🐅 持續性 3 次",
       "徽章：窗口內 3 次（11-12 起算 today−27）→ 達標")
    b2 = radar._persistence_badge({"count": 2, "last_date": today, "dates": ["2026-11-11", today]}, today)
    ok(b2["hits"] == 1 and not b2["qualified"], "徽章：today−28 不計入 → 1 次、未達標")
    ok(radar._persistence_badge(None, today) is None, "徽章：無記憶海紀錄 → None")
    ok(radar._persistence_badge({"count": 4, "last_date": today}, today)["hits"] == 4,
       "徽章：舊格式無 dates → 退回累計 count")


TESTS = [
    test_ocean_gates,
    test_merge_ocean_history,
    test_jiefu_etf_pool,
    test_jiefu_risk_params,
    test_jiefu_etf_signal,
    test_market_regime,
    test_market_data_guard,
    test_grace_source_guard,
    test_trading_halt_guard,
    test_tiger_window,
    test_backfill_ocean_dates,
    test_theme_watch,
    test_pool_layers,
]


def main():
    print("=" * 64)
    print(f"🧪 V9.x 閘門離線回歸測試（radar {radar.RADAR_VERSION}）")
    print("=" * 64)
    for t in TESTS:
        t()
    print("\n" + "=" * 64)
    print(f"✅ 全數通過：{_checks} 項斷言")
    print("=" * 64)
    return 0


if __name__ == "__main__":
    sys.exit(main())
