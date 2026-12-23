import subprocess
import logging
import os
import sys
import json
from datetime import datetime

from log_setup import setup_logging

LOCAL_PATH = os.path.dirname(os.path.abspath(__file__))
RADAR_RUN_LOG = os.path.join(LOCAL_PATH, "radar_run.log")

# 2026-08-01（稽核 E1）：改用共用的輪替 logger，取代原本無輪替的 FileHandler
setup_logging('Moly 🌸')

# ============================================================
# 方案 B：本地主算核心（2026-05-04 架構重心轉移）
# 重度運算在本地端執行，GitHub 只負責展示最終戰報 JSON。
# 假日判斷由上層 C:\Moly\moly_start.ps1 統一處理，
# 本程式不重複實作 is_trading_day()，避免雙清單不同步。
#
# Git 推送邏輯統一由 radar.py 結尾呼叫的 git_sync.py 處理，
# moly.py 不重複執行 push，避免 non-fast-forward 衝突。
# ============================================================

RADAR_SCRIPT = os.path.join(LOCAL_PATH, "radar.py")


EXIT_NOT_PRODUCED = 3      # radar.py：未產出戰報
EXIT_DELIVERY_OPEN = 20    # radar.py：戰報已產出，交付未完成


def run_radar():
    """本地直接執行 radar.py（內含 git_sync.py 交付），回傳 radar.py 退出碼。"""
    logging.info("🚀 啟動本地雷達引擎...")
    logging.info(f"   執行腳本：{RADAR_SCRIPT}")

    # 以 utf-8 環境啟動子程序，並將 radar.py 全部輸出落地至 radar_run.log，
    # 避免錯誤被吞、避免 Windows cp950 造成亂碼，供事後追因。
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    # 不緩衝：radar.py 輸出即時落地，看板可即時觀看進度；
    # 且行程遭外部強制終止時（如 2026-07-10 的 0xC000013A）輸出不會隨緩衝區消失
    env["PYTHONUNBUFFERED"] = "1"

    with open(RADAR_RUN_LOG, "w", encoding="utf-8") as f:
        result = subprocess.run(
            [sys.executable, RADAR_SCRIPT],
            cwd=LOCAL_PATH,
            env=env,
            stdout=f,
            stderr=subprocess.STDOUT
        )

    if result.returncode == 0:
        logging.info("✅ 本地雷達掃描完成！戰報已產出並由 git_sync.py 完成交付。")
    elif result.returncode == EXIT_DELIVERY_OPEN:
        logging.error("=" * 60)
        logging.error("❌ 【交付未完成】掃描成功、戰報已產出，但 git_sync.py 未完成交付。")
        logging.error("   請勿重新執行 radar.py，以免覆蓋尚未交付的內容。")
        logging.error(f"   交付明細見：{RADAR_RUN_LOG}（SYNC_RESULT）；待獨立核准後接手。")
        logging.error("=" * 60)
    elif result.returncode == EXIT_NOT_PRODUCED:
        logging.error("=" * 60)
        logging.error("❌ 【未產出】radar.py 資料不足而中止，沿用前一輪戰報，未嘗試交付。")
        logging.error(f"   完整輸出見：{RADAR_RUN_LOG}")
        logging.error("=" * 60)
    else:
        logging.error("=" * 60)
        logging.error("❌ 【嚴重錯誤】radar.py 執行失敗！")
        logging.error(f"   錯誤代碼：{result.returncode}")
        logging.error(f"   完整錯誤輸出見：{RADAR_RUN_LOG}")
        logging.error("   戰報是否已產出不明：先確認沒有未交付內容，再決定是否重跑：")
        logging.error(f"   python {RADAR_SCRIPT}")
        logging.error("=" * 60)
    return result.returncode


def _is_report_fresh():
    """檢查 log_report.json 的 last_update 是否為今日，防 radar.py 假成功早退。"""
    try:
        log_path = os.path.join(LOCAL_PATH, "log_report.json")
        with open(log_path, 'r', encoding='utf-8') as f:
            report = json.load(f)
        last = report.get("last_update", "")        # "2026-06-09 21:22:10"
        return last[:10] == datetime.now().strftime("%Y-%m-%d")
    except Exception:
        return False


def _skipped_holiday():
    """例假日略過：radar.py 正常退出 0，但沒有產出也沒有交付，不應報成推送失敗。"""
    try:
        with open(os.path.join(LOCAL_PATH, "log_report.json"), 'r', encoding='utf-8') as f:
            return json.load(f).get("status") == "Skipped-Holiday"
    except Exception:
        return False


def _check_push_status():
    """
    讀取 push_status.json，回傳 push_status 欄位。

    2026-08-01（稽核 E5）起，推送狀態由 radar.py 寫入本機 sidecar，
    不再回寫 log_report.json（該檔於 git_sync 提交後即維持乾淨）。
    以 last_update 與 log_report.json 比對時效：不一致代表 sidecar 是上一輪
    的殘留（例如 radar 在寫入前被終止），回傳 UNKNOWN 觸發告警，
    避免舊的 OK 被誤讀成本輪推送成功。
    """
    try:
        status_path = os.path.join(LOCAL_PATH, "push_status.json")
        with open(status_path, 'r', encoding='utf-8') as f:
            payload = json.load(f)
        log_path = os.path.join(LOCAL_PATH, "log_report.json")
        with open(log_path, 'r', encoding='utf-8') as f:
            report = json.load(f)
        if payload.get("last_update") != report.get("last_update"):
            return "UNKNOWN（push_status.json 非本輪產出）"
        return payload.get("push_status", "UNKNOWN")
    except FileNotFoundError:
        return "UNKNOWN（找不到 push_status.json）"
    except Exception as e:
        return f"UNKNOWN（讀取失敗：{e}）"


def main():
    logging.info("=== Moly 本地主算核心啟動（方案 B）===")

    code = run_radar()
    if code == 0:
        # 第二道驗證：returncode==0 不代表戰報真的更新，需確認 log_report 為今日，
        # 否則視為 radar.py 假成功早退（2026-06-09 事件防呆）。
        if not _is_report_fresh():
            logging.error("=" * 60)
            logging.error("❌ 【假成功攔截】radar.py 回報退出碼 0，但戰報未更新為今日！")
            logging.error("   疑似 radar.py 捕捉例外後早退，戰報實際未產出。")
            logging.error(f"   完整輸出見：{RADAR_RUN_LOG}")
            logging.error(f"   先確認沒有未交付內容，再手動補救：python {RADAR_SCRIPT}")
            logging.error("=" * 60)
            code = 1
        elif _skipped_holiday():
            logging.info("📅 例假日，radar.py 未掃描、未交付。")
        else:
            push_status = _check_push_status()
            if push_status != "OK":
                logging.error("=" * 60)
                logging.error(f"❌ 【推送失敗】git_sync.py 回報狀態：{push_status}")
                logging.error("   戰報已產出，交付狀態不符；請勿重跑 radar.py，先核對交付明細。")
                logging.error("=" * 60)
                code = EXIT_DELIVERY_OPEN
            else:
                logging.info("✅ 全流程完成：雷達掃描 → 戰報產出 → GitHub 同步（由 git_sync.py 執行）")
    elif code == EXIT_DELIVERY_OPEN:
        logging.error("⚠️  產出完成、交付未完成（退出碼 20）。不需要重新掃描。")
    elif code == EXIT_NOT_PRODUCED:
        logging.error("⚠️  本次未產出戰報，未推送任何資料。請確認網路與資料來源後重試。")
    else:
        logging.error("⚠️  radar.py 異常結束，產出與交付狀態待查。")

    logging.info("=== Moly 任務結束 ===")
    return code


if __name__ == "__main__":
    sys.exit(main())
