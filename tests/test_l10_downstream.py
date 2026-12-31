"""Synthetic integration checks for the second wave. No remote data."""
import unittest
import test_pool_scheme_validation as v
import test_pool_keys as fixtures
from factory import pool_keys as K

class Downstream(unittest.TestCase):
    def test_replay_isolation(self):
        card = v.p._card
        pools = {K.KEY_MOMENTUM: [card("1001","買入加碼",signal_mode="live"),
                                  card("1002","買入加碼",signal_mode="live",signal_paused=True)],
                 K.KEY_THEME_LINE: [card("1003","買入加碼",signal_mode="shadow",line_action="買入加碼")],
                 K.KEY_RESERVE: [card("1004","買入加碼",signal_mode="none")]}
        rows = v.p.RL.rows_from_report(dict(pool_scheme=K.POOL_SCHEME,pools=pools), "2027-01-03","abc")
        self.assertEqual(v.p.RL.buy_stock_ids(rows), ["1001"])
        self.assertEqual(v.p.RL.shadow_buy_stock_ids(rows), ["1003"])

    def test_weekly_groups(self):
        r = v.report(True)
        r["pool_meta"] = {K.KEY_SELF: {"display_name": "sample", "layer": "core"}}
        for i, key in enumerate((K.KEY_MOMENTUM,K.KEY_HEDGE,K.KEY_MIGRATION,K.KEY_RESERVE,K.KEY_THEME_LINE)):
            r["pools"][key] = [v.p._card(str(5000+i))]
        b = v.weekly(r)
        self.assertEqual(set(b["pools"]), {K.KEY_SELF, K.KEY_QUARTER, K.KEY_HEDGE,
                         K.KEY_RESERVE, K.KEY_MIGRATION, K.UNIVERSE_PASSIVE_THEME})
        self.assertEqual(b["pool_display_names"][K.KEY_SELF], "sample")

    def test_grace_source(self):
        r = fixtures._to_new_format(fixtures._fixture_report())
        name = K.UNIVERSE_PASSIVE_THEME
        cards = r["theme_watch"][name]["stocks"]
        for i, card in enumerate(cards):
            card.update(line_action="買入加碼", signal_paused=i!=0, action="靜候觀察")
        r["theme_heat"] = {name: {"score": 0, "state": "盤整"}}
        b = fixtures._run_grace(r)
        t, = [t for t in b["themes"] if t["name"]==name]
        self.assertEqual((b["pool_scheme"],t["line_buy_n"], t["buy_n"],t["heat"]),
                         (K.POOL_SCHEME,1,0,0))

    def test_invalid_schema(self):
        for read in (v.grace._passive_source, v.weekly, v.premarket,
                     lambda r:v.p.RL.rows_from_report(r,"2027-01-03","abc")):
            with self.subTest(reader=read), self.assertRaisesRegex(ValueError,"pool_scheme"):
                read(dict(v.report(True), schema_version="invalid"))

if __name__ == "__main__":
    unittest.main(verbosity=2)
