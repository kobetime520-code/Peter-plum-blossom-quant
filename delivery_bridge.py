"""delivery_bridge.py — 產出端接頭 B2（隔離版，未核准合入）

git_sync.py 由此取得核准文件、時鐘、期限與交付端。本檔不含任何傳輸指令，也沒有任何私鑰：
  ① 交付：把請求和提交物件放進交付端信箱，等它答覆。收不收由交付端決定。
  ② 核對：同步程式拿到鎖之後，把這次改動的檔案送給核對端；合格才會有內容核准票。
  ③ 設定檔由交付帳號保管，產出端只能讀。沒有設定檔＝沒有橋接，同步程式照舊停在「未交付」。

設定檔位置：環境變數 DREAMSTOCK_BRIDGE_CONFIG，未設定時為 %PROGRAMDATA%\\DreamStock\\bridge.json。

用法（值班操作，不是排程）
  python delivery_bridge.py status              交付端與核對端的公開狀態、待簽事項
  python delivery_bridge.py draft-activation    寫出啟用核准的草稿（未簽章）
  python delivery_bridge.py draft-commits       為每一筆還沒送出的提交各寫一份補送草稿（未簽章）
  python delivery_bridge.py release             依序送出已由 JW 簽核指名補送的提交
"""
import base64
import hashlib
import json
import os
import platform
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from importlib import metadata
from pathlib import Path

from delivery_port import Budget, NotSent, Port, RequestLog, Unavailable
from gate_mailbox import Client, NoReply, NotDelivered, put, read_json, use_real_git

BRIDGE_VERSION = "B2"
CONFIG_ENV = "DREAMSTOCK_BRIDGE_CONFIG"
TAIPEI = timezone(timedelta(hours=8))
SKIP_DIRS = ("tests", "_archive", "tools", "docs")          # 不在交付路徑上執行的程式，不列入啟用範圍

use_real_git()                                              # 本檔的 git 都有時限


def config_path():
    return Path(os.environ.get(CONFIG_ENV) or os.path.join(os.environ.get("PROGRAMDATA", ""), "DreamStock", "bridge.json"))


def git(tree, *args, data=None, seconds=30):
    r = subprocess.run(["git", *args], cwd=str(tree), input=data, capture_output=True, timeout=max(1, seconds), env=dict(os.environ, GIT_OPTIONAL_LOCKS="0"))
    if r.returncode:
        raise OSError("git " + args[0] + "：" + r.stderr.decode("utf-8", "replace").strip()[-160:])
    return r.stdout


def pack(tree, base, sha, seconds=30):
    """這筆提交帶來的全部新物件。交付端會逐一重算雜湊，不採信這裡寫的編號。"""
    ids = [row.split(" ", 1)[0] for row in git(tree, "rev-list", "--objects", f"{base}..{sha}", seconds=seconds).decode("utf-8", "replace").splitlines()]
    raw, pos, out = git(tree, "cat-file", "--batch", data="".join(i + "\n" for i in ids).encode(), seconds=seconds), 0, []
    for i in ids:
        end = raw.index(b"\n", pos)
        oid, kind, size = raw[pos:end].decode().split(" ")
        body = raw[end + 1:end + 1 + int(size)]
        if oid != i or len(body) != int(size):
            raise ValueError("object")
        out.append(dict(oid=oid, type=kind, data=base64.b64encode(body).decode()))
        pos = end + 2 + int(size)
    return out


def versions(names):
    out = {}
    for n in names:
        try:
            out[n] = metadata.version(n)
        except metadata.PackageNotFoundError:
            out[n] = None
    return out


class Context:
    def __init__(self, c):
        self.primary, self.dest, self.environment = Path(c["primary"]).resolve(), c["dest"], c["environment"]
        self.runtime_root, self.runtime_files = c["runtime_root"], list(c.get("runtime_files", []))
        self.lock_wait, self.lock_wait_note, self.limits = c["lock_wait"], c.get("lock_wait_note", ""), dict(c["limits"])
        self.approvals, self.drafts = Path(c["approvals"]), Path(c["drafts"])
        self.keys = read_json(c["public_keys"])
        self.gate, self.checker, self.check_seconds = Client(c["gate_box"]), Client(c["checker_box"]), c["check_seconds"]
        self.packages = list(c.get("packages", []))
        self.entry, self.files, self.budget, self.receiver, self.Unavailable = None, [], None, None, Unavailable
        self.asked = None                                   # 核對端最近一次的答覆

    # ── 同步程式要用的介面 ──
    def attach(self, verify):
        self.budget = Budget.from_config(self.limits)
        self.receiver = Port(self._channel, RequestLog(self.primary / ".git/dreamstock-sync/requests"), self.budget, notice=self.alert)

    def settings(self):
        """會影響交付行為的設定。啟用核准綁定它的摘要，改任何一項都要重簽。"""
        return dict(environment=self.environment, dest=self.dest, lock_wait=self.lock_wait, limits=self.limits, check_seconds=self.check_seconds,
                    keys=hashlib.sha256(json.dumps(self.keys, sort_keys=True).encode()).hexdigest(), python=platform.python_version(), packages=versions(self.packages))

    def now(self):
        return datetime.now(TAIPEI)

    def wait(self, seconds):
        self.event("retry_wait", seconds=seconds)
        time.sleep(seconds)
        self.checkpoint("retry")

    def documents(self):
        """核准文件（只讀）。核對端可能正在把舊票移走：清單變動時重讀，不拿半套。"""
        for _ in range(5):
            try:
                return [read_json(p) for p in sorted(self.approvals.glob("*.json"))]
            except FileNotFoundError:
                time.sleep(.02)
        raise OSError("approvals keep changing")

    def _log(self, name, row):
        d = self.primary / ".git/dreamstock-sync"
        d.mkdir(parents=True, exist_ok=True)
        fd = os.open(d / name, os.O_WRONLY | os.O_APPEND | os.O_CREAT)
        try:
            os.write(fd, (json.dumps(dict(row, at=self.now().isoformat(), pid=os.getpid(), entry=self.entry), ensure_ascii=False) + "\n").encode("utf-8"))
        finally:
            os.close(fd)

    def event(self, event_name, **kw):
        self._log(f"events-{self.now():%Y%m}.jsonl", dict(event=event_name, **kw))

    def alert(self, reason, detail=""):
        """只留紀錄並印在標準錯誤；要不要另外通知由值班流程決定，本檔不發任何外部訊息。"""
        print(f"  🔔 {reason}：{detail}", file=sys.stderr)
        self._log("alerts.jsonl", dict(reason=reason, detail=str(detail)[:500]))

    def checkpoint(self, name):
        if name == "critical":                              # 已持有鎖、還沒讀核准文件
            try:
                self._ask_checker()
            except (OSError, ValueError, subprocess.SubprocessError) as e:      # 問不到就沒有票，同步程式會停在待核
                self.alert("checker_unavailable", f"{type(e).__name__}: {e}")

    # ── 交付端 ──
    def _channel(self, msg, seconds):
        start, body = time.monotonic(), dict(msg)
        if msg["cmd"] == "submit":
            try:
                body["objects"] = pack(self.primary, msg["req"]["base"], msg["req"]["sha"], seconds)
            except (OSError, ValueError, subprocess.SubprocessError) as e:
                raise NotSent("objects:" + type(e).__name__)
        left = seconds - (time.monotonic() - start)
        if left <= 0:
            raise NotSent("budget")
        try:
            return self.gate.call(body, left)
        except NotDelivered as e:
            raise NotSent(str(e))
        except NoReply as e:
            raise Unavailable(str(e))

    # ── 核對端 ──
    def _ask_checker(self):
        """把這次改動的檔案原樣送去核對。沒有改動就不問；有刪除或已暫存的變動，同步程式本來就會停，也不問。"""
        self.asked = None
        if (self.primary / ".git/dreamstock-sync/HOLD").exists():
            return
        rows = git(self.primary, "status", "--porcelain=v1", "-z", "-uall", "--no-renames", "--", *self.files).decode("utf-8", "replace").split("\0")
        found = {r[3:]: r[:2] for r in rows if r}
        if not found or set(found.values()) - {" M", "??"}:
            return
        files = {}
        for p in sorted(found):
            files[p] = dict(data=base64.b64encode((self.primary / p).read_bytes()).decode(), blob=git(self.primary, "hash-object", "--path", p, p).decode().strip())
        body = dict(cmd="check", entry=self.entry, base=git(self.primary, "rev-parse", "--verify", "HEAD").decode().strip(), files=files)
        seconds = self.budget.cap(self.check_seconds)
        if seconds <= 0:
            return
        try:
            self.asked = self.checker.call(body, seconds)
        except (NotDelivered, NoReply) as e:
            self.asked = dict(result="unavailable", why=str(e))
        self.event("checked", answer=self.asked)
        if self.asked.get("result") != "signed":
            why = "；".join(x.get("text", "") for x in self.asked.get("problems", [])) or self.asked.get("why", "")
            self.alert("checker_not_signed", f"{self.entry} 沒有取得內容核准（{self.asked.get('id', self.asked.get('result'))}）：{why}")


def load_context():
    p = config_path()
    return Context(read_json(p)) if p.is_file() else None


# ── 值班操作 ───────────────────────────────────────────────────────────
def program_scope(ctx):
    names = [f for f in git(ctx.primary, "ls-files", "-z", "--", "*.py").decode("utf-8").split("\0") if f and f.split("/")[0] not in SKIP_DIRS]
    sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()
    return {f: sha(ctx.primary / f) for f in names}, {f: sha(Path(ctx.runtime_root) / f) for f in ctx.runtime_files}


def draft_activation(ctx):
    files, runtime = program_scope(ctx)
    text = json.dumps(ctx.settings(), sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()
    return dict(kind="activation", dest=ctx.dest, files=files, runtime=runtime, settings=hashlib.sha256(text).hexdigest())


def draft_commit(ctx, sha):
    base = git(ctx.primary, "rev-parse", "--verify", sha + "^").decode().strip()
    files = {}
    for row in git(ctx.primary, "diff-tree", "-r", "-z", "--no-renames", "--raw", "--no-abbrev", base, sha).decode("utf-8").split("\0:"):
        info, path = row.strip("\0").lstrip(":").split("\0")
        _, _, _, blob, op = info.split()
        files[path] = dict(op=op, blob=blob)
    return dict(kind="release", action="release", entry="Release", dest=ctx.dest, sha=sha, base=base, files=files,
                note=git(ctx.primary, "log", "-1", "--format=%s", sha).decode("utf-8", "replace").strip())


def release(ctx, sync):
    """送出 JW 已逐筆簽核的提交，舊到新。遇到沒有簽核的就停。與排程共用同一把鎖和同一套日誌。"""
    ctx.entry, tree, done = "Release", ctx.primary, []
    ctx.attach(None)
    token = sync._budget.set(ctx.budget)
    try:
        with sync.repo_lock(ctx, tree):
            broken = sync.incomplete_ops(sync.state_dir(tree))
            if broken:
                raise sync.Stop("recovery", "incomplete_op", broken[0].name)
            tip = sync.query_receiver(ctx)["tip"]
            for sha in sync.stranded_chain(tree, tip):
                def ticket(sha=sha, tip=tip):
                    today, used = ctx.now(), sync.used_tickets(sync.state_dir(tree))
                    docs = [d for d in ctx.documents() if isinstance(d, dict) and d.get("kind") == "release" and d.get("sha") == sha and d.get("base") == tip and d.get("id") not in used
                            and datetime.fromisoformat(d["not_before"]) <= today < datetime.fromisoformat(d["not_after"])]
                    if not docs:
                        raise sync.Stop("pending", "no_ticket", sha)
                    return docs[-1]
                d = ticket()
                sync.need_time(ctx, "deferred")
                op = sync.Operation(ctx, tree, kind="release", entry="Release", sha=sha, base=tip, ticket=d["id"])
                row = dict(sha=sha, ticket=d["id"], **sync.finish(op, lambda: sync.deliver(ctx, tree, op, sha, tip, lambda: d)))
                done.append(row)
                if row["status"] not in sync._DONE:
                    break
                tip = sha
    except sync.Stop as e:
        done.append(dict(status=e.status, reason=e.reason, detail=e.detail))
    finally:
        sync._budget.reset(token)
    return done


def main(argv):
    ctx = load_context()
    if ctx is None:
        print("沒有橋接設定檔：" + str(config_path()))
        return 1
    if argv == ["status"]:
        for name, box in (("交付端", ctx.gate), ("核對端", ctx.checker)):
            print(name, json.dumps(box.alive(), ensure_ascii=False) if box.alive() else "沒有在執行")
        return 0
    if argv in (["draft-activation"], ["draft-commits"]):
        if argv == ["draft-activation"]:
            rows = [draft_activation(ctx)]
        else:
            tip = (ctx.gate.alive() or {}).get("tip")
            if not tip:
                print("交付端沒有在執行，無法得知送到哪裡")
                return 1
            rows = [draft_commit(ctx, s) for s in git(ctx.primary, "rev-list", "--reverse", tip + "..HEAD").decode().split()]
        for d in rows:
            p = ctx.drafts / f"{d['kind']}-{d.get('sha', d.get('settings'))[:12]}.json"
            put(p, d)
            print("草稿", p)
        return 0
    if argv == ["release"]:
        import git_sync
        rows = release(ctx, git_sync)
        for r in rows:
            print("RELEASE_RESULT " + json.dumps(r, ensure_ascii=True))
        return 0 if all(r["status"] in git_sync._DONE for r in rows) else 1
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
