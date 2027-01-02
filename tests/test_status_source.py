"""test_status_source.py — 每日處置股查核與 2027Q1 事件檔（離線，零 API）

  python tests/test_status_source.py
"""
import json
import os
import shutil
import sys
import tempfile
import unittest
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import test_v10_pools as V                               # noqa: E402
from factory import config as C                          # noqa: E402
from factory import pool_keys as K                       # noqa: E402
from factory.line import quarter_pool as QP              # noqa: E402
from factory.warehouse import status_source as S         # noqa: E402

_FinMind = V.Requests                                    # Report 測試會暫時換掉 V.Requests，先留一份
NOW = datetime(2026, 12, 31, 20, 39)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def payloads():
    """六個來源的最小回應。6541、6733 只出現在公告頁（實際發生過的漏列）。"""
    return {
        C.QC_STATUS_SOURCES["twse_punish"]: [
            {"Code": "5388", "DispositionPeriod": "115/12/30～116/01/08", "ReasonsOfDisposition": "連續三次"}],
        C.QC_STATUS_SOURCES["tpex_disposal"]: [
            {"SecuritiesCompanyCode": "3259", "DispositionPeriod": "1151223~1151230", "DispositionReasons": "x"}],
        C.QC_STATUS_SOURCES["twse_change_trading"]: [{"Code": "1213"}],
        C.QC_STATUS_SOURCES["tpex_cmode"]: [{"SecuritiesCompanyCode": "2067", "AlteredTrading": "Ｙ", "PeriodicTrading": "",
                                             "ManagedStock": "", "SuspensionOfTrading": ""}],
        C.QC_STATUS_BULLETINS["twse_punish"]: {
            "stat": "OK", "total": 2, "fields": ["編號", "公布日期", "證券代號", "證券名稱", "累計", "處置條件", "處置起迄時間"],
            "data": [["1", "115/12/29", "5388", "中磊", 1, "連續三次", "115/12/30～116/01/08"],
                     ["2", "*115/12/31", "6541", "泰福-KY", 1, "連續三次", "116/01/04～116/01/08"]]},
        C.QC_STATUS_BULLETINS["tpex_disposal"]: {
            "stat": "ok", "tables": [{
                "fields": ["編號", "公布日期", "證券代號", "證券名稱", "累計", "處置起訖時間", "處置原因"],
                "data": [[1, "115/12/31", "6733", "博晟生醫", 2, "116/01/04~116/01/08", "連續3個營業日"],
                         [2, "115/12/24", "", "", "", "", ""]]}]},
    }


class Http:
    """requests 替身：給不到的網址丟連線錯誤；FinMind 交給 test_v10_pools 的替身。"""
    exceptions = V.Requests.exceptions

    def __init__(self, docs):
        self.docs, self.finmind, self.calls = docs, _FinMind(), []
        self.sids = self.finmind.sids

    def get(self, url, params=None, timeout=None, headers=None):
        if url not in self.docs and params and "data_id" in params:
            return self.finmind.get(url, params, timeout)
        self.calls.append(url)
        if self.docs.get(url) is None:
            raise self.exceptions.ConnectionError("x")

        class R:
            content = json.dumps(self.docs[url], ensure_ascii=False).encode("utf-8")

            def raise_for_status(self):
                pass
        return R()


class Status(unittest.TestCase):
    def setUp(self):
        self.docs = payloads()

    def fetch(self):
        return S.fetch_daily_status(Http(self.docs), NOW)

    def test_all_ok(self):
        snap = self.fetch()
        self.assertEqual(set(snap["sources"].values()), {"ok"})
        self.assertEqual(snap["fetched_at"], "2026-12-31T20:39:00+08:00")
        got = sorted((i["stock_id"], i["code"]) for i in snap["items"])
        self.assertEqual(got, [("1213", "altered_trading"), ("2067", "altered_trading"), ("5388", "disposition"),
                               ("6541", "disposition"), ("6733", "disposition")])      # 不重複；已結束的 3259 不列
        self.assertEqual(QP.status_codes_for(snap, "6541", "twse"), {"disposition"})
        self.assertEqual(QP.status_codes_for(snap, "2330", "twse"), frozenset())
        self.assertEqual(QP.status_codes_for(snap, "3259", "tpex"), frozenset())

    def test_ends_today_still_listed(self):
        self.docs[C.QC_STATUS_SOURCES["tpex_disposal"]][0]["DispositionPeriod"] = "1151224~1151231"
        self.assertEqual(QP.status_codes_for(self.fetch(), "3259", "tpex"), {"disposition"})

    def test_etf_code_is_kept(self):
        self.docs[C.QC_STATUS_BULLETINS["twse_punish"]]["data"][1][2] = "00923"
        self.assertEqual(QP.status_codes_for(self.fetch(), "00923", "twse"), {"disposition"})

    def test_any_source_down_means_unverified(self):
        for url in list(self.docs):
            with self.subTest(url):
                self.docs = dict(payloads(), **{url: None})
                snap = self.fetch()
                sid, market, other = ("2330", "twse", ("2317", "tpex")) if "twse" in url else ("8299", "tpex", ("2317", "twse"))
                self.assertIsNone(QP.status_codes_for(snap, sid, market))
                self.assertEqual(QP.status_codes_for(snap, *other), frozenset())       # 另一個市場不受影響

    def test_bad_bulletin_is_not_clean(self):
        url = C.QC_STATUS_BULLETINS["twse_punish"]
        good = self.docs[url]
        rows = good["data"]
        for bad in (dict(good, stat="很抱歉"), dict(good, total=3), dict(good, fields=["x"]), dict(good, data=None), [],
                    dict(good, data=[rows[0][:6] + ["看不懂"]], total=1)):
            self.docs[url] = bad
            self.assertEqual(self.fetch()["sources"]["twse_punish"], "error")

    def test_write_and_keep_earlier_complete_snapshot(self):
        d = tempfile.mkdtemp(prefix="st_")
        self.addCleanup(shutil.rmtree, d)
        path = os.path.join(d, "watchlist", "status.json")
        first = S.refresh_status(Http(self.docs), NOW, path, path)
        with open(path, encoding="utf-8") as f:
            self.assertEqual(json.load(f), first)
        broken = {k: None for k in self.docs}
        self.assertEqual(S.refresh_status(Http(broken), NOW.replace(hour=21), path, path), first)      # 同一天：沿用
        nxt = S.refresh_status(Http(broken), NOW.replace(year=2027, month=1, day=4), path, path)       # 隔天：不沿用
        self.assertEqual(set(nxt["sources"].values()), {"error"})


class Report(unittest.TestCase):
    """接到雷達後的戰報（乾跑、替身資料）。"""

    @classmethod
    def setUpClass(cls):
        cls.env = V.frozen_dir()

    def run_with(self, docs):
        real, V.Requests = V.Requests, lambda: Http(docs)
        try:
            return V.run_radar(self.env.root, QC_STATUS_FETCH=True)
        finally:
            V.Requests = real

    def test_hit_is_flagged_but_signal_unchanged(self):
        for name in ("manual_exclusions", "status"):       # 人工排除先不做；建表當天的快照也拿掉，才測得到抓取失敗
            os.remove(os.path.join(self.env.root, "watchlist", f"{name}_2027Q1.json"))
        docs = payloads()
        base = self.run_with(docs)[0]
        self.assertEqual({tuple(v) for v in base["run_stats"]["unverified"].values()}, {("X2c",)})
        sid = base["pools"][K.KEY_QUARTER][0]["stock_id"]
        docs[C.QC_STATUS_SOURCES["twse_punish"]].append(
            {"Code": sid, "DispositionPeriod": "115/12/30～116/01/08", "ReasonsOfDisposition": "x"})
        hit = self.run_with(docs)[0]
        a, b = (next(c for c in r["pools"][K.KEY_QUARTER] if c["stock_id"] == sid) for r in (base, hit))
        self.assertEqual(b["risk_flags"], ["X2b"])
        self.assertEqual(a["action"], b["action"])
        down = self.run_with({k: None for k in docs})[0]
        self.assertEqual({tuple(v) for v in down["run_stats"]["unverified"].values()}, {("X2b", "X2c")})
        strip = [{k: v for k, v in c.items() if k != "risk_flags"} for c in base["pools"][K.KEY_QUARTER]]
        self.assertEqual(strip, [{k: v for k, v in c.items() if k != "risk_flags"} for c in down["pools"][K.KEY_QUARTER]])


class Events(unittest.TestCase):
    def test_real_events_file(self):
        with open(os.path.join(ROOT, "watchlist", "events_2027Q1.json"), encoding="utf-8") as f:
            doc = json.load(f)
        hol = {"2027-01-01", "2027-03-01"} | {f"2027-02-{d:02d}" for d in range(2, 11)}
        self.assertEqual(len({e["id"] for e in doc["events"]}), len(doc["events"]))
        for e in doc["events"]:
            self.assertTrue(e["source"].startswith("https://") and e["title"] and e["checked_at"], e["id"])
        for day, sid, want in (("2027-01-04", "2327", ["YAGEO-NOMURA-CES"]), ("2027-01-04", "2330", []),
                               ("2027-01-14", "2330", ["TSMC-Q4-CONF"]), ("2027-02-12", "2330", [])):
            rep = QP.event_flags_report({"stock_id": sid}, K.KEY_QUARTER, doc, day, hol)
            self.assertEqual(([f["id"] for f in rep["flags"]], rep["warnings"]), (want, []), day)


if __name__ == "__main__":
    unittest.main(verbosity=1)
