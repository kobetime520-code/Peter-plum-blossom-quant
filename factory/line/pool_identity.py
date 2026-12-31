"""factory/line/pool_identity.py — 跨池主身分、pool_meta、legacy_pool（2027Q1 L1）

規格：docs/2027Q1_impl/right_tech_spec.md §1.2、§2.2。
assign_primary_pool 為 V9.8 radar._assign_primary_pool 的參數化版本：判斷規則一字未改，
只把 POOL_LAYERS／POOL_PRIORITY／THEME_WATCH_POOL_KEY 三個全域名稱改為參數。
純函式、零 I/O、零 API。
"""
from factory.pool_keys import LEGACY_KEY_OCEAN


def assign_primary_pool(pools: dict, theme_watch: dict, pool_layers: dict, pool_priority: dict,
                        universe_key: str = "theme_watch") -> dict:
    """
    掃描 pools 各池與 theme_watch 全部卡片，每個代碼取 pool_priority 最小（優先）者為主身分；
    同優先序依 pool_layers 宣告順序。priority 為 None（tag 層）者不競逐，但其卡片同樣寫入結果。
    每張卡片（含非主身分卡）就地寫入 card["primary_pool"]＝主身分池鍵；
    只出現在 tag 層的代碼主身分為 None。重複呼叫結果相同（冪等）。

    pools 內出現 pool_layers 未定義的池鍵 → ValueError（新增魚池須先補分層）。
    回傳 {stock_id: 主身分池鍵或 None}。
    """
    order = list(pool_layers)
    sources = []   # (池鍵, 卡片清單)
    for pool_key, cards in (pools or {}).items():
        if pool_key not in pool_layers:
            raise ValueError(f"池鍵未設定分層（POOL_LAYERS）：{pool_key}")
        sources.append((pool_key, cards or []))
    for theme in (theme_watch or {}).values():
        sources.append((universe_key, (theme or {}).get("stocks", [])))

    best = {}   # sid -> (priority, 宣告序, 池鍵)
    for pool_key, cards in sources:
        pri = pool_priority[pool_key]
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


def build_pool_meta(pool_layers: dict, pool_priority: dict, display_names: dict,
                    caps: dict = None, signal_modes: dict = None, legacy_from: dict = None) -> dict:
    """戰報頂層 pool_meta：{池鍵: {layer, display_name, priority[, cap, signal_mode, legacy_from]}}。
    只傳前三個參數時輸出與 V9.8 _build_pool_meta 相同（三欄）；2027Q1 另帶 cap／signal_mode／legacy_from。"""
    meta = {}
    for k, layer in pool_layers.items():
        m = {"layer": layer,
             "display_name": display_names.get(k, k),
             "priority": pool_priority[k]}
        if caps is not None:
            m["cap"] = caps.get(k)
        if signal_modes is not None:
            m["signal_mode"] = signal_modes.get(k, "none")
        if legacy_from is not None:
            m["legacy_from"] = [old for old, news in legacy_from.items() if k in news]
        meta[k] = m
    return meta


def legacy_pool_of(stock_id: str, legacy_membership: dict, legacy_priority: dict,
                   in_momentum: bool = False, momentum_key: str = LEGACY_KEY_OCEAN) -> str:
    """
    回傳該代碼在 V9.8 的主身分舊池鍵（依 legacy_priority 取最優先者；同序依 legacy_priority 宣告順序）。
    不在任何固定舊名單但當日在動能池 → momentum_key（🌊 汪洋大魚）；皆無 → ""（新進）。
    priority 為 None（猛虎 tag）的池不競逐。
    """
    order = list(legacy_priority)
    best = None
    for key, sids in legacy_membership.items():
        pri = legacy_priority.get(key)
        if pri is None or stock_id not in sids:
            continue
        rank = (pri, order.index(key) if key in order else len(order))
        if best is None or rank < best[0]:
            best = (rank, key)
    if best:
        return best[1]
    return momentum_key if in_momentum else ""
