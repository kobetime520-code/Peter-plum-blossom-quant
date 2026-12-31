"""factory/warehouse/calendar.py — 交易日曆（2027Q1 L3，right_tech_spec.md §3.1、§3.6）

自 premarket.py 抽出 load_holidays／prev_trading_day 的同口徑實作，並新增 trading_days_between 等。
premarket.py 本輪不改（C05 範圍限制）；兩邊口徑以 tests/test_l3_calendar.py 對照。

純函式。唯一 I/O 是 load_holidays*() 讀假日檔，路徑由呼叫端注入；其餘函式只吃 holidays 集合。
假日檔缺失 → 只排除週六日，並以 warnings 回報（§3.6：GitHub Actions 備援沒有 C:\\Moly\\holidays.txt）。
"""
import os
from datetime import datetime, timedelta

DEFAULT_HOLIDAY_FILE = r"C:\Moly\holidays.txt"
_FMT = "%Y-%m-%d"


def _parse(date_str):
    return datetime.strptime(date_str, _FMT)


def load_holidays(path=DEFAULT_HOLIDAY_FILE) -> set:
    """讀 holidays.txt（每行 yyyy-MM-dd，與 moly_start.ps1／premarket.load_holidays 同解析式）；檔案不存在回空集合。"""
    out = set()
    try:
        with open(path, encoding="utf-8-sig") as f:
            for line in f:
                tok = line.strip().split()
                if tok and len(tok[0]) == 10 and tok[0][4] == "-" and tok[0][7] == "-":
                    out.add(tok[0])
    except OSError:
        pass
    return out


def load_holidays_checked(path=DEFAULT_HOLIDAY_FILE):
    """回傳 (holidays, warnings)。檔案不存在或解析不到任何日期 → 空集合＋警告（改以週末為唯一休市日）。"""
    if not os.path.isfile(path):
        return set(), [f"假日檔缺失（{path}），僅排除週六日，國定假日未計入"]
    hol = load_holidays(path)
    if not hol:
        return hol, [f"假日檔無有效日期（{path}），僅排除週六日，國定假日未計入"]
    return hol, []


def year_coverage_warnings(holidays: set, dates) -> list:
    """假日檔完全沒有某年度任何資料、而該年度有日期要判斷 → 警告（跨年換檔漏補的防呆）。"""
    have = {h[:4] for h in holidays}
    warns = []
    for y in sorted({str(d)[:4] for d in dates}):
        if y not in have:
            warns.append(f"假日檔沒有 {y} 年任何休市日，該年度交易日判斷可能偏多")
    return warns


def is_trading_day(date_str: str, holidays: set) -> bool:
    return _parse(date_str).weekday() < 5 and date_str not in holidays


def prev_trading_day(date_str: str, holidays: set) -> str:
    """date 之前最近一個交易日（不含當日）；30 天內找不到回 ''（與 premarket 同）。"""
    d = _parse(date_str)
    for _ in range(30):
        d -= timedelta(days=1)
        s = d.strftime(_FMT)
        if is_trading_day(s, holidays):
            return s
    return ""


def next_trading_day(date_str: str, holidays: set) -> str:
    """date 之後最近一個交易日（不含當日）；30 天內找不到回 ''。"""
    d = _parse(date_str)
    for _ in range(30):
        d += timedelta(days=1)
        s = d.strftime(_FMT)
        if is_trading_day(s, holidays):
            return s
    return ""


def trading_days_between(start: str, end: str, holidays: set) -> int:
    """(start, end] 區間的交易日數：不含 start、含 end。start == end → 0；end < start → 負值（鏡像計算）。"""
    if start == end:
        return 0
    if end < start:
        return -trading_days_between(end, start, holidays)
    n = 0
    d = _parse(start)
    stop = _parse(end)
    while d < stop:
        d += timedelta(days=1)
        if is_trading_day(d.strftime(_FMT), holidays):
            n += 1
    return n


def shift_trading_days(date_str: str, n: int, holidays: set) -> str:
    """從 date 起往後（n>0）或往前（n<0）走 |n| 個交易日；date 本身不必是交易日。n==0 回原日期。
    供事件窗口「前 3、後 2 個交易日」使用。找不到（極端缺口）回 ''。"""
    if n == 0:
        return date_str
    step = next_trading_day if n > 0 else prev_trading_day
    cur = date_str
    for _ in range(abs(n)):
        cur = step(cur, holidays)
        if not cur:
            return ""
    return cur
