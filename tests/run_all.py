"""
tests/run_all.py — 離線測試批次入口（稽核 D3）

執行：python tests/run_all.py
性質：全程離線 —— 不呼叫 FinMind、不連 yfinance、不推送。可安全於任何時間執行。

納入批次：
  test_gates.py      V9.x 選股閘門回歸測試（純假資料）
  test_git_sync.py   git_sync 推送流程回歸測試（暫存 bare repo 當 origin，不碰 GitHub）
  test_premarket.py  V9.8 盤前班（B5：只排序／確認／警示，不產生新買入、不改寫戰報）
  test_golden_sample.py  V9.8 P0 黃金樣本（factory/ 重構前凍結；既有欄位 100% 一致、只允許新增欄位）
  test_signal_backtest.py  V9.9 歷史訊號回測 replay_loader（暫存 git repo 手造戰報，零 API）
  test_data_audit.py       V9.9 回測資料品質稽核（手造價格序列：缺日／價差／跳空／停牌回溯，零 API）
  test_mengong_logs.py     孟恭歷史航跡典藏庫週更（mengong_auto V2.2；手造 RSS，不連網、不寫檔）
  test_pool_keys.py        2027Q1 L1 池鍵骨架、LEGACY 凍結、主身分參數化、replay_loader／grace 新舊鍵相容（RT5／RT6）
  test_dry_run.py          2027Q1 L2 乾跑模式 RADAR_DRY_RUN=1（替身端到端跑 radar.main，零 API、不寫主工作樹）
  tools/sync_agents_md.py  AGENTS.md 是否與 CLAUDE.md 同步（--check；不同步請執行該工具重新產生）

不納入批次（需連網，請手動執行）：
  manual_atr_stop.py        ATR×2 動態停損實測（yfinance 抓真實股價）
  manual_market_regime.py   大盤環境實測（yfinance 抓 ^TWII）
  verify_v89.py             戰報輸出唯讀驗收（須先有當日戰報，非邏輯回歸測試）
"""
import sys
import os
import traceback

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import test_gates
import test_git_sync
import test_golden_sample
import test_premarket
import test_signal_backtest
import test_data_audit
import test_mengong_logs
import test_pool_keys
import test_dry_run

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))
import sync_agents_md


def _check_agents_md():
    assert sync_agents_md.is_in_sync(), "AGENTS.md 未同步：請執行 python tools/sync_agents_md.py"
    print("✅ AGENTS.md 與 CLAUDE.md 同步")

SUITES = [
    ("V9.x 閘門回歸", test_gates.main),
    ("git_sync 推送流程", test_git_sync.main),
    ("V9.8 黃金樣本", test_golden_sample.main),
    ("V9.8 盤前班", test_premarket.main),
    ("V9.9 訊號回測讀取器", test_signal_backtest.main),
    ("V9.9 資料品質稽核", test_data_audit.main),
    ("孟恭典藏庫週更", test_mengong_logs.main),
    ("2027Q1 池鍵骨架／新舊鍵相容", test_pool_keys.main),
    ("2027Q1 乾跑模式", test_dry_run.main),
    ("AGENTS.md 同步", _check_agents_md),
]


def main():
    failed = []
    for name, run in SUITES:
        try:
            run()
        except Exception:
            failed.append(name)
            print(f"\n❌ {name} 失敗：")
            traceback.print_exc()

    print()
    if failed:
        print(f"❌ 共 {len(failed)} 組測試未通過：{'、'.join(failed)}")
        return 1
    print(f"🎉 全部 {len(SUITES)} 組離線測試通過")
    return 0


if __name__ == "__main__":
    sys.exit(main())
