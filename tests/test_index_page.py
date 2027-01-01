"""首頁 index.html 離線測試：用 Node 執行頁面主程式（極簡 DOM 替身），比對新舊兩種戰報畫出的內容。
新戰報由 test_v10_pools 的替身行情產生，不連網。執行：python -B tests/test_index_page.py"""
import copy
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

import test_v10_pools as TV                               # noqa: E402
from factory import config as C                           # noqa: E402
from factory import pool_keys as K                        # noqa: E402
from factory.line.report_2027q1 import quarter_progress   # noqa: E402

BUY, WATCH = TV.BUY, TV.WATCH
PAGE = os.path.join(ROOT, "index.html")
PROBE = os.path.join(ROOT, "tests", "index_page_probe.js")
ORDER = ["核心層", K.KEY_SELF, K.KEY_QUARTER, "戰術層", K.KEY_THEME_LINE, K.KEY_MOMENTUM, "避險層", K.KEY_HEDGE,
         "觀察層", K.KEY_RESERVE, K.KEY_MIGRATION]
HOL = {"2027-01-01", "2027-02-02", "2027-02-03", "2027-02-04", "2027-02-05", "2027-02-08", "2027-02-09", "2027-02-10",
       "2027-03-01"}
BAD = re.compile(r"undefined|NaN|\bnull\b|\[object")


def draw(report, *args):
    """回傳頁面各區塊的 HTML。args＝mobile／-、檢視模式。"""
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "r.json")
        with open(p, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False)
        r = subprocess.run([shutil.which("node"), PROBE, PAGE, p, *args], capture_output=True, encoding="utf-8", timeout=60)
    if r.returncode:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout)


def buys(html):
    return len(re.findall(r'class="(?:card|compact-row) is-buy"', html))


def kpi(out):
    return int(re.search(r'id="kpi-buy">(\d+)<', out["kpi-bar"]).group(1))


@unittest.skipUnless(shutil.which("node"), "找不到 node，首頁測試未執行")
class Page(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.env = TV.frozen_dir()
        cls.rep = TV.run_radar(cls.env.root)[0]
        cls.out = draw(cls.rep)

    @classmethod
    def tearDownClass(cls):
        cls.env.doCleanups()

    def new(self):
        return copy.deepcopy(self.rep)

    def clean(self, out):
        self.assertEqual(out["errors"], [])
        self.assertIsNone(BAD.search(json.dumps({k: v for k, v in out.items() if k != "sorts"}, ensure_ascii=False)))

    def test_shadow_card_names_formal_signal(self):
        """影子卡加註正式訊號來自哪一池；停用或非正式的卡不算，正式池的卡不加註，買入數不變。"""
        r = self.new()
        line, mom = r["pools"][K.KEY_THEME_LINE], r["pools"][K.KEY_MOMENTUM]
        base = copy.deepcopy(line[0] if line else mom[0])
        shadow = dict(base, stock_id="9001", action=WATCH, line_action=BUY, signal_mode="shadow")
        alone = dict(shadow, stock_id="9002")
        r["pools"][K.KEY_THEME_LINE] = [shadow, alone]
        live = dict(base, stock_id="9001", action=BUY, signal_mode="live")
        r["pools"][K.KEY_MOMENTUM] = [live]
        r["pools"][K.KEY_RESERVE] = [dict(live, signal_mode="none")]
        out = draw(r)
        self.clean(out)
        name = "動能"
        self.assertEqual(out["main"].count("正式訊號："), 1)
        self.assertIn(f"正式訊號：{name}・買入加碼", out["pools"][K.KEY_THEME_LINE]["body"])
        self.assertNotIn("正式訊號：", out["pools"][K.KEY_MOMENTUM]["body"])
        r["pools"][K.KEY_MOMENTUM] = [dict(live, signal_paused=True)]
        self.assertNotIn("正式訊號：", draw(r)["main"])

    def test_order_and_open_state(self):
        self.assertEqual(self.out["order"], ORDER)
        self.assertEqual(self.out["open"], [K.KEY_SELF, K.KEY_QUARTER, K.KEY_THEME_LINE, K.KEY_MOMENTUM])
        self.assertEqual(len(self.out["nav"]), len(K.POOLS_IN_REPORT) + 2)
        self.assertIn("2027Q1 新池", self.out["lh-scheme"])
        self.clean(self.out)

    def test_every_card_is_shown(self):
        for key, cards in self.rep["pools"].items():
            body = self.out["pools"][key]["body"]
            for c in cards:
                self.assertIn(f'data-flip="{c["stock_id"]}"', body, key)

    def test_buy_count_equals_live_buy_cards(self):
        want = sum(c["action"] == BUY and c["signal_mode"] == "live" for v in self.rep["pools"].values() for c in v)
        self.assertGreater(want, 0)
        self.assertEqual(kpi(self.out), want)
        self.assertEqual(sum(buys(p["body"]) for p in self.out["pools"].values()), want)

    def test_shadow_never_looks_like_buy(self):
        """即使 action 誤帶買入，影子池也不得畫成正式買入，也不計入 KPI。"""
        rep = self.new()
        for c in rep["pools"][K.KEY_THEME_LINE]:
            c["action"] = BUY
        for view in ("card", "compact"):
            out = draw(rep, "-", view)
            body = out["pools"][K.KEY_THEME_LINE]["body"]
            self.assertEqual(buys(body), 0)
            self.assertNotIn("買入加碼", body)
            self.assertIn("影子・買入", body)
            self.assertIn("is-shadow", body)
            self.assertEqual(kpi(out), kpi(self.out))
        self.assertIn("影子訊號池", self.out["pools"][K.KEY_THEME_LINE]["head"])

    def test_card_and_pool_mode_take_the_safer_one(self):
        rep = self.new()
        rep["pool_meta"][K.KEY_QUARTER]["signal_mode"] = "shadow"
        for c in rep["pools"][K.KEY_SELF]:
            c["signal_mode"] = "???"
        out = draw(rep)
        self.assertEqual(buys(out["pools"][K.KEY_QUARTER]["body"]), 0)
        self.assertEqual(buys(out["pools"][K.KEY_SELF]["body"]), 0)
        self.assertIn("不產生訊號", out["pools"][K.KEY_SELF]["body"])

    def test_watch_pools_have_no_signal_or_chip(self):
        for key in (K.KEY_RESERVE, K.KEY_MIGRATION):
            body = self.out["pools"][key]["body"]
            for word in ("買入", "籌碼評級", "操作決策", "總法人"):
                self.assertNotIn(word, body)
        self.assertIn("#21", self.out["pools"][K.KEY_RESERVE]["body"])
        self.assertIn("04-01 移除", self.out["pools"][K.KEY_MIGRATION]["body"])

    def test_quarter_table(self):
        body = self.out["pools"][K.KEY_QUARTER]["body"]
        c = self.rep["pools"][K.KEY_QUARTER][0]
        for text in (c["reason"], f'{c["freeze_price"]:.2f}', f'{c["q_score"]["total"]:.1f}', "候補前 3：#21", "非買賣建議"):
            self.assertIn(text, body)
        self.assertIn("凍結日 2026-12-31", self.out["pools"][K.KEY_QUARTER]["head"])

    def test_empty_tactical_pools_show_funnel(self):
        rep = self.new()
        rep["pools"][K.KEY_THEME_LINE] = rep["pools"][K.KEY_MOMENTUM] = []
        rep["run_stats"]["theme_line"].update(x1=1, liquidity=3, ma30=40, ma5=14, heat=10, a1=0, a2=0, passed=0, picked=0)
        rep["run_stats"]["momentum"].update(entered=9, gates={"stale": 1, "chip": 6, "rsi": 2}, before_cap=0, after_cap=0)
        out = draw(rep)
        line, mom = (out["pools"][k]["body"] for k in (K.KEY_THEME_LINE, K.KEY_MOMENTUM))
        self.assertEqual([int(n) for n in re.findall(r"<b>(\d+)", line)], [68, 67, 64, 24, 10, 0, 0, 0, 0])
        self.assertEqual([int(n) for n in re.findall(r"<b>(\d+)", mom)], [9, 8, 2, 0, 0])
        self.assertEqual((line.count("is-zero"), mom.count("is-zero")), (1, 1))
        self.assertIn("今天兩個戰術池都沒有個股", out["main"])
        self.clean(out)
        del rep["run_stats"]
        self.assertIn("今日題材面無符合條件個股", draw(rep)["pools"][K.KEY_THEME_LINE]["body"])

    def test_funnel_ends_at_reported_count(self):
        t = self.rep["run_stats"]["theme_line"]
        self.assertEqual(t["universe"] - sum(t[g] for g in ("x1", "liquidity", "ma30", "ma5", "heat", "a1", "a2")), t["passed"])
        m = self.rep["run_stats"]["momentum"]
        self.assertEqual(m["entered"] - sum(m["gates"].values()), m["before_cap"])

    def test_missing_watchlist(self):
        path = os.path.join(self.env.w, "2027Q1.json")
        os.rename(path, path + ".off")
        try:
            rep = TV.run_radar(self.env.root)[0]
        finally:
            os.rename(path + ".off", path)
        out = draw(rep)
        self.assertIn("季度精選名單讀取失敗", out["pools"][K.KEY_QUARTER]["body"])
        self.clean(out)

    def test_previous_quarter_list_gives_no_signal(self):
        rep = self.new()
        rep["watchlist_meta"].update(fallback=True, quarter="2026Q4", blocking=["當季無效：file_missing"])
        for c in rep["pools"][K.KEY_QUARTER]:
            c.update(signal_mode="none", action=WATCH)
        q = draw(rep)["pools"][K.KEY_QUARTER]
        self.assertIn("沿用 2026Q4 名單", q["head"])
        self.assertEqual(buys(q["body"]), 0)
        self.assertNotIn("影子・", q["body"])

    def test_changes_are_listed(self):
        rep = self.new()
        rep["watchlist_meta"]["changes"] = [{"date": "2027-02-11", "type": "remove", "stock_id": "9999", "trigger": "X5",
                                             "replaced_by": None}]
        self.assertIn("2027-02-11 剔除 9999", draw(rep)["pools"][K.KEY_QUARTER]["body"])

    def test_filters(self):
        tiger, event = self.out["filters"].values()
        qualified = [c["stock_id"] for v in self.rep["pools"].values() for c in v if (c.get("persistence_badge") or {}).get("qualified")]
        self.assertEqual(re.findall(r'<div class="card[^>]*data-flip="(\w+)"', tiger), qualified)
        self.assertEqual(len(re.findall(r'<div class="card[^>]*data-flip', event)), 4)
        self.assertIn("此篩選條件下無個股", tiger)

    def test_voyage_strip(self):
        rep = self.new()
        rep["quarter_meta"] = quarter_progress("2027Q1", "2027-03-19", HOL, C.QUARTER_REVIEW_START, C.QUARTER_MILESTONES)
        out = draw(rep)
        self.assertIn("第 <b>47</b>／55 交易日，剩 <b>8</b> 日", out["voyage"])
        self.assertIn("檢討期 第 2／14 天", out["voyage"])
        self.assertIn('id="kpi-left">8<', out["kpi-bar"])
        rep["quarter_meta"] = quarter_progress("2027Q1", "2027-03-19", None)
        out = draw(rep)
        self.assertIn("日曆天", out["voyage"] + out["kpi-bar"])
        self.clean(out)
        del rep["quarter_meta"]
        out = draw(rep)
        self.assertEqual(out["voyage"], "")
        self.clean(out)

    def test_unknown_pool_is_not_dropped(self):
        rep = self.new()
        rep["pools"]["未來池"] = [dict(rep["pools"][K.KEY_MOMENTUM][0])]
        out = draw(rep)
        self.assertEqual(out["order"][-2:], ["未分類", "未來池"])
        self.assertEqual(buys(out["pools"]["未來池"]["body"]), 0)       # 沒有 pool_meta 就不當成正式訊號

    def test_reverse_etf_label_stays_visible_on_phone(self):
        body = self.out["pools"][K.KEY_HEDGE]["body"]
        for block in re.findall(r'class="stock-badges bdg27">(.*?)</div>', body, re.S):
            first = "".join(re.findall(r'<span class="tag.*?</span>', block)[:2])
            self.assertRegex(first, "原型|槓桿|反向")

    def test_search_uses_pool_rules(self):
        self.assertNotIn("undefined", self.out["search"])
        sid = self.rep["pools"][K.KEY_RESERVE][0]["stock_id"]
        self.assertIn(sid, self.out["search"])

    def test_old_report_keeps_old_page(self):
        with open(os.path.join(ROOT, "plum_blossom_data.json"), encoding="utf-8") as f:
            old = json.load(f)
        if old.get("pool_scheme"):
            self.skipTest("現行戰報已是新格式")
        out = draw(old)
        self.assertEqual(out["voyage"], "")
        self.assertEqual(out["filters"], {})
        self.assertIn("V9.8 舊池", out["lh-scheme"])
        shown = [k for k in out["pools"]]
        self.assertEqual(set(shown), {k for k, v in old["pools"].items() if v})
        self.assertEqual(int(out["kpi-buy"]), sum(c["action"] == BUY for v in old["pools"].values() for c in v))
        for word in ("pool27", "影子", "q-row", "bdg27"):
            self.assertNotIn(word, out["main"])
        self.assertEqual(out["errors"], [])


class Static(unittest.TestCase):
    def test_keys_match_python(self):
        with open(PAGE, encoding="utf-8") as f:
            text = f.read()
        block = re.search(r"const P27 = \{(.*?)\n        \};", text, re.S).group(1)
        self.assertEqual(set(re.findall(r"^\s+'([^']+)': \{ chop", block, re.M)), set(K.POOLS_IN_REPORT))
        self.assertTrue(text.rstrip().endswith("</html>"))

    def test_quarter_progress(self):
        def at(d, hol=HOL):
            q = quarter_progress("2027Q1", d, hol, C.QUARTER_REVIEW_START, C.QUARTER_MILESTONES)
            return q["trading_days_elapsed"], q["trading_days_left"]
        self.assertEqual([at(d) for d in ("2026-12-31", "2027-01-04", "2027-02-10", "2027-02-11", "2027-03-31", "2027-04-01")],
                         [(0, 55), (1, 54), (21, 34), (22, 33), (55, 0), (55, 0)])
        self.assertEqual(at("2027-01-04", None), (None, None))
        self.assertEqual(at("2027-01-04", {"2026-01-01"}), (None, None))      # 假日檔沒有當年度，不推估
        q = quarter_progress("2027Q1", "2027-01-04", HOL, C.QUARTER_REVIEW_START, C.QUARTER_MILESTONES)
        self.assertEqual((q["start"], q["end"], q["closures"]),
                         ("2027-01-04", "2027-03-31", [{"from": "2027-02-02", "to": "2027-02-10"}]))
        self.assertEqual(len(q["milestones"]), len(C.QUARTER_MILESTONES))


if __name__ == "__main__":
    unittest.main(verbosity=1)
