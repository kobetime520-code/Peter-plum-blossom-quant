"""C08 T15. Test actual downstream entry points with synthetic input only."""
import io
import json
import os
import sys
import tempfile
from contextlib import redirect_stdout
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import test_2027q1_p0_expectations as p
from factory import pool_keys as K
import grace_theme_gen as grace
import backtest_generator as bt


def weekly(report):
    prices = bt.pd.Series(range(1, 151))
    with tempfile.TemporaryDirectory(dir=os.path.dirname(__file__)) as td:
        src, dst = p._write(td, "input.json", report), os.path.join(td, "output.json")
        with patch.multiple(bt, PLUM_FILE=src, OUTPUT_FILE=dst,
                            fetch_close_series=lambda sid: prices, fetch_benchmark_series=lambda: prices), \
                redirect_stdout(io.StringIO()):
            bt.main()
        with open(dst, encoding="utf8") as f:
            return json.load(f)


def premarket(report):
    return p.pm.build_brief(report, {}, {}, p.TODAY, set(), pool_layers=p.radar.POOL_LAYERS,
                            assign_primary_fn=p.radar._assign_primary_pool, window_hits_fn=p.radar._window_hits,
                            display_names=p.radar.POOL_DISPLAY_NAMES, engine_version="test", generated_at="test")


def report(new=False):
    card = p._card("4001", "買入加碼")
    r = dict(last_updated="2027-01-03", pools={K.KEY_SELF: [p._card("4002")]}, theme_watch={})
    if new:
        r["pool_scheme"] = K.POOL_SCHEME
        r["pools"][K.KEY_QUARTER] = [p._card("4003")]
        r["theme_watch"][grace.PASSIVE_THEME] = {"stocks": [card]}
    else:
        r["pools"][grace.PASSIVE_POOL] = [card]
    return r


def main():
    for name, read in [("Grace", grace._passive_source), ("premarket", premarket),
                       ("weekly", weekly), ("replay", lambda r: p.RL.rows_from_report(r, "2027-01-03", "abc"))]:
        old = read(report())
        new = read(report(True))
        if name == "Grace":
            p.need(old[0][0]["stock_id"] == new[0][0]["stock_id"] == "4001" and not old[1] and new[1], name)
        elif name == "replay":
            for rows, scheme in ((old, None), (new, K.POOL_SCHEME)):
                p.need(any(r["stock_id"] == "4002" and r["pool_scheme"] == scheme for r in rows), name)
        elif name == "weekly":
            p.need(old["pools"][K.KEY_SELF]["5"]["details"], name)
        else:
            p.need("watchlist" in old and "watchlist" in new, name)
            p.need(new.get("pool_scheme") == K.POOL_SCHEME, "premarket new_format")
            print(name, "new_format PASS")
        print(name, "PASS valid input smoke")
        mixed, contradictory = report(), report(True)
        mixed["pools"][K.KEY_QUARTER] = [p._card("4003")]
        contradictory["pools"][K.LEGACY_KEY_JIEFU] = [p._card("4004")]
        for case, r in (("missing_version_mixed", mixed), ("new_version_old_key", contradictory)):
            try:
                read(r)
            except ValueError as e:
                p.need("pool_scheme" in str(e), f"{name} {case}: {e}")
            else:
                raise AssertionError(f"{name} {case} did not reject invalid pool_scheme")
            print(name, case, "PASS")
        if name in ("premarket", "weekly"):
            shared = dict(report(), pools={K.KEY_SELF: [p._card("4002")]})
            p.need(read(shared).get("pool_scheme") is None and old.get("pool_scheme") is None, name)
            p.need(read(dict(shared, pool_scheme=K.POOL_SCHEME)).get("pool_scheme") == K.POOL_SCHEME, name)
            p.need(new.get("pool_scheme") == K.POOL_SCHEME, name)
            print(name, "self_version_output PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
