"""行情快照重用：日期、完整性、失效與備援（離線，不執行建表）。
執行：python -B tests/test_price_snapshot.py"""
import contextlib
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import types
import unittest
from datetime import datetime, timedelta
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import numpy as np    # noqa: E402
import pandas as pd   # noqa: E402
from factory.warehouse import price_snapshot as PS    # noqa: E402
from tools import build_quarter_watchlist as B        # noqa: E402

BASE = "2026-12-31"
IDX = ("^TWII", "0050.TW")
ALL = [f"{1101 + i}.TW" for i in range(20)] + list(IDX)


def bars(end=BASE, n=40, k=1.0):
    days = pd.DatetimeIndex(pd.bdate_range(end=end, periods=n).values.astype("datetime64[s]"), name="Date")
    c = np.linspace(10, 20, n) * k
    return pd.DataFrame({"Open": c, "High": c + 1, "Low": c - 1, "Close": c + .123456789,
                         "Volume": np.arange(n, dtype="int64") * 1000}, index=days)


class Src:
    def __init__(self, at="2026-12-31T15:05:00+08:00"):
        self.at, self.asked, self.price_limited, self.limit_after = datetime.fromisoformat(at), [], False, None
        self.px = {t: bars(k=1 + i / 10) for i, t in enumerate(ALL)}

    def now(self):
        return self.at

    def prices(self, tickers):
        self.asked.append(list(tickers))
        self.price_limited = self.limit_after is not None
        return {t: self.px[t].copy() for t in tickers[:self.limit_after] if t in self.px}


class Snapshot(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="px_")
        self.addCleanup(shutil.rmtree, self.d)
        self.stem = os.path.join(self.d, "w", f".build_px_{BASE}")
        self.src = Src()

    def get(self, tickers=ALL, base=BASE):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            r = PS.get_prices(self.src, list(tickers), base, self.stem, always=IDX)
        self.out = out.getvalue()
        return r

    def meta(self, **change):
        with open(self.stem + ".json", encoding="utf-8") as f:
            m = json.load(f)
        if change:
            with open(self.stem + ".json", "w", encoding="utf-8") as f:
                json.dump(dict(m, **change), f)
        return m

    def reseal(self, change):
        """改資料檔並重算整檔雜湊、同步說明檔：只剩逐檔摘要與結構檢查擋得住。"""
        with np.load(self.stem + ".npz") as z:
            data = {k: z[k].copy() for k in z.files}
        doc = json.loads(str(data["meta"]))
        change(data, doc)
        data["meta"] = np.array(json.dumps(doc))
        np.savez_compressed(self.stem + ".npz", **data)
        with open(self.stem + ".npz", "rb") as f:
            doc["data_sha256"] = hashlib.sha256(f.read()).hexdigest()
        with open(self.stem + ".json", "w", encoding="utf-8") as f:
            json.dump(doc, f)

    def refetched(self):
        """下一次呼叫是否整批重抓。"""
        n = len(self.src.asked)
        _, how = self.get()
        return not how["reused"] and self.src.asked[n:] == [ALL]

    def test_second_run_downloads_nothing_and_is_identical(self):
        self.src.px["1103.TW"] = self.src.px["1103.TW"].astype({"Volume": float})      # Yahoo 會混用整數與浮點
        a, h1 = self.get()
        self.src.at += timedelta(hours=2)
        b, h2 = self.get()
        self.assertEqual((h1["reused"], h2["reused"], len(self.src.asked)), (False, True, 1))
        self.assertEqual(set(a), set(b))
        for t in a:
            pd.testing.assert_frame_equal(a[t], b[t], check_freq=False, check_exact=True)

    def test_not_reused_before_settled_time(self):
        self.src.at = datetime.fromisoformat("2026-12-31T14:59:00+08:00")
        self.get()
        self.assertFalse(os.path.exists(self.stem + ".json"))
        self.src.at += timedelta(minutes=30)
        self.assertTrue(self.refetched())

    def test_not_reused_on_another_day_or_base(self):
        self.get()
        self.src.at += timedelta(days=1)
        self.assertTrue(self.refetched())
        self.src.at = datetime.fromisoformat("2026-12-31T16:00:00+08:00")
        self.assertIsNone(PS.load(self.stem, "2026-12-30", self.src.at)[0])

    def test_clock_running_backwards_is_rejected(self):
        self.get()
        self.src.at -= timedelta(minutes=3)
        self.assertEqual(PS.load(self.stem, BASE, self.src.at)[1], "下載時間晚於現在")

    def test_market_not_updated_yet_is_not_saved(self):
        """今天的收盤還沒出來：拿到的都是前一日，不得存成今天的快照。"""
        self.src.px = {t: bars(end="2026-12-30") for t in ALL}
        got, _ = self.get()
        self.assertEqual({PS.last_date(d) for d in got.values()}, {"2026-12-30"})
        self.assertFalse(os.path.exists(self.stem + ".json"))

    def test_damaged_files_force_refetch(self):
        def cut(p):
            with open(p, "r+b") as f:
                f.truncate(200)

        def flip(p):
            with open(p, "r+b") as f:
                f.seek(300)
                f.write(b"XX")
        cases = {
            "資料截斷": lambda: cut(self.stem + ".npz"), "資料被改": lambda: flip(self.stem + ".npz"),
            "說明截斷": lambda: cut(self.stem + ".json"), "少資料檔": lambda: os.remove(self.stem + ".npz"),
            "少說明檔": lambda: os.remove(self.stem + ".json"), "版本不同": lambda: self.meta(schema="px.v0"),
            "基準日被改": lambda: self.meta(base_date="2026-12-30"),
            "筆數不符": lambda: self.meta(rows=dict(self.meta()["rows"], **{"1101.TW": 39})),
            "欄位缺漏": lambda: self.meta(tries=None)}
        for name, harm in cases.items():
            with self.subTest(name):
                self.src.at = datetime.fromisoformat("2026-12-31T15:05:00+08:00")
                self.get()
                harm()
                self.assertTrue(self.refetched(), self.out)

    def test_key_order_never_moves_prices(self):
        """50-B01：說明檔 rows 順序不同，價格不得換到別檔。2 檔與 22 檔都驗。"""
        for names in (ALL[:2], ALL):
            with self.subTest(len(names)):
                self.src.px = {t: bars(k=1 + i / 10) for i, t in enumerate(ALL)}
                self.get(names)
                rows = self.meta()["rows"]
                self.meta(rows=dict(reversed(list(rows.items()))))
                got, how = self.get(names)
                self.assertEqual((how["reused"], list(self.meta()["rows"]) != list(rows)), (True, True))
                for t in names:
                    pd.testing.assert_frame_equal(got[t], self.src.px[t], check_freq=False, check_exact=True)
                os.remove(self.stem + ".npz")

    def test_tampered_mapping_is_rejected(self):
        """整檔雜湊也一起重算時，仍要認得出價格不屬於該代碼。"""
        def swap_names(d, m):
            d["Close"][:80] = np.concatenate([d["Close"][40:80], d["Close"][:40]])

        def replace(d, m):
            d["names"][0] = "1100.TW"
            m["rows"] = {("1100.TW" if t == names[0] else t): n for t, n in m["rows"].items()}

        def duplicate(d, m):
            d["names"][1] = d["names"][0]

        def drop(d, m):
            d["names"], d["counts"], d["digests"] = d["names"][1:], d["counts"][1:], d["digests"][1:]
            del m["rows"][names[0]]

        def shift(d, m):
            d["counts"][:2] = 39, 41
            m["rows"].update({names[0]: 39, names[1]: 41})

        def shift_meta_only(d, m):
            m["rows"].update({names[0]: 39, names[1]: 41})

        def next_day(d, m):
            d["days"][:40] += 86400
        names = sorted(ALL)
        for harm in (swap_names, replace, duplicate, drop, shift, shift_meta_only, next_day):
            with self.subTest(harm.__name__):
                self.get()
                self.reseal(harm)
                self.assertTrue(self.refetched(), self.out)

    def test_mismatched_pair_duplicate_keys_and_old_format_are_rejected(self):
        self.get()
        with open(self.stem + ".npz", "rb") as f:
            first = f.read()
        self.src.px["1101.TW"] = bars(k=9)
        os.remove(self.stem + ".json")
        self.get()
        with open(self.stem + ".npz", "wb") as f:                          # 另一次下載的資料檔
            f.write(first)
        self.assertTrue(self.refetched())
        with open(self.stem + ".json", encoding="utf-8") as f:
            text = f.read()
        with open(self.stem + ".json", "w", encoding="utf-8") as f:
            f.write(text.replace('"1102.TW": 40', '"1101.TW": 40, "1102.TW": 40', 1))
        self.assertTrue(self.refetched())
        self.meta(schema="px.v1")
        self.assertTrue(self.refetched())

    def test_future_dates_are_rejected(self):
        self.src.px["1101.TW"] = bars(end="2027-01-04")
        self.get()
        self.assertEqual(PS.load(self.stem, BASE, self.src.at)[1], "含有晚於基準日的資料")

    def test_missing_and_late_are_topped_up_with_a_cap(self):
        del self.src.px["1101.TW"]
        self.src.px["1102.TW"] = bars(end="2026-12-30")
        self.src.px["0050.TW"] = bars(end="2026-12-30")
        self.get()
        got, _ = self.get()
        self.assertEqual(self.src.asked[1], ["1101.TW", "1102.TW", "0050.TW"])
        self.assertEqual(PS.last_date(got["1102.TW"]), "2026-12-30")      # 補不到就保留真實日期
        self.assertNotIn("1101.TW", got)
        self.get()
        self.assertEqual(self.src.asked[2], ["0050.TW"])                  # 個股抓滿 2 次就停，指數續補
        self.src.px["0050.TW"] = bars()
        self.assertEqual(PS.last_date(self.get()[0]["0050.TW"]), BASE)
        n = len(self.src.asked)
        self.get()
        self.assertEqual(len(self.src.asked), n)

    def test_older_topup_never_replaces_newer_data(self):
        self.src.px["1102.TW"] = bars(end="2026-12-30")
        self.get()
        self.src.px["1102.TW"] = bars(end="2026-12-28")
        self.assertEqual(PS.last_date(self.get()[0]["1102.TW"]), "2026-12-30")

    def test_limited_midway_keeps_progress_and_resumes(self):
        self.src.limit_after = 12
        got, how = self.get()
        self.assertEqual((len(got), how["complete"], how["limited"]), (12, False, True))
        self.assertEqual((how["wanted"], how["attempted"], how["got"], how["interrupted"]), (22, 12, 12, ALL[12:]))
        self.src.limit_after = None
        got, how = self.get()
        self.assertEqual((self.src.asked[1], len(got), how["complete"]), (ALL[12:], 22, True))

    def test_limited_topup_is_not_complete_and_resumes(self):
        """補抓被限流：不得回報完整；不占次數，限流解除後再補那一檔即可。"""
        del self.src.px["1101.TW"]
        _, how = self.get()
        self.assertEqual((how["complete"], how["attempted"], how["got"], how["valid"], how["missing"]),
                         (True, 22, 21, 21, ["1101.TW"]))                    # 來源沒有這檔：查完了，但不算取得
        self.src.limit_after = 0
        for _ in range(3):
            got, how = self.get()
            self.assertEqual((len(got), how["complete"], how["limited"], how["interrupted"]),
                             (21, False, True, ["1101.TW"]))
        self.src.limit_after, self.src.px["1101.TW"] = None, bars()
        got, how = self.get()
        self.assertEqual((self.src.asked[-1], len(got), how["complete"], how["valid"]), (["1101.TW"], 22, True, 22))

    def test_new_ticker_is_fetched(self):
        self.get(ALL[1:])
        got, _ = self.get()
        self.assertEqual(self.src.asked[1], ["1101.TW"])
        self.assertIn("1101.TW", got)
        self.assertEqual(set(self.get(ALL[:3])[0]), set(ALL[:3]))         # 只回傳要的

    def test_save_failure_does_not_stop_the_run(self):
        self.src.px["1101.TW"] = bars().tz_localize("Asia/Taipei")
        got, how = self.get()
        self.assertEqual((len(got), how["complete"]), (22, True))
        self.assertIn("沒有存成", self.out)
        with mock.patch.object(PS.os, "replace", side_effect=OSError("disk full")):
            self.src.px["1101.TW"] = bars()
            self.assertEqual(len(self.get()[0]), 22)
        self.assertFalse([f for f in os.listdir(os.path.dirname(self.stem)) if f.endswith(".tmp")])


class Download(unittest.TestCase):
    """Sources.prices：分辨限流與本來就沒資料。以替身取代 yfinance。"""

    def run_(self, answer):
        calls = []

        def download(tickers, **kw):
            calls.append(list(tickers))
            got = answer(tickers, len(calls))
            if got is None:
                raise RuntimeError("YFRateLimitError")
            return pd.concat({t: bars() for t in got}, axis=1) if got else pd.DataFrame()
        src = B.Sources()
        with mock.patch.dict(sys.modules, yfinance=types.SimpleNamespace(download=download)), \
                mock.patch("time.sleep"), contextlib.redirect_stdout(io.StringIO()):
            got = src.prices([f"{1000 + i}.TW" for i in range(600)])
        return src, got, calls

    def test_all_good(self):
        src, got, calls = self.run_(lambda t, n: t)
        self.assertEqual((len(got), len(calls), src.price_limited), (600, 4, False))

    def test_limited_stops_at_once(self):
        for bad in ([], None):
            src, got, calls = self.run_(lambda t, n: t if n == 1 else bad)
            self.assertEqual((len(got), len(calls), src.price_limited), (150, 3, True))   # 第 3 次是台積電探測

    def test_empty_batch_without_limit_continues(self):
        src, got, calls = self.run_(lambda t, n: [] if n == 2 else t)
        self.assertEqual((len(got), len(calls), src.price_limited), (450, 5, False))


if __name__ == "__main__":
    unittest.main(verbosity=1)
