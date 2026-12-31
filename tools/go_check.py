"""C08 離線 G3 卡數核對與換池檢查。不提供 L11 正式放行；通過不等於可以上線。

  python tools/go_check.py --report plum_blossom_data.json --summary dryrun_summary.json \\
         --watchlist watchlist/2027Q1.json --today 2026-12-31 [--own-expected 9] [--out 紀錄.json]

結束碼：0 通過｜1 不通過（含讀不到檔案）。只讀輸入檔；--out 另存檢查紀錄（輸入檔雜湊與原因），已存在就拒絕覆寫。
自選、避險的核准代碼取自同版 radar.py（V10_SELF_POOL、JIEFU_ETF_POOL）與凍結名單，不看待驗戰報；不符時 result.pool_diff 列出各池多、少、重複的代碼。
摘要須是產生這份戰報的那一次乾跑：摘要的 report_sha256 要等於戰報檔的 SHA-256。
正式流程目前沒有呼叫本檢查，接法待 JW 決定。
"""
import argparse
import math
import hashlib
import json
import os
import sys
import tempfile
from datetime import date, datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from factory import pool_keys as K                     # noqa: E402
from factory.line import quarter_pool as QP            # noqa: E402
from factory.line import report_integrity as integrity  # noqa: E402


# 正式 2027Q1 只收 JW 確認過的規則版（JW 12-27）；規則再改版時，這裡與核對端 k1_wire.py 要一起更新
RULE_VERSIONS = ("Q-1.1",)


def _iso(value):
    return date.fromisoformat(value).isoformat() == value


def _check_members(wl, today, count):
    """只接受同日 L4 結果。以生效轉出解釋短少，不能拿 remove 或待補紀錄抵數。"""
    if (wl["source"] != "current" or wl["fallback"] is not False
            or wl["overlap_checked"] is not True or wl["blocking"] != []
            or wl["transfer_pending"] != []):
        return "watchlist_blocked"
    start, end = wl["meta"]["effective_from"], wl["meta"]["effective_to"]
    if not all(map(_iso, (start, today, end))) or not start <= today <= end:
        return "outside_effective_dates"
    ids = {m["stock_id"] for m in wl["members"]}
    if len(ids) != 20 or len(wl["members"]) != 20:
        return "frozen_count"

    gone = set()
    for t in wl["transfers"]:
        if (t["recorded"] is not True or t["source"] not in ("changes", "caller")
                or t["type"] != QP.CHANGE_TRANSFER or t["approved_by"] not in ("Peter", "JW")
                or t["stock_id"] not in ids or not _iso(t["date"])
                or not start <= t["date"] <= today):
            return "invalid_transfer"
        if t["source"] == "changes":
            original = {k: v for k, v in t.items() if k not in ("source", "recorded")}
            if original not in wl["changes"] or original["trigger"] != "J1A":
                return "missing_transfer_record"
        gone.add(t["stock_id"])
    if not set(wl["overlap"]) <= gone:
        return "unrecorded_overlap"
    active = {m["stock_id"] for m in QP.active_members(wl, today)}
    if active != ids - gone or len(active) != count:
        return "active_count"
    return ""


def check_g3(summary, *, watchlist=None, today=None, own_expected=9):
    """無 L4 資料只驗首日 9/4/20。季中須傳入當日 load_watchlist 結果與 ISO 日期。
    own_expected：自選檔數，預設 9；季中有股票轉入自選時，由呼叫端傳入 JW 核准的檔數。"""
    try:
        counts = summary["pool_counts"]
        own, hedge, quarter = (counts[k] for k in (K.KEY_SELF, K.KEY_HEDGE, K.KEY_QUARTER))
        meta = summary.get("watchlist") or {}
        if meta.get("fallback") or summary.get("blocking") or meta.get("blocking"):
            reason = "summary_blocked"
        elif (any(type(n) is not int for n in (own, hedge, quarter))
              or own != own_expected or hedge != 4 or quarter not in (19, 20)):
            reason = "pool_counts"
        elif watchlist is None:
            reason = "" if quarter == 20 else "freeze_count"
        else:
            reason = _check_members(watchlist, today, quarter)
    except (KeyError, TypeError, ValueError, AttributeError):
        reason = "invalid_input"
    return {"pass": not reason, "reason": reason}


def _day(text):
    """戰報時間 → YYYY-MM-DD（2026/12/31 20:45 與 2026-12-31 20:45:00 都收）。"""
    return str(text or "")[:10].replace("/", "-")


def _summary_problems(summary, report, report_sha256):
    """摘要是不是這份戰報那一次成功執行的紀錄。缺欄、空值、型別不對都算不符（False 不能當結束碼 0）。
    摘要日期只跟戰報比；戰報日期是否等於檢查日由 report_date 判定，兩項都過才是三者一致。"""
    bad = []
    status, code, day, scheme = (summary.get(k) for k in ("status", "exit", "latest_trade_date", "pool_scheme"))
    if status != "Success":
        bad.append(f"summary_status:{status!r}")
    if type(code) is not int or code != 0:
        bad.append(f"summary_exit:{code!r}")
    if not isinstance(day, str) or not day or day != report.get("latest_trade_date"):
        bad.append(f"summary_date:{day!r}")
    if scheme != K.POOL_SCHEME:
        bad.append(f"summary_scheme:{scheme!r}")
    if not report_sha256 or summary.get("report_sha256") != report_sha256:
        bad.append("summary_report_sha256")
    if summary.get("dry_run") is not True or report.get("dry_run") is not True:
        bad.append("summary_dry_run")
    meta = summary.get("watchlist")
    if (not isinstance(meta, dict) or meta.get("status") != "frozen"
            or meta.get("fallback") is not False or meta.get("blocking", []) != []
            or summary.get("blocking", []) != []):
        bad.append("summary_watchlist")
    return bad


def _transferred(wl, today):
    """今天已生效、有紀錄的轉入自選代碼。"""
    return {t["stock_id"] for t in wl["transfers"] if t["recorded"] is True and t["date"] <= today}


def _pool_diff(cards, want):
    """一池的卡片與核准代碼逐檔比對，不看順序。回傳 {extra, missing, duplicate}，只留有內容的。"""
    got = [c["stock_id"] for c in cards]
    out = {"extra": set(got) - want, "missing": want - set(got), "duplicate": {s for s in got if got.count(s) > 1}}
    return {k: sorted(v, key=str) for k, v in out.items() if v}


def _identity_problems(pools, wl, today, effective, own_ids, hedge_ids, self_snapshot):
    """自選、避險、精選分池核對完整代碼集合。回傳 (原因, {池: 差異})。
    自選＝同版名單＋已生效的轉入；轉入的那一檔沒出現在自選池就不過，只有檔數相符不算。"""
    own, hedge, moved = set(own_ids), set(hedge_ids), _transferred(wl, today)
    if not own or not hedge or own & hedge or not all(isinstance(s, str) and s for s in own | hedge):
        return ["approved_list"], {}
    bad, diff = [], {}
    if self_snapshot is not None and own - moved != set(self_snapshot):      # 程式名單與凍結時核准的自選不同版
        bad.append("self_source")
        diff["self_source"] = _pool_diff([{"stock_id": s} for s in own - moved], set(self_snapshot))
    want = {K.KEY_SELF: ("self_ids", own | moved), K.KEY_HEDGE: ("hedge_ids", hedge)}
    if wl["members"]:
        members = QP.active_members(wl, today) if effective else wl["members"]
        want[K.KEY_QUARTER] = ("quarter_ids", {m["stock_id"] for m in members})
    for key, cards in pools.items():
        reason, ids = want.get(key, ("", {c["stock_id"] for c in cards}))
        d = _pool_diff(cards, ids)
        if d:
            diff[key] = d
        if "duplicate" in d:
            bad.append("duplicate_cards:" + key)
        if "extra" in d or "missing" in d:
            bad.append(reason)
    return bad, diff


def _side_problems(pools, doc, own, active, today):
    """候補、遷移觀察與凍結名單逐檔比對。多出的不通過；少的可能是抓不到股價，只列出供人工確認。"""
    noms = [n for n in doc.get("nominations") or [] if n.get("approved_by")][:10]
    want = {K.KEY_RESERVE: ("reserve_ids", {r["stock_id"] for r in doc["reserves"] + noms} - own - active),
            K.KEY_MIGRATION: ("migration_ids", {m["stock_id"] for m in doc["migration_watch"] if m["until"] >= today})}
    bad, diff = [], {}
    for key, (reason, ids) in want.items():
        d = _pool_diff(pools[key], ids)
        if d:
            diff[key] = d
        if "extra" in d:
            bad.append(reason)
    return bad, diff


def _signal_problems(report):
    """只供觀察的卡片不得帶正式訊號，與核對端 k1_proposal 同一規則。題材宇宙依所在區域判斷，不看卡片自述。
    候補、遷移觀察、題材輪動不得標 live；任何非 live 的卡片都須是靜候觀察。"""
    hold, bad = "靜候觀察", []
    if any(c.get("signal_mode") != "none" or c.get("action") != hold for t in report["theme_watch"].values() for c in t["stocks"]):
        bad.append("theme_signal")
    if any(c.get("signal_mode") == "live" for k in (K.KEY_RESERVE, K.KEY_MIGRATION, K.KEY_THEME_LINE) for c in report["pools"].get(k) or []) \
            or any(c.get("signal_mode") != "live" and c.get("action") != hold for v in report["pools"].values() for c in v):
        bad.append("watch_signal")
    return bad


def _content_problems(report, wl, today, effective):
    """戰報是不是今天、照這一份名單產生的：版本、日期、檔數。逐檔代碼見 _identity_problems。"""
    meta, pools = report["watchlist_meta"], report["pools"]
    want = {"content_hash": wl["content_hash"], "quarter": wl["quarter"],
            **{k: wl["meta"][k] for k in ("base_date", "rule_version", "frozen_at")}}
    bad = ["list_" + k for k, v in want.items() if not v or meta.get(k) != v]
    if not integrity.changes_match(meta.get("changes"), integrity.changes_through(wl["changes"], today)):
        bad.append("list_changes")
    if not today == _day(report.get("last_updated")) == report.get("latest_trade_date"):
        bad.append("report_date")
    members = QP.active_members(wl, today) if effective else wl["members"]
    ids = {m["stock_id"] for m in members}
    if meta.get("members_n") != 20 or meta.get("active_n") != len(ids):
        bad.append("list_count")
    if {c["stock_id"] for c in pools[K.KEY_QUARTER]} & {c["stock_id"] for c in pools[K.KEY_SELF]}:
        bad.append("self_overlap")
    return bad


def check_switch(report, summary, *, watchlist, today, own_expected=9, report_sha256=None,
                 own_ids=None, hedge_ids=None, self_snapshot=None, frozen=None, replay=False):
    """戰報算不算換池成功。回傳 {pass, reasons, effective}；reasons 空才通過，有代碼不符時另附 pool_diff。
    report_sha256：戰報檔原始位元組的雜湊，須與摘要記的相同；沒給就不通過。
    own_ids、hedge_ids：當日核准的自選與避險代碼，預設取自同版 radar.py。self_snapshot：凍結檔記的自選，有給就一併核對。
    空池須保留池鍵並輸出 []，少了鍵就是漏池。名單降級（缺檔、退回上季、待補轉出）的戰報照出，但不算換池成功。
    watchlist 須為同一天 load_watchlist 的結果；戰報的名單版本、日期與每一檔代碼都要跟它一致。
    effective＝今天是否已到名單生效日；生效前只接受基準日（含）之後的展示、完整 20 檔、沒有任何轉出。"""
    bad, diff = [], {}
    try:
        if own_ids is None or hedge_ids is None:
            import radar
            own_ids = radar.V10_SELF_POOL if own_ids is None else own_ids
            hedge_ids = radar.JIEFU_ETF_POOL if hedge_ids is None else hedge_ids
        if report.get("pool_scheme") is None:
            return {"pass": False, "reasons": ["old_format"], "effective": False}
        try:
            K.validate_pool_scheme(report)
        except ValueError:
            bad.append("scheme_invalid")
        if report.get("schema_version") != K.SCHEMA_VERSION:
            bad.append("schema_version")
        pools = report["pools"]
        bad += ["missing_pool:" + k for k in K.POOLS_IN_REPORT if k not in pools]
        if not all(isinstance(v, list) and all(isinstance(c, dict) and c.get("stock_id") for c in v) for v in pools.values()):
            bad.append("pool_cards")
        tw = report.get("theme_watch")
        if not isinstance(tw, dict) or not tw or not all(isinstance(t, dict) and t.get("stocks") for t in tw.values()):
            bad.append("theme_watch")
        elif "pool_cards" not in bad:
            bad += _signal_problems(report)
        meta = report.get("watchlist_meta") or {}
        if meta.get("status") != "frozen" or meta.get("fallback") is not False or meta.get("blocking") != []:
            bad.append("watchlist_degraded")
        counts = summary["pool_counts"]
        if any(type(counts.get(k)) is not int or counts[k] != len(pools[k])
               for k in K.POOLS_IN_REPORT if k in pools):
            bad.append("summary_mismatch")
        bad += _summary_problems(summary, report, report_sha256)

        if replay:
            bad.append("replay_only")                          # 歷史回放：其他項目照查，但永遠不算換池成功
        elif watchlist["meta"].get("rule_version") not in RULE_VERSIONS:
            bad.append("rule_version")
        start = watchlist["meta"].get("effective_from")
        effective = bool(start) and _iso(today) and today >= start
        if not effective and not (watchlist["meta"].get("base_date") or "9999") <= today:
            bad.append("before_base_date")
        if effective or not start:
            g3 = check_g3(summary, watchlist=watchlist, today=today, own_expected=own_expected)
        else:
            g3 = check_g3(summary, own_expected=own_expected)
            if watchlist["fallback"] is not False or watchlist["blocking"] or watchlist["transfers"] \
                    or len(watchlist["members"]) != 20:
                bad.append("watchlist_blocked")
        if not g3["pass"]:
            bad.append("g3:" + g3["reason"])
        if not any(b.startswith("missing_pool") for b in bad) and "pool_cards" not in bad:
            wrong, diff = _identity_problems(pools, watchlist, today, effective, own_ids, hedge_ids, self_snapshot)
            bad += wrong
            if watchlist["members"]:
                bad += _content_problems(report, watchlist, today, effective)
                if frozen is not None:
                    active = {m["stock_id"] for m in (QP.active_members(watchlist, today) if effective else watchlist["members"])}
                    more, side = _side_problems(pools, frozen, set(own_ids) | _transferred(watchlist, today), active, today)
                    bad += more
                    diff.update({k: v for k, v in side.items() if k not in diff})
        if not bad:
            priority = sorted(K.POOL_LAYERS, key=K.POOL_PRIORITY.get)
            errors = integrity.primary_errors(report, priority)
            if errors:
                return {"pass": False, "reasons": ["primary_pool"], "primary_diff": errors, "effective": effective}
    except (KeyError, TypeError, ValueError, AttributeError):
        return {"pass": False, "reasons": bad + ["invalid_input"], "effective": False}
    return dict({"pass": not bad, "reasons": bad, "effective": effective}, **({"pool_diff": diff} if diff else {}))


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate JSON key")
    return result


def _finite(text):
    number = float(text)
    if not math.isfinite(number):
        raise ValueError("nonfinite JSON number")
    return number


def main(argv=None, self_ids=None, hedge_ids=None) -> int:
    ap = argparse.ArgumentParser(description="換池檢查（只讀，不交付）")
    for name in ("--report", "--summary", "--watchlist", "--today"):
        ap.add_argument(name, required=True)
    ap.add_argument("--own-expected", type=int, default=9, help="自選檔數；季中有轉入時填 JW 核准的檔數")
    ap.add_argument("--out", help="檢查紀錄存檔位置")
    ap.add_argument("--replay", action="store_true", help="隔離區歷史回放：不看規則版本，結果一律不通過")
    a = ap.parse_args(argv)
    if a.out and os.path.exists(a.out):
        ap.error(f"{a.out} 已存在，不覆寫")
    if self_ids is None or hedge_ids is None:
        import radar
        self_ids = radar.V10_SELF_POOL if self_ids is None else self_ids
        hedge_ids = radar.JIEFU_ETF_POOL if hedge_ids is None else hedge_ids
    rec = {"checked_at": datetime.now().astimezone().isoformat(timespec="seconds"), "today": a.today,
           "own_expected": a.own_expected, "approved": {"self": list(self_ids), "hedge": list(hedge_ids)}, "inputs": {}}
    docs = {}
    try:
        for name in ("report", "summary", "watchlist"):
            with open(getattr(a, name), "rb") as f:
                raw = f.read()
            rec["inputs"][name] = {"file": os.path.basename(getattr(a, name)), "sha256": hashlib.sha256(raw).hexdigest()}
            docs[name] = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique,
                                    parse_float=_finite, parse_constant=_finite)
        with tempfile.TemporaryDirectory() as tmp:             # 只認上面讀進來、已記下雜湊的那一份，中途換檔不影響
            copy = os.path.join(tmp, os.path.basename(a.watchlist))
            with open(copy, "wb") as f:
                f.write(raw)
            wl = QP.load_watchlist(copy, None, a.today, self_ids=set(self_ids))
        rec["approved"]["self_at_freeze"] = docs["watchlist"].get("self_snapshot")
        rec["approved"]["self"] = sorted(set(self_ids) | _transferred(wl, a.today))
        rec["result"] = check_switch(docs["report"], docs["summary"], watchlist=wl, today=a.today,
                                     own_expected=a.own_expected, report_sha256=rec["inputs"]["report"]["sha256"],
                                     own_ids=self_ids, hedge_ids=hedge_ids, self_snapshot=docs["watchlist"].get("self_snapshot"), frozen=docs["watchlist"], replay=a.replay)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError, OverflowError) as e:
        rec["result"] = {"pass": False, "reasons": [f"unreadable:{type(e).__name__}"], "effective": False}
    text = json.dumps(rec, ensure_ascii=False, indent=1)
    if a.out:
        with open(a.out, "x", encoding="utf-8", newline="\n") as f:
            f.write(text + "\n")
    print(text)
    return 0 if rec["result"]["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
