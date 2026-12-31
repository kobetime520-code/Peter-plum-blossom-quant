"""factory/warehouse/price_snapshot.py — 季度建表的當日行情快照（同一基準日只整批下載一次）

重用條件（缺一不可，否則整批重抓）：
  1. 快照的基準日＝本次基準日，且現在就是基準日當天。
  2. 快照是當天 15:00 以後才開始下載的（盤中或剛收盤的量價可能還會變）。
  3. 資料檔與說明檔成對、逐檔摘要相符、代碼不重複、日期遞增且沒有晚於基準日。
缺漏或沒有基準日收盤的股票仍會補抓，每檔最多抓 MAX_TRIES 次；指數與 0050 每次都補抓。
補不到時保留原有資料與原本的日期，不改日期、不補值。
資料存成 .npz（不用 pickle）加一份 .json 說明；刪掉任一個就會整批重抓。

px.v2：代碼、筆數、逐檔摘要都存在 .npz 裡，切割只依 .npz。.json 供人查看，內容須與 .npz 內的說明一致。
px.v1 的代碼只寫在 .json，無法驗證價格屬於哪一檔，一律重抓。
"""
import hashlib
import io
import json
import os
from collections import Counter
from datetime import datetime

SCHEMA = "px.v2"
SETTLED_AT = "15:00"
MAX_TRIES = 2
COLUMNS = ["Open", "High", "Low", "Close", "Volume"]


def last_date(df) -> str:
    return str(df.index[-1])[:10]


def reusable_time(fetched_at, now, base_date) -> str:
    """可重用回空字串，否則回原因。"""
    if now.date().isoformat() != base_date:
        return "今天不是基準日"
    if fetched_at.date().isoformat() != base_date or fetched_at.strftime("%H:%M") < SETTLED_AT:
        return f"不是基準日 {SETTLED_AT} 以後下載的"
    if fetched_at > now:
        return "下載時間晚於現在"
    return ""


def _write(path, raw: bytes):
    tmp = path + ".tmp"
    try:
        with open(tmp, "wb") as f:
            f.write(raw)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def _digest(name, days, cols) -> str:
    """一檔的摘要：代碼、筆數、日期、五欄數值。代碼與價格對調就對不上。"""
    h = hashlib.sha256(f"{name}|{len(days)}|".encode("utf-8"))
    for v in [days] + cols:
        h.update(v.tobytes())
    return h.hexdigest()


def _no_repeat(pairs):
    doc = dict(pairs)
    if len(doc) != len(pairs):
        raise ValueError("說明檔有重複的欄位或代碼")
    return doc


def save(stem, px, meta):
    """先寫資料、後寫說明；中途中斷時雜湊對不上，下次就會重抓。"""
    import numpy as np
    names = sorted(px)
    days, cols = {}, {}
    for t in names:
        d = px[t]
        if list(d.columns) != COLUMNS or d.index.tz is not None or not d.index.is_monotonic_increasing \
                or not d.index.is_unique or any(d[c].dtype != "float64" for c in COLUMNS[:4]):
            raise ValueError(f"{t} 的欄位或日期格式與預期不同")
        days[t] = d.index.values.astype("datetime64[s]").astype("int64")
        cols[t] = [d[c].to_numpy().astype("float64") for c in COLUMNS]
    doc = dict(meta, schema=SCHEMA, last_dates=dict(Counter(last_date(px[t]) for t in names)),
               rows={t: len(px[t]) for t in names},
               float_volume=[t for t in names if px[t]["Volume"].dtype.kind == "f"])
    buf = io.BytesIO()
    np.savez_compressed(buf, names=np.array(names), counts=np.array([len(days[t]) for t in names], dtype="int64"),
                        digests=np.array([_digest(t, days[t], cols[t]) for t in names]),
                        meta=np.array(json.dumps(doc, ensure_ascii=False)),
                        days=np.concatenate([days[t] for t in names]),
                        **{c: np.concatenate([cols[t][i] for t in names]) for i, c in enumerate(COLUMNS)})
    raw = buf.getvalue()
    os.makedirs(os.path.dirname(stem), exist_ok=True)
    _write(stem + ".npz", raw)
    _write(stem + ".json", (json.dumps(dict(doc, data_sha256=hashlib.sha256(raw).hexdigest()), ensure_ascii=False)
                            + "\n").encode("utf-8"))


def load(stem, base_date, now):
    """回傳 (行情, 說明)；不能重用回 (None, 原因)。"""
    import numpy as np
    import pandas as pd
    if not os.path.isfile(stem + ".json") or not os.path.isfile(stem + ".npz"):
        return None, "沒有快照"
    try:
        with open(stem + ".json", encoding="utf-8") as f:
            meta = json.load(f, object_pairs_hook=_no_repeat)
        if meta["schema"] != SCHEMA or meta["base_date"] != base_date:
            return None, "版本或基準日不同"
        why = reusable_time(datetime.fromisoformat(meta["fetched_at"]), now, base_date)
        if why:
            return None, why
        with open(stem + ".npz", "rb") as f:
            raw = f.read()
        if hashlib.sha256(raw).hexdigest() != meta.pop("data_sha256"):
            return None, "雜湊不符"
        with np.load(io.BytesIO(raw), allow_pickle=False) as z:
            data = {k: z[k] for k in z.files}
        if json.loads(str(data["meta"])) != meta:
            return None, "說明檔與資料檔內容不一致"
        names, counts, digests = data["names"].tolist(), data["counts"].tolist(), data["digests"].tolist()
        if not names or names != sorted(set(names)) or len(counts) != len(names) or len(digests) != len(names) \
                or meta["rows"] != dict(zip(names, counts)):
            return None, "代碼重複、缺漏或與筆數對不上"
        if min(counts) < 1 or any(len(data[k]) != sum(counts) for k in ["days"] + COLUMNS):
            return None, "筆數不符"
        out, i = {}, 0
        for t, n, want in zip(names, counts, digests):
            days, cols = data["days"][i:i + n], [data[c][i:i + n] for c in COLUMNS]
            i += n
            if _digest(t, days, cols) != want:
                return None, f"{t} 的內容與代碼對不上"
            if (np.diff(days) <= 0).any():
                return None, f"{t} 的日期沒有遞增"
            out[t] = pd.DataFrame(dict(zip(COLUMNS, cols)),
                                  index=pd.DatetimeIndex(days.astype("datetime64[s]"), name="Date"))
            if t not in meta["float_volume"]:
                out[t]["Volume"] = out[t]["Volume"].astype("int64")
        if max(last_date(d) for d in out.values()) > base_date:
            return None, "含有晚於基準日的資料"
        return out, dict(meta, tries={t: int(n) for t, n in meta["tries"].items()})
    except Exception as e:                                   # 任何讀取問題都退回重抓，不中斷建表
        return None, f"讀不出來（{type(e).__name__}）"


def get_prices(src, tickers, base_date, stem, always=()):
    """回傳 (行情, 說明)。src 需有 now()、prices(清單)；src.price_limited 為真代表下載途中被限流。

    說明把四件事分開記，不用嘗試次數代表齊全：
      attempted    問過而且有得到明確結果的檔數（含「來源沒有這檔」）
      got / valid  手上有資料的檔數／其中有基準日收盤的檔數
      interrupted  這次該抓、因限流沒問到結果的代碼
    complete 只表示「沒有因限流而中斷」；為假時呼叫端不得拿來建表，稍後重跑只補抓中斷的部分。
    來源本來就沒有的股票不擋 complete，由 missing 列出，覆蓋率門檻由呼叫端判斷。"""
    started = src.now()
    px, meta = load(stem, base_date, started)
    reused = px is not None
    if reused:
        tries, fetched_at = meta["tries"], meta["fetched_at"]
        todo = [t for t in tickers if (t not in px or last_date(px[t]) != base_date)
                and (t in always or tries.get(t, 0) < MAX_TRIES)]
        print(f"  ♻️ 重用 {fetched_at[:16]} 的行情快照（{len(px)} 檔），補抓 {len(todo)} 檔")
    else:
        px, tries, todo = {}, {}, list(tickers)
        fetched_at = started.isoformat()
        print(f"  ⬇️ 整批下載行情（{meta}）")
    got = src.prices(todo) if todo else {}
    limited = bool(getattr(src, "price_limited", False)) if todo else False
    for t, d in got.items():
        if t not in px or last_date(d) >= last_date(px[t]):
            px[t] = d
    for t in todo:
        if t in got or not limited:
            tries[t] = tries.get(t, 0) + 1
    interrupted = [t for t in todo if t not in got] if limited else []
    info = {"base_date": base_date, "fetched_at": fetched_at, "tries": tries}
    ready = Counter(last_date(d) for d in px.values()).most_common(1)
    why = reusable_time(datetime.fromisoformat(fetched_at), started, base_date)
    if todo and not why and ready and ready[0][0] == base_date:
        try:
            save(stem, px, info)
        except Exception as e:
            print(f"  ⚠️ 行情快照沒有存成（{type(e).__name__}: {e}），本次照常使用，下次會重抓")
    have = {t: px[t] for t in tickers if t in px}
    how = dict(info, reused=reused, limited=limited, complete=not interrupted, interrupted=interrupted,
               wanted=len(tickers), attempted=sum(1 for t in tickers if tries.get(t, 0)), got=len(have),
               valid=sum(1 for d in have.values() if last_date(d) == base_date),
               missing=[t for t in tickers if t not in have])
    print(f"  📊 行情：要 {how['wanted']} 檔，問過 {how['attempted']} 檔，取得 {how['got']} 檔，"
          f"有 {base_date} 收盤 {how['valid']} 檔，因限流中斷 {len(interrupted)} 檔")
    return have, how
