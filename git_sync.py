"""
git_sync.py — 彼夫有責戰情室交付腳本
V1.7.2-lab43 | 2026-12-23 | 43 號隔離候選，以 V1.7.1-lab43 為底只修 Git 時限，未核准合入

與 V1.4 的差異（決策依據：JW 2026-12-22 七項決策）
  ① 不再自行 pull／push。交付一律經外部橋接（load_context）；沒有橋接就停止，不交付。
     本檔不含任何傳輸指令，橋接見 delivery_bridge.py。
  ② 三段分開：產出前核准（policy：入口、動作、路徑、日期、版本）→ 產出後獨立內容核對（content：
     基準、檔案、位元組、提交 SHA）→ 實際交付。候選只驗簽章，不能自行簽發。
  ③ 無票時，只有「確定無變更且無滯留」記為 NOOP 並回 0；查不到、狀態不明、未核准變更一律停止。
  ④ 滯留提交不自動補送。另有核准（takeover）指名 SHA 才接手一次；接手結果與本次自有報表分列。
  ⑤ 推進 main 前先留操作日誌（父項、候選 SHA、索引、工作檔、內容副本），中斷後可分辨並恢復。
  ⑥ 鎖改用共用 Git 目錄上的作業系統鎖，程序結束自動釋放；有限等待，逾時告警並以非零退出。
  ⑦ 不使用 stash，不動他人暫存內容、鎖與工作檔。
34 號新增
  ⑧ 啟用閘門：交付預設停用。須同時沒有 HOLD、各工作樹都有舊版封鎖檔、且有核准人簽署並綁定七檔雜湊的啟用文件。
  ⑨ 舊版封鎖檔沿用 V1.4 自己的 .git_sync.lock 協定（修改時間設在遠期，V1.4 不會當成殘留回收），V1.4 等滿 180 秒後放棄，不提交也不送出。
  ⑩ index.lock 改以「先記錄身分、再改名就位」取得，任何時點中斷都能辨認是否為本次的鎖。
  ⑪ 接收端提交查詢失敗與「已被他人推進」分開；更新參照失敗時先查證 main，不再一律當成他人推進。
41 號新增
  ⑫ 整體期限：等鎖、每道 Git 指令、退避、送出與查證共用橋接給的 ctx.budget。沒有期限設定就不交付。
     時間不夠做完「一次嘗試＋查證＋收尾」就不開始下一個不可撤回步驟；已送出未確認仍記狀態不明。
  ⑬ 有限接手：一次最多接手 ctx.budget.max_takeovers 筆滯留，其餘與新報保留；新報被擋會累計次數並告警。
  ⑭ 交付端明確拒收（refused:原因）立即停止，不再用同一份核准重試。
43 號新增
  ⑮ 未交付內容另存要落盤並讀回核對，成功才說「已另存」；存不成就明講失敗、告警，並記下原檔雜湊。
  ⑯ 執行中途出錯，先前已完成的接手結果仍保留在結果裡（14），不再整批丟失；已送出後記不了日誌一律記狀態不明。
  ⑰ 期限跟著單次呼叫走，不放在整個程序共用的變數；等鎖與換索引的短暫重試也受同一期限約束。
  ⑱ 啟用文件除七檔外，還要涵蓋實際載入的樹內模組、交付埠與橋接等樹外元件，以及實際生效的設定。
  ⑲ 橋接模組名稱改為 delivery_bridge，本檔不再依賴任何實驗目錄或實驗名稱。
V1.7.1 新增
  ⑳ 目的端名稱改讀 dreamstock.destination；並把本次的檔案清單交給橋接，讓核對端只核對這一批。
V1.7.2 新增
  ㉑ 改用真正的 git.exe。PATH 上的 Git\\cmd\\git.exe 是轉接程式，時限到了結束不了真正的 git，整體期限會失效。

退出碼：0 完成或 NOOP｜10 待核／拒絕｜11 重試耗盡｜12 狀態不明｜13 等鎖逾時｜14 部分完成｜15 有中斷待恢復
        ｜16 遇外來變動｜17 時限或批次上限，本次未送｜1 其他錯誤
        （17 是新增碼；只看「是否為 0」的呼叫端不受影響，需要舊碼時一律視同 10）
用法：python git_sync.py [--entry 入口] [檔案…]     不帶檔案＝該入口預設清單
"""
import sys
import io

# 強制 UTF-8 輸出，防止 Windows CP950 終端對 emoji 拋 UnicodeEncodeError
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
else:
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import time
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
from pathlib import Path

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# 預設清單（與 V1.4 相同）
SYNC_FILES = [
    "plum_blossom_data.json",
    "ocean_history.json",
    "log_report.json",
    "backtest_report.json",
    "grace_theme_data.json",
]
MENGONG_FILES = ["mengong_summary.json", "mengong_logs.json"]

# 各入口最多能碰的路徑。實際可交付集合由 policy 與 content 核准再縮小，不會放大。
ENTRY_SCOPE = {
    "Daily": SYNC_FILES,
    "Grace": SYNC_FILES,
    "Weekly": SYNC_FILES,
    "PreMarket": ["premarket_brief.json"],
    "Mengong": MENGONG_FILES,
    "CLI": SYNC_FILES + MENGONG_FILES + ["premarket_brief.json", "grace_feature_data.json"],
}
REPORT_PATHS = sorted(set().union(*ENTRY_SCOPE.values()))

PUSH_RETRY_DELAYS = (15, 45, 90)   # 與 V1.4 相同：最多 4 次
GIT_CMD_TIMEOUT = 60
LOCK_POLL_SECONDS = 0.05
INDEX_SWAP_SECONDS = 1.0           # 索引被短暫佔用時最多再試多久；仍受整體期限約束
MAIN_REF = "refs/heads/main"

EXIT_CODE = {"accepted": 0, "confirmed": 0, "noop": 0, "pending": 10, "denied": 10, "rejected": 11,
             "unknown": 12, "busy": 13, "recovery": 15, "foreign": 16, "deferred": 17, "error": 1}
EXIT_PARTIAL = 14
EXIT_NAME = {0: "完成", 1: "錯誤", 10: "待核／拒絕", 11: "重試耗盡", 12: "狀態不明", 13: "等鎖逾時",
             14: "部分完成", 15: "有中斷待恢復", 16: "遇外來變動", 17: "時限或批次上限，本次未送"}
_SEVERITY = ("recovery", "unknown", "foreign", "error", "rejected", "denied", "pending", "deferred", "busy")
_DONE = ("accepted", "confirmed", "noop")

KIND_ROLE = {"calendar": "policy", "policy": "policy", "content": "checker", "takeover": "approver", "revocation": "approver", "activation": "approver"}
KIND_ACTION = {"policy": "deliver", "content": "deliver", "takeover": "takeover"}
OP_TERMINAL = {"aborted", "accepted", "confirmed", "stranded", "unknown"}

PROGRAM_FILES = ("git_sync.py", "moly.py", "radar.py", "premarket.py", "grace_run.py", "mengong_auto.py", "backtest_run.py")
LEGACY_LOCK = ".git_sync.lock"     # V1.4 的鎖檔；封鎖檔用同一路徑
BARRIER_MARK = "dreamstock-barrier"
BARRIER_AHEAD_SECONDS = 365 * 86400

last_result = None                 # 最近一次結果明細，供呼叫端分列產出與交付
_budget = ContextVar("dreamstock_budget", default=None)      # 本次呼叫的整體期限（ctx.budget）；run_git 沒有 ctx，由此取得。交錯呼叫互不影響


class Stop(Exception):
    """停止交付。status 決定退出碼，reason 為實際命中的判斷。"""

    def __init__(self, status, reason, detail=""):
        super().__init__(f"{status}:{reason} {detail}".strip())
        self.status, self.reason, self.detail = status, reason, detail


# ── Git（只有本機操作）────────────────────────────────────────────────
SELF_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()     # 載入當下的程式；之後檔案被換掉也認得出來


def use_real_git():
    """Windows 的 Git\\cmd、Git\\bin 裡的 git.exe 只是轉接程式：時限到了只結束得了它，真正的 git 還握著輸出管線，呼叫端會一直等下去。
    把真正的 git 所在資料夾排到本程序 PATH 最前面，時限才有效；找不到就維持原狀。回傳實際會用到的 git。"""
    found = shutil.which("git")
    if found and Path(found).parent.name.lower() in ("cmd", "bin"):
        for name in ("mingw64", "clangarm64", "mingw32"):
            real = Path(found).parents[1] / name / "bin" / "git.exe"
            if real.is_file():
                os.environ["PATH"] = str(real.parent) + os.pathsep + os.environ.get("PATH", "")
                return str(real)
    return found


use_real_git()


def run_git(tree, *args, index=None, env=None, data=None, fail=None, raw=False):
    e = dict(os.environ, GIT_OPTIONAL_LOCKS="0", **(env or {}))
    if index:
        e["GIT_INDEX_FILE"] = str(index)
    budget = _budget.get()
    limit = budget.cap(GIT_CMD_TIMEOUT) if budget else GIT_CMD_TIMEOUT
    out_of_time = Stop("deferred" if budget and budget.phase == "work" else "unknown", "budget", args[0])
    if limit <= 0:
        raise out_of_time
    try:
        r = subprocess.run(["git", *args], cwd=str(tree), env=e, input=data, capture_output=True, timeout=limit)
    except subprocess.TimeoutExpired:
        raise out_of_time if limit < GIT_CMD_TIMEOUT else Stop("unknown", "timeout:" + args[0])
    if r.returncode:
        status, reason = fail or ("unknown", "query:" + args[0])
        raise Stop(status, reason, r.stderr.decode("utf-8", "replace").strip()[-200:])
    return r.stdout if raw else r.stdout.decode("utf-8", "replace").rstrip("\r\n")


def common_dir(tree):
    return (Path(tree) / run_git(tree, "rev-parse", "--git-common-dir")).resolve()


def notify(ctx, reason, detail=""):
    """告警送不出去不改變交付結果，也不中斷流程；改寫到標準錯誤留痕。"""
    try:
        ctx.alert(reason, detail)
    except Exception as e:
        print(f"ALERT_FAILED {reason} {type(e).__name__}", file=sys.stderr)


def state_dir(tree, base=None):
    d = (base or common_dir(tree)) / "dreamstock-sync"
    for name in ("ops", "outbox"):
        (d / name).mkdir(parents=True, exist_ok=True)
    return d


def sha256(data):
    return hashlib.sha256(data).hexdigest()


# ── 核准文件驗證（只有公鑰，不能簽發）──────────────────────────────────
def canonical(doc):
    body = {k: v for k, v in doc.items() if k != "signature"}
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def signature_ok(doc, keys):
    """RSASSA-PKCS1-v1_5／SHA-256，並核對金鑰角色與文件種類相符。"""
    try:
        key = keys[doc["key"]]
        if key["role"] != KIND_ROLE[doc["kind"]]:
            return False
        n = int(key["n"], 16)
        size = (n.bit_length() + 7) // 8
        tail = bytes.fromhex("3031300d060960864801650304020105000420") + hashlib.sha256(canonical(doc)).digest()
        want = b"\0\1" + b"\xff" * (size - len(tail) - 3) + b"\0" + tail
        return pow(int(doc["signature"], 16), key["e"], n) == int.from_bytes(want, "big")
    except (KeyError, ValueError, TypeError):
        return False


def running_version(tree):
    """實際執行版本取自工作樹的 radar.py，不採信呼叫端或核准文件自報。"""
    try:
        text = (Path(tree) / "radar.py").read_text(encoding="utf-8")
        return re.search(r'^RADAR_VERSION\s*=\s*"([^"]+)"', text, re.M).group(1)
    except (OSError, AttributeError):
        raise Stop("unknown", "version")


# ── 啟用閘門 ───────────────────────────────────────────────────────────
def work_trees(tree):
    rows = run_git(tree, "worktree", "list", "--porcelain", "-z").split("\0")
    return [Path(r[9:]) for r in rows if r.startswith("worktree ")]


def barrier_ok(tree):
    """封鎖檔存在、有標記、修改時間仍在遠期（V1.4 才不會當成殘留回收）。"""
    p = Path(tree) / LEGACY_LOCK
    try:
        return p.read_text(encoding="utf-8").startswith(BARRIER_MARK) and p.stat().st_mtime > time.time() + BARRIER_AHEAD_SECONDS
    except (OSError, ValueError):
        return False


def loaded_files():
    """這個程序實際載入的模組檔案；Python 安裝目錄內的不列（套件版本由設定摘要涵蓋）。"""
    home = tuple(os.path.normcase(os.path.abspath(x)) + os.sep for x in (sys.prefix, sys.base_prefix))
    out = set()
    for m in list(sys.modules.values()):
        f = getattr(m, "__file__", None)
        if isinstance(f, str) and not os.path.normcase(os.path.abspath(f)).startswith(home) and os.path.isfile(f):
            out.add(Path(f).resolve())
    return out


def scope_why(ctx, tree, d):
    """啟用文件涵蓋的範圍是否等於現在真正在執行的東西。少列、多列而不存在、或內容不同都不算核准。"""
    files, runtime, root = d.get("files"), d.get("runtime"), Path(ctx.runtime_root).resolve()
    if not isinstance(files, dict) or not set(PROGRAM_FILES) <= set(files) or files["git_sync.py"] != SELF_SHA256:
        return "files"
    if not isinstance(runtime, dict):
        return "runtime"
    for base, rows, why in ((Path(tree), files, "files"), (root, runtime, "runtime")):
        for name, want in rows.items():
            q = base / name
            if not q.is_file() or sha256(q.read_bytes()) != want:
                return why
    listed = {(Path(tree) / f).resolve() for f in files} | {(root / f).resolve() for f in runtime}
    if loaded_files() - listed:
        return "runtime_unlisted"
    if d.get("settings") != sha256(json.dumps(ctx.settings(), sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()):
        return "settings"
    return None


def require_enabled(ctx, tree):
    """交付預設停用。每次重試都重驗：HOLD、各工作樹封鎖檔、啟用文件與實際執行的程式、元件、設定。"""
    if (state_dir(tree) / "HOLD").exists():
        raise Stop("denied", "delivery_hold")
    for t in work_trees(tree):
        if not barrier_ok(t):
            raise Stop("denied", "legacy_barrier", str(t))
    now = ctx.now()
    try:
        docs = [d for d in ctx.documents() if isinstance(d, dict)]
    except (OSError, ValueError):
        raise Stop("unknown", "approvals")
    revoked = {i for d in docs if d.get("kind") == "revocation" and signature_ok(d, ctx.keys) and d.get("environment") == ctx.environment for i in d["ids"]}

    def why(d):
        if not signature_ok(d, ctx.keys):
            return "forged"
        if d.get("environment") != ctx.environment:
            return "environment"
        if d["id"] in revoked:
            return "revoked"
        if d["dest"] != ctx.dest:
            return "destination"
        if not datetime.fromisoformat(d["not_before"]) <= now < datetime.fromisoformat(d["not_after"]):
            return "window"
        return scope_why(ctx, tree, d)
    reasons = [why(d) for d in docs if d.get("kind") == "activation"]
    if None not in reasons:
        raise Stop("denied", "activation:" + (sorted(set(reasons))[0] if reasons else "missing"))


class Approvals:
    """一次讀取的核准文件快照。每次重試都重新建立，撤銷與過期即時生效。"""

    def __init__(self, ctx, tree, entry):
        self.ctx, self.tree, self.entry, self.now = ctx, tree, entry, ctx.now()
        if self.now.utcoffset() is None or self.now.utcoffset().total_seconds() != 8 * 3600:
            raise Stop("unknown", "clock")
        try:
            docs = ctx.documents()
        except (OSError, ValueError):
            raise Stop("unknown", "approvals")
        self.docs = [d for d in docs if isinstance(d, dict)]
        good = [d for d in self.docs if signature_ok(d, ctx.keys) and d.get("environment") == ctx.environment]
        self.revoked = {i for d in good if d["kind"] == "revocation" for i in d["ids"]}
        self.calendar = {}
        for d in good:
            if d["kind"] == "calendar":
                for day, row in d["days"].items():
                    if self.calendar.setdefault(day, row) != row:
                        raise Stop("denied", "calendar_conflict")
        self.version = running_version(tree)
        self.used = used_tickets(state_dir(tree))

    def of(self, kind):
        return [d for d in self.docs if d.get("kind") == kind]

    def why_not(self, d, base=None):
        """回傳第一個不成立的條件；全部成立回 None。"""
        if not signature_ok(d, self.ctx.keys):
            return "forged"
        if d.get("environment") != self.ctx.environment:
            return "environment"
        if d["id"] in self.revoked:
            return "revoked"
        if d["id"] in self.used:
            return "used"
        if d["action"] != KIND_ACTION[d["kind"]]:
            return "action"
        if d["entry"] != self.entry:
            return "entry"
        if not d["dest"] == self.ctx.dest == run_git(self.tree, "config", "--local", "dreamstock.destination"):
            return "destination"
        if d["version"] != self.version:
            return "version"
        day = self.now.date().isoformat()
        if d["run_date"] != day:
            return "date"
        row = self.calendar.get(day)
        if row is None or row["version"] != d["version"] or row["mode"] != d["purpose"]:
            return "calendar"
        if self.now < datetime.fromisoformat(d["not_before"]):
            return "not_yet"
        if self.now >= datetime.fromisoformat(d["not_after"]):
            return "expired"
        if base is not None and d["base"] != base:
            return "base"
        return None

    def pick(self, kind, base, want=lambda d: True, missing="no_ticket"):
        # 其他入口已用畢的票屬歷史紀錄，不算本次的票（本入口用畢的票仍明列 used）
        docs = [d for d in self.of(kind) if want(d) and not (d.get("id") in self.used and d.get("entry") != self.entry)]
        if not docs:
            raise Stop("pending", missing)
        why = {d.get("id", "?"): self.why_not(d, base) for d in docs}
        valid = [d for d in docs if why[d.get("id", "?")] is None]
        if len(valid) == 1:
            return valid[0]
        if valid:
            raise Stop("denied", "ambiguous", ",".join(d["id"] for d in valid))
        reasons = sorted(set(why.values()))
        raise Stop("denied", reasons[0] if len(reasons) == 1 else "no_valid_ticket", json.dumps(why))


# ── 鎖 ────────────────────────────────────────────────────────────────
@contextmanager
def repo_lock(ctx, tree):
    """共用 Git 目錄上的作業系統鎖：同樹與連結樹共用一把；程序結束即自動釋放，不靠時間或 PID 強拆。"""
    import msvcrt
    path = state_dir(tree) / "sync.lock"
    limit = max(0, ctx.budget.cap(ctx.lock_wait))                              # 等鎖也算在整體期限內
    ctx.event("lock_request", limit=limit, tree=str(tree))
    clock = ctx.budget.clock
    start = clock()
    with open(path, "a+b") as f:
        waited = False
        while True:
            f.seek(0)
            try:
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                if not waited:
                    ctx.event("lock_wait")
                    waited = True
                left = limit - (clock() - start)
                if left <= 0:
                    ctx.event("lock_timeout", waited=clock() - start)
                    notify(ctx, "lock_timeout", f"等鎖超過 {limit:g} 秒（{ctx.lock_wait_note}）")
                    raise Stop("busy", "lock_timeout", f"{limit:g}s")
                time.sleep(min(LOCK_POLL_SECONDS, left))                      # 不睡過期限
        ctx.event("lock_acquired", waited=clock() - start)
        try:
            yield
        finally:
            ctx.event("lock_release")
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)


# ── 操作日誌與內容保存 ─────────────────────────────────────────────────
class Operation:
    """單次操作的可恢復紀錄。每一步先落地再動作。"""

    def __init__(self, ctx, tree, **head):
        self.ctx = ctx
        self.id = f"{ctx.now():%Y%m%dT%H%M%S}-{os.getpid()}-{secrets.token_hex(3)}"
        self.dir = state_dir(tree) / "ops" / self.id
        self.dir.mkdir()
        self.state, self.sent = None, False           # sent：送出後還沒得到「確定沒收」的回覆
        self.log("started", **head)

    def log(self, state, **kw):
        row = dict(state=state, at=self.ctx.now().isoformat(), mono=time.monotonic(), pid=os.getpid(), **kw)
        with open(self.dir / "journal.jsonl", "a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())
        self.state = state


def read_journal(op_dir):
    rows = []
    for line in (Path(op_dir) / "journal.jsonl").read_text(encoding="utf-8").splitlines():
        try:
            rows.append(json.loads(line))
        except ValueError:            # 寫到一半中斷的最後一行
            rows.append(dict(state="torn"))
    return rows


def incomplete_ops(state):
    out = []
    for d in sorted((Path(state) / "ops").iterdir()):
        rows = read_journal(d) if (d / "journal.jsonl").exists() else []
        if not rows or rows[-1]["state"] not in OP_TERMINAL:
            out.append(d)
    return out


def used_tickets(state):
    """一票一次：操作推進過 main 或送出過即用畢，不論結果。只有未動 main 就中止（aborted）的票可再用。"""
    out = set()
    for d in (Path(state) / "ops").iterdir():
        rows = read_journal(d) if (d / "journal.jsonl").exists() else []
        if rows and rows[-1]["state"] in OP_TERMINAL - {"aborted"}:
            out |= {r["ticket"] for r in rows if "ticket" in r}
    return out


def write_checked(path, data):
    """寫入、落盤、讀回核對。任何一步不成就拋 OSError。"""
    with open(path, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    if Path(path).read_bytes() != data:
        raise OSError("readback mismatch: " + Path(path).name)


def box_ok(box, digest):
    """既有副本是否真的完整；檔名相同不代表內容還在。"""
    try:
        meta = json.loads((box / "meta.json").read_text(encoding="utf-8"))
        return meta["sha256"] == digest and all(sha256((box / p).read_bytes()) == h for p, h in digest.items())
    except (OSError, ValueError, KeyError, TypeError):
        return False


def preserve(ctx, state, entry, data, reason):
    """把內容另存成一份讀回核對過的副本，回傳副本名稱。只新增，不覆寫也不刪除別的副本；失敗拋 OSError。"""
    digest = {p: sha256(b) for p, b in sorted(data.items())}
    box = Path(state) / "outbox" / f"{entry}-{sha256(json.dumps(digest).encode())[:16]}"
    if box_ok(box, digest):
        return box.name
    if box.exists():                                       # 同名副本已損壞：原樣留著，另存一份新的
        box = box.with_name(box.name + ".r" + secrets.token_hex(3))
    tmp = box.with_name(box.name + ".tmp-" + secrets.token_hex(3))
    tmp.mkdir()
    try:
        for p, b in data.items():
            (tmp / p).parent.mkdir(parents=True, exist_ok=True)
            write_checked(tmp / p, b)
        meta = dict(entry=entry, saved_at=(ctx.now() if ctx else datetime.now(timezone(timedelta(hours=8)))).isoformat(), reason=reason, sha256=digest)
        write_checked(tmp / "meta.json", json.dumps(meta, ensure_ascii=False, indent=1).encode("utf-8"))
        os.replace(tmp, box)
    except OSError:
        shutil.rmtree(tmp, ignore_errors=True)             # 只收自己這次沒寫完的暫存
        raise
    if not box_ok(box, digest):
        raise OSError("copy not intact: " + box.name)
    return box.name


def keep(ctx, tree, entry, files, reason, known=None):
    """未交付的自有內容另存副本，回傳要併入結果的欄位。連變更清單都查不到時，範圍內現存報表整組留存。
    存不成不掩蓋原本的停止原因，但一定寫明 preserve_failed 並告警，不得讓人以為已經保留。"""
    own = sorted(known) if known else [f for f in files if f in ENTRY_SCOPE.get(entry, ())]
    out, budget = dict(preserved=None), _budget.get()
    if budget:
        budget.enter("stop")
    try:
        if own and not known:
            try:
                own = sorted(changed(tree, own))
            except (Stop, OSError):                        # 查不到變更清單，或 Git 根本無法啟動
                pass
        data = {p: (Path(tree) / p).read_bytes() for p in own if (Path(tree) / p).is_file()}
        if not data:
            return out
        out["input_sha256"] = {p: sha256(b) for p, b in sorted(data.items())}
        try:
            state = state_dir(tree)
        except (Stop, OSError):                            # Git 沒回應、無法啟動或時間用完：主工作樹的狀態目錄位置是固定的
            if not (Path(tree) / ".git").is_dir():
                raise
            state = state_dir(tree, (Path(tree) / ".git").resolve())
        out["preserved"] = preserve(ctx, state, entry, data, reason)
    except (Stop, OSError) as e:
        out["preserve_failed"] = f"{type(e).__name__}: {e}"[:200]
        if ctx:
            notify(ctx, "preserve_failed", f"{entry} {'、'.join(own)}：內容只剩工作樹上的原檔（{out['preserve_failed']}）")
    return out


# ── 狀態查詢與核對 ─────────────────────────────────────────────────────
def require_tree(ctx, tree):
    if tree != ctx.primary or not (tree / ".git").is_dir():
        raise Stop("denied", "tree")
    if run_git(tree, "symbolic-ref", "HEAD", fail=("denied", "branch")) != MAIN_REF:
        raise Stop("denied", "branch")


def require_index(tree):
    if (tree / ".git" / "index.lock").exists():
        raise Stop("foreign", "index_lock")
    if run_git(tree, "diff", "--cached", "--name-only", "HEAD"):
        raise Stop("denied", "index")


def query_receiver(ctx):
    try:
        return ctx.receiver.query()
    except ctx.Unavailable as e:
        raise Stop("unknown", "receiver", str(e))


def changed(tree, paths):
    """{路徑: 兩碼狀態}，含未追蹤新檔；不把未追蹤誤判為無變更。"""
    out = {}
    rows = run_git(tree, "status", "--porcelain=v1", "-z", "-uall", "--no-renames", "--", *paths)
    for row in rows.split("\0"):
        if row and row[3:].rsplit("/", 1)[-1] != LEGACY_LOCK:      # 封鎖檔不是使用者內容
            out[row[3:]] = row[:2]
    return out


def stranded_chain(tree, tip):
    """接收端 tip 之後、尚未交付的本機提交（舊到新）。接收端已被他人推進則停止。"""
    # 查詢失敗（非零退出）由 run_git 回 query:cat-file；只有 Git 明確回答「沒有這個提交」才算他人推進
    answer = run_git(tree, "cat-file", "--batch-check", data=(tip + "\n").encode()).split()
    if answer == [tip, "missing"]:
        raise Stop("foreign", "receiver_advanced", tip)
    if len(answer) != 3 or answer[:2] != [tip, "commit"]:
        raise Stop("unknown", "receiver_tip", " ".join(answer)[:120])
    if run_git(tree, "rev-list", "--count", "HEAD.." + tip) != "0":
        raise Stop("foreign", "receiver_advanced", tip)
    chain, parent = [], tip
    for row in run_git(tree, "rev-list", "--reverse", "--topo-order", "--parents", tip + "..HEAD").splitlines():
        sha, *parents = row.split()
        if parents != [parent]:
            raise Stop("denied", "parents", sha)
        chain.append(sha)
        parent = sha
    return chain


def verify_commit(tree, sha, base, files):
    """單一父項、完整差異、模式與 blob 都要與核准相符。只看提交物件，不受工作檔後續改寫影響。"""
    if run_git(tree, "rev-list", "--parents", "-1", sha).split() != [sha, base]:
        raise Stop("denied", "parents")
    got = {}
    for row in run_git(tree, "diff-tree", "-r", "--no-renames", "--raw", "--no-abbrev", base, sha).splitlines():
        info, path = row.split("\t", 1)
        _, mode, _, blob, op = info.split()
        got[path] = (op, mode, blob)
    if {p: v[0] for p, v in got.items()} != {p: v["op"] for p, v in files.items()}:
        raise Stop("denied", "history", json.dumps(sorted(got)))
    for p, (_, mode, blob) in got.items():
        if mode != "100644":
            raise Stop("denied", "mode", p)
        if blob != files[p]["blob"]:
            raise Stop("denied", "blob", p)


def verify_content(tree, files):
    for p, v in files.items():
        q = tree / p
        if not q.is_file() or q.is_symlink() or q.resolve() != q or q.stat().st_nlink != 1:
            raise Stop("denied", "file", p)
        if sha256(q.read_bytes()) != v["raw_sha256"]:
            raise Stop("denied", "content", p)


# ── 交付（每次嘗試重驗全部條件）────────────────────────────────────────
def need_time(ctx, status, extra=0):
    """剩餘時間放不下「等待＋一次嘗試＋查證＋收尾」就停，不開始下一個不可撤回步驟。"""
    if not ctx.budget.allows(extra):
        ctx.event("budget_stop", left=ctx.budget.left(), extra=extra)
        raise Stop(status, "budget", f"剩 {ctx.budget.left():.1f} 秒")


def deliver(ctx, tree, op, sha, base, revalidate):
    calls = 0
    for n, delay in enumerate((0,) + PUSH_RETRY_DELAYS, 1):
        if delay:
            need_time(ctx, "rejected", delay)
            ctx.wait(delay)
        doc = revalidate()
        q = query_receiver(ctx)
        if sha in q["history"]:
            return "confirmed", calls
        if q["tip"] != base:
            raise Stop("foreign", "receiver_advanced", q["tip"])
        need_time(ctx, "rejected" if calls else "deferred")
        op.log("submitting", n=n, sha=sha)
        op.sent = True
        answer = ctx.receiver.submit(dict(sha=sha, base=base, entry=ctx.entry, doc=doc, at=ctx.now().isoformat()))
        if answer != "ok" and answer != "lost" and not answer.startswith("conflict:"):
            op.sent = False                        # 明確答覆沒收，或根本沒有送出
        ctx.budget.enter("verify")                 # 送出時已替查證留了時間，現在可以動用
        ctx.checkpoint("after_submit")
        op.log("response", n=n, answer=answer)
        if answer == "refused:budget":             # 登記時就沒時間了：確定沒送出
            raise Stop("rejected" if calls else "deferred", "budget")
        calls += 1
        if answer == "ok":
            return "accepted", calls
        if answer == "lost":                       # 回覆遺失：只查證，不重送
            if sha in query_receiver(ctx)["history"]:
                return "confirmed", calls
            raise Stop("unknown", "response_lost")
        if answer.startswith("conflict:") or answer == "refused:unresolved":      # 帳與歷史矛盾，或上次結果還沒對清楚
            raise Stop("unknown", answer.split(":", 1)[1])
        ctx.budget.enter("work")                   # 確定沒收
        if answer == "refused:not-fast-forward":
            raise Stop("foreign", "receiver_advanced")
        if answer.startswith("refused:"):          # 重試也不會收
            raise Stop("denied", answer[8:])
    raise Stop("rejected", "exhausted")


def finish(op, fn):
    """執行交付並把終局寫入日誌。提交已在本機者，未完成一律記為 stranded／unknown。"""
    try:
        status, calls = fn()
        op.log(status)
        return dict(status=status, reason=None)
    except Stop as e:
        out = dict(status=e.status, reason=e.reason, detail=e.detail)
        try:
            op.log("unknown" if e.status == "unknown" else "stranded", reason=e.reason)
        except OSError as x:                       # 終局記不下：下次會當成有中斷待恢復
            out["journal_failed"] = type(x).__name__
        return out
    except OSError as e:                           # 日誌寫不進去。送出後不知道或沒記下結果，都不得報完成
        return dict(status="unknown" if op.sent else "error", reason="journal", detail=str(e)[-200:], journal_failed=type(e).__name__)
    finally:
        op.ctx.budget.enter("work")


def take_over(ctx, tree, entry, sha, base):
    """有獨立核准時，接手指定 SHA 一次。核准綁定原 SHA；不看工作檔，也不順帶送新報。"""
    item = dict(kind="takeover", sha=sha)

    def ticket():
        a = Approvals(ctx, tree, entry)
        other = any(d.get("base") == base and d.get("sha") != sha for d in a.of("takeover"))
        return a.pick("takeover", base, lambda d: d.get("sha") == sha, missing="sha" if other else "no_ticket")

    def revalidate():
        require_tree(ctx, tree)
        require_enabled(ctx, tree)
        require_index(tree)
        if sha not in stranded_chain(tree, base):
            raise Stop("foreign", "head")
        d = ticket()
        verify_commit(tree, sha, base, d["files"])
        return d
    try:
        d = revalidate()
        need_time(ctx, "deferred")
    except Stop as e:
        return dict(item, status=e.status, reason=e.reason, detail=e.detail)
    if d["origin"] not in ENTRY_SCOPE or not set(d["files"]) <= set(ENTRY_SCOPE[d["origin"]]):
        return dict(item, status="denied", reason="scope")
    op = Operation(ctx, tree, kind="takeover", entry=entry, sha=sha, base=base, ticket=d["id"])
    return dict(item, ticket=d["id"], op=op.id, **finish(op, lambda: deliver(ctx, tree, op, sha, base, revalidate)))


def content_ticket(ctx, tree, entry, base):
    a = Approvals(ctx, tree, entry)
    d = a.pick("content", base)
    try:
        policy = a.pick("policy", None, lambda p: p.get("id") == d["policy"], missing="missing")
    except Stop as e:
        raise Stop(e.status, "policy:" + e.reason, e.detail)
    if not set(d["files"]) <= set(policy["paths"]):
        raise Stop("denied", "policy_scope")
    return d


def own_report(ctx, tree, entry, files, base, changes):
    """本次自有報表：核對 → 私有索引建提交 → 推進 main → 換索引 → 交付。"""
    def before_commit():
        require_tree(ctx, tree)
        require_enabled(ctx, tree)
        if run_git(tree, "rev-parse", "--verify", "HEAD") != base:
            raise Stop("foreign", "head")
        d = content_ticket(ctx, tree, entry, base)
        if not set(d["files"]) <= set(ENTRY_SCOPE[entry]):
            raise Stop("denied", "scope")
        now = changed(tree, files)
        bad = {p: x for p, x in now.items() if x not in (" M", "??")}
        if bad:
            raise Stop("denied", "operation", json.dumps(bad))
        if set(now) != set(d["files"]):
            raise Stop("denied", "set", json.dumps([sorted(now), sorted(d["files"])]))
        if {p: "A" if x == "??" else "M" for p, x in now.items()} != {p: v["op"] for p, v in d["files"].items()}:
            raise Stop("denied", "new")
        verify_content(tree, d["files"])
        need_time(ctx, "deferred")                 # 送不完就不建立提交，避免多留一筆滯留
        return d

    require_index(tree)
    d = before_commit()
    git_dir = tree / ".git"
    index, gate = git_dir / "index", git_dir / "index.lock"
    op = Operation(ctx, tree, kind="own", entry=entry, base=base, ticket=d["id"], files=d["files"])
    owned, advanced = False, False
    try:
        before = index.read_bytes()
        (op.dir / "index.before").write_bytes(before)
        private = op.dir / "index.new"
        private.write_bytes(before)
        for p, v in d["files"].items():
            q = op.dir / "content" / p
            q.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(tree / p, q)
            if run_git(tree, "hash-object", "--path", p, p) != v["blob"]:      # 換行正規化後的 blob
                raise Stop("denied", "blob", p)
            run_git(tree, "hash-object", "-w", "--path", p, p)
            run_git(tree, "update-index", "--add", "--cacheinfo", f"100644,{v['blob']},{p}", index=private)
        c = d["commit"]
        who = {f"GIT_{r}_{k}": v for r in ("AUTHOR", "COMMITTER") for k, v in (("NAME", c["name"]), ("EMAIL", c["email"]), ("DATE", c["date"]))}
        sha = run_git(tree, "commit-tree", run_git(tree, "write-tree", index=private), "-p", base, "-m", c["message"], env=who)
        if sha != c["oid"]:
            raise Stop("denied", "sha", sha)
        verify_commit(tree, sha, base, d["files"])
        dirty = {p: sha256((tree / p).read_bytes()) for p in changed(tree, ["."]) if (tree / p).is_file()}
        op.log("prepared", sha=sha, index_before=sha256(before), index_new=sha256(private.read_bytes()), worktree=dirty)
        ctx.checkpoint("before_gate")
        token = op.dir / "gate"                                                # 先寫好並記下身分，再以不覆寫的改名就位
        token.write_bytes(private.read_bytes())
        op.log("gating", gate_inode=token.stat().st_ino, gate_sha256=sha256(token.read_bytes()))
        try:
            os.rename(token, gate)                                             # Windows：目的地已存在即失敗
            owned = True
        except FileExistsError:
            raise Stop("foreign", "index_lock")
        ctx.checkpoint("gate_made")                                            # 鎖已就位、尚未記為 gated
        op.log("gated")
        if index.read_bytes() != before:
            raise Stop("foreign", "index")
        if before_commit()["id"] != d["id"]:
            raise Stop("denied", "ticket_changed")
        ctx.checkpoint("F1")                                                   # 推進參照前
        ctx.budget.enter("verify")                                             # 推進 main 到換好索引之間不因期限中斷
        try:
            run_git(tree, "update-ref", "-m", "dreamstock-sync " + op.id, MAIN_REF, sha, base)
        except Stop as e:                                                      # 失敗或中斷：以 main 實際位置為準
            advanced = True                                                    # 查證前先當成可能已推進，不自行清理
            now = run_git(tree, "rev-parse", "--verify", MAIN_REF, fail=("recovery", "ref_unknown"))
            if now != sha:
                advanced = False
                if now != base:
                    raise Stop("foreign", "head")
                if any((common_dir(tree) / x).exists() for x in (MAIN_REF + ".lock", "HEAD.lock")):
                    raise Stop("foreign", "ref_lock")
                raise Stop("unknown", e.reason, e.detail)
        advanced = True
        op.log("ref_updated")
        ctx.checkpoint("F2")                                                   # 參照已更新、索引未換
        limit, clock = ctx.budget.cap(INDEX_SWAP_SECONDS), ctx.budget.clock
        start = clock()
        while True:                                                            # 至少試一次；重試受期限約束
            try:
                os.replace(gate, index)
                owned = False
                break
            except PermissionError:                                            # 防毒或編輯器短暫佔用
                left = limit - (clock() - start)
                if left <= 0:
                    raise Stop("recovery", "index_swap")
                time.sleep(min(LOCK_POLL_SECONDS, left))
        op.log("index_swapped")
        ctx.budget.enter("work")
    except (Stop, OSError) as e:
        why = e if isinstance(e, Stop) else Stop("recovery" if advanced else "error", "io:" + type(e).__name__, str(e)[-200:])
        if advanced:                                                           # 已推進：留給恢復程序，不自行清理
            raise why
        try:
            if owned:
                gate.unlink()
            op.log("aborted", reason=why.reason)
        except OSError as x:                                                   # 記不下中止：日誌停在未結，下次會要求恢復
            why.detail = f"{why.detail}｜日誌未結：{type(x).__name__}"
        raise why
    ctx.checkpoint("F3")                                                       # 索引已換、交付未確認

    def revalidate():
        require_tree(ctx, tree)
        require_enabled(ctx, tree)
        if run_git(tree, "rev-parse", "--verify", "HEAD") != sha:
            raise Stop("foreign", "head")
        require_index(tree)
        t = content_ticket(ctx, tree, entry, base)
        if t["id"] != d["id"]:
            raise Stop("denied", "ticket_changed")
        verify_content(tree, d["files"])                                       # 同次重試期間被改寫即停；提交仍保留
        verify_commit(tree, sha, base, d["files"])
        return t
    return dict(sha=sha, ticket=d["id"], op=op.id, **finish(op, lambda: deliver(ctx, tree, op, sha, base, revalidate)))


def track_delay(ctx, state, entry, own, left):
    """新報被積壓或時限擋住時累計次數並告警，完成即歸零；不讓它無聲地一直延後。"""
    path = state / "delayed.json"
    try:
        rows = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except (OSError, ValueError):
        rows = {}
    if own["status"] in _DONE:
        if rows.pop(entry, None) is None:
            return
    elif own["reason"] in ("blocked_by_stranded", "budget"):
        row = rows.setdefault(entry, dict(count=0, since=ctx.now().isoformat()))
        row["count"] += 1
        own["delayed"] = dict(row)
        notify(ctx, "own_delayed", f"{entry} 新報連續 {row['count']} 次未送出（自 {row['since']}），前面還有 {left} 筆滯留")
    else:
        return
    try:                                                   # 記不下次數只告警，不得丟掉本次的交付結果
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
    except OSError as e:
        notify(ctx, "delay_not_recorded", type(e).__name__)


# ── 主流程 ────────────────────────────────────────────────────────────
def _sync(ctx, tree, entry, files, items):
    """結果逐筆放進呼叫端給的 items；中途停下時，已完成的部分仍在呼叫端手上。"""
    if entry not in ENTRY_SCOPE or not files or not set(files) <= set(ENTRY_SCOPE[entry]):
        raise Stop("denied", "scope")
    with repo_lock(ctx, tree):
        ctx.checkpoint("critical")
        state = state_dir(tree)
        require_tree(ctx, tree)
        require_enabled(ctx, tree)
        if not any((tree / f).exists() for f in files):
            raise Stop("denied", "no_files")
        try:
            broken = incomplete_ops(state)
            if broken:
                raise Stop("recovery", "incomplete_op", broken[0].name)
            require_index(tree)
            tip = query_receiver(ctx)["tip"]
            chain = stranded_chain(tree, tip)
        except Stop as e:
            if e.status in ("foreign", "recovery", "unknown"):
                notify(ctx, e.reason, e.detail)
            raise

        # 一、滯留：逐筆需有指名 SHA 的獨立核准；沒有就保留並列待核
        left = len(chain)
        for n, sha in enumerate(chain):
            if n >= ctx.budget.max_takeovers:              # 其餘留給下一次，以當時的狀態與核准重新判斷
                items += [dict(kind="takeover", sha=s, status="deferred", reason="batch_limit") for s in chain[n:]]
                break
            item = take_over(ctx, tree, entry, sha, tip)
            items.append(item)
            if item["status"] not in _DONE:
                items += [dict(kind="takeover", sha=s, status="pending", reason="behind_stranded") for s in chain[chain.index(sha) + 1:]]
                break
            tip, left = sha, left - 1

        # 二、本次自有報表
        head = run_git(tree, "rev-parse", "--verify", "HEAD")
        changes, own = {}, dict(kind="own", files=[])
        try:                                               # 查詢失敗只影響本項，不得丟掉前面的接手結果
            changes = changed(tree, files)
            own["files"] = sorted(changes)
            if not changes:
                a = Approvals(ctx, tree, entry)
                unused = [d["id"] for d in a.of("content") if a.why_not(d, tip) is None]
                if unused:                                 # 已核准的報表不在工作樹：內容去向不明，不當成無事可做
                    raise Stop("denied", "set", json.dumps(unused))
                own["other_changes"] = sorted(changed(tree, REPORT_PATHS))
                if own["other_changes"] and not items:     # 無票空跑：其他報表仍有未核准變更，不得記 NOOP
                    raise Stop("pending", "other_changes")
                own.update(status="noop", reason=None)
            elif tip != head:
                raise Stop("pending", "blocked_by_stranded", head)
            else:
                own.update(own_report(ctx, tree, entry, files, tip, changes))
        except Stop as e:
            own.update(status=e.status, reason=e.reason, detail=e.detail)
        if own["status"] not in _DONE:
            own.update(keep(ctx, tree, entry, files, own["reason"], changes))
        items.append(own)
        track_delay(ctx, state, entry, own, left)
        for i in items:
            if i["status"] in ("foreign", "unknown", "rejected", "recovery"):
                notify(ctx, i["reason"], i["kind"])


def overall(items):
    """全部完成才回 0；有完成也有未完成回 14，不得整體報成功。"""
    open_items = [i["status"] for i in items if i["status"] not in _DONE]
    if not open_items:
        return 0
    if any(i["status"] in ("accepted", "confirmed") for i in items):
        return EXIT_PARTIAL
    return EXIT_CODE[min(open_items, key=_SEVERITY.index)]


def sync(files=None, commit_msg=None, *, entry="CLI", ctx=None):
    """回傳結果明細 dict（items 逐筆、exit 為整體退出碼）。"""
    global last_result
    files = list(files) if files else list(ENTRY_SCOPE.get(entry, []) if entry in ("Mengong", "PreMarket") else SYNC_FILES)
    tree, items = Path(BASE_DIR).resolve(), []
    result = dict(entry=entry, files=files, items=items, exit=1)
    missing = ("no_binding", "")
    if ctx is None:
        try:
            ctx = load_context()
        except Exception as e:                             # 橋接在，但載入失敗：同樣不交付，原因分開記
            missing = ("bridge_error", f"{type(e).__name__}: {e}"[:200])
    if ctx is None:
        items.append(dict(kind="own", status="denied", reason=missing[0], detail=missing[1], **keep(None, tree, entry, files, missing[0])))
        result["exit"] = overall(items)
        last_result = result
        return result
    ctx.entry, ctx.files, token = entry, files, None
    try:
        try:
            ctx.attach(lambda d: signature_ok(d, ctx.keys))
            ctx.budget.left()
        except (AttributeError, KeyError, ValueError, TypeError) as e:      # 橋接沒給期限或格式不對：不交付
            raise Stop("denied", "no_budget", str(e)[:120])
        token = _budget.set(ctx.budget)
        _sync(ctx, tree, entry, files, items)
    except Stop as e:
        items.append(dict(kind="run", status=e.status, reason=e.reason, detail=e.detail, **keep(ctx, tree, entry, files, e.reason)))      # outbox 只新增，沒拿到鎖也可留存
        if e.status == "deferred":
            notify(ctx, "run_deferred", f"{entry} 時間不足，本次沒有開始交付（{e.detail}）")
    except (OSError, subprocess.SubprocessError, KeyError, ValueError, TypeError) as e:
        items.append(dict(kind="run", status="error", reason=type(e).__name__, detail=str(e)[-200:], **keep(ctx, tree, entry, files, type(e).__name__)))
    finally:
        if token:
            _budget.reset(token)
    result["exit"] = overall(items)
    try:
        ctx.event("result", **result)
    except OSError as e:                                   # 事件紀錄寫不進去不改變交付結果
        print(f"EVENT_FAILED {type(e).__name__}", file=sys.stderr)
    last_result = result
    return result


def load_context():
    """外部橋接（核准文件、交付端、期限）。模組或設定檔找不到即回 None（停止交付）。"""
    try:
        import delivery_bridge
    except ModuleNotFoundError as e:
        if e.name == "delivery_bridge":
            return None
        raise
    return delivery_bridge.load_context()


_KIND_TEXT = {"own": "本次自有報表", "takeover": "接手滯留提交", "run": "本次執行"}
_STATUS_TEXT = {"accepted": "已接受", "confirmed": "已接受（查證）", "noop": "NOOP 無變更無滯留", "pending": "待核", "denied": "拒絕",
                "rejected": "重試耗盡", "unknown": "狀態不明", "busy": "等鎖逾時", "recovery": "有中斷待恢復",
                "foreign": "遇外來變動，已停止", "deferred": "時限或批次上限，留待下次", "error": "錯誤"}


def sync_to_github(files=None, commit_msg=None, *, entry="CLI", ctx=None):
    """介面與 V1.4 相容：全部完成或 NOOP 回 True，其餘 False。明細見 last_result。"""
    return report(sync(files, commit_msg, entry=entry, ctx=ctx)) == 0


def report(result):
    """印出逐筆結果，回傳整體退出碼。只看傳進來的這一份，不讀共用變數。"""
    print("\n🔗 git_sync.py：授權與待送狀態核對結果")
    for i in result["items"]:
        icon = "✅" if i["status"] in _DONE else "❌"
        ref = (i.get("sha") or "")[:10]
        print(f"  {icon} {_KIND_TEXT[i['kind']]} {ref} {_STATUS_TEXT[i['status']]}"
              + (f"（{i['reason']}）" if i.get("reason") else "") + (f"｜內容副本 {i['preserved']}" if i.get("preserved") else "") + ("｜⚠ 內容另存失敗" if i.get("preserve_failed") else ""))
    if result["exit"]:
        lost = any(i.get("preserve_failed") for i in result["items"])
        saved = any(i.get("preserved") for i in result["items"])
        print(f"  🔔 交付未完成，退出碼 {result['exit']}（{EXIT_NAME[result['exit']]}）。"
              + ("⚠ 內容另存失敗，目前只剩工作樹上的原檔，請先人工另存。" if lost else "未交付內容已另存副本。" if saved else "")
              + "請勿重跑產生程式；待獨立核准後再執行 git_sync.py。")
    print("SYNC_RESULT " + json.dumps(result, ensure_ascii=True))
    return result["exit"]


def _cli(argv):
    entry = "CLI"
    if argv[:1] == ["--entry"]:
        entry, argv = argv[1], argv[2:]
    return report(sync(argv or None, entry=entry))


if __name__ == "__main__":
    sys.exit(_cli(sys.argv[1:]))
