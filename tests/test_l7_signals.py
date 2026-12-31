"""Offline regression for the 12/20 L7 signal slice. No report generation."""
import copy
import unittest

import test_2027q1_p0_expectations as p
from factory import pool_keys as K


def buy(mode="live"):
    return p._card("3010", "買入加碼", signal_mode=mode)


def brief(pools):
    return p._brief(dict(last_updated="2027-01-03", pool_scheme=K.POOL_SCHEME,
                         pools=pools, theme_watch={}))


class SignalTests(unittest.TestCase):
    def test_order_and_source(self):
        shadow = buy("shadow")
        shadow["strength_score"] = 99
        pairs = [(K.KEY_THEME_LINE, [shadow]), (K.KEY_MOMENTUM, [buy()])]
        for order in (pairs, pairs[::-1]):
            pools = dict(order)
            before = copy.deepcopy(pools)
            row, = brief(pools)["watchlist"]
            self.assertEqual((row["primary_pool"], row["signal_pool"], row["strength_score"]),
                             (K.KEY_THEME_LINE, K.KEY_MOMENTUM, 50))
            self.assertEqual(before, pools)

    def test_hedge_and_core(self):
        for key in [K.KEY_HEDGE, K.KEY_QUARTER, K.KEY_SELF]:
            with self.subTest(key=key):
                result = brief({key: [buy()], K.KEY_MOMENTUM: [buy()]})
                self.assertEqual(result["watchlist"], [])
                conflict, = result["conflicts"]
                self.assertEqual(conflict["stock_id"], "3010")
                self.assertFalse(conflict.get("signal_paused"))

    def test_no_signal(self):
        for card in [buy("shadow"), buy("none"), p._card("3010", "買入加碼"),
                     dict(buy(), signal_paused=True)]:
            with self.subTest(card=card):
                self.assertFalse(brief({K.KEY_MOMENTUM: [card]})["watchlist"])

    def test_scheme_mismatch(self):
        for fields in [dict(pool_scheme="unknown"),
                       dict(pool_scheme=K.POOL_SCHEME, schema_version="other")]:
            with self.assertRaisesRegex(ValueError, "pool_scheme"):
                p._brief(dict(fields, pools={K.KEY_SELF: [buy()]}))

    def test_live_only_stats(self):
        pools = {K.KEY_SELF: [buy(), p._card("3020", signal_mode="live")],
                 K.KEY_HEDGE: [buy()], K.KEY_QUARTER: [buy("shadow")],
                 K.KEY_MOMENTUM: [buy()], K.KEY_THEME_LINE: [buy("shadow")],
                 K.KEY_RESERVE: [buy("none")], K.KEY_MIGRATION: [buy("none")]}
        ratio, stats = p.radar._dashboard_signal_stats(pools, K.POOL_SCHEME)
        self.assertEqual(ratio, {"buy": 1, "watch": 1})
        self.assertEqual(stats, {K.KEY_SELF: {"total": 2, "buy": 1},
                                 K.KEY_HEDGE: {"total": 1, "buy": 1}})

    def test_legacy_stats(self):
        pools = {key: [p._card("3010", "買入加碼")] for key in
                 (K.LEGACY_KEY_OCEAN, K.LEGACY_KEY_KAWA, K.LEGACY_KEY_PESHEN, K.LEGACY_KEY_JIEFU)}
        ratio, stats = p.radar._dashboard_signal_stats(pools)
        self.assertEqual(ratio, {"buy": 1, "watch": 0})
        self.assertEqual(set(stats), {K.LEGACY_KEY_PESHEN, K.LEGACY_KEY_JIEFU})


if __name__ == "__main__":
    unittest.main(verbosity=2)
