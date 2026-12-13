"""
tools/sync_agents_md.py — 由 CLAUDE.md 產生 AGENTS.md（Codex 用協作記憶檔，2026-12-13）

規則：CLAUDE.md 為唯一正本，AGENTS.md 一律由本工具產生，**不要手改 AGENTS.md**。
換名對應（沿用 2026-10-20 首版 AGENTS.md 的手工規則）：
  CLAUDE.md → AGENTS.md
  .claude   → .Codex
  Claude    → Codex（claude.ai 帳號名稱保留不換）

執行：python tools/sync_agents_md.py           # 重新產生 AGENTS.md
      python tools/sync_agents_md.py --check   # 只比對，不一致回 1（tests/run_all.py 會呼叫）
不呼叫任何 API、不推送；寫入後由 git_sync.py 或手動 commit 推送。
"""
import io
import os
import re
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "CLAUDE.md")
DST = os.path.join(ROOT, "AGENTS.md")


def render(text):
    """CLAUDE.md 全文 → AGENTS.md 全文（純函式）。"""
    text = text.replace("CLAUDE.md", "AGENTS.md").replace(".claude", ".Codex")
    return re.sub(r"Claude(?!\.ai)", "Codex", text)


def _read(path):
    with io.open(path, encoding="utf-8", newline="") as f:
        return f.read()


def is_in_sync():
    return os.path.exists(DST) and _read(DST) == render(_read(SRC))


def main(argv):
    if "--check" in argv:
        if is_in_sync():
            print("✅ AGENTS.md 與 CLAUDE.md 同步")
            return 0
        print("❌ AGENTS.md 未同步：請執行 python tools/sync_agents_md.py")
        return 1
    with io.open(DST, "w", encoding="utf-8", newline="") as f:
        f.write(render(_read(SRC)))
    print("✅ 已由 CLAUDE.md 重新產生 AGENTS.md")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
