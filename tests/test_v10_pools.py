"""2027Q1 新魚池端到端離線測試：建表程式產出的凍結名單 → radar.main() 乾跑 → 戰報與下游讀取。
行情、FinMind、官方名單全為替身，不連網。執行：python -B tests/test_v10_pools.py"""
import contextlib
import copy
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import types
import unittest
from datetime import datetime as _dt
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

import numpy as np                                   # noqa: E402
import pandas as pd                                  # noqa: E402
import grace_theme_gen as gtg                        # noqa: E402
import premarket                                     # noqa: E402
import radar                                         # noqa: E402
import test_build_watchlist as TB                    # noqa: E402
import test_dry_run as TD                            # noqa: E402
from factory import config as C                      # noqa: E402
from factory import pool_keys as K                   # noqa: E402
from factory.line import report_2027q1 as RP         # noqa: E402
from factory.line import theme_heat as TH            # noqa: E402
from factory.line import theme_line as TL            # noqa: E402
from factory.line.price_only import cap_momentum, price_only_card  # noqa: E402
from factory.warehouse import paths                  # noqa: E402
from factory.line import quarter_pool as QP          # noqa: E402
from factory.line.pool_identity import assign_primary_pool  # noqa: E402
from tools.go_check import check_g3, check_switch, main as go_main  # noqa: E402

DAY = "2026-12-31"
BUY, WATCH = "買入加碼", "靜候觀察"
HOT = TB.NEW[:20]                                    # 只有這 20 檔會通過全市場粗篩
ETFS = radar.JIEFU_ETF_POOL + ["00923", "00910"]


class Clock(TD._real_datetime):
    @classmethod
    def utcnow(cls):
        return _dt(2026, 12, 31, 12, 39)             # 台灣 20:39

    @classmethod
    def now(cls, tz=None):
        return cls.utcnow() if tz is None else super().now(tz)


def bars(sid):
    """溫和上漲（RSI 約 65，低於中性上限 75）。只有 HOT 最後一天放量；其餘 1,500 張，過流動性、不過全市場粗篩。"""
    n = sum(map(ord, sid))
    steps = np.where(np.arange(60) % 3 == 2, -0.012, 0.010 + n % 7 * 0.0003)
    steps[-1] = 0.02
    close = 50 * np.cumprod(1 + steps)
    vol = np.full(60, 3_000_000.0 if sid in HOT else 1_500_000.0)
    if sid in HOT:
        vol[-1] = 7_000_000.0
    return pd.DataFrame({"Open": close, "High": close * 1.01, "Low": close * .99, "Close": close, "Volume": vol},
                        index=pd.bdate_range(end=DAY, periods=60))


class YF:
    def download(self, chunk, **_kw):
        return pd.concat({t: bars(t.split(".")[0]) for t in chunk}, axis=1)

    class Ticker:
        def __init__(self, sym):
            self.info = {}

        def history(self, period="60d"):
            return pd.DataFrame()


class Requests:
    exceptions = radar.requests.exceptions

    def __init__(self):
        self.sids = []

    def get(self, url, params=None, timeout=None):
        self.sids.append(params["data_id"])
        rows = [{"date": DAY, "stock_id": params["data_id"], "name": n, "buy": 2_000_000, "sell": 0}
                for n in ("Foreign_Investor", "Investment_Trust")]
        return TD._FakeResp({"msg": "success", "data": rows})


def frozen_dir():
    """以建表程式實際凍結一份名單，回傳 (暫存根目錄, 清理函式)。"""
    env = TB.Env()
    env.setUp()
    env.freeze()
    path = os.path.join(env.root, "finmind_info_cache.json")
    with open(path, encoding="utf-8") as f:
        info = json.load(f)
    info["data"] += [{"stock_id": s, "stock_name": "ETF" + s, "type": "twse", "industry_category": "ETF"} for s in ETFS]
    env.put("finmind_info_cache.json", info, env.root)
    env.put("yf_info_cache.json", {"date": DAY, "industry": {}, "sector": {}}, env.root)
    env.put("ocean_history.json", {"2330": {"count": 3, "last_date": "2026-12-10",
                                            "dates": ["2026-12-08", "2026-12-09", "2026-12-10"]},
                                   HOT[0]: {"count": 2, "last_date": "2026-12-30",
                                            "dates": ["2026-12-29", "2026-12-30"]}}, env.root)
    env.put("events_2027Q1.json", {"schema": "events.v1", "version": "t1", "events": [
        {"id": "E-ALL", "date": DAY, "name": "測試事件", "effect": "warn_only", "window": {"pre": 1, "post": 1},
         "scope": {"pools": [K.KEY_HEDGE], "themes": [], "stock_ids": []}}]})
    return env


def run_radar(root, scheme="2027Q1", **patches):
    """乾跑一次 radar.main()，回傳 (戰報, 摘要, 輸出資料夾內容, 替身 requests)。"""
    out = tempfile.mkdtemp(prefix="v10_")
    env = {"RADAR_DRY_RUN": "1", "RADAR_OUT_DIR": out, "RADAR_INPUT_DIR": root}
    hol = os.path.join(root, "hol.txt")
    with open(hol, "w") as f:
        f.write("2027-01-01\n")
    req = Requests()
    try:
        with mock.patch.dict(os.environ, {"RADAR_POOL_SCHEME": scheme, "DREAMSTOCK_HOLIDAY_FILE": hol}), \
                TD._Patched(env), contextlib.redirect_stdout(io.StringIO()):
            radar.yf, radar.requests, radar.datetime = YF(), req, Clock
            with contextlib.ExitStack() as st:
                for name, value in {"QC_STATUS_FETCH": False, **patches}.items():   # 官方狀態抓取另由 test_status_source.py 測
                    st.enter_context(mock.patch.object(C, name, value))
                radar.main()
        docs = {}
        for n in (x for x in os.listdir(out) if os.path.isfile(os.path.join(out, x))):
            with open(os.path.join(out, n), encoding="utf-8") as f:
                docs[n] = json.load(f)
        with open(os.path.join(out, "plum_blossom_data.json"), "rb") as f:
            req.report_bytes = f.read()              # 實際寫出的戰報檔，用來驗摘要記的雜湊
        return docs["plum_blossom_data.json"], docs["dryrun_summary.json"], docs, req
    finally:
        shutil.rmtree(out)


def cards_of(rep):
    for key, cards in rep["pools"].items():
        for c in cards:
            yield key, c
    for t in rep["theme_watch"].values():
        for c in t["stocks"]:
            yield K.KEY_UNIVERSE, c


class EndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.env = frozen_dir()
        cls.before = {n: os.path.getmtime(os.path.join(cls.env.w, n)) for n in os.listdir(cls.env.w)}
        cls.rep, cls.sm, cls.docs, cls.req = run_radar(cls.env.root)
        cls.pools = cls.rep["pools"]
        cls.frozen = cls.env.doc()

    @classmethod
    def tearDownClass(cls):
        cls.env.doCleanups()

    def ids(self, key):
        return [c["stock_id"] for c in self.pools[key]]

    def test_pool_counts_and_gate(self):
        self.assertEqual(tuple(self.pools), K.POOLS_IN_REPORT)
        self.assertEqual({k: len(self.pools[k]) for k in (K.KEY_HEDGE, K.KEY_SELF, K.KEY_QUARTER, K.KEY_RESERVE)},
                         {K.KEY_HEDGE: 4, K.KEY_SELF: 9, K.KEY_QUARTER: 20, K.KEY_RESERVE: 10})
        self.assertEqual(self.sm["pool_counts"]["theme_watch"], 68)
        self.assertEqual(check_g3(self.sm), {"pass": True, "reason": ""})
        self.assertEqual(self.sm["run_stats_present"], {K.KEY_THEME_LINE: True, K.KEY_MOMENTUM: True})
        self.assertEqual((self.sm["pool_scheme"], self.sm["unknown_pool_keys"], self.sm["primary_unique"]),
                         ("2027Q1", [], True))
        self.assertEqual(self.sm["legacy_coverage"]["missing"], [])
        self.assertTrue(self.sm["ocean_unchanged"])

    def test_quarter_cards(self):
        self.assertEqual(self.ids(K.KEY_QUARTER), [m["stock_id"] for m in self.frozen["members"]])
        for c, m in zip(self.pools[K.KEY_QUARTER], self.frozen["members"]):
            self.assertEqual((c["q_badge"], c["q_rank"], c["signal_mode"]), ("🧭Q1", m["rank"], "live"))
            self.assertEqual(c["q_return_since_freeze"], round((c["close"] / m["freeze_price"] - 1) * 100, 2))
            self.assertIsNone(c["q_excess_vs_twii"])         # 大盤抓不到，不以 0 冒充
        self.assertEqual(self.rep["watchlist_meta"]["status"], "frozen")
        self.assertIs(self.rep["watchlist_meta"]["fallback"], False)

    def test_momentum_cap_keeps_full_history(self):
        ids = self.ids(K.KEY_MOMENTUM)
        st = self.rep["run_stats"]["momentum"]
        self.assertEqual((len(ids), st["before_cap"], st["after_cap"]), (12, 20, 12))
        ocean = self.docs["ocean_history.preview.json"]
        self.assertTrue(all(ocean[s]["last_date"] == DAY for s in HOT))
        self.assertIn("2330", ocean)
        self.assertEqual(set(self.docs["stock_result_cache.json"]), set(HOT))
        self.assertEqual(set(ids) | set(st["dropped"]), set(HOT))
        self.assertEqual(set(st["coarse"]), {"vol", "ma30", "ma5", "volratio"})
        self.assertEqual(run_radar(self.env.root)[0]["pools"][K.KEY_MOMENTUM], self.pools[K.KEY_MOMENTUM])   # 可重現

    def test_only_live_cards_carry_buy(self):
        for key, c in cards_of(self.rep):
            self.assertEqual(c["signal_mode"] in ("live", "shadow", "none"), True)
            if c["signal_mode"] != "live":
                self.assertEqual(c["action"], WATCH, (key, c["stock_id"]))
        for c in self.pools[K.KEY_THEME_LINE]:
            self.assertEqual((c["signal_mode"], c["line_action"]), ("shadow", BUY))
        uni = [c for k, c in cards_of(self.rep) if k == K.KEY_UNIVERSE]
        self.assertIn(BUY, {c["raw_action"] for c in uni})
        self.assertTrue(all("line_action" in c and "closes_21d" in c for c in uni))
        self.assertEqual({c["tier"] for c in self.rep["theme_watch"][K.UNIVERSE_PASSIVE_THEME]["stocks"]},
                         {"Tier 1", "Tier 2", "Tier 3"})

    def test_theme_line_picks_exist(self):
        n = len(self.pools[K.KEY_THEME_LINE])
        self.assertTrue(1 <= n <= C.THEME_LINE_TOTAL_CAP)
        self.assertEqual(self.rep["run_stats"]["theme_line"]["picked"], n)
        self.assertEqual(self.rep["run_stats"]["theme_line"]["universe"], 68)

    def test_watch_pools_use_no_finmind(self):
        watch = [c for k in (K.KEY_RESERVE, K.KEY_MIGRATION) for c in self.pools[k]]
        self.assertTrue(watch)
        for c in watch:
            self.assertEqual((c["signal_basis"], c["inst_buy"], c["chip_signal"]), ("price_only", None, None))
        others = {c["stock_id"] for k, c in cards_of(self.rep) if k not in (K.KEY_RESERVE, K.KEY_MIGRATION)} | set(HOT)
        self.assertEqual(set(self.req.sids) - others, set())
        self.assertEqual(len(self.req.sids), len(set(self.req.sids)))      # 同檔只抓一次
        self.assertEqual(self.rep["run_stats"]["api_calls"], len(self.req.sids))
        self.assertLess(len(self.req.sids), C.API_SOFT)

    def test_common_fields(self):
        for key, c in cards_of(self.rep):
            self.assertTrue({"primary_pool", "legacy_pool", "signal_mode", "action"} <= set(c), key)
            self.assertNotEqual(c["theme_tag"], "🔩 石英/被動元件")
        maple = next(c for _, c in cards_of(self.rep) if c["stock_id"] == "1785")
        self.assertEqual((maple["legacy_pool"], maple["legacy_source_label"]), (K.LEGACY_KEY_MAPLE, "原：楓大"))
        etf = {c["stock_id"] for c in self.pools[K.KEY_SELF] if "造市避險" in c.get("chip_note", "")}
        self.assertEqual(etf, {"00923", "00910"})
        flagged = {k for k, c in cards_of(self.rep) if c.get("event_flags")}
        self.assertEqual(flagged, {K.KEY_HEDGE})
        self.assertEqual(self.rep["events_meta"]["active_events"], ["E-ALL"])

    def test_stale_human_check_is_not_reused(self):
        """建表當日的快照隔天就過期：未查核要列出，不得當成沒事。"""
        self.assertFalse(self.rep["run_stats"]["unverified"].get("2484"))   # 當日有效
        root = tempfile.mkdtemp(prefix="v10s_")
        self.addCleanup(shutil.rmtree, root)
        shutil.copytree(self.env.root, root, dirs_exist_ok=True)
        os.remove(os.path.join(root, "watchlist", "manual_exclusions_2027Q1.json"))
        path = os.path.join(root, "watchlist", "status_2027Q1.json")
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
        doc["fetched_at"] = "2026-12-30T15:00:00+08:00"
        with open(path, "w", encoding="utf-8") as f:
            json.dump(doc, f)
        rep = run_radar(root)[0]
        self.assertEqual(rep["run_stats"]["unverified"]["2484"], ["X2b", "X2c"])

    def test_dashboard_excludes_unofficial_pools(self):
        by = self.rep["dashboard_stats"]["pool_buy_stats"]
        self.assertEqual(set(by), {K.KEY_HEDGE, K.KEY_SELF, K.KEY_QUARTER})
        r = self.rep["dashboard_stats"]["action_ratio"]
        self.assertEqual(r["buy"] + r["watch"], 29)

    def test_downstream_readers(self):
        cards, from_universe = gtg._passive_source(self.rep)
        self.assertEqual((len(cards), from_universe), (13, True))
        brief = premarket.build_brief(copy.deepcopy(self.rep), {}, premarket.overnight_moves({}, "2027-01-04"),
                                      "2027-01-04", {"2027-01-01"}, K.POOL_LAYERS, "tactical", K.POOL_DISPLAY_NAMES)
        rows = brief["watchlist"]
        self.assertTrue(rows)
        self.assertEqual({r["signal_pool"] for r in rows}, {K.KEY_MOMENTUM})

    def test_inputs_untouched(self):
        self.assertEqual({n: os.path.getmtime(os.path.join(self.env.w, n)) for n in os.listdir(self.env.w)}, self.before)


class Degraded(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.env = frozen_dir()

    @classmethod
    def tearDownClass(cls):
        cls.env.doCleanups()

    def test_missing_watchlist_blocks_release_but_reports(self):
        path = os.path.join(self.env.w, "2027Q1.json")
        os.rename(path, path + ".off")
        try:
            rep, sm, _, _ = run_radar(self.env.root)
        finally:
            os.rename(path + ".off", path)
        self.assertEqual(rep["pools"][K.KEY_QUARTER], [])
        self.assertIs(rep["watchlist_meta"]["fallback"], True)
        self.assertIn("file_missing:2027Q1.json", str(rep["watchlist_meta"]["blocking"]))
        self.assertNotIn(os.path.basename(self.env.root), json.dumps(rep, ensure_ascii=False))     # 戰報會公開，不可帶本機路徑
        self.assertEqual(sm["legacy_coverage"]["missing"], [])
        self.assertEqual(check_g3(sm)["reason"], "summary_blocked")

    def test_api_budget_protects_core_pools(self):
        rep, _, _, req = run_radar(self.env.root, API_SOFT=10, API_HARD=30)
        self.assertEqual(len(req.sids), 30)
        for c in rep["pools"][K.KEY_HEDGE] + rep["pools"][K.KEY_SELF]:
            self.assertNotIn("API 預算保護", c.get("data_note") or "")
        self.assertEqual(rep["run_stats"]["momentum"]["before_cap"], 10)
        noted = [c for _, c in cards_of(rep) if "API 預算保護" in (c.get("data_note") or "")]
        self.assertTrue(noted)
        self.assertLessEqual({c["stock_id"] for c in noted}, set(rep["run_stats"]["api_budget"]["skipped"]))

    def test_shadow_quarter(self):
        with mock.patch.dict(K.POOL_SIGNAL_MODE, {K.KEY_QUARTER: "shadow"}):
            rep = run_radar(self.env.root, QUARTER_SIGNAL_MODE="shadow")[0]
        q = rep["pools"][K.KEY_QUARTER]
        self.assertEqual({(c["action"], c["signal_mode"]) for c in q}, {(WATCH, "shadow")})
        self.assertIn(BUY, {c["raw_action"] for c in q})
        self.assertNotIn(K.KEY_QUARTER, rep["dashboard_stats"]["pool_buy_stats"])

    def test_heat_failure_does_not_stop_report(self):
        with mock.patch.object(TH, "heat_report", side_effect=ZeroDivisionError):
            rep = run_radar(self.env.root)[0]
        self.assertIs(rep["run_stats"]["theme_line"]["heat_error"], True)
        self.assertEqual(rep["theme_heat"], {})


class ApiCap(unittest.TestCase):
    """51-01：每次實際送出前都檢查並計數，含重試、股票清單、行情補抓。"""

    def send(self, start, priority, answer=None, dataset=None, cached=False, n=1):
        """回傳 (實際送出, 帳面次數, 是否被擋)。"""
        answer = answer or TD._FakeResp({"msg": "failure"})
        got = []
        for i in range(n):
            obj = types.SimpleNamespace(R=radar, today=DAY, budget=RP.ApiBudget.radar_budget(), skipped=[])
            got.append((dataset or RP.INST, f"{1000 + i}", obj))
        cache = {f"{d}_{s}_2026-12-01_{DAY}": {"ts": "", "data": [{"a": 1}]} for d, s, _ in got} if cached else {}
        with mock.patch.multiple(radar, _finmind_cache=cache, _api_calls_count=start, _finmind_stop="",
                                 time=mock.Mock()), mock.patch.object(radar.requests, "get") as get, \
                contextlib.redirect_stdout(io.StringIO()):
            get.return_value = answer
            flags = [RP.Report2027Q1.fetch(o, d, "2026-12-01", s, priority)[1] for d, s, o in got]
            return get.call_count, radar._api_calls_count, flags[-1]

    def test_limits_with_failing_retries(self):
        core, other = K.POOL_PRIORITY[K.KEY_QUARTER], K.POOL_PRIORITY[K.KEY_MOMENTUM]
        for start, pri, sent in ((169, core, 3), (169, other, 1), (170, core, 3), (170, other, 0),
                                 (194, core, 1), (194, other, 0), (195, core, 0), (195, other, 0)):
            for dataset in (RP.INST, "TaiwanStockPrice"):
                with self.subTest(start=start, pri=pri, dataset=dataset):
                    blocked = sent < 3
                    self.assertEqual(self.send(start, pri, dataset=dataset), (sent, start + sent, blocked))

    def test_never_over_hard_limit_under_constant_failure(self):
        self.assertEqual(self.send(0, 1, n=100)[:2], (C.API_HARD, C.API_HARD))
        self.assertEqual(self.send(0, 5, n=100)[:2], (C.API_SOFT, C.API_SOFT))

    def test_cache_hit_is_free_even_when_spent(self):
        for start in (169, 170, 194, 195):
            self.assertEqual(self.send(start, 5, cached=True), (0, start, False))

    def test_quota_reply_stops_the_whole_run(self):
        resp = TD._FakeResp({"msg": "Requests reach the upper limit", "status": 402})
        resp.status_code = 402
        self.assertEqual(self.send(10, 1, answer=resp, n=5), (1, 11, True))

    def test_stock_list_is_counted_and_capped(self):
        """清單快取缺檔時也占額度，連續失敗要停在上限內並回報未產出。"""
        with mock.patch.multiple(radar, _finmind_cache={}, _api_calls_count=0, _finmind_stop="", time=mock.Mock()), \
                mock.patch.object(radar.requests, "get", return_value=TD._FakeResp({"msg": "failure"})) as get:
            budget = RP.ApiBudget(1, 2)
            df = radar.fetch_finmind("TaiwanStockInfo", "2020-01-01", DAY, "", allow=lambda u: budget.allow(u, 1))
            self.assertEqual((get.call_count, radar._api_calls_count, df.attrs["api_blocked"]), (2, 2, True))

    def test_old_pool_keeps_its_retries_but_counts_each(self):
        with mock.patch.multiple(radar, _finmind_cache={}, _api_calls_count=300, time=mock.Mock()), \
                mock.patch.object(radar.requests, "get", return_value=TD._FakeResp({"msg": "failure"})) as get:
            radar.fetch_finmind(RP.INST, "2026-12-01", DAY, "2330")
            self.assertEqual((get.call_count, radar._api_calls_count), (3, 303))

    def test_whole_run_with_quota_reply_still_reports(self):
        """整輪都回 402：只送 1 次，其餘卡片標示籌碼暫缺，摘要寫明停止原因。"""
        env = frozen_dir()
        self.addCleanup(env.doCleanups)
        resp = TD._FakeResp({"msg": "limit"})
        resp.status_code = 402
        with mock.patch.object(Requests, "get", autospec=True,
                               side_effect=lambda self, url, params=None, timeout=None: self.sids.append(1) or resp):
            rep, _, _, req = run_radar(env.root)
        b = rep["run_stats"]["api_budget"]
        self.assertEqual((len(req.sids), b["sent"], b["stopped"]), (1, 1, "FinMind 回覆額度用盡（402）"))
        self.assertEqual(rep["pools"][K.KEY_MOMENTUM], [])
        for c in rep["pools"][K.KEY_HEDGE] + rep["pools"][K.KEY_QUARTER]:
            self.assertIn("API 預算保護", c["data_note"])
            self.assertNotEqual((c["stock_id"] in ETFS, c["action"]), (False, BUY))


def at_day(day, fn):
    """把時鐘與行情最後一天換成 day 再跑 fn。"""
    clock = type("Day", (Clock,), {"utcnow": classmethod(lambda cls: _dt.fromisoformat(day + "T12:39:00"))})
    with mock.patch.dict(globals(), {"DAY": day, "Clock": clock}):
        return fn()


def paired(rep, sm):
    """改過戰報後，重算摘要裡跟著戰報走的兩項（張數、檔案雜湊），讓案例只剩要測的那個差異。回傳戰報檔內容。"""
    raw = json.dumps(rep, ensure_ascii=False).encode("utf-8")
    sm["report_sha256"] = hashlib.sha256(raw).hexdigest()
    if "pool_counts" in sm:
        sm["pool_counts"].update({k: len(v) for k, v in rep["pools"].items()})
    return raw


class SwitchCheck(unittest.TestCase):
    """51-05：什麼樣的戰報才算換池成功。"""
    @classmethod
    def setUpClass(cls):
        cls.env = frozen_dir()
        cls.path = os.path.join(cls.env.w, "2027Q1.json")
        cls.rep, cls.sm, _, _ = run_radar(cls.env.root)
        cls.wl = cls.read(DAY)
        cls.live = at_day("2027-01-04", lambda: run_radar(cls.env.root))[:2]

    @classmethod
    def tearDownClass(cls):
        cls.env.doCleanups()

    @classmethod
    def read(cls, day):
        return QP.load_watchlist(cls.path, None, day, self_ids=set(radar.V10_SELF_POOL))

    def ask(self, change=None, wl=None, day=DAY):
        rep, sm = copy.deepcopy(self.live if day == "2027-01-04" else (self.rep, self.sm))
        sm["report_sha256"] = "x"                       # 換成與測試用雜湊一致；配對本身另有案例驗
        if change:
            change(rep, sm)
        return check_switch(rep, sm, watchlist=wl or self.wl, today=day, report_sha256="x")

    def test_freeze_day_and_effective_day(self):
        self.assertEqual(self.ask(), {"pass": True, "reasons": [], "effective": False})
        self.assertEqual(self.ask(wl=self.read("2027-01-04"), day="2027-01-04"), {"pass": True, "reasons": [], "effective": True})
        self.assertEqual(self.ask(wl=self.read("2027-01-04"), day="2027-04-01")["reasons"],
                         ["g3:outside_effective_dates", "report_date"])

    def test_same_count_but_wrong_content(self):
        """53-01：張數不變，換股、重複、錯版本、錯日期都要擋；凍結當晚與生效日各驗一次。"""
        Q = K.KEY_QUARTER

        def fewer(r, s):
            r["pools"][Q].pop()
            s["pool_counts"][Q] = r["watchlist_meta"]["active_n"] = 19

        def meta(**kw):
            return lambda r, s: r["watchlist_meta"].update(kw)
        cases = {"換成名單外": (lambda r, s: r["pools"][Q][0].update(stock_id="9998"), "quarter_ids"),
                 "換成候補": (lambda r, s: r["pools"][Q][0].update(stock_id=r["pools"][K.KEY_RESERVE][0]["stock_id"]), "quarter_ids"),
                 "代碼變數字": (lambda r, s: r["pools"][Q][0].update(stock_id=9998), "quarter_ids"),
                 "重複卡": (lambda r, s: r["pools"][Q].__setitem__(1, copy.deepcopy(r["pools"][Q][0])), "duplicate_cards:" + Q),
                 "自選重複": (lambda r, s: r["pools"][K.KEY_SELF].__setitem__(1, r["pools"][K.KEY_SELF][0]), "duplicate_cards:" + K.KEY_SELF),
                 "一起改成 19": (fewer, "quarter_ids"), "錯季": (meta(quarter="2027Q2"), "list_quarter"),
                 "有效檔數 0": (meta(active_n=0), "list_count"), "基準日": (meta(base_date="2026-12-30"), "list_base_date"),
                 "別份名單": (meta(content_hash="sha256:" + "0" * 64), "list_content_hash"),
                 "沒寫雜湊": (lambda r, s: r["watchlist_meta"].pop("content_hash"), "list_content_hash"),
                 "規則版本": (meta(rule_version="Q-0.1"), "list_rule_version"),
                 "凍結時間": (meta(frozen_at="2026-12-30T15:00:00+08:00"), "list_frozen_at"),
                 "戰報是昨天的": (lambda r, s: r.update(last_updated="2026/12/30 20:45"), "report_date"),
                 "行情落後": (lambda r, s: r.update(latest_trade_date="2026-12-30"), "report_date")}
        for day in (DAY, "2027-01-04"):
            wl = self.read(day)
            self.assertTrue(self.ask(wl=wl, day=day)["pass"])
            for name, (change, reason) in cases.items():
                with self.subTest(day + name):
                    r = self.ask(change, wl=wl, day=day)
                    self.assertFalse(r["pass"])
                    self.assertIn(reason, r["reasons"])

    def test_check_date_must_be_in_the_display_period(self):
        for day in ("2026-11-01", "2026-12-30"):
            r = self.ask(wl=self.read(day), day=day)
            self.assertFalse(r["pass"])
            self.assertIn("before_base_date", r["reasons"])
        self.assertFalse(self.ask(day="20261231")["pass"])
        rep, sm = copy.deepcopy((self.rep, self.sm))                          # 1/1 重看 12/31 的戰報：日期對不上
        self.assertEqual(check_switch(rep, sm, watchlist=self.read("2027-01-01"), today="2027-01-01",
                                      report_sha256=sm["report_sha256"])["reasons"], ["report_date"])

    def test_command_leaves_a_record(self):
        """指令的結束碼可接在交付之前；不通過時交付不會執行，兩種結果都有紀錄。"""
        with tempfile.TemporaryDirectory() as d:
            sent = []
            for name, sid, code in (("good", None, 0), ("bad", "9998", 1)):
                rep = copy.deepcopy(self.rep)
                if sid:
                    rep["pools"][K.KEY_QUARTER][0]["stock_id"] = sid
                sm = copy.deepcopy(self.sm)
                for n, raw in (("rep", paired(rep, sm)), ("sum", json.dumps(sm, ensure_ascii=False).encode("utf-8"))):
                    with open(os.path.join(d, n), "wb") as f:
                        f.write(raw)
                argv = ["--report", os.path.join(d, "rep"), "--summary", os.path.join(d, "sum"), "--watchlist", self.path,
                        "--today", DAY, "--out", os.path.join(d, name)]
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                    got = go_main(argv, radar.V10_SELF_POOL)
                    self.assertRaises(SystemExit, go_main, argv, radar.V10_SELF_POOL)      # 紀錄不覆寫
                if got == 0:
                    sent.append(name)
                self.assertEqual(got, code)
                with open(os.path.join(d, name), encoding="utf-8") as f:
                    rec = json.load(f)
                self.assertEqual((rec["result"]["pass"], len(rec["inputs"])), (code == 0, 3))
            self.assertEqual(sent, ["good"])
            argv[1] = os.path.join(d, "nothing")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(go_main(argv[:-2], radar.V10_SELF_POOL), 1)

    def test_empty_pool_is_fine_but_missing_pool_is_not(self):
        def stale(rep, sm):
            for k in (K.KEY_MOMENTUM, K.KEY_THEME_LINE, K.KEY_MIGRATION):
                rep["pools"][k], sm["pool_counts"][k] = [], 0
        def empty(rep, sm):
            stale(rep, sm)
            assign_primary_pool(rep["pools"], rep["theme_watch"], K.POOL_LAYERS, K.POOL_PRIORITY)
        self.assertIn("primary_pool", self.ask(stale)["reasons"])
        self.assertTrue(self.ask(empty)["pass"])
        for key in K.POOLS_IN_REPORT:
            with self.subTest(key):
                r = self.ask(lambda rep, sm: rep["pools"].pop(key))
                self.assertIn("missing_pool:" + key, r["reasons"])
                self.assertFalse(r["pass"])

    def test_bad_formats(self):
        def scheme(rep, sm):
            rep.pop("pool_scheme")
        cases = {"old_format": scheme,
                 "scheme_invalid": lambda r, s: r["pools"].update({K.LEGACY_KEY_KAWA: []}),
                 "schema_version": lambda r, s: r.pop("schema_version"),
                 "theme_watch": lambda r, s: r.pop("theme_watch"),
                 "pool_cards": lambda r, s: r["pools"].update({K.KEY_MOMENTUM: ["2330"]}),
                 "summary_mismatch": lambda r, s: r["pools"][K.KEY_RESERVE].pop(),
                 "watchlist_degraded": lambda r, s: r["watchlist_meta"].update(status="preview"),
                 "invalid_input": lambda r, s: s.pop("pool_counts")}
        for reason, change in cases.items():
            with self.subTest(reason):
                r = self.ask(change)
                self.assertIn(reason, r["reasons"])
                self.assertFalse(r["pass"])
        inside = self.ask(lambda r, s: r["pools"].update({K.KEY_UNIVERSE: []}) or r.pop("theme_watch"))
        self.assertIn("theme_watch", inside["reasons"])                    # 塞進 pools 不算獨立輸出

    def test_first_day_19_fails(self):
        def drop(rep, sm):
            rep["pools"][K.KEY_QUARTER].pop()
            sm["pool_counts"][K.KEY_QUARTER] = 19
        self.assertEqual(self.ask(drop)["reasons"], ["g3:freeze_count", "quarter_ids"])
        self.assertFalse(self.ask(drop, wl=self.read("2027-01-04"), day="2027-01-04")["pass"])

    def test_missing_list_is_not_a_switch(self):
        os.rename(self.path, self.path + ".off")
        try:
            rep, sm, _, _ = run_radar(self.env.root)
            wl = self.read(DAY)
        finally:
            os.rename(self.path + ".off", self.path)
        self.assertEqual(tuple(rep["pools"]), K.POOLS_IN_REPORT)           # 戰報照出、七池都在
        r = check_switch(rep, sm, watchlist=wl, today=DAY)
        self.assertFalse(r["pass"])
        self.assertIn("watchlist_degraded", r["reasons"])

    def test_midquarter_transfer(self):
        """精選股轉入自選：有當日紀錄時精選 19、自選 10；自選檔數須由 JW 核准，沒有紀錄則不通過。"""
        day, doc = "2027-01-06", self.env.doc()
        sid = doc["members"][3]["stock_id"]
        change = {"type": "transfer_to_self", "trigger": "J1A", "stock_id": sid, "date": day, "approved_by": "JW", "note": "測試"}
        own = list(radar.V10_SELF_POOL) + [sid]
        with mock.patch.object(radar, "V10_SELF_POOL", own):
            for changes, reason in (([change], ""), ([], "watchlist_degraded")):
                self.env.put("2027Q1.json", dict(doc, changes=changes))
                try:
                    rep, sm, _, _ = at_day(day, lambda: run_radar(self.env.root))
                    wl = self.read(day)
                finally:
                    self.env.put("2027Q1.json", doc)
                self.assertEqual([len(rep["pools"][k]) for k in (K.KEY_SELF, K.KEY_QUARTER)], [10, 19])
                pair = {"report_sha256": sm["report_sha256"]}
                r = check_switch(rep, sm, watchlist=wl, today=day, own_expected=10, **pair)
                self.assertEqual(r["pass"], not reason, r)
                if reason:
                    self.assertIn(reason, r["reasons"])
                self.assertFalse(check_switch(rep, sm, watchlist=wl, today=day, **pair)["pass"])      # 沒給核准檔數就不過


class SwitchIdentity(unittest.TestCase):
    """55 號：自選、避險逐檔核對（54-01），摘要與戰報配對（54-02）。每案都走 check_switch 與實際命令列，兩邊結果須相同。"""
    S, H, Q = K.KEY_SELF, K.KEY_HEDGE, K.KEY_QUARTER

    @classmethod
    def setUpClass(cls):
        cls.env = frozen_dir()
        cls.path = os.path.join(cls.env.w, "2027Q1.json")
        cls.runs, cls.raw = {}, {}
        for day in (DAY, "2027-01-04"):
            rep, sm, _, req = at_day(day, lambda: run_radar(cls.env.root))
            cls.runs[day], cls.raw[day] = (rep, sm), req.report_bytes
        cls.doc = cls.env.doc()
        cls.sid = cls.doc["members"][3]["stock_id"]
        cls.change = {"type": "transfer_to_self", "trigger": "J1A", "stock_id": cls.sid, "date": "2027-01-06",
                      "approved_by": "JW", "note": "測試"}
        with mock.patch.object(radar, "V10_SELF_POOL", radar.V10_SELF_POOL + [cls.sid]), cls.listed([cls.change]):
            rep, sm, _, req = at_day("2027-01-06", lambda: run_radar(cls.env.root))
        cls.runs["2027-01-06"], cls.raw["2027-01-06"] = (rep, sm), req.report_bytes

    @classmethod
    def tearDownClass(cls):
        cls.env.doCleanups()

    @classmethod
    @contextlib.contextmanager
    def listed(cls, changes):
        cls.env.put("2027Q1.json", dict(cls.doc, changes=changes))
        try:
            yield
        finally:
            cls.env.put("2027Q1.json", cls.doc)

    def ask(self, raw, sm, day=DAY, own=9, self_ids=None, changes=(), hedge_ids=None):
        """回傳 (結果, 結束碼)；順便確認 check_switch 與命令列一致、--out 有紀錄。"""
        with self.listed(list(changes)), tempfile.TemporaryDirectory() as d:
            names = [os.path.join(d, n) for n in ("r", "s", "out")]
            for path, data in zip(names, (raw, json.dumps(sm, ensure_ascii=False).encode("utf-8"))):
                with open(path, "wb") as f:
                    f.write(data)
            ids = radar.V10_SELF_POOL if self_ids is None else self_ids
            wl = QP.load_watchlist(self.path, None, day, self_ids=set(ids))
            with contextlib.redirect_stdout(io.StringIO()):
                code = go_main(["--report", names[0], "--summary", names[1], "--watchlist", self.path, "--today", day,
                                "--own-expected", str(own), "--out", names[2]], ids, hedge_ids)
            with open(names[2], encoding="utf-8") as f:
                rec = json.load(f)
            self.assertEqual(rec["inputs"]["report"]["sha256"], hashlib.sha256(raw).hexdigest())
        direct = check_switch(json.loads(raw), sm, watchlist=wl, today=day, own_expected=own, own_ids=ids, hedge_ids=hedge_ids,
                              self_snapshot=self.doc["self_snapshot"], report_sha256=hashlib.sha256(raw).hexdigest())
        self.assertEqual(rec["result"], direct)
        self.assertEqual(code, 0 if direct["pass"] else 1)
        return direct

    def cards(self, change, day=DAY, **kw):
        """只動戰報卡片，摘要同步重產。"""
        rep, sm = copy.deepcopy(self.runs[day])
        change(rep["pools"])
        return self.ask(paired(rep, sm), sm, day, **kw)

    def test_files_written_by_the_run_pass_as_they_are(self):
        for day, effective in ((DAY, False), ("2027-01-04", True)):
            rep, sm = self.runs[day]
            self.assertEqual(sm["report_sha256"], hashlib.sha256(self.raw[day]).hexdigest())
            self.assertEqual(self.ask(self.raw[day], sm, day), {"pass": True, "reasons": [], "effective": effective})

    def test_order_does_not_matter(self):
        def shuffle(p):
            for k in (self.S, self.H, self.Q):
                p[k].reverse()
        for day in (DAY, "2027-01-04"):
            self.assertTrue(self.cards(shuffle, day)["pass"])

    def test_wrong_own_or_hedge_is_located(self):
        S, H, Q = self.S, self.H, self.Q

        def swap(p):
            p[S][0], p[H][0] = p[H][0], p[S][0]
        put = lambda key, i, sid: lambda p: p[key][i].update(stock_id=sid)      # noqa: E731
        own_last = len(self.runs[DAY][0]["pools"][S]) - 1
        cases = {
            "自選避險互換": (swap, {S: {"extra": ["00635U"], "missing": ["2484"]}, H: {"extra": ["2484"], "missing": ["00635U"]}}),
            "自選換股": (put(S, own_last, "9998"), {S: {"extra": ["9998"], "missing": ["00910"]}}),
            "避險換股": (put(H, 0, "00999"), {H: {"extra": ["00999"], "missing": ["00635U"]}}),
            "掉前導零": (put(S, own_last, "910"), {S: {"extra": ["910"], "missing": ["00910"]}}),
            "代碼變數字": (put(S, 0, 2484), {S: {"extra": [2484], "missing": ["2484"]}}),
            "掉 ETF 字尾": (put(H, 0, "00635"), {H: {"extra": ["00635"], "missing": ["00635U"]}}),
            "自選重複": (lambda p: p[S].__setitem__(1, p[S][0]), {S: {"missing": ["3221"], "duplicate": ["2484"]}}),
            "避險重複": (lambda p: p[H].__setitem__(1, p[H][0]), {H: {"missing": ["00708L"], "duplicate": ["00635U"]}}),
            "自選漏卡": (lambda p: p[S].pop(0), {S: {"missing": ["2484"]}}),
            "避險漏卡": (lambda p: p[H].pop(0), {H: {"missing": ["00635U"]}}),
            "自選多卡": (lambda p: p[S].append(dict(p[S][0], stock_id="9998")), {S: {"extra": ["9998"]}}),
            "精選換股": (put(Q, 0, "9998"), {Q: {"extra": ["9998"], "missing": [self.doc["members"][0]["stock_id"]]}}),
        }
        codes = {S: "self_ids", H: "hedge_ids", Q: "quarter_ids"}
        for day in (DAY, "2027-01-04"):
            for name, (change, diff) in cases.items():
                with self.subTest(day + name):
                    r = self.cards(change, day)
                    self.assertFalse(r["pass"])
                    self.assertEqual(r["pool_diff"], diff)
                    self.assertFalse([x for x in r["reasons"] if x.startswith("summary")], "摘要相符，須由代碼檢查攔下")
                    self.assertEqual({x for x in r["reasons"] if x in codes.values()}, {codes[k] for k in diff})

    def test_transfer_needs_the_approved_stock_in_own_pool(self):
        day, S, Q = "2027-01-06", self.S, self.Q
        ten = radar.V10_SELF_POOL + [self.sid]
        ok = dict(day=day, own=10, self_ids=ten, changes=[self.change])
        self.assertEqual([len(self.runs[day][0]["pools"][k]) for k in (S, Q)], [10, 19])
        self.assertTrue(self.ask(self.raw[day], self.runs[day][1], **ok)["pass"])
        same = lambda p: None                                                    # noqa: E731
        self.assertTrue(self.cards(same, **dict(ok, self_ids=None))["pass"])     # 程式名單未改，靠核准紀錄認得轉入的那一檔
        other = self.cards(lambda p: p[S][-1].update(stock_id="9998"), **ok)
        self.assertEqual((other["reasons"], other["pool_diff"]), (["self_ids"], {S: {"extra": ["9998"], "missing": [self.sid]}}))
        for own in (9, 10):                                                      # 漏轉入：核准檔數填 9 或 10 都不能過
            lost = self.cards(lambda p: p[S].pop(), **dict(ok, own=own))
            self.assertIn("self_ids", lost["reasons"])
            self.assertEqual(lost["pool_diff"], {S: {"missing": [self.sid]}})
        self.assertEqual(self.cards(same, **dict(ok, own=9))["reasons"], ["g3:pool_counts"])
        no_record = self.cards(same, **dict(ok, changes=[]))
        self.assertIn("self_source", no_record["reasons"])
        self.assertFalse(self.cards(same, **dict(ok, changes=[], self_ids=None))["pass"])

    def test_code_list_must_match_the_list_approved_at_freeze(self):
        """程式名單跟戰報一起改錯，兩邊會一致；用凍結檔記的自選名單抓出來。"""
        wrong = radar.V10_SELF_POOL[:-1] + ["9998"]
        r = self.cards(lambda p: p[self.S][-1].update(stock_id="9998"), self_ids=wrong)
        self.assertEqual((r["reasons"], r["pool_diff"]), (["self_source"], {"self_source": {"extra": ["9998"], "missing": ["00910"]}}))
        for kw in ({"self_ids": []}, {"hedge_ids": []}, {"hedge_ids": ["2484"]}):
            self.assertIn("approved_list", self.ask(self.raw[DAY], self.runs[DAY][1], **kw)["reasons"])

    def test_primary_pool_is_recomputed_from_all_cards(self):
        day = "2027-01-04"
        for key, wrong in ((K.KEY_MOMENTUM, self.S), (self.H, K.KEY_MOMENTUM), (self.Q, self.H)):
            r = self.cards(lambda p: p[key][0].update(primary_pool=wrong), day)
            self.assertEqual(r["reasons"], ["primary_pool"])
            self.assertIn(self.runs[day][0]["pools"][key][0]["stock_id"], r["primary_diff"][0])
        rep, sm = copy.deepcopy(self.runs[day])
        card = next(iter(rep["theme_watch"].values()))["stocks"][0]
        card.pop("primary_pool")
        self.assertIn("primary_pool", self.ask(paired(rep, sm), sm, day)["reasons"])
        rep, sm = copy.deepcopy(self.runs[day])
        own, momentum = rep["pools"][self.S][0], rep["pools"][K.KEY_MOMENTUM][0]
        momentum.update(stock_id=own["stock_id"], primary_pool=self.S)
        rep["pools"] = dict(reversed(list(rep["pools"].items())))
        self.assertTrue(self.ask(paired(rep, sm), sm, day)["pass"])
        own["primary_pool"] = momentum["primary_pool"] = K.KEY_MOMENTUM
        rep["pool_meta"][K.KEY_MOMENTUM]["priority"] = 0
        self.assertIn("primary_pool", self.ask(paired(rep, sm), sm, day)["reasons"])

    def test_strict_dry_run_metadata(self):
        raw, sm = self.raw[DAY], self.runs[DAY][1]
        valid = dict(sm["watchlist"], blocking=[])
        self.assertTrue(self.ask(raw, dict(sm, watchlist=valid))["pass"])
        for meta in (None, [], {}, {"status": "frozen"}, {"fallback": False}, dict(valid, status="degraded"),
                     dict(valid, fallback=0), dict(valid, fallback=None), dict(valid, blocking=None),
                     dict(valid, blocking=False), dict(valid, blocking=["blocked"])):
            with self.subTest(meta=meta):
                self.assertIn("summary_watchlist", self.ask(raw, dict(sm, watchlist=meta))["reasons"])
        for k in ("watchlist", "dry_run"):
            self.assertFalse(self.ask(raw, {a: b for a, b in sm.items() if a != k})["pass"])
        for flag in (False, 1, None, "true"):
            self.assertIn("summary_dry_run", self.ask(raw, dict(sm, dry_run=flag))["reasons"])
        rep, sm = copy.deepcopy(self.runs[DAY])
        rep.pop("dry_run")
        self.assertIn("summary_dry_run", self.ask(paired(rep, sm), sm)["reasons"])

    def test_report_changes_follow_trusted_record(self):
        day = "2027-01-06"
        rep, sm = copy.deepcopy(self.runs[day])
        kw = dict(day=day, own=10, changes=[self.change])
        row = rep["watchlist_meta"]["changes"][0]
        self.assertTrue(self.ask(self.raw[day], sm, **kw)["pass"])
        for value in (None, [], [row, row], [dict(row, stock_id="9998")], [dict(row, trigger="J2")],
                      [dict(row, type="remove")], [dict(row, date="2027-01-05")], [dict(row, replaced_by="9998")],
                      [{k: v for k, v in row.items() if k != "replaced_by"}]):
            with self.subTest(value=value):
                rep["watchlist_meta"]["changes"] = value
                self.assertIn("list_changes", self.ask(paired(rep, sm), sm, **kw)["reasons"])
        rep["watchlist_meta"].pop("changes")
        self.assertIn("list_changes", self.ask(paired(rep, sm), sm, **kw)["reasons"])
        future = dict(self.change, date="2027-01-07")
        self.assertTrue(self.ask(self.raw[DAY], self.runs[DAY][1], changes=[future])["pass"])
        r = self.ask(self.raw[day], self.runs[day][1], day=day, own=10, changes=[self.change, self.change])
        self.assertIn("list_changes", r["reasons"])

    def test_summary_must_be_a_success(self):
        sm = self.runs[DAY][1]
        cases = {"失敗但退出碼 0": ({"status": "Failed"}, {"summary_status"}), "成功但退出碼 1": ({"exit": 1}, {"summary_exit"}),
                 "都錯": ({"status": "Failed", "exit": 1}, {"summary_status", "summary_exit"}),
                 "退出碼 false": ({"exit": False}, {"summary_exit"}), "退出碼 0.0": ({"exit": 0.0}, {"summary_exit"}),
                 "退出碼字串": ({"exit": "0"}, {"summary_exit"}), "狀態空字串": ({"status": ""}, {"summary_status"}),
                 "狀態小寫": ({"status": "success"}, {"summary_status"}), "狀態是 true": ({"status": True}, {"summary_status"}),
                 "前日": ({"latest_trade_date": "2026-12-30"}, {"summary_date"}), "日期空": ({"latest_trade_date": ""}, {"summary_date"}),
                 "日期數字": ({"latest_trade_date": 20261231}, {"summary_date"}),
                 "舊池": ({"pool_scheme": None}, {"summary_scheme"}), "別季": ({"pool_scheme": "2027Q2"}, {"summary_scheme"}),
                 "legacy": ({"pool_scheme": "legacy"}, {"summary_scheme"}),
                 "雜湊空": ({"report_sha256": ""}, {"summary_report_sha256"}), "雜湊別份": ({"report_sha256": "0" * 64}, {"summary_report_sha256"})}
        for name, (change, want) in cases.items():
            with self.subTest(name):
                r = self.ask(self.raw[DAY], dict(sm, **change))
                self.assertEqual({x.split(":")[0] for x in r["reasons"]}, want)
        for key, want in (("status", "summary_status"), ("exit", "summary_exit"), ("latest_trade_date", "summary_date"),
                          ("pool_scheme", "summary_scheme"), ("report_sha256", "summary_report_sha256"), ("pool_counts", "invalid_input")):
            for bad in ({k: v for k, v in sm.items() if k != key}, dict(sm, **{key: None})):
                with self.subTest("缺 " + key):
                    r = self.ask(self.raw[DAY], bad)
                    self.assertEqual({x.split(":")[0] for x in r["reasons"]}, {want})
        for bad in ([], "Success", None):
            self.assertFalse(self.ask(self.raw[DAY], bad)["pass"])
        self.assertIn("summary_report_sha256", check_switch(                     # 沒告知戰報雜湊也不能當成已配對
            self.runs[DAY][0], sm, watchlist=QP.load_watchlist(self.path, None, DAY, self_ids=set(radar.V10_SELF_POOL)), today=DAY)["reasons"])

    def test_summary_from_another_run_is_refused(self):
        """同一天跑兩次、內容不同：各自配對通過，互配拒絕。"""
        later = type("Later", (Clock,), {"utcnow": classmethod(lambda cls: _dt(2026, 12, 31, 13, 5))})
        with mock.patch.dict(globals(), {"Clock": later}):
            rep2, sm2, _, req2 = run_radar(self.env.root)
        raw1, sm1, raw2 = self.raw[DAY], self.runs[DAY][1], req2.report_bytes
        self.assertNotEqual(raw1, raw2)
        self.assertEqual(rep2["latest_trade_date"], DAY)
        self.assertTrue(self.ask(raw1, sm1)["pass"] and self.ask(raw2, sm2)["pass"])
        for raw, sm in ((raw1, sm2), (raw2, sm1)):
            self.assertEqual(self.ask(raw, sm)["reasons"], ["summary_report_sha256"])
        r = self.ask(self.raw["2027-01-04"], sm1, "2027-01-04")                  # 前一次的摘要配今天的戰報
        self.assertEqual({x.split(":")[0] for x in r["reasons"]}, {"summary_date", "summary_report_sha256"})
        _, old_sm, _, old_req = run_radar(self.env.root, scheme="")              # 舊池乾跑：摘要照出、不算換池成功
        self.assertEqual(old_sm["report_sha256"], hashlib.sha256(old_req.report_bytes).hexdigest())
        self.assertEqual(self.ask(old_req.report_bytes, old_sm)["reasons"], ["old_format"])
        self.assertIn("summary_scheme", {x.split(":")[0] for x in self.ask(raw1, old_sm)["reasons"]})


class Switch(unittest.TestCase):
    def test_default_is_old_pools(self):
        self.assertIsNone(C.RADAR_POOL_SCHEME)
        with mock.patch.dict(os.environ):
            os.environ.pop("RADAR_POOL_SCHEME", None)
            self.assertIsNone(radar._pool_scheme())

    def test_environment_only_works_in_dry_run(self):
        with mock.patch.dict(os.environ, {"RADAR_POOL_SCHEME": "2027Q1", "RADAR_DRY_RUN": ""}):
            self.assertIsNone(radar._pool_scheme())
            os.environ["RADAR_DRY_RUN"] = "1"
            self.assertEqual(radar._pool_scheme(), "2027Q1")
            os.environ["RADAR_POOL_SCHEME"] = "2027Q2"
            self.assertRaises(ValueError, radar._pool_scheme)
        paths.reset()


def card(sid, theme="A", subcat="s1", score=50, **kw):
    return dict({"stock_id": sid, "theme": theme, "subcat": subcat, "close": 10, "ma5": 9, "ma30": 8, "volume": 5000,
                 "foreign_buy": 1, "trust_buy": 0, "rsi14": 60, "strength_score": score, "inst_grade": "A",
                 "vol_ratio": 1, "action": WATCH}, **kw)


class ThemeLine(unittest.TestCase):
    P = {"total_cap": 8, "theme_cap": 3, "subcat_cap": 2, "min_lots": 1000, "min_value_ntd": 5e7, "window": 20}

    def run_line(self, uni, heat, on=False, exempt=()):
        uni = {k: {"stocks": v} for k, v in uni.items()}
        ids = [c["stock_id"] for t in uni.values() for c in t["stocks"]]
        liq = {s: {"avg_vol_lots": 5000, "avg_value_ntd": 1e8, "n": 20, "n_days": 20, "window": 20, "days": 20} for s in ids}
        with mock.patch.object(TL, "passes_liquidity", lambda q, *a: (q["avg_vol_lots"] >= 1000, "")):
            return TL.run_theme_line(uni, heat, {"on": on, "exempt": set(exempt)}, 75, liq, self.P)

    def test_gate_order(self):
        cases = {"x1": {"signal_paused": True, "close": 1}, "ma30": {"ma30": 11, "ma5": 11}, "ma5": {"ma5": 11},
                 "a1": {"foreign_buy": 0, "rsi14": 90}, "a2": {"rsi14": 75}}
        for gate, kw in cases.items():
            picks, st = self.run_line({"A": [card("1", **kw)]}, {"A": {"state": "升溫"}})
            self.assertEqual((picks, st[gate]), ([], 1), gate)

    def test_heat_and_caps(self):
        four = [card(str(i), subcat=f"s{i}", score=90 - i) for i in range(4)]
        for state, n in (("升溫", 3), ("盤整", 1), ("降溫", 0)):
            picks, st = self.run_line({"A": copy.deepcopy(four)}, {"A": {"state": state}})
            self.assertEqual(len(picks), n, state)
        same = [card(str(i), score=90 - i) for i in range(4)]
        picks, st = self.run_line({"A": same}, {"A": {"state": "升溫"}})
        self.assertEqual(([c["stock_id"] for c in picks], st["cap_excluded"]), (["0", "1"], 2))
        self.assertEqual(same[2]["line_action"], WATCH)

    def test_beta_groups_share_one_cap(self):
        uni = {t: [card(f"{t}{i}", theme=t, subcat=f"{t}{i}") for i in range(3)] for t in "ABC"}
        heat = {t: {"state": "降溫"} for t in "AB"}
        heat["C"] = {"state": "升溫"}
        picks, _ = self.run_line(uni, heat, on=True, exempt={"C"})
        n = {t: sum(c["theme"] == t for c in picks) for t in "ABC"}
        self.assertEqual((n["A"] + n["B"], n["C"]), (3, 3))

    def test_stock_in_two_themes_counts_once(self):
        picks, st = self.run_line({"A": [card("1")], "B": [card("1", theme="B", subcat="s2")]},
                                  {"A": {"state": "升溫"}, "B": {"state": "升溫"}})
        self.assertEqual((len(picks), st["universe"], st["passed"]), (1, 1, 1))


class HeatAndBeta(unittest.TestCase):
    def seq(self, values):
        out, st = [], {}
        for i, v in enumerate(values):
            on, st = TH.beta_mode(v, 0.75, st, 3, f"d{i}")
            out.append(on)
        return out

    def test_beta_enter_and_release(self):
        self.assertEqual(self.seq([.6, .75, .7, .7, .75, .7, .7, .7]), [False, True, True, True, True, True, True, False])
        self.assertEqual(self.seq([.8, None, .7]), [True, True, True])

    def test_same_day_rerun_does_not_count_twice(self):
        st = {"on": True, "below_days": 1, "date": "d1"}
        on, a = TH.beta_mode(.5, .75, st, 3, "d2")
        on2, b = TH.beta_mode(.5, .75, a, 3, "d2")
        self.assertEqual((on, on2, a), (True, True, b))

    def test_exempt(self):
        heat = {"A": {"mean_corr": .6}, "B": {"mean_corr": .61}, "C": {"mean_corr": None}}
        self.assertEqual(TH.beta_exempt_themes(heat, .8, .2), {"A"} if .6 <= .8 - .2 else set())
        self.assertEqual(TH.beta_exempt_themes({"A": {"mean_corr": .5}}, .8, .2), {"A"})
        self.assertEqual(TH.beta_exempt_themes(heat, None, .2), set())


class Small(unittest.TestCase):
    def test_price_only(self):
        c = price_only_card(radar.calculate_stock_data, "1111", "x", "航運業", bars("1111"))
        self.assertEqual((c["action"], c["inst_buy"], c["inst_grade"]), (WATCH, None, None))

    def test_cap(self):
        self.assertEqual(cap_momentum([1, 2, 3], 2), ([1, 2], [3]))


if __name__ == "__main__":
    unittest.main(verbosity=1)
