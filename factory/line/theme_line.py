"""factory/line/theme_line.py — 題材輪動影子訊號（2027Q1 L6，right_tech_spec.md §3.7）

純函式、零 I/O。輸入為題材宇宙卡片，只寫 line_action／line_status，不改 action。
順序：X1 → B2 → MA30 → MA5 → 熱度閘 → A1 → A2；A1／A2 直接呼叫 factory/line/gates.py。
"""
from collections import Counter

from factory.line.concentration import STATUS_CAP_PREFIX, STATUS_UNCLASSIFIED, is_unclassified
from factory.line.gates import _passes_ocean_gates
from factory.line.theme_heat import STATE_DOWN, STATE_FLAT
from factory.qc.liquidity import passes_liquidity

BUY, WATCH = "買入加碼", "靜候觀察"
GATES = ("x1", "liquidity", "ma30", "ma5", "heat", "a1", "a2")
BETA_THEME = "β 同群"
_GRADE = {"S": 0, "A": 1, "B": 2, "C": 3, "X": 4}


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def theme_line_gate(card: dict, *, heat_state: str, beta: bool, exempt: bool, rsi_ceiling: float,
                    liq: dict, params: dict) -> tuple:
    """回傳 (通過, 首個未過關卡名)；通過時關卡名為 ""。"""
    close = card.get("close")
    if card.get("signal_paused") or not _num(close) or not card.get("volume"):
        return False, "x1"
    if not passes_liquidity(liq, params["min_lots"], params["min_value_ntd"], params["window"])[0]:
        return False, "liquidity"
    if close < card["ma30"]:
        return False, "ma30"
    if close < card["ma5"]:
        return False, "ma5"
    if heat_state == STATE_DOWN and not (beta and not exempt):
        return False, "heat"
    ok, why = _passes_ocean_gates(card, rsi_ceiling)
    return (True, "") if ok else (False, "a1" if why == "chip" else "a2")


def run_theme_line(universe: dict, heat: dict, beta_info: dict, rsi_ceiling: float,
                   liq_by_sid: dict, params: dict) -> tuple:
    """就地寫入 line_action／line_status，回傳 (picks 卡片副本, 統計)。

    heat 為 None（熱度計算失敗）→ 全部視為盤整放行，統計註記 heat_error。
    beta_info＝{"on": bool, "exempt": set}。β 模式下，非豁免題材共用一個「β 同群」題材上限，熱度不作用。
    盤整題材的上限減半（向下取整，至少 1）。
    params：total_cap、theme_cap、subcat_cap、min_lots、min_value_ntd、window。
    """
    beta, exempt = bool(beta_info.get("on")), set(beta_info.get("exempt") or ())
    stats = {"universe": 0, **{g: 0 for g in GATES}, "passed": 0, "picked": 0, "cap_excluded": 0,
             "heat_error": heat is None}
    passed, seen = [], set()
    for theme, body in universe.items():
        state = STATE_FLAT if heat is None else (heat.get(theme) or {}).get("state", STATE_FLAT)
        grouped = beta and theme not in exempt
        for card in body.get("stocks") or []:
            sid = card["stock_id"]
            stats["universe"] += sid not in seen
            ok, gate = theme_line_gate(card, heat_state=state, beta=beta, exempt=theme in exempt,
                                       rsi_ceiling=rsi_ceiling, liq=liq_by_sid.get(sid), params=params)
            card["line_action"] = WATCH
            card["line_status"] = "通過" if ok else f"未過:{gate}"
            if ok:
                cap = params["theme_cap"]
                if state == STATE_FLAT and not grouped:
                    cap = max(1, cap // 2)
                passed.append((card, BETA_THEME if grouped else theme, cap))
            elif sid not in seen:
                stats[gate] += 1
            seen.add(sid)

    passed.sort(key=lambda p: (-p[0].get("strength_score", 0), _GRADE.get(p[0].get("inst_grade"), 9),
                               -p[0].get("vol_ratio", 0), p[0]["stock_id"]))
    picks, themes, subcats, picked = [], Counter(), Counter(), set()
    for card, group, cap in passed:
        if is_unclassified(card.get("subcat")):
            why = STATUS_UNCLASSIFIED
        elif card["stock_id"] in picked:
            why = STATUS_CAP_PREFIX + "duplicate"
        elif len(picks) >= params["total_cap"]:
            why = STATUS_CAP_PREFIX + "total"
        elif themes[group] >= cap:
            why = STATUS_CAP_PREFIX + "theme"
        elif subcats[card["subcat"]] >= params["subcat_cap"]:
            why = STATUS_CAP_PREFIX + "subcat"
        else:
            card["line_action"] = BUY
            themes[group] += 1
            subcats[card["subcat"]] += 1
            picked.add(card["stock_id"])
            picks.append(dict(card))
            continue
        card["line_status"] = why
    stats["passed"] = len({p[0]["stock_id"] for p in passed})
    stats["picked"] = len(picks)
    stats["cap_excluded"] = stats["passed"] - stats["picked"]
    return picks, stats
