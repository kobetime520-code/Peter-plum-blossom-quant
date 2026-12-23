"""
backtest_run.py — 每週回測排程執行器（任務1）
用途：每週六由 C:\\Moly\\backtest_start.ps1 觸發
流程：執行 backtest_generator.py 產生 backtest_report.json → 呼叫 git_sync.py 推送
日誌：與 Moly 共用 moly.log（標記 [Backtest]）
"""
import sys
import io

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
else:
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

import os
import logging
import subprocess

from log_setup import setup_logging

LOCAL_PATH = os.path.dirname(os.path.abspath(__file__))

# 2026-08-01（稽核 E1）：改用共用的輪替 logger，取代原本無輪替的 FileHandler
setup_logging('Moly 🌸 [Backtest]')

GENERATOR = os.path.join(LOCAL_PATH, "backtest_generator.py")
GIT_SYNC = os.path.join(LOCAL_PATH, "git_sync.py")


def main():
    logging.info("=== 每週回測排程啟動（每週六 06:00）===")

    # Step 1：產生回測報告
    logging.info("📊 執行 backtest_generator.py ...")
    gen = subprocess.run(
        [sys.executable, GENERATOR], cwd=LOCAL_PATH,
        encoding="utf-8", errors="replace",
    )
    if gen.returncode != 0:
        logging.error("❌ backtest_generator.py 執行失敗（返回碼 %s），本次不推送。", gen.returncode)
        logging.info("=== 回測排程結束（失敗）===")
        return 3                # 未產出

    logging.info("✅ backtest_report.json 產生完成。")

    # Step 2：推送（重用 git_sync.py，含 rebase/衝突處理）
    logging.info("🔗 呼叫 git_sync.py 推送回測報告 ...")
    push = subprocess.run(
        [sys.executable, GIT_SYNC, "--entry", "Weekly"], cwd=LOCAL_PATH,
        encoding="utf-8", errors="replace",
    )
    if push.returncode == 0:
        logging.info("✅ 回測報告已推送至 GitHub main。")
    else:
        logging.error("❌ 回測報告已產出，交付未完成（返回碼 %s）；請勿重跑產生程式，待獨立核准後接手", push.returncode)

    logging.info("=== 回測排程結束 ===")
    return 0 if push.returncode == 0 else 20


if __name__ == "__main__":
    sys.exit(main())
