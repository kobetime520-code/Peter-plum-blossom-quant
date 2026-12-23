"""
grace_run.py — 每日 Grace 題材分析排程執行器（任務4）
由 C:\\Moly\\grace_start.ps1 每日台灣時間 06:00 觸發
流程：執行 grace_theme_gen.py 產生 grace_theme_data.json → 呼叫 git_sync.py 推送
日誌：與 Moly 共用 moly.log（標記 [Grace]）
"""
import sys, io
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
else:
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

import os
import logging
import subprocess

from log_setup import setup_logging

LOCAL_PATH = os.path.dirname(os.path.abspath(__file__))

# 2026-08-01（稽核 E1）：改用共用的輪替 logger，取代原本無輪替的 FileHandler
setup_logging('Moly 🌸 [Grace]')

GENERATOR = os.path.join(LOCAL_PATH, "grace_theme_gen.py")
GIT_SYNC = os.path.join(LOCAL_PATH, "git_sync.py")


def main():
    logging.info("=== Grace 題材分析排程啟動（每日 06:00）===")

    logging.info("🎯 執行 grace_theme_gen.py ...")
    gen = subprocess.run([sys.executable, GENERATOR], cwd=LOCAL_PATH,
                         encoding="utf-8", errors="replace")
    if gen.returncode != 0:
        logging.error("❌ grace_theme_gen.py 執行失敗（返回碼 %s），本次不推送。", gen.returncode)
        logging.info("=== Grace 排程結束（失敗）===")
        return 3                # 未產出
    logging.info("✅ grace_theme_data.json 產生完成。")

    logging.info("🔗 呼叫 git_sync.py 推送題材分析 ...")
    push = subprocess.run([sys.executable, GIT_SYNC, "--entry", "Grace"], cwd=LOCAL_PATH,
                          encoding="utf-8", errors="replace")
    if push.returncode == 0:
        logging.info("✅ 題材分析已推送至 GitHub main。")
    else:
        logging.error("❌ 題材分析已產出，交付未完成（返回碼 %s）；請勿重跑產生程式，待獨立核准後接手", push.returncode)

    logging.info("=== Grace 排程結束 ===")
    return 0 if push.returncode == 0 else 20


if __name__ == "__main__":
    sys.exit(main())
