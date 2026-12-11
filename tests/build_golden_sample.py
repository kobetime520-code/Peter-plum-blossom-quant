"""
tests/build_golden_sample.py — V9.8 P0 黃金樣本產生器（一次性；重構前凍結）

用途：在 factory/ 拆分「之前」，以當時 main 的 radar.py 對凍結輸入算出期望輸出，
      寫入 tests/fixtures/golden_v98.json，供 tests/test_golden_sample.py 每次回歸比對。

性質：全離線 —— 不呼叫 FinMind、不連 yfinance、不推送。
      法人資料取自本機 finmind_cache.json 既有快取；戰報卡片取自當時 plum_blossom_data.json；
      記憶海取自 ocean_history.json 前 200 筆；K 線為固定亂數種子產生的合成序列。
      所有輸入一併凍結進 fixture，之後不再依賴這三個會每日變動的檔案。

⚠️ 不要在重構後重跑本檔覆寫 fixture —— 那會把「重構後的行為」當成基準，失去比對意義。
   只有在 JW 核准「刻意改變輸出」的版本（例如 V9.9 改訊號）時，才以 --force 重建並在版本日誌載明。
"""
import copy
import json
import os
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import numpy as np
import pandas as pd

import golden_common as gc

FIXTURE = os.path.join(ROOT, "tests", "fixtures", "golden_v98.json")


def _synthetic_prices():
    """24 組合成 K 線（含邊界：短序列、缺 High/Low、末日量 0、平盤、FinMind 原始欄位）。"""
    series = []
    dates = pd.bdate_range(end="2026-12-10", periods=60)
    for i in range(18):
        rs = np.random.RandomState(1000 + i)
        drift = [-0.004, -0.001, 0.0, 0.002, 0.005, 0.009][i % 6]
        rets = rs.normal(drift, 0.022, 60)
        close = 50 * (1 + i) * np.cumprod(1 + rets)
        high = close * (1 + np.abs(rs.normal(0, 0.01, 60)))
        low = close * (1 - np.abs(rs.normal(0, 0.01, 60)))
        vol = rs.randint(500, 30000, 60) * 1000
        if i % 5 == 4:
            vol[-1] = vol[-6:-1].mean() * 2.5   # 爆量日
        df = pd.DataFrame({"Open": close, "High": high, "Low": low, "Close": close, "Volume": vol},
                          index=dates)
        series.append((f"syn{i:02d}", df))
    # 邊界 1：短序列 10 筆（MA30 以收盤代入、突破日 0）
    series.append(("short10", series[3][1].tail(10).copy()))
    # 邊界 2：極短 3 筆
    series.append(("short3", series[4][1].tail(3).copy()))
    # 邊界 3：缺 High/Low（FinMind 後備路徑 → ATR VOL_FALLBACK、趨勢 N/A）
    series.append(("nohl", series[5][1][["Close", "Volume"]].copy()))
    # 邊界 4：末日量 0（停牌）
    d = series[6][1].copy(); d.iloc[-1, d.columns.get_loc("Volume")] = 0
    series.append(("vol0", d))
    # 邊界 5：平盤（RSI avg_loss == 0）
    flat = series[7][1].copy(); flat["Close"] = 100.0; flat["High"] = 100.0; flat["Low"] = 100.0
    series.append(("flat", flat))
    # 邊界 6：連漲（多頭排列、STRONG 候選）
    up = series[8][1].copy()
    up["Close"] = [80 * (1.012 ** k) for k in range(60)]
    up["Low"] = up["Close"] * 0.995; up["High"] = up["Close"] * 1.01
    series.append(("uptrend", up))
    return series


def _finmind_raw(df):
    """把合成 K 線轉為 FinMind TaiwanStockPrice 原始欄位（date / close / Trading_Volume）。"""
    out = pd.DataFrame({"date": [str(x)[:10] for x in df.index],
                        "close": df["Close"].values, "Trading_Volume": df["Volume"].values})
    return out


def _inst_samples(n=12):
    cache = json.load(open(os.path.join(ROOT, "finmind_cache.json"), encoding="utf-8"))
    keys = sorted(k for k in cache if k.startswith("TaiwanStockInstitutionalInvestorsBuySell_"))
    picked = []
    for k in keys:
        data = cache[k].get("data") or []
        if data:
            picked.append((k.split("_")[1], data))
        if len(picked) >= n:
            break
    picked.append(("empty", []))
    return picked


def build():
    import radar

    prices = _synthetic_prices()
    insts = _inst_samples()
    report = json.load(open(os.path.join(ROOT, "plum_blossom_data.json"), encoding="utf-8"))
    ocean_all = json.load(open(os.path.join(ROOT, "ocean_history.json"), encoding="utf-8"))
    ocean = {k: ocean_all[k] for k in list(ocean_all)[:200]}

    inputs = {
        "prices": {name: gc.df_to_obj(df) for name, df in prices},
        "finmind_raw": {name: gc.df_to_obj(_finmind_raw(df), keep_index=False) for name, df in prices[:4]},
        "inst": {sid: data for sid, data in insts},
        "report": {"last_updated": report.get("last_updated"),
                   "pools": report.get("pools", {}),
                   "theme_watch": report.get("theme_watch", {})},
        "ocean": ocean,
    }
    cases = gc.make_cases(inputs)
    expected = gc.run_cases(radar, inputs, cases)
    out = {
        "meta": {
            "built_at": pd.Timestamp.now(tz="Asia/Taipei").strftime("%Y-%m-%d %H:%M:%S"),
            "engine": radar.RADAR_VERSION,
            "source_report_last_updated": report.get("last_updated"),
            "note": "V9.8 P0 黃金樣本：factory/ 重構前凍結。比對規則＝既有欄位 100% 一致，只允許新增欄位。",
            "case_count": len(cases),
        },
        "inputs": inputs,
        "cases": [dict(c, expected=e) for c, e in zip(cases, expected)],
    }
    return out


if __name__ == "__main__":
    if os.path.exists(FIXTURE) and "--force" not in sys.argv:
        print(f"❌ {FIXTURE} 已存在；黃金樣本不可覆寫（真要重建請加 --force 並於版本日誌載明）")
        sys.exit(1)
    os.makedirs(os.path.dirname(FIXTURE), exist_ok=True)
    data = build()
    with open(FIXTURE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"), default=gc.json_default)
    print(f"✅ 已寫入 {FIXTURE}：{data['meta']['case_count']} 個案例")
