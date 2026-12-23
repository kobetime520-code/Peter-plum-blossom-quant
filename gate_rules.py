"""gate_rules.py — 受控交付端的決定、撤銷、結清與更正規則 G1-lab43（隔離版，未核准合入）

合成交付端與日後的正式橋接共用這一份規則；儲存、鎖、目的端動作與故障點由各自的交付端提供。
本檔不碰檔案、不碰 Git、不傳輸，也不採信候選自報的任何欄位。呼叫端必須在同一把獨占鎖內依序使用。

規則（D41-1、D41-2；43 號 B2）
  ① 一筆請求只有一個決定。決定與撤銷共用遞增編序 seq，先後只看編序。
  ② 撤銷編序在決定之前：拒絕。在決定之後：決定照舊有效，不改成拒絕、不要求新票重送，只能另立更正。
  ③「已決定」與「已完成」分開。目的端歷史已有該提交，就依歷史補記原收據；沒有就維持未決。
  ④ 未推進的既有決定，只能由核准人指名結清原請求一次。結清重驗的是「能不能照原決定履行」，不是重審當初的核准。
  ⑤ 目的端分歧、證據不足或查不到：保留未決並回報，不報完成。確定無法履行時，由核准人另簽更正結案，原決定不改。
  ⑥ 耗時查核（Git、讀檔、驗章）之後，在決定點重新取時間、重讀核准文件，再核一次全部條件。
  ⑦ 全停（halt）擋下所有新決定與結清推進，包含指名補送；解除須另簽 resume。
"""
import hashlib
import json
from datetime import datetime

GATE_VERSION = "G1-lab43"
ROLE = {"calendar": "policy", "policy": "policy", "content": "checker", "takeover": "approver", "release": "approver", "revocation": "approver",
        "activation": "approver", "settlement": "approver", "correction": "approver", "halt": "approver", "resume": "approver"}
ACTION = {"content": "deliver", "takeover": "takeover", "release": "release"}
CONTROL = ("revocation", "halt", "resume")


class Evidence(Exception):
    """查核資料拿不到。不是拒絕，也不是通過。"""


# ── 基本 ───────────────────────────────────────────────────────────────
def digest(x):
    return hashlib.sha256(json.dumps(x, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()).hexdigest()


def signed(d, keys, environment):
    try:
        k = keys[d["key"]]; n = int(k["n"], 16); size = (n.bit_length() + 7) // 8
        body = json.dumps({x: v for x, v in d.items() if x != "signature"}, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()
        t = bytes.fromhex("3031300d060960864801650304020105000420") + hashlib.sha256(body).digest()
        want = int.from_bytes(b"\0\1" + b"\xff" * (size - len(t) - 3) + b"\0" + t, "big")
        return d["environment"] == environment and k["role"] == ROLE[d["kind"]] and pow(int(d["signature"], 16), k["e"], n) == want
    except (KeyError, ValueError, TypeError, AttributeError):
        return False


def in_window(d, now):
    return datetime.fromisoformat(d["not_before"]) <= now < datetime.fromisoformat(d["not_after"])


def binding_of(r):
    """由請求重算識別內容。與候選端 delivery_port.binding_of 各寫一份，兩邊必須算出同一個編號。"""
    d = r["doc"]
    return dict(entry=r["entry"], kind=d.get("kind"), action=d.get("action"), version=d.get("version"), run_date=d.get("run_date"), not_before=d.get("not_before"), not_after=d.get("not_after"),
                dest=d.get("dest"), content=digest(d.get("files")), parent=r["base"], baseline=d.get("base"), commit=r["sha"], ticket=d.get("id"), ticket_sha256=digest(d))


def new_state(name, tip):
    return dict(name=name, tip=tip, history=[tip], accepted=0, seq=0, epoch=0, fence=True, used=[], receipts={}, revocations=[], halts=[], corrections=[], orders=[])


def tick(s):
    s["seq"] += 1
    return s["seq"]


# ── 撤銷與全停 ─────────────────────────────────────────────────────────
def register(s, d, source, mono=None):
    """撤銷、全停、解除全停取得編序即生效；同一份只編一次。回傳登記列。"""
    if d["kind"] != "revocation":
        old = next((r for r in s["halts"] if r["doc"] == d["id"]), None)
        if old:
            return old
        s["halts"].append(dict(doc=d["id"], kind=d["kind"], refers=d.get("refers"), seq=tick(s), source=source, mono=mono))
        return s["halts"][-1]
    old = next((r for r in s["revocations"] if r["doc"] == d["id"]), None)
    if old:
        return old
    seq = tick(s)
    late = [i for i, r in s["receipts"].items() if set(d["ids"]) & grounds(r["decision"])]
    s["revocations"].append(dict(doc=d["id"], ids=list(d["ids"]), seq=seq, source=source, mono=mono, too_late_for=late))
    return s["revocations"][-1]


def absorb(s, docs, keys, environment, source, mono=None):
    """把匣內已簽章、尚未編序的撤銷與全停文件全部編序。"""
    return [register(s, d, source, mono) for d in docs if isinstance(d, dict) and d.get("kind") in CONTROL and signed(d, keys, environment)]


def halted(s):
    """最近一次全停是否還沒解除。解除必須指名那一份全停。"""
    stops = [h for h in s["halts"] if h["kind"] == "halt"]
    lifted = {h["refers"] for h in s["halts"] if h["kind"] == "resume"}
    return any(h["doc"] not in lifted for h in stops)


def revoked_ids(s, before=None):
    return {i for x in s["revocations"] if before is None or x["seq"] < before for i in x["ids"]}


def grounds(dec):
    """這個決定所依據的核准文件。"""
    return {x for x in (dec["ticket"], dec.get("policy"), dec.get("activation")) if x}


# ── 收據狀態 ───────────────────────────────────────────────────────────
def is_open(r):
    """已決定、目的端未確認、也沒有更正結案。"""
    return r["state"] == "decided" and "correction" not in r


def contradictions(s):
    """帳面與目的端歷史互相矛盾之處。有任何一項就不得再決定或結清。"""
    h, out = s["history"], []
    if not isinstance(h, list) or not h or s["tip"] != h[-1]:
        out.append("tip")
    if len(set(h or [])) != len(h or []):
        out.append("history-duplicate")
    done = [r["decision"]["sha"] for r in s["receipts"].values() if r["state"] == "completed"]
    if any(x not in (h or []) for x in done):
        out.append("completed-not-in-history")
    if len(set(done)) != len(done):
        out.append("commit-completed-twice")
    if any(r["decision"]["ticket"] not in s["used"] for r in s["receipts"].values()):
        out.append("ticket-not-marked")
    if any(revoked_ids(s, r["decision"]["seq"]) & grounds(r["decision"]) for r in s["receipts"].values()):
        out.append("decided-after-revocation")
    for r in s["receipts"].values():                         # 已更正結案的提交又出現在歷史，且沒有另一筆完成的決定可以解釋
        if "correction" in r and r["decision"]["sha"] in (h or []) and r["decision"]["sha"] not in done:
            out.append("corrected-but-in-history")
    return out


def reconcile(s):
    """先對帳：目的端歷史已有的提交，補記原收據完成。只補記，不推進、不改決定。回傳仍未結的編號。"""
    if s["tip"] is not None:
        for r in s["receipts"].values():
            if is_open(r) and r["decision"]["sha"] in s["history"]:
                r.update(state="completed", completed_seq=tick(s), completed_by="目的端歷史")
    return [i for i, r in s["receipts"].items() if is_open(r)]


def status(s, rid):
    """純讀取：不開場次、不補記。"""
    r = s["receipts"].get(rid)
    if r:
        sha = r["decision"]["sha"]; inside = sha in s["history"]
        if r["state"] == "completed":
            return dict(state="accepted" if inside else "conflict", why=None if inside else "completed-not-in-history", sha=sha)
        return dict(state="corrected" if "correction" in r else "decided", why=r.get("correction", {}).get("why"), sha=sha)
    row = next((x for x in reversed(s.get("requests", [])) if x["id"] == rid), None)
    return dict(state="refused" if row and row["final"] else "absent", why=row and row["why"], sha=None)


def open_session(s, ids):
    """作廢舊場次並對帳。先前進場次，再查全部未結；有未決或矛盾就只回報，不放行。"""
    s["epoch"] += 1
    if s["tip"] is None:
        return dict(unavailable="history", epoch=s["epoch"], requests={i: status(s, i) for i in ids})
    left, bad = reconcile(s), contradictions(s)
    out = dict(tip=s["tip"], history=list(s["history"]), epoch=s["epoch"], requests={i: status(s, i) for i in ids})
    if bad:
        out["unavailable"] = "contradiction:" + ",".join(bad)
    elif left:
        out["unavailable"] = "unsettled"
    return out


# ── 決定 ───────────────────────────────────────────────────────────────
def why_not(r, s, docs, now, facts, keys, environment):
    """回傳第一個不成立的條件；全部成立回 None。facts(提交, 父項) 回 (父項清單, {路徑: (模式, blob, 動作)})，拿不到就拋 Evidence。"""
    d, tip = r["doc"], s["tip"]
    if not isinstance(d, dict) or d.get("kind") not in ACTION or not signed(d, keys, environment): return "signature"
    if r["sha"] in s["history"]: return "duplicate-commit"
    good = [x for x in docs if isinstance(x, dict) and signed(x, keys, environment)]; revoked = revoked_ids(s)
    if d["id"] in revoked: return "revoked"
    if d["id"] in s["used"]: return "ticket-used"
    if d["action"] != ACTION[d["kind"]]: return "action"
    if d["entry"] != r["entry"]: return "entry"
    if d["dest"] != s["name"]: return "destination"
    if d["run_date"] != now.date().isoformat(): return "date"
    if not in_window(d, now): return "window"
    if halted(s): return "halted"
    if d["kind"] != "release":
        row = {day: v for x in good if x["kind"] == "calendar" for day, v in x["days"].items()}.get(d["run_date"])
        if row != dict(version=d["version"], mode=d["purpose"]): return "calendar"
    if d["kind"] == "content":                           # 核准的範圍在同一步再查一次
        p = next((x for x in good if x["kind"] == "policy" and x["id"] == d["policy"]), None)
        if p is None: return "policy:missing"
        if p["id"] in revoked: return "policy:revoked"
        if [p[k] for k in ("entry", "dest", "version", "run_date")] != [d[k] for k in ("entry", "dest", "version", "run_date")] or not in_window(p, now) or not set(d["files"]) <= set(p["paths"]): return "policy:scope"
    # D41-1：啟用核准只管「候選可否自行交付」；指名補送由核准人逐筆簽提交編號
    if d["kind"] != "release" and not active(s, good, now): return "activation"
    if r["base"] != tip or d["base"] != tip: return "not-fast-forward"
    return mismatch(r["sha"], tip, d, facts)


def active(s, good, now):
    revoked = revoked_ids(s)
    return next((x["id"] for x in good if x["kind"] == "activation" and x["id"] not in revoked and x["dest"] == s["name"] and in_window(x, now)), None)


def mismatch(sha, parent, d, facts):
    """提交物件是否正是核准的那一份：單一父項、完整差異、模式、blob、提交編號。"""
    parents, rows = facts(sha, parent)
    if parents != [parent]: return "parents"
    if rows != {p: ("100644", v["blob"], v["op"]) for p, v in d["files"].items()}: return "content"
    if sha != (d["commit"]["oid"] if d["kind"] == "content" else d["sha"]): return "sha"
    return None


def precheck(s, q, docs, now, facts, keys, environment):
    """決定前的完整查核（含耗時的 Git）。回 (原因, 是否終局)；None＝可進入決定點。重播由呼叫端先用 replay() 處理。"""
    b = binding_of(q["req"])
    if q.get("binding") != b or q.get("id") != "rq-" + digest(b)[:40]: return "identity", True
    if s["fence"] and q.get("epoch") != s["epoch"]: return "stale-session", True
    if s["tip"] is None: return "evidence:history", False
    left = reconcile(s)                                  # 先依歷史補記，再看有沒有矛盾或未決
    if contradictions(s): return "contradiction", True
    if left: return "unsettled", True
    try:
        return why_not(q["req"], s, docs, now, facts, keys, environment), True
    except Evidence as e:                                # 查不到不是拒絕：本次沒收，可重試
        return "evidence:" + str(e), False


def replay(s, q):
    """同一編號、同一內容而且已完成：回原收據，不再決定一次。"""
    b = binding_of(q["req"]); r = s["receipts"].get(q.get("id"))
    return r["decision"] if r and r["state"] == "completed" and q.get("binding") == b and q["id"] == "rq-" + digest(b)[:40] and r["decision"]["sha"] in s["history"] else None


def decide(s, q, docs, checked_at, now, facts, keys, environment, mono=None):
    """決定點。docs 與 now 必須是耗時查核之後重新取得的。成立才寫入唯一收據（state＝decided）；呼叫端須先落盤再動目的端。"""
    absorb(s, docs, keys, environment, "決定點掃描", mono)          # 決定前已送到的撤銷先取得編序
    if now < checked_at: return "clock", None
    if s["fence"] and q.get("epoch") != s["epoch"]: return "stale-session", None
    if any(is_open(r) for r in s["receipts"].values()): return "unsettled", None
    try:
        why = why_not(q["req"], s, docs, now, facts, keys, environment)
    except Evidence as e:
        why = "evidence:" + str(e)
    if why: return why, None
    d = q["req"]["doc"]; good = [x for x in docs if isinstance(x, dict) and signed(x, keys, environment)]
    s["used"].append(d["id"])
    dec = dict(id=q["id"], seq=tick(s), sha=q["req"]["sha"], parent=s["tip"], entry=q["req"]["entry"], kind=d["kind"], ticket=d["id"], policy=d.get("policy"), activation=None if d["kind"] == "release" else active(s, good, now),
               ticket_sha256=digest(d), epoch=q.get("epoch"), checked_at=checked_at.isoformat(), at=now.isoformat(), mono=mono)
    s["receipts"][q["id"]] = dict(state="decided", decision=dec, doc=d)          # 連同核准文件一起保存：結清時不必再回頭找
    return None, dec


def applied(s, rid):
    """目的端已推進到這個決定的提交。只有目的端回報成功（或自行推進）後才呼叫。"""
    x = s["receipts"][rid]["decision"]
    assert s["tip"] == x["parent"] and x["sha"] not in s["history"], "目的端位置與決定不符"
    s["tip"] = x["sha"]; s["history"].append(x["sha"]); s["accepted"] += 1


def complete(s, rid, by):
    r = s["receipts"][rid]
    assert is_open(r) and r["decision"]["sha"] in s["history"], "目的端還沒有這個提交"
    r.update(state="completed", completed_seq=tick(s), completed_by=by)


# ── 結清與更正 ─────────────────────────────────────────────────────────
def order_why(s, order, kind, rid, now, keys, environment):
    """核准人對單一未決請求的處置單：指名請求與提交，一單只處置一筆。"""
    r = s["receipts"][rid]["decision"]
    if not isinstance(order, dict) or order.get("kind") != kind or not signed(order, keys, environment): return "signature"
    if order["id"] in revoked_ids(s): return "revoked"
    if order.get("dest") != s["name"]: return "destination"
    if order.get("request") != rid or order.get("sha") != r["sha"]: return "request"
    if not in_window(order, now): return "window"
    used = next((o for o in s["orders"] if o["doc"] == order["id"]), None)
    if used and used["request"] != rid: return "used"
    return None


def fulfil_why(s, rid, facts, keys, environment):
    """能不能照原決定履行。不看決定之後才到的撤銷，也不看核准是否已過期：那些在決定當下已經成立。"""
    dec, d = s["receipts"][rid]["decision"], s["receipts"][rid].get("doc")
    if revoked_ids(s, dec["seq"]) & grounds(dec): return "decided-after-revocation"
    if not isinstance(d, dict) or digest(d) != dec["ticket_sha256"] or not signed(d, keys, environment): return "ticket-damaged"
    if s["tip"] != dec["parent"]: return "diverged"
    try:
        return mismatch(dec["sha"], dec["parent"], d, facts)
    except Evidence as e:
        return "evidence:" + str(e)


def settle_ready(s, rid, order, clock, facts, keys, environment):
    """結清一筆未決。clock() 在耗時查核之後才取時間。回 (結果, 原因)：
      completed  目的端歷史已有，已補記原收據（不需處置單，也不會再推進）
      apply      可照原決定推進一次；呼叫端依序：落盤 → applied() → complete(…, "結清") → 落盤
      held       維持未決並告警；原決定不變"""
    if rid not in s["receipts"]: return "held", "unknown-request"
    if s["tip"] is None: return "held", "history-unknown"
    reconcile(s); r = s["receipts"][rid]
    bad = contradictions(s)                              # 先看矛盾：帳上寫完成、歷史卻沒有，不能回報完成
    if bad: return "held", "contradiction:" + ",".join(bad)
    if r["state"] == "completed": return "completed", r["completed_by"]
    if "correction" in r: return "held", "corrected"
    broken = fulfil_why(s, rid, facts, keys, environment); now = clock()
    why = order_why(s, order, "settlement", rid, now, keys, environment)
    if why: return "held", "order:" + why
    if halted(s): return "held", "halted"
    if broken: return "held", broken
    if not any(o["doc"] == order["id"] for o in s["orders"]):
        s["orders"].append(dict(doc=order["id"], kind="settlement", request=rid, seq=tick(s), at=now.isoformat()))
    r["settlement"] = order["id"]
    return "apply", None


def correct(s, rid, order, clock, facts, keys, environment):
    """更正結案：只用於確定無法履行的未決決定。原決定保留，另立更正紀錄；之後同一提交要送，須有全新核准與全新請求。"""
    if rid not in s["receipts"]: return "held", "unknown-request"
    if s["tip"] is None: return "held", "history-unknown"
    reconcile(s); r = s["receipts"][rid]
    if r["state"] == "completed": return "held", "already-completed"
    if "correction" in r: return "corrected", r["correction"]["why"]
    why = fulfil_why(s, rid, facts, keys, environment); now = clock()
    bad = order_why(s, order, "correction", rid, now, keys, environment)
    if bad: return "held", "order:" + bad
    if why is None: return "held", "fulfillable"               # 還能履行就只能結清，不能用更正變相撤回
    if why.startswith("evidence:"): return "held", why
    seq = tick(s)
    s["orders"].append(dict(doc=order["id"], kind="correction", request=rid, seq=seq, at=now.isoformat()))
    s["corrections"].append(dict(id=order["id"], request=rid, sha=r["decision"]["sha"], decision_seq=r["decision"]["seq"], seq=seq, why=why, reason=order.get("reason"), at=now.isoformat()))
    r["correction"] = dict(id=order["id"], seq=seq, why=why)
    return "corrected", why


def late_revocations(s, rid):
    """決定之後才編序、但涉及這個決定的撤銷。交付結果不變；要改內容，須另行更正交付。"""
    dec = s["receipts"][rid]["decision"]
    return [x["doc"] for x in s["revocations"] if x["seq"] > dec["seq"] and set(x["ids"]) & grounds(dec)]
