"""
tests/golden_common.py — V9.8 P0 黃金樣本共用邏輯（案例定義、執行、比對）

產生器 build_golden_sample.py 與比對測試 test_golden_sample.py 共用同一份案例定義與執行器，
確保「凍結時怎麼算」與「回歸時怎麼算」完全相同；被比對的是 radar 模組對外的函式行為。

比對規則（對應 V10 藍圖「既有欄位 100% 一致，只允許新增欄位」）：
  dict  ：基準有的鍵，現行輸出必須有且值相同；現行輸出多出的鍵允許（新增欄位）
  list  ：長度相同、逐項比對
  其他  ：JSON 往返後相等（NaN 視為相等）
"""
import copy
import json
import math

import numpy as np
import pandas as pd


# ---------- 序列化 ----------
def json_default(o):
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return float(o)
    if isinstance(o, (np.bool_,)):
        return bool(o)
    if isinstance(o, (pd.Timestamp,)):
        return str(o)
    if isinstance(o, tuple):
        return list(o)
    raise TypeError(f"無法序列化 {type(o)}")


def normalize(x):
    """JSON 往返：tuple→list、numpy→python，與 fixture 讀回的型別一致。"""
    return json.loads(json.dumps(x, ensure_ascii=False, default=json_default))


def df_to_obj(df, keep_index=True):
    obj = {"columns": {c: [None if (isinstance(v, float) and math.isnan(v)) else
                           (v.item() if hasattr(v, "item") else v) for v in df[c].tolist()]
                       for c in df.columns}}
    if keep_index:
        obj["index"] = [str(x)[:10] for x in df.index]
    return obj


def obj_to_df(obj):
    df = pd.DataFrame(obj["columns"])
    if "index" in obj:
        df.index = pd.to_datetime(obj["index"])
    return df


# ---------- 案例定義 ----------
_TECH_GRID = [
    (100, 98, 96, 90, 60), (100, 101, 99, 95, 45), (100, 99, 100, 101, 72), (100, 97, 98, 99, 35),
    (100, 102, 101, 100, 25), (50, 48, 49, 51, 50), (50, 0, 0, 0, 70), (100, 96.9, 95, 94, 40),
]
_VOL_GRID = [(12000, 2.1), (6000, 1.6), (3500, 1.1), (2100, 0.8), (1500, 0.5), (10000, 2.0),
             (5000, 1.5), (3000, 1.0), (2000, 0.7), (0, 0)]
_CHIP_GRID = [(6000, 10, 10), (1200, 0, 5), (600, 5, 0), (1, -1, -1), (0, 0, 0), (-500, 100, -600),
              (5000, 1, 1), (1000, -1, 1), (500, 1, -1)]
_THEME_ARGS = [
    ("半導體業", "", "", ""), ("電子零組件業", "Semiconductors", "Technology", ""),
    ("化學生技醫療", "", "", ""), ("", "", "", ""), ("", "", "", "2383"), ("其他", "", "", "4716"),
    ("航運業", "Marine Shipping", "Industrials", ""), ("金融保險", "", "", ""), ("", "Software", "", ""),
    ("光電業", "", "", "2308"), ("ETF", "", "", "00635U"), ("電腦及週邊設備業", "AI Server", "", ""),
]
_INDUSTRIES = ["半導體業", "電子零組件業", "", "化學生技醫療", "航運業"]


def _report_cards(report):
    cards = []
    for pool_key, lst in (report.get("pools") or {}).items():
        for c in lst or []:
            cards.append((pool_key, c))
    for theme, cfg in (report.get("theme_watch") or {}).items():
        for c in (cfg or {}).get("stocks", []) or []:
            cards.append(("theme_watch:" + theme, c))
    return cards


def _report_trade_date(report):
    counts = {}
    for _, c in _report_cards(report):
        d = str(c.get("price_date", ""))
        if d and d != "0000-00-00":
            counts[d] = counts.get(d, 0) + 1
    return max(counts, key=counts.get) if counts else None


def make_cases(inputs):
    cases = []
    price_names = list(inputs["prices"])
    for name in price_names:
        for fn in ("_calc_rsi14", "_calc_atr14", "_calc_ma5_breakout", "_calc_trend_quality"):
            cases.append({"fn": fn, "price": name})
        cases.append({"fn": "_recent_closes", "price": name})
        cases.append({"fn": "_recent_closes", "price": name, "n": 5})
    for name in inputs["finmind_raw"]:
        cases.append({"fn": "normalize_finmind_price_df", "raw": name})
        cases.append({"fn": "_recent_closes", "raw": name})
    cases.append({"fn": "normalize_finmind_price_df", "raw": None})
    for a in _TECH_GRID:
        cases.append({"fn": "_calc_technical_score", "args": list(a)})
    for a in _VOL_GRID:
        cases.append({"fn": "_calc_volume_score", "args": list(a)})
    for a in _CHIP_GRID:
        cases.append({"fn": "_calc_chip_score", "args": list(a)})
    for a in _THEME_ARGS:
        cases.append({"fn": "_get_theme_tag", "args": list(a)})
    cases.append({"fn": "_theme_watch_sids"})

    inst_ids = list(inputs["inst"])
    theme_sids = ["2383", "2308", "4716", "6173"]
    for i, name in enumerate(price_names):
        inst_id = inst_ids[i % len(inst_ids)]
        sid = inst_id if inst_id != "empty" else theme_sids[i % len(theme_sids)]
        if i % 3 == 1:
            sid = theme_sids[i % len(theme_sids)]
        for sf in (1.0, 0.92, 0.85):
            cases.append({"fn": "calculate_stock_data", "price": name, "inst": inst_id, "sid": sid,
                          "industry": _INDUSTRIES[i % len(_INDUSTRIES)], "score_factor": sf,
                          "yf_info": ({"industry": "Semiconductors", "sector": "Technology"} if i % 4 == 0 else None)})
    for name in inputs["finmind_raw"]:
        cases.append({"fn": "calculate_stock_data", "raw": name, "inst": inst_ids[0], "sid": "1234",
                      "industry": "半導體業", "score_factor": 1.0, "yf_info": None})
    for fs in (True, False):
        cases.append({"fn": "calculate_stock_data", "price": None, "inst": "empty", "sid": "2383",
                      "industry": "", "score_factor": 1.0, "yf_info": None, "force_show": fs})

    cases.append({"fn": "_latest_trade_date", "variant": "all"})
    cases.append({"fn": "_latest_trade_date", "variant": "outlier"})
    cases.append({"fn": "_latest_trade_date", "variant": "empty"})
    for v, t in [(0, 2543), (99, 200), (100, 200), (100, 400), (762, 2543), (763, 2543), (1985, 2543), (5, 0)]:
        cases.append({"fn": "is_market_data_sufficient", "args": [v, t]})

    report = inputs["report"]
    td = _report_trade_date(report)
    for idx, (pool_key, card) in enumerate(_report_cards(report)):
        for ltd in (td, "2026-12-31", None):
            cases.append({"fn": "_apply_trading_halt_guard", "card": idx, "latest": ltd})
        for rc in (70, 75, 80):
            cases.append({"fn": "_passes_ocean_gates", "card": idx, "rsi_ceiling": rc})
        cases.append({"fn": "_apply_jiefu_risk_params", "card": idx})
        cases.append({"fn": "_apply_jiefu_etf_signal", "card": idx})
    cases.append({"fn": "_assign_primary_pool"})
    cases.append({"fn": "_build_pool_meta"})

    ocean_pool = (report.get("pools") or {}).get("🌊 汪洋大魚", []) or []
    hits = [c.get("stock_id") for c in ocean_pool if c.get("stock_id")]
    for today in (td or "2026-12-10", "2026-12-11", "2027-01-20"):
        cases.append({"fn": "merge_ocean_history", "hits": hits, "today": today})
        cases.append({"fn": "merge_ocean_history", "hits": hits + ["9999", "8888"], "today": today})
        cases.append({"fn": "merge_ocean_history", "hits": [], "today": today})
        for sid in list(inputs["ocean"])[:60]:
            cases.append({"fn": "_persistence_badge", "ocean_sid": sid, "today": today})
            cases.append({"fn": "_window_hits", "ocean_sid": sid, "today": today})
    return cases


# ---------- 執行 ----------
def _call(mod, inputs, c, cards):
    fn = getattr(mod, c["fn"])
    name = c["fn"]
    if name in ("_calc_rsi14",):
        return fn(obj_to_df(inputs["prices"][c["price"]])["Close"])
    if name in ("_calc_atr14", "_calc_ma5_breakout", "_calc_trend_quality"):
        return fn(obj_to_df(inputs["prices"][c["price"]]))
    if name == "_recent_closes":
        df = obj_to_df(inputs["prices"][c["price"]]) if "price" in c else obj_to_df(inputs["finmind_raw"][c["raw"]])
        return fn(df, c["n"]) if "n" in c else fn(df)
    if name == "normalize_finmind_price_df":
        out = fn(obj_to_df(inputs["finmind_raw"][c["raw"]]) if c["raw"] else None)
        return df_to_obj(out)
    if name in ("_calc_technical_score", "_calc_volume_score", "_calc_chip_score",
                "_get_theme_tag", "is_market_data_sufficient"):
        return fn(*c["args"])
    if name == "_build_pool_meta":
        # 2027Q1 L1 黃金樣本轉接層（right_tech_spec.md §10.3，附錄 D-9）：fixture 不重建，
        # 改呼叫參數化函式並傳 V9.8 凍結常數 LEGACY_*，radar 換新池鍵後仍比對 V9.8 語意。
        from factory.line.pool_identity import build_pool_meta
        from factory.pool_keys import LEGACY_POOL_LAYERS, LEGACY_POOL_PRIORITY, LEGACY_DISPLAY_NAMES
        return build_pool_meta(LEGACY_POOL_LAYERS, LEGACY_POOL_PRIORITY, LEGACY_DISPLAY_NAMES)
    if name == "_theme_watch_sids":
        return fn()
    if name == "calculate_stock_data":
        if c.get("price"):
            df = obj_to_df(inputs["prices"][c["price"]])
        elif c.get("raw"):
            df = obj_to_df(inputs["finmind_raw"][c["raw"]])
        else:
            df = None
        df_inst = pd.DataFrame(copy.deepcopy(inputs["inst"][c["inst"]]))
        old = mod._SCORE_FACTOR
        try:
            mod._SCORE_FACTOR = c["score_factor"]
            return fn(c["sid"], "測試股", c["industry"], df, df_inst,
                      force_show=c.get("force_show", False), yf_info=c.get("yf_info"))
        finally:
            mod._SCORE_FACTOR = old
    if name == "_latest_trade_date":
        dfs = {k: obj_to_df(v) for k, v in inputs["prices"].items()}
        if c["variant"] == "outlier":
            d = dfs["syn00"].copy()
            d.index = d.index + pd.Timedelta(days=30)
            dfs["syn00"] = d
        elif c["variant"] == "empty":
            dfs = {}
        return fn(dfs)
    if name == "_apply_trading_halt_guard":
        return fn(copy.deepcopy(cards[c["card"]][1]), c["latest"])
    if name == "_passes_ocean_gates":
        return fn(copy.deepcopy(cards[c["card"]][1]), c["rsi_ceiling"])
    if name in ("_apply_jiefu_risk_params", "_apply_jiefu_etf_signal"):
        return fn(copy.deepcopy(cards[c["card"]][1]))
    if name == "_assign_primary_pool":
        rep = copy.deepcopy(inputs["report"])
        # 2027Q1 L1 轉接層：同上，以 LEGACY_* 常數呼叫參數化主身分函式
        from factory.line.pool_identity import assign_primary_pool
        from factory.pool_keys import LEGACY_POOL_LAYERS, LEGACY_POOL_PRIORITY, LEGACY_KEY_THEME_WATCH
        primary = assign_primary_pool(rep["pools"], rep["theme_watch"],
                                      LEGACY_POOL_LAYERS, LEGACY_POOL_PRIORITY, LEGACY_KEY_THEME_WATCH)
        tagged = [[k, cd.get("stock_id"), cd.get("primary_pool")] for k, cd in _report_cards(rep)]
        return {"primary": primary, "tagged": tagged}
    if name == "merge_ocean_history":
        return fn(copy.deepcopy(inputs["ocean"]), list(c["hits"]), c["today"])
    if name in ("_persistence_badge", "_window_hits"):
        return fn(copy.deepcopy(inputs["ocean"][c["ocean_sid"]]), c["today"])
    raise KeyError(f"未定義的案例函式：{name}")


def run_cases(mod, inputs, cases):
    cards = _report_cards(inputs["report"])
    results = []
    for c in cases:
        try:
            out = _call(mod, inputs, c, cards)
            results.append(normalize({"ok": out}))
        except Exception as e:   # 例外也是行為的一部分，型別須一致
            results.append({"error": type(e).__name__})
    return results


# ---------- 比對 ----------
def compare(expected, actual, path="$"):
    diffs = []
    if isinstance(expected, dict):
        if not isinstance(actual, dict):
            return [f"{path}：型別 dict → {type(actual).__name__}"]
        for k, v in expected.items():
            if k not in actual:
                diffs.append(f"{path}.{k}：既有欄位消失")
            else:
                diffs.extend(compare(v, actual[k], f"{path}.{k}"))
        return diffs
    if isinstance(expected, list):
        if not isinstance(actual, list) or len(actual) != len(expected):
            return [f"{path}：清單長度 {len(expected)} → {len(actual) if isinstance(actual, list) else type(actual).__name__}"]
        for i, (e, a) in enumerate(zip(expected, actual)):
            diffs.extend(compare(e, a, f"{path}[{i}]"))
        return diffs
    if isinstance(expected, float) and isinstance(actual, float) and math.isnan(expected) and math.isnan(actual):
        return []
    if type(expected) is not type(actual):   # 嚴格：int 不可變 float、bool 不可變 int
        return [f"{path}：型別 {type(expected).__name__} → {type(actual).__name__}（{expected!r} → {actual!r}）"]
    if expected != actual:
        return [f"{path}：{expected!r} → {actual!r}"]
    return []
