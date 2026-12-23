"""delivery_port.py — 共用受控交付埠 P2-lab43（隔離版，未核准合入；以 P1-lab41 為底）

六個入口都經 git_sync.py 走到這裡，所以只有這一份。本檔不認識 Git、不認識入口程式，也不判斷核准是否有效；
有權決定「收或不收」的只有交付端（gate）。正式橋接可以沿用本檔，只換 channel。

職責
  ① 穩定識別：同一份核准與內容，重試永遠是同一個編號；內容有任何不同，編號就不同。
  ② 先登記再送：登記沒有落盤就不送。
  ③ 分辨「確定沒收」與「不知道」：不知道就停，不重送。
  ④ 整體期限：等鎖、每次呼叫、退避、查證、收尾共用同一個剩餘時間；過期後的收尾寬限整次執行只給一次。
  ⑤ 開場次的回覆必須完整：場次確實前進、每個未結編號都有答案、已接受的提交真的在目的端歷史上。缺一項就停，不放行。
"""
import hashlib
import json
import math
import os
import time
from pathlib import Path

PORT_VERSION = "P2-lab43"
DEADLINE_ENV = "DREAMSTOCK_DEADLINE_MONO"      # 外層傳入的絕對期限（同機單調時鐘秒數）
CALL_LIMIT = 60                                # 單次呼叫上限；另受剩餘時間約束

REGISTERED, PENDING, ACCEPTED, REFUSED, CORRECTED, UNKNOWN = "已登記", "待核", "已接受", "被拒", "更正結案", "結果不明"


class Unavailable(Exception):
    """交付端狀態查不到，或回覆不可信。"""


class NotSent(Unavailable):
    """確定沒有離開本機。只有在呼叫前就停下，或傳送程序根本沒啟動時才能用；有任何疑問都用 Unavailable。"""


# ── 整體期限 ───────────────────────────────────────────────────────────
class Budget:
    """一次執行的整體期限。所有時刻用同一個單調時鐘；外層另有絕對期限時取較早者。

    階段決定要替後面保留多少：
      work    一般步驟，保留「查證＋收尾」
      verify  不可撤回的步驟已開始，保留「收尾」
      stop    收尾，只看期限；第一次進入時若已過期，整次執行總共再給 grace 秒，用完就沒有，不逐次重給
    """

    def __init__(self, total, reserve_verify, reserve_stop, attempt, max_takeovers, clock=time.monotonic, outer_deadline=None, elapsed=0.0, grace=1.0):
        for name, v, low in (("total", total, 0), ("reserve_verify", reserve_verify, 0), ("reserve_stop", reserve_stop, 0), ("attempt", attempt, 0), ("elapsed", elapsed, 0), ("grace", grace, 0)):
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < low:
                raise ValueError("budget:" + name)
        if total <= 0 or attempt <= 0:
            raise ValueError("budget:total_or_attempt")
        if type(max_takeovers) is not int or max_takeovers < 0:
            raise ValueError("budget:max_takeovers")
        self.reserve_verify, self.reserve_stop, self.attempt = reserve_verify, reserve_stop, attempt
        self.max_takeovers, self.clock, self.grace, self.phase, self.stop_until = max_takeovers, clock, grace, "work", None
        self.started = clock() - elapsed
        self.deadline = self.started + total
        if outer_deadline is not None:
            self.deadline = min(self.deadline, outer_deadline)

    @classmethod
    def from_config(cls, config, environ=os.environ, **kw):
        """config 由橋接提供；缺任何一欄都不給預設值。外層期限格式不對視為設定錯誤，不當成沒有期限。"""
        text = environ.get(DEADLINE_ENV)
        outer = None
        if text is not None:
            outer = float(text)
            if not math.isfinite(outer):
                raise ValueError("budget:outer_deadline")
        return cls(config["total"], config["reserve_verify"], config["reserve_stop"], config["attempt"], config["max_takeovers"],
                   outer_deadline=outer, elapsed=config.get("elapsed", 0.0), **kw)

    def left(self):
        return self.deadline - self.clock()

    def enter(self, phase):
        assert phase in ("work", "verify", "stop")
        if phase == "stop" and self.stop_until is None:      # 收尾截止點只訂一次
            self.stop_until = max(self.deadline, self.clock() + self.grace)
        self.phase = phase

    def cap(self, limit):
        """這一步最多能用幾秒；0 或負數＝不可開始。"""
        if self.phase == "stop":
            return min(limit, self.stop_until - self.clock())
        return min(limit, self.left() - (self.reserve_stop if self.phase == "verify" else self.reserve_verify + self.reserve_stop))

    def allows(self, extra=0.0):
        """先等 extra 秒、再做一次完整嘗試，之後還留得下查證與收尾嗎？"""
        return self.left() >= extra + self.attempt + self.reserve_verify + self.reserve_stop


# ── 請求識別 ───────────────────────────────────────────────────────────
def digest(x):
    return hashlib.sha256(json.dumps(x, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()).hexdigest()


def binding_of(req):
    """識別綁定的全部內容。送出時刻與第幾次嘗試不在內，所以重試的編號不變。"""
    d = req["doc"]
    return dict(entry=req["entry"], kind=d.get("kind"), action=d.get("action"), version=d.get("version"), run_date=d.get("run_date"),
                not_before=d.get("not_before"), not_after=d.get("not_after"), dest=d.get("dest"), content=digest(d.get("files")),
                parent=req["base"], baseline=d.get("base"), commit=req["sha"], ticket=d.get("id"), ticket_sha256=digest(d))


def request_id(binding):
    return "rq-" + digest(binding)[:40]


# ── 請求登記簿 ─────────────────────────────────────────────────────────
RESULT = {"accepted": ACCEPTED, "refused": REFUSED, "corrected": CORRECTED, "retry": PENDING, "absent": PENDING, "not_sent": PENDING}      # 其餘（lost、decided、conflict…）一律不明


def append_row(path, row):
    """整列寫入並落盤。前一次寫到一半留下的殘行先補換行，不讓新的一列黏上去。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (json.dumps(row, ensure_ascii=False) + "\n").encode("utf-8")
    with open(path, "a+b") as f:
        if f.tell():
            f.seek(-1, os.SEEK_END)
            if f.read(1) != b"\n":
                data = b"\n" + data
        f.write(data)
        f.flush()
        os.fsync(f.fileno())


def read_rows(path):
    """讀不懂的一列以 torn 代表，位置保留。"""
    out = []
    for line in path.read_bytes().split(b"\n") if path.exists() else []:
        if line.strip():
            try:
                row = json.loads(line.decode("utf-8"))
                out.append(row if isinstance(row, dict) and isinstance(row.get("state"), str) else dict(state="torn"))
            except ValueError:
                out.append(dict(state="torn"))
    return out


class RequestLog:
    """一筆請求一個檔，只增不改，每列先落盤才往下走。"""

    def __init__(self, folder):
        self.dir = Path(folder)

    def add(self, rid, state, **kw):
        append_row(self.dir / (rid + ".jsonl"), dict(state=state, mono=time.monotonic(), pid=os.getpid(), **kw))

    def rows(self, rid):
        return read_rows(self.dir / (rid + ".jsonl"))

    def ids(self):
        return sorted(p.stem for p in self.dir.glob("rq-*.jsonl")) if self.dir.exists() else []

    def binding(self, rid):
        return next((r["binding"] for r in self.rows(rid) if r["state"] == "registered" and isinstance(r.get("binding"), dict)), None)

    def status(self, rid):
        """由登記列推導，不另存結論。沒有登記回 None。殘行之後沒有重新對帳過，一律不明。"""
        rows = self.rows(rid)
        if not rows:
            return None
        torn = max((n for n, r in enumerate(rows) if r["state"] == "torn"), default=-1)
        if torn >= 0 and not any(r["state"] == "reconciled" for r in rows[torn + 1:]):
            return UNKNOWN
        if any(r.get("result") == "accepted" for r in rows[torn + 1:]):
            return ACCEPTED
        last = rows[-1]
        if last["state"] == "registered":
            return REGISTERED
        return RESULT.get(last.get("result"), UNKNOWN)

    def unresolved(self):
        return [i for i in self.ids() if self.status(i) == UNKNOWN]

    # 場次只能前進：另存本機看過的最大編號，換程序也認得出「沒有前進」
    def last_epoch(self):
        return max((r["epoch"] for r in read_rows(self.dir / "sessions.jsonl") if r["state"] == "opened" and type(r.get("epoch")) is int), default=0)

    def opened(self, epoch):
        append_row(self.dir / "sessions.jsonl", dict(state="opened", epoch=epoch, mono=time.monotonic(), pid=os.getpid()))


# ── 交付埠 ─────────────────────────────────────────────────────────────
class Port:
    """候選看到的接收端。channel(訊息, 秒數) 回傳 dict，逾時或失敗拋 Unavailable；確定沒送出才拋 NotSent。

    query()   第一次呼叫會向交付端開新場次：舊場次的請求從此一律不收，同時把上次結果不明的請求對清楚。
    peek()    純讀取，不開場次、不寫登記簿。
    submit()  回 "ok"｜"reject"（這次確定沒收，可重試）｜"lost"（不知道）｜"refused:原因"（確定不收，重試也沒用）｜"conflict:原因"（帳與歷史矛盾，必須停）
    """

    def __init__(self, channel, log, budget, notice=lambda reason, detail: None):
        self.channel, self.log, self.budget, self.epoch, self.history = channel, log, budget, None, []

        def tell(reason, detail=""):           # 告警送不出去，不得改變對交付結果的判斷
            try:
                notice(reason, detail)
            except Exception:
                pass
        self.notice = tell

    def _call(self, **msg):
        seconds = self.budget.cap(CALL_LIMIT)
        if seconds <= 0:
            raise NotSent("budget")
        a = self.channel(msg, seconds)
        if not isinstance(a, dict):
            raise Unavailable("malformed")
        return a

    def _distrust(self, why, detail=""):
        """回覆不完整或互相矛盾：告警並停，不採用其中任何一部分。"""
        self.notice("receiver_reply_rejected", (why + " " + str(detail)).strip()[:300])
        raise Unavailable(why)

    def _history(self, a):
        h = a.get("history")
        if not isinstance(h, list) or not h or not all(isinstance(x, str) for x in h) or len(set(h)) != len(h) or a.get("tip") != h[-1]:
            self._distrust("history_malformed")
        if h[:len(self.history)] != self.history:
            self._distrust("history_regressed")
        self.history = list(h)
        return a

    def peek(self):
        a = self._call(cmd="query")
        if "unavailable" in a:
            raise Unavailable(a["unavailable"])
        return self._history(a)

    def query(self):
        return self._open() if self.epoch is None else self.peek()

    def _open(self):
        ids = self.log.unresolved()
        a = self._call(cmd="session", ids=ids)
        if "unavailable" in a and "epoch" not in a:          # 根本沒開成
            raise Unavailable(a["unavailable"])
        epoch, got, seen = a.get("epoch"), a.get("requests"), self.log.last_epoch()
        if type(epoch) is not int or epoch <= seen:
            self._distrust("session_not_advanced", f"{epoch!r} <= {seen}")
        if not isinstance(got, dict) or set(got) != set(ids) or not all(isinstance(x, dict) and isinstance(x.get("state"), str) for x in got.values()):
            self._distrust("requests_incomplete", f"問 {len(ids)} 筆")
        if "history" in a:
            self._history(a)
            for rid in self.log.ids():                       # 本機或交付端說已接受，目的端歷史就一定要有
                if self.log.status(rid) == ACCEPTED or got.get(rid, {}).get("state") == "accepted":
                    b = self.log.binding(rid); sha = b["commit"] if b else got.get(rid, {}).get("sha")
                    if sha not in self.history or got.get(rid, {}).get("sha") not in (None, sha):
                        self._distrust("log_history_conflict", rid)
        elif any(x["state"] == "accepted" for x in got.values()) or "unavailable" not in a:
            self._distrust("history_missing")
        self.log.opened(epoch)
        for rid, x in got.items():
            self.log.add(rid, "reconciled", result=x["state"], why=x.get("why"), epoch=epoch)
        if "unavailable" in a:                               # 有未決或矛盾：場次已作廢舊請求，但不放行新請求
            raise Unavailable(a["unavailable"])
        self.epoch = epoch
        return a

    def submit(self, req):
        if self.epoch is None:
            return "refused:no_session"
        binding = binding_of(req)
        rid = request_id(binding)
        known = self.log.status(rid)
        if known == ACCEPTED:                  # 已接受只對帳，而且要目的端歷史也有
            if binding["commit"] in self.history:
                return "ok"
            self.notice("log_history_conflict", rid)
            return "conflict:accepted_not_in_history"
        if known == UNKNOWN:                   # 不知道就不重送
            return "refused:unresolved"
        if known == CORRECTED:                 # 原請求已更正結案，要送須另有核准（編號會不同）
            return "refused:corrected"
        if self.budget.cap(CALL_LIMIT) <= 0:   # 還沒送就沒時間了：確定沒送，不是「不明」
            return "refused:budget"
        try:
            if known is None:
                self.log.add(rid, "registered", binding=binding)
            if self.budget.cap(CALL_LIMIT) <= 0:   # 時間在登記時用完：停在「已登記」
                return "refused:budget"
            n = 1 + sum(r["state"] == "submitting" for r in self.log.rows(rid))
            self.log.add(rid, "submitting", n=n, epoch=self.epoch)
        except OSError as e:
            self.notice("not_registered", type(e).__name__)
            return "refused:not_registered"
        try:
            a = self._call(cmd="submit", id=rid, binding=binding, epoch=self.epoch, attempt=n, req=req)
        except NotSent as e:                   # 「送出中」已落盤，但確定沒有離開本機
            a = dict(result="not_sent", why=str(e))
        except Unavailable as e:
            a = dict(result="lost", why=str(e))
        a = self._judge(a, rid, binding)
        try:
            self.log.add(rid, "answer", n=n, result=a["result"], why=a.get("why"), receipt=a.get("receipt"))
        except OSError as e:                   # 記不下回覆：本機停在「送出中」＝不明，下次開場次時再對一次
            self.notice("answer_not_logged", type(e).__name__)
        if a["result"] == "not_sent":
            return "refused:budget" if a["why"] == "budget" else "reject"
        return {"accepted": "ok", "retry": "reject", "lost": "lost"}.get(a["result"]) or "refused:" + str(a.get("why"))

    def _judge(self, a, rid, binding):
        """回覆格式不對、收據對不上這一筆，都當成不知道，不當成功也不當拒絕。"""
        result = a.get("result")
        if result == "accepted":
            c = a.get("receipt")
            if not isinstance(c, dict) or (c.get("id"), c.get("sha"), c.get("parent"), c.get("ticket_sha256")) != (rid, binding["commit"], binding["parent"], binding["ticket_sha256"]):
                self.notice("receipt_mismatch", rid)
                return dict(result="lost", why="receipt_mismatch")
        elif result not in ("retry", "refused", "lost", "not_sent"):
            self.notice("reply_malformed", rid)
            return dict(result="lost", why="malformed")
        return a
