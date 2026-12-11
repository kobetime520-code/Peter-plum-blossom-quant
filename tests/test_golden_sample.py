"""
tests/test_golden_sample.py — V9.8 P0 黃金樣本回歸比對（V10 藍圖 02_Right §6）

性質：全離線。讀 tests/fixtures/golden_v98.json（factory/ 重構前以 V9.8 radar.py 凍結），
      以目前的 radar 模組重跑同一批案例，逐欄比對：
        既有欄位必須 100% 一致（含型別）、只允許新增欄位；例外型別也須一致。
執行：python tests/run_all.py     （或 python tests/test_golden_sample.py）
"""
import json
import os
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import golden_common as gc

FIXTURE = os.path.join(ROOT, "tests", "fixtures", "golden_v98.json")


def main():
    import radar
    with open(FIXTURE, encoding="utf-8") as f:
        golden = json.load(f)
    cases = golden["cases"]
    actual = gc.run_cases(radar, golden["inputs"], cases)

    failures = []
    fn_counts = {}
    for i, (c, a) in enumerate(zip(cases, actual)):
        fn_counts[c["fn"]] = fn_counts.get(c["fn"], 0) + 1
        diffs = gc.compare(c["expected"], a)
        if diffs:
            failures.append((i, c["fn"], diffs[:3]))

    print(f"\n[黃金樣本] 基準 {golden['meta']['engine']}（凍結於 {golden['meta']['built_at']}）"
          f"：{len(cases)} 案例、{len(fn_counts)} 個函式")
    if failures:
        for i, fn, diffs in failures[:10]:
            print(f"  ❌ #{i} {fn}：{'；'.join(diffs)}")
        raise AssertionError(f"黃金樣本不一致：{len(failures)}/{len(cases)} 案例")
    print(f"  ✅ {len(cases)}/{len(cases)} 案例既有欄位 100% 一致")
    return len(cases)


if __name__ == "__main__":
    main()
