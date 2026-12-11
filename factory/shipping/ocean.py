"""factory/shipping/ocean.py — 記憶海真·僅追加合併＋猛虎 28 天窗口晉升判定

V9.8 factory/ 零行為重構（2026-12-11，V10 藍圖 02_Right §2.4）：函式本體自 radar.py（1dc2044）逐字搬入，
判斷條件一字未改；radar.py 以同名再匯出，既有 `radar.xxx` 呼叫與排程指令不變。
"""

from datetime import datetime, timedelta

from factory.config import TIGER_WINDOW_DAYS, TIGER_MIN_HITS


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
