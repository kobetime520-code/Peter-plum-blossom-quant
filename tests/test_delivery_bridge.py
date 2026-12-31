"""
tests/test_delivery_bridge.py — 正式橋接（delivery_bridge／gate_mailbox）離線測試

性質：純離線。只用暫存資料夾裡的信箱和一個沒有遠端的本機庫；不讀正式設定檔，也不會找到正式的交付端。
執行：python tests/test_delivery_bridge.py（或 python tests/run_all.py）

涵蓋範圍：
  ① 沒有設定檔＝沒有橋接；設定檔壞掉要報錯，不能當成沒有橋接
  ② 對方沒在執行、逾時沒人收 → 確定沒送；已被收走卻沒回覆 → 不知道
  ③ 正常一問一答；不是自己的請求不會收到回覆
  ④ 打包的物件逐一重算編號都相符，而且只含這一筆帶來的新物件
"""
import base64
import hashlib
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["DREAMSTOCK_BRIDGE_CONFIG"] = str(ROOT / "tests" / "no_such_bridge.json")
import delivery_bridge
import gate_mailbox

_checks = 0


def ok(cond, msg):
    global _checks
    _checks += 1
    if not cond:
        raise AssertionError(msg)
    print(f"  ✅ {msg}")


def outcome(fn):
    try:
        return fn()
    except Exception as e:
        return type(e).__name__


def test_config(tmp):
    print("\n── ① 設定檔 ──")
    ok(delivery_bridge.load_context() is None, "沒有設定檔：沒有橋接")
    bad = tmp / "bad.json"
    bad.write_text("{", encoding="utf-8")
    keep, os.environ["DREAMSTOCK_BRIDGE_CONFIG"] = os.environ["DREAMSTOCK_BRIDGE_CONFIG"], str(bad)
    try:
        ok(isinstance(outcome(delivery_bridge.load_context), str), "設定檔壞掉：報錯")
    finally:
        os.environ["DREAMSTOCK_BRIDGE_CONFIG"] = keep


def test_mailbox(tmp):
    print("\n── ②③ 信箱 ──")
    box = tmp / "box"
    client = gate_mailbox.Client(box)
    ok(outcome(lambda: client.call(dict(cmd="x"), 1)) == "NotDelivered", "對方沒在執行：確定沒送")
    server = gate_mailbox.Server(box)
    server.beat(service="test")
    ok(outcome(lambda: client.call(dict(cmd="x"), .4)) == "NotDelivered" and not list((box / "in").iterdir()), "逾時沒人收：收回請求，確定沒送")

    def serve(answer):
        end = time.monotonic() + 5
        while time.monotonic() < end:
            for name in server.take():
                q, left = server.open(name)
                if answer and left > 0:
                    server.reply(name, dict(echo=q["cmd"]))
                    server.done(name)
                return
            time.sleep(.01)
    t = threading.Thread(target=serve, args=(True,))
    t.start()
    got = outcome(lambda: client.call(dict(cmd="hello"), 5))
    t.join()
    ok(got == dict(echo="hello"), "一問一答")
    t = threading.Thread(target=serve, args=(False,))
    t.start()
    got = outcome(lambda: client.call(dict(cmd="hello"), .6))
    t.join()
    ok(got == "NoReply", "已被收走卻沒回覆：不知道，不能當成沒送")


def test_pack(tmp):
    print("\n── ④ 打包 ──")
    repo = tmp / "repo"
    repo.mkdir()

    def git(*a):
        return subprocess.run(["git", *a], cwd=repo, capture_output=True, check=True).stdout.decode().strip()
    git("init", "-q", "-b", "main")
    for k, v in (("user.name", "test"), ("user.email", "test@example.com"), ("core.autocrlf", "false"), ("commit.gpgsign", "false")):
        git("config", k, v)
    (repo / "old.json").write_text("{}\n", encoding="utf-8", newline="\n")
    git("add", ".")
    git("commit", "-qm", "one")
    base = git("rev-parse", "HEAD")
    (repo / "new.json").write_text("{\"v\": 1}\n", encoding="utf-8", newline="\n")
    git("add", ".")
    git("commit", "-qm", "two")
    rows = delivery_bridge.pack(repo, base, git("rev-parse", "HEAD"))
    ok(sorted(r["type"] for r in rows) == ["blob", "commit", "tree"], "只含這一筆的提交、目錄與新檔案")
    ok(all(hashlib.sha1(f"{r['type']} {len(b)}\0".encode() + b).hexdigest() == r["oid"] for r in rows for b in [base64.b64decode(r["data"])]), "每個物件重算編號都相符")


def main():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        for i, test in enumerate((test_config, test_mailbox, test_pack)):
            tmp = Path(d).resolve() / str(i)
            tmp.mkdir()
            test(tmp)
    print(f"\n🎉 全部 {_checks} 項橋接測試通過（未碰正式設定與交付端）")


if __name__ == "__main__":
    main()
