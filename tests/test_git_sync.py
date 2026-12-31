"""
tests/test_git_sync.py — git_sync V1.7 離線回歸測試（V9.9 改寫）

性質：純離線。只在暫存目錄建一個沒有遠端的本機庫；不 clone、不 push、不碰專案 repo。
執行：python tests/test_git_sync.py（或 python tests/run_all.py）

為什麼改寫：V9.8 版測的是 V1.4「無變更也自動補推滯留提交」。V1.7 起每一筆交付都要有獨立核准，
沒有正式橋接就完全不送，所以舊的 ①③④⑤ 不再是正確行為。這裡只守住「沒有橋接時」的行為；
有核准、拒收重試、接手滯留、並行與中斷恢復，要用交付測試環境驗證，不在這支範圍。

涵蓋範圍：
  ① 沒有橋接 → 回報失敗、退出碼 10、不提交、不改工作樹，內容另存副本且位元組相同
  ② 重跑：內容相同不重複存；內容改變另存新的，舊副本保留
  ③ 不屬於該入口的檔案不代管；預設清單依入口而定
  ④ 退出碼彙總：全部完成才是 0，部分完成是 14，其餘取最嚴重者
  ⑤ 重試次數與間隔沿用 V1.4；原始碼沒有任何傳輸類 Git 指令
"""
import ast
import io
import os
import subprocess
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
# 正式電腦裝好橋接後，離線測試也不得找到它：一律指向不存在的設定檔（run_all 會先匯入本檔，整批都適用）
os.environ["DREAMSTOCK_BRIDGE_CONFIG"] = str(ROOT / "tests" / "no_such_bridge.json")
import git_sync

_checks = 0


def ok(cond, msg):
    global _checks
    _checks += 1
    if not cond:
        raise AssertionError(msg)
    print(f"  ✅ {msg}")


def git(cwd, *args):
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def make_repo(root):
    repo = Path(root).resolve() / "work"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    for k, v in (("user.name", "test"), ("user.email", "test@example.com"), ("core.autocrlf", "false"), ("commit.gpgsign", "false")):
        git(repo, "config", k, v)
    for name in ("plum_blossom_data.json", "premarket_brief.json", "mengong_summary.json"):
        (repo / name).write_text('{"v": 0}\n', encoding="utf-8", newline="\n")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "init")
    return repo


def copies(repo):
    box = repo / ".git" / "dreamstock-sync" / "outbox"
    return {d.name: {p.name: p.read_bytes() for p in d.iterdir() if p.name != "meta.json"} for d in box.iterdir()} if box.is_dir() else {}


def sync(files, entry):
    text = io.StringIO()
    with redirect_stdout(text):
        done = git_sync.sync_to_github(files=files, commit_msg="auto", entry=entry)
    return done, git_sync.last_result, text.getvalue()


def test_no_bridge(repo):
    print("\n── ① 沒有橋接：不送、不提交，內容另存 ──")
    head, new = git(repo, "rev-parse", "HEAD"), b'{"v": 1}\n'
    (repo / "plum_blossom_data.json").write_bytes(new)
    done, r, text = sync(["plum_blossom_data.json"], "Daily")
    ok(done is False and r["exit"] == 10, "回報失敗，退出碼 10")
    ok([(i["status"], i["reason"]) for i in r["items"]] == [("denied", "no_binding")], "原因是沒有橋接")
    ok("交付未完成" in text and "請勿重跑產生程式" in text, "訊息說明交付未完成、不要重跑")
    ok(git(repo, "rev-parse", "HEAD") == head and git(repo, "stash", "list") == "", "沒有新提交、沒有 stash")
    ok((repo / "plum_blossom_data.json").read_bytes() == new, "工作樹上的新內容沒有被動到")
    ok(list(copies(repo).values()) == [{"plum_blossom_data.json": new}], "另存一份，位元組相同")


def test_repeat(repo):
    print("\n── ② 重跑不重複存，也不覆蓋舊副本 ──")
    first = copies(repo)
    sync(["plum_blossom_data.json"], "Daily")
    ok(copies(repo) == first, "內容相同：副本不增加")
    (repo / "plum_blossom_data.json").write_bytes(b'{"v": 2}\n')
    sync(["plum_blossom_data.json"], "Daily")
    now = copies(repo)
    ok(len(now) == 2 and all(now[k] == v for k, v in first.items()), "內容改變：另存新的，舊副本原樣保留")


def test_scope(repo):
    print("\n── ③ 各入口只碰自己的檔案 ──")
    before = set(copies(repo))
    (repo / "premarket_brief.json").write_bytes(b'{"v": 3}\n')
    (repo / "mengong_summary.json").write_bytes(b'{"v": 3}\n')
    done, r, _ = sync(["premarket_brief.json", "mengong_summary.json"], "PreMarket")
    new = [v for k, v in copies(repo).items() if k not in before]
    ok(done is False and [sorted(x) for x in new] == [["premarket_brief.json"]], "盤前班不代管孟恭的檔案")
    ok(sync(None, "PreMarket")[1]["files"] == ["premarket_brief.json"], "盤前班的預設清單只有簡報")
    ok(sync(None, "Daily")[1]["files"] == git_sync.SYNC_FILES, "每日班的預設清單與 V1.4 相同")


def test_exit_codes():
    print("\n── ④ 退出碼彙總 ──")
    code = lambda *s: git_sync.overall([dict(status=x) for x in s])
    ok(code() == code("accepted", "noop", "confirmed") == 0, "全部完成或無事可做 → 0")
    ok(code("accepted", "pending") == 14, "有完成也有未完成 → 14，不報成功")
    ok(code("pending", "unknown") == 12 and code("busy", "recovery") == 15, "都沒完成 → 取最嚴重者")
    ok(all(git_sync.EXIT_CODE[s] != 0 for s in git_sync._SEVERITY), "任何未完成狀態都不是 0")


def test_static():
    print("\n── ⑤ 重試設定與傳輸指令 ──")
    ok(git_sync.PUSH_RETRY_DELAYS == (15, 45, 90), "重試間隔與 V1.4 相同，最多 4 次")
    tree = ast.parse((ROOT / "git_sync.py").read_text(encoding="utf-8"))
    words = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    ok(not words & {"push", "pull", "fetch", "clone", "merge", "rebase", "ls-remote", "remote"}, "沒有任何傳輸類 Git 指令")


def main():
    global _checks
    _checks = 0
    print("🧪 git_sync V1.7 離線回歸測試")
    saved = git_sync.BASE_DIR, git_sync.load_context
    with tempfile.TemporaryDirectory(prefix="gitsync_test_", ignore_cleanup_errors=True) as td:
        repo = make_repo(td)
        git_sync.BASE_DIR, git_sync.load_context = str(repo), lambda: None      # 模擬沒有正式橋接，不受執行環境影響
        try:
            for t in (test_no_bridge, test_repeat, test_scope):
                t(repo)
        finally:
            git_sync.BASE_DIR, git_sync.load_context = saved
    test_exit_codes()
    test_static()
    print(f"\n✅ git_sync 全數通過：{_checks} 項斷言")
    return 0


if __name__ == "__main__":
    sys.exit(main())
