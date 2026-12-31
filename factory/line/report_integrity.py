"""2027Q1 換池與 K1 共用的唯讀核對。僅用標準庫，優先序與異動來自核對端。"""
import json


def primary_errors(report, priority):
    """依可信優先序重建每檔的主身分，同時查所有副卡。不可依賴輸出順序或戰報 pool_meta。"""
    sources = dict(report["pools"])
    themes = report.get("theme_watch")
    if not isinstance(themes, dict) or not themes:
        return ["theme_watch"]
    groups = [t.get("stocks") if isinstance(t, dict) else None for t in themes.values()]
    if not all(isinstance(g, list) and g for g in groups):
        return ["theme_watch.stocks"]
    sources["theme_watch"] = [card for group in groups for card in group]
    best = {}
    for key in priority:
        cards = sources.get(key)
        if not isinstance(cards, list):
            return [f"{key}:cards"]
        for card in cards:
            sid = card.get("stock_id") if isinstance(card, dict) else None
            if not isinstance(sid, str) or not sid.strip():
                return [f"{key}:stock_id"]
            best.setdefault(sid, key)
    errors = []
    for key in priority:
        for card in sources[key]:
            sid = card["stock_id"]
            if card.get("primary_pool") != best[sid]:
                errors.append(f"{key}/{sid}: {card.get('primary_pool')!r} -> {best[sid]}")
    return errors


def changes_through(changes, today):
    """與戰報相同，取截至核對日的公開欄位，保留原順序及 null。"""
    fields = ("date", "type", "stock_id", "trigger", "replaced_by")
    return [{key: c.get(key) for key in fields} for c in changes if c["date"] <= today]


def changes_match(actual, expected):
    """比對完整清單，包含欄位型別與筆數。相同的轉出不能重複計入。"""
    if not isinstance(actual, list) or not isinstance(expected, list):
        return False
    if json.dumps(actual, sort_keys=True) != json.dumps(expected, sort_keys=True):
        return False
    moved = [c["stock_id"] for c in expected if c["type"] == "transfer_to_self"]
    return len(moved) == len(set(moved))
