"""C08 offline G3 contract tests. Run with python -B tests/test_g3.py."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from factory import pool_keys as K
from factory.line import quarter_pool as qp
from factory.shipping.dryrun_summary import build_dryrun_summary
from tools.go_check import check_g3
from test_quarter_pool import _doc, _tr


def summary(n):
    return {"pool_counts": {K.KEY_SELF: 9, K.KEY_HEDGE: 4, K.KEY_QUARTER: n}}


class G3(unittest.TestCase):
    def read(self, changes=(), self_ids=("2000",), history=(), day="2027-01-06"):
        with tempfile.TemporaryDirectory(dir=HERE) as td:
            path = Path(td) / "2027Q1.json"
            raw = json.dumps(_doc(changes=list(changes))).encode()
            path.write_bytes(raw)
            wl = qp.load_watchlist(str(path), None, day, self_ids=set(self_ids), transfers=history)
            self.assertEqual(raw, path.read_bytes())
            self.assertFalse(wl["fallback"], wl["errors"])
            return wl

    def check(self, wl, expected, n=19, day="2027-01-06"):
        data = summary(n)
        before = copy.deepcopy((data, wl))
        self.assertIs(check_g3(data, watchlist=wl, today=day)["pass"], expected)
        self.assertEqual((data, wl), before)

    def test_freeze(self):
        for n in (0, 18, 19, 20, 21, True, "20", None):
            with self.subTest(n=n):
                self.assertIs(check_g3(summary(n))["pass"], n == 20)
        for key in (K.KEY_SELF, K.KEY_HEDGE, K.KEY_QUARTER):
            data = summary(20)
            data["pool_counts"][key] -= 1
            self.assertIs(check_g3(data)["pass"], False)
            del data["pool_counts"][key]
            self.assertIs(check_g3(data)["pass"], False)

    def test_midquarter(self):
        wl = self.read([_tr()], history=[_tr()])
        self.assertEqual(len(wl["transfers"]), 1)
        self.assertEqual(len(qp.active_members(wl, "2027-01-06")), 19)
        self.check(wl, True)
        self.check(wl, False, 20)
        self.check(wl, False, 18)

    def test_cancel_keeps_history(self):
        self.check(self.read(self_ids=(), history=[_tr(approved_by="JW")]), True)
        self.check(self.read(self_ids=()), False)

    def test_dryrun_summary(self):
        day = "2027-01-06"
        own = ["2000"] + [str(7010 + n) for n in range(8)]
        wl = self.read([_tr()], self_ids=own)
        ids = {K.KEY_SELF: own, K.KEY_HEDGE: ["8000", "8001", "8002", "8003"],
               K.KEY_QUARTER: [m["stock_id"] for m in qp.active_members(wl, day)]}
        pools = {k: [{"stock_id": sid, "primary_pool": k} for sid in group]
                 for k, group in ids.items()}
        for fallback in (False, True):
            report = {"pools": pools, "pool_scheme": K.POOL_SCHEME,
                      "watchlist_meta": {"status": "frozen", "fallback": fallback}}
            data = build_dryrun_summary(
                report, started_at="", finished_at="", exit_code=0, status="ok",
                api_calls=0, cache_hits=0, latest_trade_date=day, pool_layers=K.POOL_LAYERS,
                legacy_membership={}, ocean_sha256_before="a", ocean_sha256_after="a")
            self.assertEqual(data["pool_counts"][K.KEY_QUARTER], 19)
            self.assertIs(check_g3(data, watchlist=wl, today=day)["pass"], not fallback)
            self.assertFalse(check_g3(data)["pass"])

    def test_pending_and_future(self):
        for wl in (self.read(), self.read([_tr(date="2027-01-07")])):
            self.assertTrue(wl["transfer_pending"])
            self.check(wl, False)
        self.check(self.read([_tr(date="2027-01-07")], self_ids=()), False)

    def test_invalid_evidence(self):
        wl = self.read([_tr()])
        for field, value in (("fallback", True), ("blocking", ["bad"]),
                             ("transfer_pending", ["2000"]), ("overlap_checked", False)):
            with self.subTest(field=field):
                self.check(dict(wl, **{field: value}), False)
        for change in (dict(approved_by="rule-X5"), dict(recorded=False),
                       dict(stock_id="9999"), dict(date="2027-01-07")):
            with self.subTest(change=change):
                self.check(dict(wl, transfers=[dict(wl["transfers"][0], **change)]), False)

    def test_dates(self):
        wl = self.read([_tr()])
        for day in ("2026-12-31", "2027-01-04", "2027-04-01"):
            self.check(wl, False, day=day)


if __name__ == "__main__":
    unittest.main(verbosity=2)
