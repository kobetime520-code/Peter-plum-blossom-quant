"""factory/qc/exclusion.py — B1 守門排除 X1–X4（2027Q1 L3，right_tech_spec.md §3.2、§9）

純函式、零 I/O。狀態快照（X2b）與人工清單（X2c）由呼叫端讀檔後以參數傳入。

  X1  停牌／量 0／資料落後（判準同 factory/qc/halt_guard.py）
  X2a 近 x2_lookback 個交易列連續零量 ≥ x2_zero_streak（減資停止買賣代理，6173 案）
  X2b status_codes 含 disposition／altered_trading／full_delivery（§9 公開 OpenAPI 快照）
  X2c manual_codes（Grace 人工核對）含該股代碼
  X3  有效交易列數 < min_listing_days（上市日代理；FinMind 無上市日欄位）
  X4  ETF／ETN（allow_etf=True 時略過，供避險與自選）

查核缺證不等於通過（§9.3「API 回空不推定清白；未完成核對不得視為合格」）：
  status_codes 或 manual_codes 傳 None＝該來源「沒有查到證據」→ 不排除，但記入 unverified，
  ExclusionResult.verified 為 False、passed 為 False。呼叫端要看 passed，不能只看 excluded。
"""
from dataclasses import dataclass

STATUS_EXCLUDE_CODES = frozenset({"disposition", "altered_trading", "full_delivery"})
_MODES = ("exclude", "flag")


@dataclass(frozen=True)
class ExclusionResult:
    excluded: bool            # mode="flag" 時恆為 False
    codes: tuple              # 命中的碼，如 ("X1", "X2a")；flag 模式照樣列出
    notes: tuple              # 人可讀說明
    unverified: tuple = ()    # 因缺證而未能查核的碼，如 ("X2b", "X2c")

    @property
    def verified(self) -> bool:
        return not self.unverified

    @property
    def passed(self) -> bool:
        """通過守門＝沒有任何命中碼（flag 模式也算）且全部查核項皆有證據。"""
        return not self.codes and self.verified


def _valid_rows(df_price):
    if df_price is None or len(df_price) == 0:
        return None
    try:
        d = df_price.dropna(subset=["Close", "Volume"])
    except (KeyError, TypeError):
        return None
    return d if len(d) else None


def zero_volume_streak(df_price, lookback: int = 60, min_streak: int = 3) -> int:
    """近 lookback 個交易列中，最長連續 Volume==0 天數（原始計數）。無資料回 0。

    簽名同規格 §3.2（位置與關鍵字皆可傳 min_streak，舊的 zero_volume_streak(df, 60) 呼叫不變）。
    分工：本函式只量測，低於門檻也回實際值；min_streak 僅為相容參數，**不影響回傳值**。
    「是否算 X2a」只在 classify_exclusion 以 x2_zero_streak 判斷一次，門檻不在此重複判定，
    故調整分類門檻不會改變原始計數。
    """
    d = _valid_rows(df_price)
    if d is None:
        return 0
    best = cur = 0
    for v in d["Volume"].tail(lookback).astype(float):
        if v == 0:
            cur += 1
            best = max(best, cur)
        else:
            cur = 0
    return best


def listing_trading_days(df_price_1y) -> int:
    """1 年資料的有效交易列數（Close 非空）。X3 代理。"""
    if df_price_1y is None or len(df_price_1y) == 0:
        return 0
    try:
        return int(df_price_1y["Close"].notna().sum())
    except (KeyError, TypeError):
        return 0


def is_etf_like(stock_id: str, industry_category: str) -> bool:
    """代碼非 4 碼純數字，或產業別含 ETF／ETN／受益憑證 → True（與 radar pure_stocks 同口徑，另補 ETN）。"""
    sid = str(stock_id or "")
    if not (len(sid) == 4 and sid.isdigit()):
        return True
    ind = str(industry_category or "")
    return any(k in ind for k in ("ETF", "ETN", "受益憑證"))


def _last_date_str(d):
    idx = d.index[-1]
    return idx.strftime("%Y-%m-%d") if hasattr(idx, "strftime") else str(idx)[:10]


def classify_exclusion(stock_id: str, df_price, *, latest_trade_date, industry_category: str,
                       status_codes, manual_codes, mode: str = "exclude",
                       allow_etf: bool = False, min_listing_days: int = 120,
                       x2_lookback: int = 60, x2_zero_streak: int = 3) -> ExclusionResult:
    """依序判 X1、X2a、X2b、X2c、X3、X4。

    status_codes：該股在狀態快照中的碼集合（set／可迭代），None＝快照不可用（→ X2b 缺證）。
    manual_codes：人工排除的股票代碼集合，None＝人工核對未完成（→ X2c 缺證）。
    mode="flag"：不排除，只回傳 codes 供 risk_flags。
    """
    if mode not in _MODES:
        raise ValueError(f"mode 須為 {_MODES}，收到 {mode!r}")
    sid = str(stock_id)
    codes, notes, unverified = [], [], []
    d = _valid_rows(df_price)

    # X1 停牌／量 0／資料落後
    if d is None:
        codes.append("X1")
        notes.append("X1 無股價資料")
    else:
        if float(d["Volume"].iloc[-1]) == 0:
            codes.append("X1")
            notes.append("X1 停牌／無成交（當日量 0）")
        else:
            last = _last_date_str(d)
            if latest_trade_date and last < str(latest_trade_date):
                codes.append("X1")
                notes.append(f"X1 股價停在 {last}，落後最新交易日 {latest_trade_date}")

    # X2a 連續零量
    streak = zero_volume_streak(df_price, x2_lookback)
    if streak >= x2_zero_streak:
        codes.append("X2a")
        notes.append(f"X2a 近 {x2_lookback} 交易列連續零量 {streak} 日")

    # X2b 處置／變更交易／全額交割
    if status_codes is None:
        unverified.append("X2b")
        notes.append("X2b 狀態快照不可用，未查核（不視為通過）")
    else:
        hit = sorted(set(status_codes) & STATUS_EXCLUDE_CODES)
        if hit:
            codes.append("X2b")
            notes.append("X2b 狀態：" + "、".join(hit))

    # X2c 人工核對
    if manual_codes is None:
        unverified.append("X2c")
        notes.append("X2c 人工核對未完成，未查核（不視為通過）")
    elif sid in set(map(str, manual_codes)):
        codes.append("X2c")
        notes.append("X2c 人工核對排除")

    # X3 上市天數
    n_days = listing_trading_days(df_price)
    if n_days < min_listing_days:
        codes.append("X3")
        notes.append(f"X3 有效交易列 {n_days} < {min_listing_days}")

    # X4 ETF／ETN
    if not allow_etf and is_etf_like(sid, industry_category):
        codes.append("X4")
        notes.append("X4 ETF／ETN")

    return ExclusionResult(excluded=(mode == "exclude" and bool(codes)),
                           codes=tuple(codes), notes=tuple(notes), unverified=tuple(unverified))
