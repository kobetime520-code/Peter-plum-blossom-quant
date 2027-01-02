"""factory/warehouse/status_source.py — 處置股與變更交易的官方狀態（X2b）

parse_status、roc_period 原在 tools/build_quarter_watchlist.py，逐字搬來，讓季度建表與每日雷達共用。
refresh_status 供雷達每日呼叫：抓四個開放資料來源，再查兩個交易所的處置公告頁，寫成 status.v1。

為什麼要再查公告頁：開放資料會漏掉「已公告、隔一個交易日才開始處置」的股票
（2026-12-31 晚上證交所漏 6541；2027-01-02 櫃買漏 6733），而 20:39 的戰報是給下一個交易日看的。

查不到就是未查核：任一來源失敗、格式不符或回空，該市場的股票仍列為未查核，不當成沒事。
這裡只取得資料，不改訊號。FinMind 0 次。
"""
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

from factory import config as C


def roc_period(text) -> tuple:
    """『115/12/21～115/12/28』或『1151224~1151231』→ (西元起, 西元迄)；解析不了回 (None, None)。"""
    days = re.findall(r"(\d{3})/?(\d{2})/?(\d{2})", str(text or ""))
    try:
        out = [date(int(y) + 1911, int(m), int(d)).isoformat() for y, m, d in days]
    except ValueError:
        return None, None
    return (out[0], out[1]) if len(out) == 2 else (None, None)


def parse_status(raw: dict, fetched_at: str, backup=()) -> dict:
    """四個官方來源 → status.v1。raw：{來源: 原始列 list 或 None}。

    None 或任一列格式不符 → error；0 筆 → unverified（回空不推定清白）。兩者都要人工補位（backup）才視為 ok。
    只收 4 碼個股。櫃買 cmode 四種旗標任一為 Ｙ 即列入；證交所 TWT85U 在名單上即為變更交易。"""
    spec = {"twse_punish": ("Code", "DispositionPeriod", "ReasonsOfDisposition", "disposition"),
            "tpex_disposal": ("SecuritiesCompanyCode", "DispositionPeriod", "DispositionReasons", "disposition"),
            "twse_change_trading": ("Code", None, None, "altered_trading"),
            "tpex_cmode": ("SecuritiesCompanyCode", None, None, "altered_trading")}
    cmode_flags = ("AlteredTrading", "PeriodicTrading", "ManagedStock", "SuspensionOfTrading")
    snap = {"schema": "status.v1", "fetched_at": fetched_at, "sources": {}, "items": [],
            "manual_backup": [dict(b) for b in backup]}
    for src, (key, period, reason, code) in spec.items():
        rows, items = raw.get(src), []
        need = (key,) + ((period,) if period else ()) + (cmode_flags if src == "tpex_cmode" else ())
        if not isinstance(rows, list) or any(not isinstance(r, dict) or any(k not in r for k in need) for r in rows):
            snap["sources"][src] = "error"
        else:
            snap["sources"][src] = "ok" if rows else "unverified"
            for r in rows:
                sid = str(r[key]).strip()
                if len(sid) != 4 or not sid.isdigit():
                    continue
                if src == "tpex_cmode" and not any(str(r[f]).strip() in ("Ｙ", "Y") for f in cmode_flags):
                    continue
                p = str(r[period]) if period else ""
                start, end = roc_period(p)
                items.append({"stock_id": sid, "code": code, "period": p, "period_from": start, "period_to": end,
                              "source": src, "raw_reason": str(r.get(reason) or "") if reason else ""})
        snap["items"] += items
        if snap["sources"][src] != "ok" and any(b.get("source") == src for b in backup):
            snap["sources"][src] = "ok"
    return snap


# 公告頁 → 對應的開放資料來源。公告頁失敗時，該來源改記 error（缺隔日生效的名單，不能證明沒事）
BULLETINS = {"twse_punish": ("處置起迄時間", "處置條件", "%Y%m%d"),
             "tpex_disposal": ("處置起訖時間", "處置原因", "%Y/%m/%d")}


def bulletin_items(src, doc):
    """公告頁 JSON → 處置 items；狀態、欄位、筆數或期間不對就回 None（視為沒查到）。"""
    period, reason, _ = BULLETINS[src]
    try:
        if str(doc["stat"]).lower() != "ok":
            return None
        table = doc["tables"][0] if src == "tpex_disposal" else doc
        at = {k: table["fields"].index(k) for k in ("證券代號", period, reason)}
        total = table.get("total")
        if total is not None and int(total) != len(table["data"]):
            return None                                  # 沒有拿到完整清單
        out = []
        for row in table["data"]:
            sid, p = str(row[at["證券代號"]]).strip(), str(row[at[period]]).strip()
            if not re.fullmatch(r"[0-9]{4,6}", sid):      # 5～6 碼要留：自選有 ETF（00923、00910）
                continue
            start, end = roc_period(p)
            if end is None:
                return None
            out.append({"stock_id": sid, "code": "disposition", "period": p, "period_from": start, "period_to": end,
                        "source": src, "raw_reason": str(row[at[reason]])})
        return out
    except (KeyError, IndexError, TypeError, ValueError, AttributeError):
        return None


def build_daily_status(raw, bulletins, fetched_at, today) -> dict:
    """開放資料＋公告頁 → 當日 status.v1。已結束的處置不列；已公告、尚未開始的照列。"""
    snap = parse_status(raw, fetched_at)
    for src in BULLETINS:
        items = bulletin_items(src, bulletins.get(src))
        if items is None:
            snap["sources"][src] = "error"
            continue
        seen = {(i["stock_id"], i["period_from"], i["period_to"]) for i in snap["items"] if i["source"] == src}
        snap["items"] += [i for i in items if (i["stock_id"], i["period_from"], i["period_to"]) not in seen]
    snap["items"] = [i for i in snap["items"] if not (i["period_to"] and i["period_to"] < today)]
    return snap


def _get_json(http, url, params):
    """最多試兩次；失敗回 None。"""
    for _ in range(2):
        try:
            res = http.get(url, params=params, timeout=C.QC_STATUS_TIMEOUT_SEC, headers={"User-Agent": "Mozilla/5.0"})
            res.raise_for_status()
            return json.loads(res.content.decode("utf-8-sig"))
        except (http.exceptions.RequestException, ValueError):
            continue
    return None


def fetch_daily_status(http, now) -> dict:
    """now：台灣時間。http：requests 模組（測試可換替身）。六個請求同時送，最久約兩次逾時。"""
    today = now.date()
    jobs = {("open", k): (u, None) for k, u in C.QC_STATUS_SOURCES.items()}
    for src, url in C.QC_STATUS_BULLETINS.items():
        fmt = BULLETINS[src][2]
        jobs["page", src] = (url, {"startDate": (today - timedelta(days=45)).strftime(fmt),
                                   "endDate": (today + timedelta(days=15)).strftime(fmt), "response": "json"})
    with ThreadPoolExecutor(len(jobs)) as ex:
        got = dict(zip(jobs, ex.map(lambda j: _get_json(http, *j), jobs.values())))
    return build_daily_status({k: v for (t, k), v in got.items() if t == "open"},
                              {k: v for (t, k), v in got.items() if t == "page"},
                              now.strftime("%Y-%m-%dT%H:%M:%S+08:00"), today.isoformat())


def refresh_status(http, now, read_path, write_path) -> dict:
    """抓當日狀態並寫檔。這次沒有查齊、而當天稍早已有查齊的快照 → 保留稍早那份。寫檔失敗不擋戰報。"""
    snap = fetch_daily_status(http, now)
    bad = sorted(k for k, v in snap["sources"].items() if v != "ok")
    if bad:
        print(f"  - ⚠️ 處置股查核未完成：{'、'.join(bad)}")
        try:
            with open(read_path, encoding="utf-8-sig") as f:
                old = json.load(f)
            if str(old["fetched_at"])[:10] == now.date().isoformat() and set(old["sources"]) == set(snap["sources"]) \
                    and all(v == "ok" for v in old["sources"].values()):
                print(f"  - 沿用今天 {str(old['fetched_at'])[11:16]} 已查齊的快照")
                return old
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass
    try:
        os.makedirs(os.path.dirname(write_path) or ".", exist_ok=True)
        tmp = write_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(snap, f, ensure_ascii=False, indent=1)
        os.replace(tmp, write_path)
    except OSError as e:
        print(f"  - ⚠️ 處置股快照寫檔失敗：{type(e).__name__}（本輪仍使用剛查到的結果）")
    return snap
