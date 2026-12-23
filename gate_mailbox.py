"""gate_mailbox.py — 產出端與交付端、核對端之間的信箱 M2（隔離版，未核准合入）

兩邊用不同的 Windows 帳號執行，只靠資料夾權限交換檔案，不開網路埠。產出端與服務端用同一份檔案。

  <信箱>/in/     產出端放請求；服務端取走
  <信箱>/out/    服務端放回覆；產出端只能讀
  <信箱>/alive.json  服務端的心跳與公開狀態；產出端只能讀

分辨「確定沒送」與「不知道」：
  服務端先把請求改名為 .taken 才開始處理；產出端等不到回覆時，先試著收回請求。
  收得回來＝服務端沒有碰過＝確定沒送；收不回來＝可能已處理＝不知道，不得重送。
"""
import json
import os
import secrets
import shutil
import time
from pathlib import Path

MAILBOX_VERSION = "M2"
MAX_BYTES = 96 * 1024 * 1024
STALE_SECONDS = 120                # 心跳超過這麼久沒更新，視為服務沒在執行
MAX_WAIT = 120                     # 請求最多只能要求等這麼久；更遠的期限視為不可信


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


class NotDelivered(Exception):
    """確定沒有被服務端處理。"""


class NoReply(Exception):
    """不知道服務端有沒有處理。"""


def unique(pairs):
    d = dict(pairs)
    if len(d) != len(pairs):
        raise ValueError("duplicate key")
    return d


def read_json(path, wait=2.0):
    """讀一份 JSON。檔案被別的程式（例如防毒掃描）短暫占用時稍後再讀，不當成內容有問題。"""
    path, end = Path(path), time.monotonic() + wait
    while True:
        try:
            if path.stat().st_size > MAX_BYTES:
                raise ValueError("too large")
            raw = path.read_bytes()
            break
        except PermissionError:
            if time.monotonic() >= end:
                raise
            time.sleep(.02)
    return json.loads(raw.decode("utf-8"), object_pairs_hook=unique)


def put(path, value, wait=2.0):
    """整份寫好、落盤，再一次換上；讀的人不會看到半份。別人正在讀時短暫重試。"""
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp-" + secrets.token_hex(4))
    with open(tmp, "wb") as f:
        f.write(json.dumps(value, ensure_ascii=False).encode("utf-8"))
        f.flush()
        os.fsync(f.fileno())
    end = time.monotonic() + wait
    while True:
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if time.monotonic() > end:
                raise
            time.sleep(.01)


class Client:
    """產出端。call() 回服務端的答覆；NotDelivered＝確定沒送，NoReply＝不知道。"""

    def __init__(self, box, poll=.02):
        self.box, self.poll = Path(box), poll

    def alive(self):
        """服務端公開狀態；沒有、讀不到或太舊回 None。"""
        try:
            a = read_json(self.box / "alive.json")
            return a if 0 <= time.time() - a["at"] + 5 <= STALE_SECONDS + 5 else None
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def call(self, body, seconds):
        start = time.monotonic()
        if self.alive() is None:
            raise NotDelivered("service-not-running")
        name = f"{time.time_ns():020d}-{os.getpid()}-{secrets.token_hex(8)}.json"
        asked, reply = self.box / "in" / name, self.box / "out" / name
        try:
            put(asked, dict(name=name, deadline=time.time() + seconds, body=body))
        except (OSError, TypeError, ValueError) as e:
            raise NotDelivered("mailbox:" + type(e).__name__)
        while True:
            try:
                a = read_json(reply, wait=0)               # 外圈本來就會再讀
                if a["name"] != name:
                    raise ValueError("name")
                return a["body"]
            except (FileNotFoundError, PermissionError):
                pass
            except (OSError, ValueError, KeyError, TypeError) as e:
                raise NoReply("reply:" + type(e).__name__)
            if time.monotonic() - start >= seconds:
                try:
                    os.remove(asked)
                except OSError:
                    raise NoReply("timeout")
                raise NotDelivered("withdrawn")
            time.sleep(self.poll)


class Server:
    """服務端。take() 取走請求；答覆後 done()。中斷留下的 .taken 在下次啟動時重新處理，處理本身必須可重複。"""

    def __init__(self, box):
        self.box, self.why = Path(box), None
        for d in ("in", "out"):
            (self.box / d).mkdir(parents=True, exist_ok=True)

    def beat(self, **info):
        put(self.box / "alive.json", dict(info, at=time.time(), pid=os.getpid()))

    def left_over(self):
        return [p.name[:-6] for p in sorted((self.box / "in").glob("*.json.taken"))]

    def take(self):
        for p in sorted((self.box / "in").glob("*.json")):
            try:
                os.replace(p, str(p) + ".taken")
            except OSError:                            # 產出端剛好收回，或正在寫
                continue
            yield p.name

    def open(self, name):
        """回 (內容, 剩餘秒數)。格式不對、太大或不是一般檔案回 (None, 0)，原因記在 why；過期回 (內容, 0)。"""
        p, self.why = self.box / "in" / (name + ".taken"), "content"
        try:
            if p.is_symlink() or p.is_dir():
                return None, 0
            m = read_json(p)
            left = float(m["deadline"]) - time.time()
            if m["name"] != name or not isinstance(m["body"], dict) or not left <= MAX_WAIT:
                return None, 0
            return m["body"], max(0.0, left)
        except (OSError, ValueError, KeyError, TypeError, RecursionError) as e:
            self.why = type(e).__name__
            return None, 0

    def reply(self, name, body):
        put(self.box / "out" / name, dict(name=name, body=body))

    def done(self, name):
        try:
            os.remove(self.box / "in" / (name + ".taken"))
        except OSError:
            pass

    def sweep(self, keep=86400):
        """只收自己寫的舊回覆。"""
        for p in (self.box / "out").glob("*.json"):
            try:
                if time.time() - p.stat().st_mtime > keep:
                    os.remove(p)
            except OSError:
                pass
