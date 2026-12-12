"""
aftersales/price_cache.py — V9.9 歷史訊號回測：日 OHLCV 價格快取（yfinance 一次批次，FinMind 0 次）

下載對象：replay_loader 主樣本內任何池出現過「買入加碼」的代碼（含被動卡娃、theme_watch，供 H6–H8 對照）
          ＋ 基準 ^TWII、0050.TW。
區間：主樣本首日前 40 個交易日（以 70 個日曆天近似）至今日。
上市櫃別：讀本機 finmind_info_cache.json（不呼叫 API）決定 .TW／.TWO 先試順序；
          第一輪抓不到者以另一後綴補抓一輪，仍失敗即列缺價（不補 0、不反覆重試）。
輸出：aftersales/.cache/prices.parquet（長表：date, stock_id, ticker, open, high, low, close, adj_close, volume）
      aftersales/.cache/prices_meta.json（下載時間、區間、缺價清單、耗時）
      `.cache/` 不進版控。

用法：
  python aftersales/price_cache.py --since 2026-07-07
"""
import argparse
import json
import os
import sys
import time
from datetime import date, datetime, timedelta

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

CACHE_DIR = os.path.join(_HERE, ".cache")
PRICES_FILE = os.path.join(CACHE_DIR, "prices.parquet")
META_FILE = os.path.join(CACHE_DIR, "prices_meta.json")
BENCHMARKS = {"^TWII": "^TWII", "0050": "0050.TW"}
LOOKBACK_CALENDAR_DAYS = 70   # ≈ 40 個交易日（含春節外的一般休市緩衝）


def load_listing_types(path=os.path.join(_ROOT, "finmind_info_cache.json")):
    """{stock_id: 'twse'|'tpex'|...}；檔案不存在或格式不符回 {}。"""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f).get("data") or []
        return {str(x.get("stock_id")): str(x.get("type") or "") for x in data if isinstance(x, dict)}
    except Exception:
        return {}


def suffix_order(stock_id, listing):
    t = listing.get(stock_id, "")
    return (".TWO", ".TW") if t == "tpex" else (".TW", ".TWO")


def _to_long(raw, ticker_to_sid):
    """yfinance 多檔下載（group_by='ticker'）→ 長表；整檔全 NaN 者不輸出。"""
    import pandas as pd
    frames = []
    for ticker, sid in ticker_to_sid.items():
        try:
            df = raw[ticker] if isinstance(raw.columns, pd.MultiIndex) else raw
        except KeyError:
            continue
        df = df.dropna(how="all")
        if df.empty or df["Close"].dropna().empty:
            continue
        out = pd.DataFrame({
            "date": pd.to_datetime(df.index).tz_localize(None).normalize(),
            "stock_id": sid, "ticker": ticker,
            "open": df["Open"].values, "high": df["High"].values, "low": df["Low"].values,
            "close": df["Close"].values,
            "adj_close": (df["Adj Close"] if "Adj Close" in df else df["Close"]).values,
            "volume": df["Volume"].values,
        })
        frames.append(out.dropna(subset=["close"]))
    return frames


def _download(tickers, start, end):
    import yfinance as yf
    if not tickers:
        return None
    return yf.download(tickers, start=start, end=end, group_by="ticker", auto_adjust=False,
                       actions=False, threads=True, progress=False)


def build_price_cache(stock_ids, since, today=None):
    import pandas as pd
    today = today or date.today()
    start = (datetime.strptime(since, "%Y-%m-%d").date() - timedelta(days=LOOKBACK_CALENDAR_DAYS)).isoformat()
    end = (today + timedelta(days=1)).isoformat()
    listing = load_listing_types()
    t0 = time.time()

    first = {f"{sid}{suffix_order(sid, listing)[0]}": sid for sid in stock_ids}
    first.update({tk: name for name, tk in BENCHMARKS.items()})
    frames = _to_long(_download(list(first), start, end), first)
    got = {f["stock_id"].iloc[0] for f in frames}

    retry = {f"{sid}{suffix_order(sid, listing)[1]}": sid for sid in stock_ids if sid not in got}
    if retry:
        frames += _to_long(_download(list(retry), start, end), retry)
        got = {f["stock_id"].iloc[0] for f in frames}

    elapsed = round(time.time() - t0, 1)
    prices = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
    missing = sorted(set(stock_ids) - got)
    missing_bench = sorted(set(BENCHMARKS) - got)
    os.makedirs(CACHE_DIR, exist_ok=True)
    prices.to_parquet(PRICES_FILE, index=False)
    meta = {
        "built_at": datetime.now().isoformat(timespec="seconds"),
        "since": since, "start": start, "end": end,
        "requested": len(stock_ids), "got": len(set(stock_ids) & got),
        "missing": missing, "missing_rate": round(len(missing) / len(stock_ids), 4) if stock_ids else 0.0,
        "missing_benchmarks": missing_bench, "rows": int(len(prices)),
        "retried_other_suffix": len(retry), "elapsed_sec": elapsed,
    }
    with open(META_FILE, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    return prices, meta


def load_prices():
    import pandas as pd
    return pd.read_parquet(PRICES_FILE)


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    from aftersales.replay_loader import load_replay, all_buy_stock_ids
    ap = argparse.ArgumentParser(description="V9.9 回測價格快取（yfinance 一批，FinMind 0 次）")
    ap.add_argument("--since", default="2026-07-07")
    a = ap.parse_args(argv)
    rows, _ = load_replay(since=a.since)
    ids = all_buy_stock_ids(rows)
    print(f"下載代碼 {len(ids)} 檔＋基準 {len(BENCHMARKS)} 檔 …")
    _, meta = build_price_cache(ids, a.since)
    print(json.dumps({k: v for k, v in meta.items() if k != "missing"}, ensure_ascii=False, indent=2))
    print(f"缺價代碼：{meta['missing']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
