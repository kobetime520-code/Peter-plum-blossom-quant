"""季度精選建表離線測試（right_tech_spec.md §5、§10.4）。全部用合成行情與替身，不連網。
執行：python -B tests/test_build_watchlist.py"""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from collections import Counter
from datetime import datetime, timedelta
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import numpy as np    # noqa: E402
import pandas as pd   # noqa: E402
import radar          # noqa: E402
from factory import config as C                     # noqa: E402
from factory import pool_keys as K                  # noqa: E402
from factory.line import concentration as CN        # noqa: E402
from factory.line import quarter_pool as QP         # noqa: E402
from factory.line import quarter_score as QS        # noqa: E402
from tools import build_quarter_watchlist as B      # noqa: E402

APPROVED_SCORER = QS.SCORER_VERSION      # 測試會替換版本字樣，先記下程式原值
SELECT = B.select
BASE = "2026-12-31"
HOL = {"2027-01-01"}
DAYS = pd.bdate_range(end=BASE, periods=250)
TAGS = ["航運業", "半導體業", "生技醫療業", "金融保險業", "鋼鐵工業", "光電業"]
NEW = [str(9200 + i) for i in range(60)]           # 名單外的一般股票
OLD = [s for k in (K.LEGACY_KEY_MAPLE, K.LEGACY_KEY_TESTER) for s in K.LEGACY_MEMBERSHIP[k] if len(s) == 4]
THEME = [s for c in radar._v10_universe().values() for g in c["groups"].values() for s in g]
SIDS = list(dict.fromkeys(NEW + OLD + THEME + radar.V10_SELF_POOL[:7]))


def bars(drift, vol=3_000_000, n=250):
    close = 100 * np.cumprod(np.full(n, 1 + drift))
    return pd.DataFrame({"Open": close, "High": close * 1.01, "Low": close * .99, "Close": close,
                         "Volume": np.full(n, float(vol))}, index=DAYS[-n:])


class Fake(B.Sources):
    """預設：全部股票都有行情與四種 FinMind 資料，官方四來源皆正常。"""

    def __init__(self, at="2026-12-31T15:00:00+08:00"):
        self.foreign_dealer = {}
        self.at = datetime.fromisoformat(at)
        self.calls = []
        self.px = {}
        for i, s in enumerate(SIDS):
            self.px[s] = bars(0.0005 + 0.00002 * i)
        self.fail = set()
        self.bench_cut, self.official = {}, {}          # {指數: 少幾天}、{指數: 官方收盤}
        row = {"Code": "1000", "DispositionPeriod": "115/12/21～115/12/28", "ReasonsOfDisposition": "x"}
        self.status = {
            "twse_punish": [row], "twse_change_trading": [{"Code": "1001"}],
            "tpex_disposal": [{"SecuritiesCompanyCode": "1002", "DispositionPeriod": "1151224~1151231",
                               "DispositionReasons": "y"}],
            "tpex_cmode": [{"SecuritiesCompanyCode": "1003", "AlteredTrading": "Ｙ", "PeriodicTrading": "",
                            "ManagedStock": "", "SuspensionOfTrading": ""}]}

    def now(self):
        return self.at

    def prices(self, tickers):
        """只給到「現在」這天為止的日線，才能跑前一日預覽、當日凍結的兩天流程。"""
        return {t: d.loc[:self.at.date().isoformat()] for t, d in self._prices(tickers).items()}

    def _prices(self, tickers):
        out = {"^TWII": bars(0.0003), "0050.TW": bars(0.0004)}
        for k, n in self.bench_cut.items():
            out[k] = out[k].iloc[:-n]
        out.update({t: self.px[t.split(".")[0]] for t in tickers if t.split(".")[0] in self.px})
        return out

    def official_closes(self, name, base_date):
        return self.official.get(name, {})

    def status_raw(self):
        return self.status

    def finmind(self, dataset, sid, start, end):
        self.calls.append((dataset, sid))
        if (dataset, sid) in self.fail:
            return None
        k = int(sid) % 97
        if dataset == B.REVENUE:
            return [{"date": "2026-12-10", "revenue_year": 2025 + (m + 7) // 12, "revenue_month": (m + 7) % 12 + 1,
                     "revenue": 100 + (k if m >= 12 else 0)} for m in range(16)]
        if dataset == B.FINANCIAL:
            return [{"date": f"{y}-{q}", "type": "EPS", "value": 1.0} for y in (2025, 2026)
                    for q in ("03-31", "06-30", "09-30", "12-31") if start <= f"{y}-{q}" <= end]
        if dataset == B.INST:
            return [{"date": end, "name": "Foreign_Investor", "buy": 1000 * k, "sell": 0},
                    {"date": end, "name": "Foreign_Dealer_Self", "buy": self.foreign_dealer.get(sid, 0), "sell": 0},
                    {"date": end, "name": "Dealer_self", "buy": 9e9, "sell": 0}]
        return [{"date": end}]


class Env(unittest.TestCase):
    def setUp(self):
        self.seen = {"base_date": "2026-12-30", "content_hash": "sha256:" + "0" * 64,
                     "file_sha256": "sha256:" + "0" * 64}
        p = mock.patch.object(QS, "SCORER_VERSION", "test-1")
        p.start()
        self.addCleanup(p.stop)
        self.root = tempfile.mkdtemp(prefix="wl_")
        self.addCleanup(shutil.rmtree, self.root)
        self.w = os.path.join(self.root, "watchlist")
        os.makedirs(self.w)
        self.src = Fake()
        info = [{"stock_id": s, "stock_name": "N" + s, "type": "tpex" if int(s) % 2 else "twse",
                 "industry_category": TAGS[i % len(TAGS)], "date": "2026-12-01"} for i, s in enumerate(SIDS)]
        info += [{"stock_id": "0050", "stock_name": "ETF", "type": "twse", "industry_category": "ETF", "date": "2026-12-01"},
                 {"stock_id": "9999", "stock_name": "興櫃", "type": "emerging", "industry_category": "航運業", "date": "2026-12-01"}]
        self.put("finmind_info_cache.json", {"date": BASE, "data": info}, self.root)
        self.put("grace_theme_data.json", {"source_price_date": "2026-12-30", "themes": [
            {"name": n, "heat": 10 * i} for i, n in enumerate(radar._v10_universe(), 1)]}, self.root)
        self.side()

    def put(self, name, doc, where=None):
        with open(os.path.join(where or self.w, name), "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False)

    def side(self, vetoes=(), skip=()):
        status = {r: "declined" for r in QP.VETO_RESEARCHERS}
        status.update({v["by"]: "vetoed" for v in vetoes})
        docs = {"approval": self.approval(),
                "vetoes": {"status": status, "vetoes": list(vetoes)},
                "manual_exclusions": {"checked_by": "TEST", "checked_at": "2026-12-31T14:30:00+08:00",
                                      "checked_ids": SIDS, "excluded": []},
                "theme_override": {"overrides": [
                    {"stock_id": s, "theme": f"T{i % 9}", "subcat": f"S{i % 30}", "by": "TEST", "at": "2026-12-30", "reason": "測試"}
                    for i, s in enumerate(NEW)]}}
        for k, d in docs.items():
            path = os.path.join(self.w, f"{k}_2027Q1.json")
            if k in skip:
                if os.path.exists(path):
                    os.remove(path)
            else:
                self.put(f"{k}_2027Q1.json", d)

    def approval(self, **change):
        return dict({"rules_by": "JW", "rules_at": "2026-12-30T21:00:00+08:00", "evidence": "合成測試核准",
                     "scope": {"quarter": "2027Q1", "rule_version": "Q-1.1", "scorer_version": QS.SCORER_VERSION},
                     "preview": self.seen}, **change)

    def sign(self, prev, **change):
        """把預覽檔改一改重新封存，並在核准檔記下審核時看到的日期與雜湊。"""
        prev = dict(prev, **change)
        prev["content_hash"] = QP.canonical_content_hash(prev)
        self.put("2027Q1.preview.json", prev)
        self.approve(prev)
        return prev

    def approve(self, prev):
        """核准檔記下審閱當時的日期、名單雜湊與整份預覽檔的雜湊。"""
        with open(os.path.join(self.w, "2027Q1.preview.json"), "rb") as f:
            self.seen = dict({k: prev[k] for k in ("base_date", "content_hash")}, file_sha256=B.sha(f.read()))
        self.put("approval_2027Q1.json", self.approval())

    def run_(self, *flags, base=BASE, resume=False):
        argv = ["--resume"] if resume else ["--quarter", "2027Q1", "--base-date", base, "--build"]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = B.main(argv + list(flags), src=self.src, root=self.root, holidays=HOL)
        self.out = out.getvalue()
        return code

    def doc(self, name="2027Q1.json"):
        with open(os.path.join(self.w, name), encoding="utf-8") as f:
            return json.load(f)

    def preview(self):
        """冷快取要 240 次，超過單批 190：用盡後過 61 分鐘續跑。
        為省時間用 12/31 的行情產生，再改記成 12/30 的預覽；真正隔日的兩天流程見 SignOff.test_two_real_days。"""
        code = self.run_("--preview")
        if code == B.EXIT_BUDGET:
            self.src.at += timedelta(minutes=61)
            code = self.run_(resume=True)
        self.assertEqual(code, 0, self.out)
        p = self.doc("2027Q1.preview.json")
        return self.sign(p, base_date="2026-12-30", frozen_at="2026-12-30T15:00:00+08:00",
                         **{k: [dict(m, freeze_date="2026-12-30") for m in p[k]] for k in ("members", "reserves")})

    def drop_prices(self):
        """刪掉行情快照，下次執行會整批重抓。"""
        gone = [f for f in os.listdir(self.w) if f.startswith(".build_px_")]
        for f in gone:
            os.remove(os.path.join(self.w, f))
        self.assertEqual(len(gone), 2)

    def no_frozen(self):
        self.assertFalse([f for f in os.listdir(self.w) if f == "2027Q1.json" or f.endswith(".tmp")])

    def freeze(self):
        self.preview()
        code = self.run_()
        self.assertEqual(code, 0, self.out)
        return self.doc()


class PriceReuse(Env):
    """行情快照接到建表：同一基準日只整批下載一次；限流時停止，不拿缺漏的行情建表。"""

    def setUp(self):
        super().setUp()
        self.full, real = [], self.src.prices

        def prices(tickers):
            self.full.append(len(tickers))
            return real(tickers)
        self.src.prices = prices

    def test_preview_resume_and_freeze_download_once(self):
        """預覽第一批、續跑、正式凍結共三次執行，整批下載只有一次。"""
        self.src.at = datetime.fromisoformat("2026-12-31T15:05:00+08:00")
        d = self.freeze()
        self.assertEqual(len([n for n in self.full if n > 10]), 1, self.full)
        self.assertEqual(len(d["members"]), 20)

    def test_reuse_gives_the_same_list_as_refetch(self):
        def result():
            self.assertEqual(self.run_("--dry-run"), 0, self.out)
            out = os.path.join(self.w, "_dryrun")
            with open(os.path.join(out, sorted(os.listdir(out))[-1], "2027Q1.json"), encoding="utf-8") as f:
                d = json.load(f)
            return {k: d[k] for k in ("members", "reserves", "funnel", "benchmark_freeze", "warnings")}
        self.preview()
        self.src.at += timedelta(minutes=5)
        n = len(self.full)
        a = result()
        self.assertEqual([x for x in self.full[n:] if x > 10], [])
        self.drop_prices()
        self.src.at += timedelta(minutes=5)
        n = len(self.full)
        self.assertEqual(a, result())
        self.assertEqual(len([x for x in self.full[n:] if x > 10]), 1)

    def test_limited_download_stops_before_finmind(self):
        real = self.src.prices

        def limited(tickers):
            self.src.price_limited = True
            got = real(tickers)
            return {t: got[t] for t in list(got)[:len(got) * 3 // 4]}
        self.src.prices = limited
        self.assertEqual(self.run_(), B.EXIT_NO_DATA)
        self.assertIn("研判被限流", self.out)
        self.assertEqual(self.src.calls, [])
        self.no_frozen()


    def test_limited_topup_stops_then_resumes(self):
        """缺一檔、補抓時被限流：停在結束碼 3，不花 FinMind；限流解除後只補那一檔就能繼續。"""
        self.src.at = datetime.fromisoformat("2026-12-31T15:05:00+08:00")
        lost = self.src.px.pop(NEW[0])
        self.assertEqual(self.run_("--preview"), B.EXIT_BUDGET, self.out)
        self.src.at += timedelta(minutes=61)
        real, asked, calls = self.src.prices, [], len(self.src.calls)

        def limited(tickers):
            asked.append(list(tickers))
            self.src.price_limited = True
            return {}
        self.src.prices = limited
        for _ in range(3):
            self.assertEqual(self.run_(resume=True), B.EXIT_NO_DATA, self.out)
        self.assertIn("1 檔沒問到結果", self.out)
        self.assertEqual((len(asked), {len(a) for a in asked}, len(self.src.calls)), (3, {1}, calls))
        self.src.price_limited, self.src.prices = False, real
        self.src.px[NEW[0]] = lost
        self.assertEqual(self.run_(resume=True), 0, self.out)
        self.assertEqual((self.full[-1], self.doc("2027Q1.preview.json")["funnel"]["px_valid"]),
                         (1, self.doc("2027Q1.preview.json")["funnel"]["px_wanted"]))


class Formal(Env):
    def test_freeze_is_readable_by_radar_loader(self):
        d = self.freeze()
        wl = QP.load_watchlist(os.path.join(self.w, "2027Q1.json"), None, "2027-01-04",
                               self_ids=set(radar.V10_SELF_POOL))
        self.assertFalse(wl["fallback"], wl["errors"])
        self.assertEqual((len(d["members"]), len(d["reserves"])), (20, 10))
        self.assertEqual((d["effective_from"], d["effective_to"]), ("2027-01-04", "2027-03-31"))
        self.assertEqual([c["rank"] for c in d["members"] + d["reserves"]], list(range(1, 31)))
        # 引用檔的雜湊以原始位元組重算相符
        for ref in (d["universe_ref"], d["approval_ref"]):
            with open(os.path.join(self.root, ref["file"]), "rb") as f:
                self.assertEqual(B.sha(f.read()), ref["sha256"])
        for key, name in (("status_snapshot_sha256", "status"), ("manual_exclusions_sha256", "manual_exclusions")):
            with open(os.path.join(self.w, f"{name}_2027Q1.json"), "rb") as f:
                self.assertEqual(B.sha(f.read()), d["check_digest"][key])
        self.assertEqual(set(d["benchmark_freeze"]), {"^TWII", "0050"})
        self.assertEqual(d["preview_diff"]["added"], [])
        self.assertNotIn("須通知 JW", self.out)

    def test_funnel_and_forced_inclusion(self):
        d = self.freeze()
        f = d["funnel"]
        with open(os.path.join(self.w, "2027Q1.universe.json"), encoding="utf-8") as fh:
            u = json.load(fh)
        cand = {c["stock_id"] for c in u["candidates"]}
        self.assertEqual((f["universe"], f["rs_top"], f["to_finmind"], f["scored"]),
                         (len(SIDS) - 7, 40, 60, 60))
        self.assertLessEqual(set(OLD), cand)                        # 舊名單通過者全保留
        self.assertFalse(cand & (set(radar.V10_SELF_POOL) | {"0050", "9999"}))
        chosen = {c["stock_id"] for c in d["members"] + d["reserves"]}
        self.assertEqual({m["stock_id"] for m in d["migration_watch"]}, set(OLD) - chosen)

    def test_frozen_file_is_never_overwritten(self):
        self.freeze()
        before = self.doc()
        self.assertEqual(self.run_(), B.EXIT_REFUSED)
        self.assertEqual(self.doc(), before)

    def test_unapproved_scorer_cannot_freeze(self):
        for version in ("placeholder-1", "draft-Q1-1.0"):
            with self.subTest(version), mock.patch.object(QS, "SCORER_VERSION", version):
                self.assertEqual(self.run_(), B.EXIT_REFUSED)
                self.assertIn("尚未經 JW 核准", self.out)
                self.assertEqual(self.src.calls, [])
                self.no_frozen()

    def test_scorer_is_the_approved_version(self):
        self.assertEqual(APPROVED_SCORER, "Q1-1.0")
        with mock.patch.object(QS, "SCORER_VERSION", APPROVED_SCORER):
            self.assertEqual(self.freeze()["scorer_version"], "Q1-1.0")

    def test_missing_human_files_refuse_before_any_call(self):
        for name in ("approval", "vetoes", "manual_exclusions"):
            with self.subTest(name):
                self.side(skip=(name,))
                self.assertEqual(self.run_(), B.EXIT_REFUSED)
                self.assertEqual(self.src.calls, [])
                self.no_frozen()

    def test_unchecked_candidate_blocks_before_finmind(self):
        self.side()
        self.put("manual_exclusions_2027Q1.json", {
            "checked_by": "TEST", "checked_at": "2026-12-31T14:30:00+08:00",
            "checked_ids": [s for s in SIDS if s != "2308"], "excluded": []})
        self.assertEqual(self.run_(), B.EXIT_REFUSED)
        self.assertIn("2308", self.out)
        self.assertEqual(self.src.calls, [])
        self.no_frozen()

    def test_stale_manual_check_or_heat_refuses(self):
        self.put("manual_exclusions_2027Q1.json", {"checked_by": "TEST", "checked_at": "2026-12-30T14:30:00+08:00",
                                                   "checked_ids": SIDS, "excluded": []})
        self.assertEqual(self.run_(), B.EXIT_REFUSED)
        self.side()
        self.put("grace_theme_data.json", {"source_price_date": "2026-12-28", "themes": []}, self.root)
        self.assertEqual(self.run_(), B.EXIT_REFUSED)
        self.assertIn("熱度", self.out)
        self.no_frozen()

    def test_fetch_failure_refuses_then_rerun_only_fetches_it(self):
        self.preview()
        cache = self.doc(".build_cache.json")
        del cache[f"{B.INST}_2308"]
        self.put(".build_cache.json", cache)
        self.src.fail = {(B.INST, "2308")}
        self.assertEqual(self.run_(), B.EXIT_REFUSED)
        self.no_frozen()
        self.src.fail, self.src.calls = set(), []
        self.assertEqual(self.run_(), 0, self.out)
        self.assertEqual(self.src.calls, [(B.INST, "2308")])

    def test_too_few_members_refuses(self):
        self.preview()
        self.side(skip=("theme_override",))      # 一般股票退回大類標籤，子類上限 2 使名單不足 20
        self.put("theme_override_2027Q1.json", {"overrides": [
            {"stock_id": s, "theme": "同題材", "subcat": "同子類", "by": "T", "at": BASE, "reason": "r"} for s in SIDS]})
        self.assertEqual(self.run_(), B.EXIT_REFUSED)
        self.assertIn("須為 20 檔", self.out)
        self.no_frozen()

    def test_big_difference_from_preview_asks_to_notify(self):
        p = self.preview()
        keep = p["members"][:16]
        fit = CN.swap_candidates(keep, p["reserves"], theme_key="theme_final", subcat_key="subcat_final",       # 名次與可替換對象按這 16 檔重算
                                 total_cap=C.Q_TOP_N, theme_cap=C.Q_THEME_CAP, subcat_cap=C.Q_SUBCAT_CAP)
        self.sign(p, members=keep, reserves=[dict(r, rank=17 + i) for i, r in enumerate(r for r in fit if r["swap_ok_for"])])
        self.assertEqual(self.run_(), 0, self.out)
        self.assertIn("須通知 JW", self.out)
        self.assertIs(self.doc()["approved"]["jw_notified"], False)
        self.assertEqual(self.doc()["approved"]["preview_diff_count"], 4)


class BenchmarkBackup(Env):
    """指數或 0050 缺基準日收盤 → 用證交所官方值補；對不上就照舊停止。"""

    @staticmethod
    def official(drift, n=5):
        return {str(d)[:10]: float(v) for d, v in bars(drift)["Close"].iloc[-n:].items()}

    def test_backup_gives_same_list_and_is_noted(self):
        full = self.preview()
        self.drop_prices()                       # 快照裡的指數是完整的，留著就用不到備援
        self.src.bench_cut = {"^TWII": 1, "0050.TW": 2}
        self.src.official = {"^TWII": self.official(0.0003), "0050": self.official(0.0004)}
        d = self.freeze()
        self.assertEqual([m["stock_id"] for m in d["members"]], [m["stock_id"] for m in full["members"]])
        self.assertEqual([m["q_score"] for m in d["members"]], [m["q_score"] for m in full["members"]])
        self.assertEqual(d["benchmark_freeze"], full["benchmark_freeze"])
        note = [w for w in d["warnings"] if "證交所官方值" in w]
        self.assertEqual(len(note), 2)
        self.assertIn("2026-12-30、2026-12-31", note[1])

    def test_unusable_backup_still_stops(self):
        good = self.official(0.0003)
        self.src.bench_cut = {"^TWII": 1}
        for bad in ({}, {k: v for k, v in good.items() if k != BASE},          # 官方也沒有當天
                    {BASE: good[BASE]},                                       # 沒有重疊日可核對
                    {k: v * 1.01 for k, v in good.items()}):                  # 對不上
            with self.subTest(len(bad)):
                self.src.official = {"^TWII": bad}
                self.assertEqual(self.run_(), B.EXIT_NO_DATA)
                self.assertIn("^TWII", self.out)
                self.assertEqual(self.src.calls, [])
                self.no_frozen()

    def test_not_called_when_quotes_are_complete(self):
        self.src.official_closes = mock.Mock(side_effect=AssertionError("不該查備援"))
        self.preview()

    def test_missing_series_and_timezone(self):
        self.assertIsNone(B.extend_benchmark(None, self.official(0.0003), BASE)[0])
        df = bars(0.0003).iloc[:-1].tz_localize("Asia/Taipei")
        got, days = B.extend_benchmark(df, self.official(0.0003), BASE)
        self.assertEqual((days, len(got), str(got.index.tz)), ([BASE], 250, "Asia/Taipei"))

    def test_official_format(self):
        body = {"stat": "OK", "fields": ["日期", "開盤指數", "收盤指數"],
                "data": [["115/12/23", "38,658.49", "37,271.13"], ["115/12/24", "37,460.48", "38,040.02"], ["x", "--", "--"]]}
        self.assertEqual(B.official_rows(body, "收盤指數"), {"2026-12-23": 37271.13, "2026-12-24": 38040.02})
        for bad in (None, [], {"stat": "很抱歉，沒有符合條件的資料!"}, dict(body, fields=["日期"])):
            self.assertEqual(B.official_rows(bad, "收盤指數"), {})


class Vetoes(Env):
    def test_complete(self):
        done = {"Tim": "vetoed", "Grace": "declined", "Joe": "declined", "Eric": "vetoed"}
        self.assertIs(B.vetoes_complete(done), True)
        for bad in (dict(done, Joe="pending"), {"Tim": "vetoed"}, dict(done, X="declined"), None, {}):
            self.assertIs(B.vetoes_complete(bad), False)

    def test_replacement_keeps_caps_and_is_logged(self):
        first = self.preview()
        hit = first["members"][0]["stock_id"]
        self.side(vetoes=[{"by": "Tim", "stock_id": hit, "reason": "測試", "at": BASE}])
        self.assertEqual(self.run_(), 0, self.out)
        d = self.doc()
        ids = [m["stock_id"] for m in d["members"]]
        new = d["vetoes"][0]["replaced_by"]
        self.assertNotIn(hit, ids + [r["stock_id"] for r in d["reserves"]])
        self.assertIn(new, ids)
        legal = [r["stock_id"] for r in first["reserves"] if hit in r["swap_ok_for"]]
        self.assertEqual(new, legal[0])
        self.assertIn(hit, d["pre_veto"]["members"])

    def test_bad_veto_files(self):
        v = {"by": "Tim", "stock_id": "2308", "reason": "r", "at": BASE}
        for vetoes in ([v, dict(v, stock_id="2327")], [dict(v, reason="")], [v, dict(v, by="Joe")]):
            self.side(vetoes=vetoes)
            self.assertEqual(self.run_(), B.EXIT_REFUSED)
        self.no_frozen()

    def test_no_legal_replacement(self):
        def card(s, t, sub):
            return {"stock_id": s, "theme_final": t, "subcat_final": sub}
        caps = {"total_cap": 3, "theme_cap": 2, "subcat_cap": 1}
        ranked = [card("1", "A", "a"), card("2", "A", "b"), card("3", "B", "c"), card("4", "A", "d")]
        r = B.select(ranked, [{"by": "Joe", "stock_id": "3"}], caps, 10)
        self.assertEqual([c["stock_id"] for c in r["members"]], ["1", "2"])
        self.assertIsNone(r["vetoes"][0]["replaced_by"])
        r = B.select(ranked, [{"by": "Joe", "stock_id": "1"}], caps, 10)
        self.assertEqual([c["stock_id"] for c in r["members"]], ["2", "3", "4"])


    def test_code_must_be_a_plain_string(self):
        """51-03：3090 寫成數字時，否決曾經失效。不合格式一律拒絕，不自動轉型。"""
        first = self.preview()
        hit = first["members"][0]["stock_id"]
        v = {"by": "Tim", "reason": "r", "at": BASE}
        for bad in (int(hit), float(hit), " " + hit, hit + "\n", "", None, True, [hit], "ABCD", "３０９０", "123"):
            with self.subTest(repr(bad)):
                self.side(vetoes=[dict(v, stock_id=bad)])
                self.assertEqual(self.run_(), B.EXIT_REFUSED)
                self.assertIn("stock_id 須為", self.out)
        self.side(vetoes=[dict(v, stock_id=hit), dict(v, by="Joe", stock_id=int(hit))])      # 混型重複
        self.assertEqual(self.run_(), B.EXIT_REFUSED)
        for late in ("2027-01-01", "2026-12-31T23:59:00+08:00", "昨天"):
            self.side(vetoes=[dict(v, stock_id=hit, at=late)])
            self.assertEqual(self.run_(), B.EXIT_REFUSED)
        self.no_frozen()
        self.assertTrue(B.is_code("0050"))                                                   # 前導零保留

    def test_vetoed_never_in_members_or_reserves(self):
        """四人各否決一檔（兩檔精選、兩檔候補）：最終名單都不得出現，換股後上限仍成立。"""
        first = self.preview()
        gone = [first["members"][0]["stock_id"], first["members"][7]["stock_id"],
                first["reserves"][0]["stock_id"], first["reserves"][3]["stock_id"]]
        self.side(vetoes=[{"by": r, "stock_id": s, "reason": "測試", "at": BASE} for r, s in zip(QP.VETO_RESEARCHERS, gone)])
        self.assertEqual(self.run_(), 0, self.out)
        d = self.doc()
        self.assertFalse(set(gone) & {c["stock_id"] for c in d["members"] + d["reserves"]})
        self.assertEqual(len(d["members"]), 20)
        for key, cap in (("theme_final", 5), ("subcat_final", 2)):
            self.assertLessEqual(max(Counter(m[key] for m in d["members"]).values()), cap)
        with mock.patch.object(B, "select", side_effect=lambda ranked, vetoes, *a: real(ranked, [], *a)):   # 遞補邏輯失靈
            real = SELECT
            os.remove(os.path.join(self.w, "2027Q1.json"))
            self.assertEqual(self.run_(), B.EXIT_REFUSED)
            self.assertIn("仍在精選或候補", self.out)
        self.no_frozen()


class SoftwareMerge(Env):
    """JW 12-27 核准：資安/軟體與資訊服務業合併算一個題材上限，兩個軟體子類合併，資安子類獨立。"""
    MERGED = ("資訊服務/資安", "💻 資訊服務/軟體")

    def test_labels(self):
        it = {"資訊服務業", "電子工業"}
        for args, want in {
                ("資安/軟體", "🛡️ 資安"): ("資訊服務/資安", "🛡️ 資安"),                    # 資安子類獨立
                ("資安/軟體", "💻 軟體服務"): self.MERGED, ("資訊服務業", "💻 軟體/遊戲"): self.MERGED,
                self.MERGED: self.MERGED,                                                    # 已是新名稱
                ("文化創意業", "💻 軟體/遊戲"): ("文化創意業", self.MERGED[1]),              # 只併子類
                ("半導體業", "🔬 半導體"): ("半導體業", "🔬 半導體"),
                ("數位雲端類", "🤖 AI/雲端"): ("數位雲端類", "🤖 AI/雲端"),                  # 不自動併入
                ("📌 其他", "📌 其他"): ("📌 其他", "📌 其他")}.items():
            with self.subTest(args):
                self.assertEqual(B.cap_labels(*args), want)
        for theme, tag in (("電子工業", "📌 其他"), ("電子工業", "🔬 半導體"), ("資訊服務業", "🔬 半導體")):
            self.assertEqual(B.cap_labels(theme, tag, it), self.MERGED)
        self.assertEqual(B.cap_labels("電子工業", "🔬 半導體", {"電子工業"}), ("電子工業", "🔬 半導體"))
        self.assertEqual(B.cap_labels("電子工業", "🔬 半導體", {None}), ("電子工業", "🔬 半導體"))

    def test_whole_build(self):
        """七檔資訊服務股分數最高：兩種列序、英文產業名稱、補標與沒補標都要歸到同一類，並受上限約束。"""
        soft, manual, other = NEW[:6], NEW[6], NEW[7]
        with open(os.path.join(self.root, "finmind_info_cache.json"), encoding="utf-8") as f:
            info = json.load(f)
        rows = [r for r in info["data"] if r["stock_id"] not in soft]
        for i, s in enumerate(soft):
            two = ["資訊服務業", "電子工業"][::1 if i % 2 else -1]
            rows += [{"stock_id": s, "stock_name": "N" + s, "type": "tpex" if int(s) % 2 else "twse", "industry_category": c,
                      "date": "2026-12-22"} for c in two]
        safe, memory = radar.THEME_WATCH["資安/軟體"]["groups"]["資安"], radar.THEME_WATCH["記憶體/HDD"]["groups"]["記憶體"]
        for r in rows:                                       # 真實資料中資安股也列在資訊服務業；宇宙成員與人工補標都不得被產業別蓋掉
            if r["stock_id"] in safe + memory + [other]:
                r.update(industry_category="資訊服務業", date="2026-12-22")      # 要有日期，產業別才會被採用，才測得到優先順序
        self.put("finmind_info_cache.json", dict(info, data=rows), self.root)
        english = ["Information Technology Services", "Software - Application"]
        self.put("yf_info_cache.json", {"industry": {s: english[i % 2] for i, s in enumerate(soft)}, "sector": {}}, self.root)
        doc = self.doc("theme_override_2027Q1.json")
        keep = [o for o in doc["overrides"] if o["stock_id"] not in soft]
        for o in keep:
            if o["stock_id"] == manual:
                o.update(theme="資訊服務業", subcat="💻 軟體/遊戲")
            if o["stock_id"] == other:                       # 人工改標為別的題材，不得被產業別蓋掉
                o.update(theme="半導體業", subcat="🔬 半導體")
        self.put("theme_override_2027Q1.json", {"overrides": keep})
        for s in soft + [manual, other]:
            self.src.px[s] = bars(0.01)
        d = self.freeze()
        cards = {c["stock_id"]: c for c in self.doc("2027Q1.universe.json")["candidates"]}
        self.assertEqual({cards[s]["subcat"] for s in soft}, {"🔬 半導體"})                  # 原標籤確實被誤標
        self.assertEqual({(cards[s]["theme_final"], cards[s]["subcat_final"]) for s in soft + [manual]}, {self.MERGED})
        self.assertEqual((cards[other]["theme_final"], cards[other]["subcat_final"]), ("半導體業", "🔬 半導體"))
        self.assertTrue(set(safe) & set(cards) and set(memory) & set(cards))
        for s in set(safe) & set(cards):
            self.assertEqual((cards[s]["theme_final"], cards[s]["subcat_final"]), ("資訊服務/資安", "🛡️ 資安"))
            self.assertEqual((cards[s]["theme"], cards[s]["score_detail"]["raw"]["theme"]), ("資安/軟體", 50))       # 熱度不變
        for s in set(memory) & set(cards):
            self.assertEqual((cards[s]["theme_final"], cards[s]["subcat_final"]), ("記憶體/HDD", "💾 記憶體"))
        n = Counter(m["subcat_final"] for m in d["members"])
        self.assertEqual(n[self.MERGED[1]], 2)
        self.assertLessEqual(sum(m["theme_final"] == self.MERGED[0] for m in d["members"]), 5)
        self.assertFalse({m["theme_final"] for m in d["members"] + d["reserves"]} & {"資安/軟體", "資訊服務業"})
        wl = QP.load_watchlist(os.path.join(self.w, "2027Q1.json"), None, "2027-01-04", self_ids=set(radar.V10_SELF_POOL))
        self.assertFalse(wl["fallback"], wl["errors"])

    def test_latest_industry_day(self):
        """59-R3：每檔只看不晚於基準日的最新一日，同日多列合併；日期不明又會改變結果的要列出來。"""
        def go(*rows):
            return B.latest_industries([{"stock_id": "1", "industry_category": c, **({} if d is None else {"date": d})} for d, c in rows], "2026-12-30")
        it, el, new, old, future = "資訊服務業", "電子工業", "2026-12-22", "2023-06-30", "2026-12-31"
        for name, rows, want, unsure, later in (
                ("舊列不算", [(old, it), (new, "數位雲端")], ["數位雲端"], 0, 0), ("列序反轉", [(new, "數位雲端"), (old, it)], ["數位雲端"], 0, 0),
                ("同日兩列", [(new, it), (new, el)], [it, el], 0, 0), ("同日兩列反轉", [(new, el), (new, it)], [el, it], 0, 0),
                ("跨日改列", [(old, el), (new, it)], [it], 0, 0), ("基準日當天可用", [("2026-12-30", it)], [it], 0, 0),
                ("未來改列", [(new, el), (future, it)], [el], 0, 1), ("未來改列但結果相同", [(new, it), (future, it)], [it], 0, 0),
                ("只有未來列", [(future, it)], None, 1, 0), ("缺日期", [(new, el), (None, it)], [el], 1, 0),
                ("日期無效", [(new, it), ("2026-02-30", el)], [it], 1, 0), ("日期是數字", [(20261222, it)], None, 1, 0),
                ("只有一筆缺日期，與資訊服務業無關", [(None, el)], None, 1, 0), ("空字串", [("", it)], None, 1, 0)):
            with self.subTest(name):
                a, b, c = go(*rows)
                self.assertEqual((a.get("1"), len(b), len(c)), (want, unsure, later))

    def test_unknown_industry_date_needs_an_override(self):
        """無法判斷新舊的資訊服務業：正式凍結前要人工補標，不自行猜測。"""
        sid = NEW[5]
        with open(os.path.join(self.root, "finmind_info_cache.json"), encoding="utf-8") as f:
            info = json.load(f)
        for r in info["data"]:
            if r["stock_id"] == sid:
                r["industry_category"] = "資訊服務業"
                del r["date"]                                                                  # 這一列沒有日期
        self.put("finmind_info_cache.json", info, self.root)
        self.src.px[sid] = bars(0.01)
        full = self.doc("theme_override_2027Q1.json")
        self.preview()
        self.put("theme_override_2027Q1.json", {"overrides": [o for o in full["overrides"] if o["stock_id"] != sid]})
        self.assertEqual(self.run_(), B.EXIT_REFUSED)
        self.assertIn(f"請人工補標：{sid}", self.out)
        self.no_frozen()
        self.put("theme_override_2027Q1.json", full)
        self.assertEqual(self.run_(), 0, self.out)

    def test_labels_that_only_look_the_same(self):
        """59-R4：前後空白、全形、零寬等近似標籤會被拆開計數，一律拒收；標籤內必要的空格保留。"""
        now = datetime.fromisoformat("2026-12-31T15:00:00+08:00")
        def go(*labels):
            return B.override_problems([{"stock_id": str(1000 + i), "theme": t, "subcat": s, "by": "JW", "at": BASE, "reason": "r"}
                                        for i, (t, s) in enumerate(labels)], now)
        good = ("資訊服務業", "💻 軟體/遊戲")
        self.assertEqual(go(good, good, ("資安/軟體", "🛡️ 資安"), ("光電業", "💡 裝飾燈")), [])
        for name, (t, s) in {"尾端空白": ("資訊服務業 ", "💻 軟體/遊戲 "), "前端空白": (" 資訊服務業", good[1]), "全形空白": ("資訊服務業\u3000", good[1]),
                             "換行": (good[0], "💻 軟體/遊戲\n"), "多一格": (good[0], "💻  軟體/遊戲"), "少一格": (good[0], "💻軟體/遊戲"),
                             "全形斜線": (good[0], "💻 軟體／遊戲"), "零寬": (good[0], "💻 軟體\u200b/遊戲"), "合併後名稱多一格": ("資訊服務/資安", "💻 資訊服務/軟體 ")}.items():
            with self.subTest(name):
                self.assertTrue(any("補標不合規則" in b for b in go(good, good, (t, s))))
        self.assertTrue(go(("散熱", "🌀 散熱"), ("散熱", "🌀散熱")))                              # 兩筆補標互相近似，也要擋

    def test_every_undated_row_counts(self):
        """61-R3：日期不明的列逐筆看；只有未來列也算無法判斷。列序不影響結果。"""
        it, el, ce, old, future = "資訊服務業", "電子工業", "水泥工業", "2026-12-01", "2026-12-31"
        for name, rows, want, unsure, later in (
                ("缺日期兩筆，一筆相同一筆不同", [(old, it), (None, it), (None, el)], [it], 1, 0),
                ("無效日期兩筆", [(old, it), ("2026-02-30", it), ("2026-02-30", el)], [it], 1, 0),
                ("缺日期但都相同", [(old, it), (None, it), (None, it)], [it], 0, 0),
                ("只有未來列，與資訊服務業無關", [(future, ce)], None, 1, 0), ("未來列與有效列不同，僅提醒", [(old, ce), (future, el)], [ce], 0, 1)):
            for order in (1, -1):
                with self.subTest(name, order=order):
                    a, b, c = B.latest_industries([{"stock_id": "1", "industry_category": c, **({} if d is None else {"date": d})} for d, c in rows[::order]], "2026-12-30")
                    self.assertEqual((a.get("1"), len(b), len(c)), (want, unsure, later))

    def test_hidden_characters_do_not_split_a_label(self):
        """61-R4：看不見的字元不能把同一個標籤拆開；看得見的組合音標仍是不同標籤。擋下時列出兩個原文與碼位。"""
        now = datetime.fromisoformat("2026-12-31T15:00:00+08:00")
        def go(*themes):
            return B.override_problems([{"stock_id": str(1000 + i), "theme": t, "subcat": f"S{i}", "by": "JW", "at": BASE, "reason": "r"} for i, t in enumerate(themes)], now)
        for c in "\u00ad\u034f\u061c\u115f\u1160\u17b4\u180b\u200b\u200d\u2060\u2800\u3164\ufe00\ufe0f\ufeff\uffa0\U000e0100":
            with self.subTest(f"U+{ord(c):04X}"):
                bad = go("光電業", "光" + c + "電業")
                self.assertTrue(any(f"U+{ord(c):04X}" in b and "1001" in b for b in bad), bad)
        self.assertEqual(go("cafe", "caf\u00e9"), [])
        self.assertTrue(go("caf\u00e9", "cafe\u0301"))
        self.assertTrue(go("caf\u00e9", "cafe\u034f\u0301"))
        bad = " ".join(go("AB C", "A BC"))
        for w in ("'AB C'", "'A BC'", "U+0041 U+0042 U+0020 U+0043", "U+0041 U+0020 U+0042 U+0043"):
            self.assertIn(w, bad)

    def test_old_rule_is_refused(self):
        """合併前產生的預覽、寫舊規則的核准檔，都不能拿來凍結。"""
        prev = self.preview()
        self.sign(prev, rule_version="Q-1.0")
        self.assertEqual(self.run_(), B.EXIT_REFUSED)
        self.assertIn("規則版本為 Q-1.0", self.out)
        self.sign(prev)
        self.put("approval_2027Q1.json", self.approval(
            scope={"quarter": "2027Q1", "rule_version": "Q-1.0", "scorer_version": QS.SCORER_VERSION}))
        self.assertEqual(self.run_(), B.EXIT_REFUSED)
        self.assertIn("規則 Q-1.1", self.out)
        self.no_frozen()


class IndustryDay(Env):
    """61-R3：多一檔沒有補標、不在題材宇宙的股票，分類只能靠股票清單。"""
    SID = "1234"

    def setUp(self):
        SIDS.append(self.SID)
        self.addCleanup(SIDS.remove, self.SID)
        super().setUp()

    def test_unknown_industry_day_in_a_whole_build(self):
        """61-R3：未來列不得拿來分類；日期不明的列會改變最終題材或子類時要補標，不會改變時不擋。"""
        sid, day = self.SID, "2026-12-22"
        self.src.px[sid] = bars(0.01)
        with open(os.path.join(self.root, "finmind_info_cache.json"), encoding="utf-8") as f:
            info = json.load(f)
        info["data"] = [r for r in info["data"] if r["stock_id"] != sid]
        full = self.doc("theme_override_2027Q1.json")["overrides"]
        for name, rows, theme, ask in (
                ("只有未來列", [("2027-01-03", "水泥工業")], "", True), ("有效列加未來列", [("2027-01-03", "塑膠工業"), (day, "水泥工業")], "水泥工業", False),
                ("缺日期會改類", [(day, "水泥工業"), (None, "塑膠工業")], "水泥工業", True), ("缺日期但相同", [(day, "水泥工業"), (None, "水泥工業")], "水泥工業", False)):
            with self.subTest(name):
                self.put("theme_override_2027Q1.json", {"overrides": full})
                self.put("finmind_info_cache.json", dict(info, data=info["data"] + [
                    {"stock_id": sid, "stock_name": "N", "type": "twse", "industry_category": c, **({} if d is None else {"date": d})} for d, c in rows]), self.root)
                p = self.preview()
                card = next(c for c in self.doc("2027Q1.preview.universe.json")["candidates"] if c["stock_id"] == sid)
                self.assertEqual((card["theme"], card["theme_final"]), (theme, theme))
                self.assertEqual("請人工補標：" + sid in " ".join(p["warnings"]), ask)
                self.assertEqual(self.run_(), B.EXIT_REFUSED if ask else 0, self.out)
                if ask:
                    self.assertIn("請人工補標：" + sid, self.out)
                    self.no_frozen()
                    self.put("theme_override_2027Q1.json", {"overrides": full + [dict(full[0], stock_id=sid, theme="水泥工業", subcat="合成")]})
                    self.assertEqual(self.run_(), 0, self.out)
                os.remove(os.path.join(self.w, "2027Q1.json"))

    def build(self, rows, price=True):
        """rows＝[(日期或 None, 產業別, 市場別)]；回傳 (候選卡或 None, 預覽警告)。"""
        with open(os.path.join(self.root, "finmind_info_cache.json"), encoding="utf-8") as f:
            info = json.load(f)
        info["data"] = [r for r in info["data"] if r["stock_id"] != self.SID] + [
            {"stock_id": self.SID, "stock_name": "N", "type": t, "industry_category": c, **({} if d is None else {"date": d})} for d, c, t in rows]
        self.put("finmind_info_cache.json", info, self.root)
        self.src.px.pop(self.SID, None)
        if price:
            self.src.px[self.SID] = bars(0.01)
        p = self.preview()
        return next((c for c in self.doc("2027Q1.preview.universe.json")["candidates"] if c["stock_id"] == self.SID), None), " ".join(p["warnings"])

    def label(self):
        full = self.doc("theme_override_2027Q1.json")["overrides"]
        self.put("theme_override_2027Q1.json", {"overrides": full + [dict(full[0], stock_id=self.SID, theme="水泥工業", subcat="合成")]})

    def bar_it(self):
        man = self.doc("manual_exclusions_2027Q1.json")
        self.put("manual_exclusions_2027Q1.json", dict(man, excluded=[{"stock_id": self.SID, "reason": "合成", "official_ref": "合成"}]))

    def test_no_usable_date_is_never_classified(self):
        """62-R3：唯一列缺日期或日期無效，不得退回那一列分類；預覽提醒，正式凍結前要人工補標。"""
        for d in (None, "bad", "", "2026-02-30", 20261222):
            with self.subTest(d):
                card, warn = self.build([(d, "水泥工業", "twse")])
                self.assertEqual((card["theme"], card["theme_final"]), ("", ""))
                self.assertIn("請人工補標：" + self.SID, warn)
                self.assertEqual(self.run_(), B.EXIT_REFUSED)
                self.assertIn("請人工補標：" + self.SID, self.out)
                self.no_frozen()
        self.label()
        self.assertEqual(self.run_(), 0, self.out)

    def test_undated_rows_cannot_decide_the_market(self):
        """62-R3：上市櫃、興櫃、ETF 的說法不一致，或只有日期不明的列說不該收，都要有人確認，不看列序。"""
        ce, day, ask = "水泥工業", "2026-12-22", "請更正來源或列入人工排除：" + self.SID
        both = [(None, ce, "twse"), (None, ce, "emerging")]
        for name, rows, kept in (("上市、興櫃", both, True), ("興櫃、上市", both[::-1], True), ("ETF、一般股", [(None, "ETF", "twse"), (None, ce, "twse")], True),
                                 ("有效上市＋無日期興櫃", [(day, ce, "twse"), (None, ce, "emerging")], True),
                                 ("只有無日期興櫃", both[1:], False), ("有效 ETF＋無日期一般股", [(day, "ETF", "twse"), (None, ce, "twse")], False)):
            with self.subTest(name):
                card, warn = self.build(rows)
                self.assertEqual(card is not None, kept)
                self.assertIn(ask, warn)
                self.assertEqual(self.run_(), B.EXIT_REFUSED)
                self.assertIn(ask, self.out)
                self.no_frozen()
        self.label()
        self.assertEqual(self.run_(), B.EXIT_REFUSED)                 # 不在候選範圍的，補標不算確認
        self.bar_it()
        self.assertEqual(self.run_(), 0, self.out)

    def test_self_and_hedge_are_not_asked(self):
        """62-R3：自選與避險本來就不從股票清單挑，只有日期不明的列也不必確認。"""
        with open(os.path.join(self.root, "finmind_info_cache.json"), encoding="utf-8") as f:
            info = json.load(f)
        ours = [next(s for s in radar.V10_SELF_POOL if len(s) == 4), radar.JIEFU_ETF_POOL[0]]
        info["data"] = [r for r in info["data"] if r["stock_id"] not in ours] + [
            {"stock_id": s, "stock_name": "N", "type": t, "industry_category": "水泥工業"} for s in ours for t in ("twse", "emerging")]
        self.put("finmind_info_cache.json", info, self.root)
        self.assertNotIn("股票清單日期不明", " ".join(self.preview()["warnings"]))
        self.assertEqual(self.run_(), 0, self.out)

    def test_undated_stock_without_prices_is_reported(self):
        """62-R3：日期不明又抓不到行情，可能是市場別寫錯，不得悄悄漏掉。"""
        card, warn = self.build([(None, "水泥工業", "tpex")], price=False)
        self.assertIsNone(card)
        self.assertIn(self.SID + "（沒有有效日期、也抓不到行情）", warn)
        self.assertEqual(self.run_(), B.EXIT_REFUSED)
        self.no_frozen()
        self.bar_it()
        self.assertEqual(self.run_(), 0, self.out)


class SignOff(Env):
    """51-04、51-07：核准、人工核對、預覽與補標的證據不足時不得凍結。"""

    def refused(self, *words):
        self.assertEqual(self.run_(), B.EXIT_REFUSED, self.out)
        for w in words:
            self.assertIn(w, self.out)
        self.no_frozen()

    def test_two_real_days(self):
        """12/30 預覽 → JW 記下雜湊 → 12/31 凍結，日期全部由程式產生，不改寫檔案。"""
        self.src.at = datetime.fromisoformat("2026-12-30T15:00:00+08:00")
        self.assertEqual(self.run_("--preview", base="2026-12-30"), B.EXIT_BUDGET)
        self.src.at += timedelta(minutes=61)
        self.assertEqual(self.run_(resume=True), 0, self.out)
        prev = self.doc("2027Q1.preview.json")
        self.approve(prev)
        for v in self.seen.values():
            self.assertIn(v, self.out)                                       # 核准檔要抄的三個值都有印出來
        self.src.at = datetime.fromisoformat("2026-12-31T15:05:00+08:00")
        self.assertEqual(self.run_(), 0, self.out)
        d = self.doc()
        self.assertEqual((prev["base_date"], d["preview_diff"]["base"], d["preview_diff"]["content_hash"]),
                         ("2026-12-30", "2026-12-30", prev["content_hash"]))
        self.assertEqual(QP.validate_doc(d, "2027-01-04"), [])

    def test_approval_must_be_complete(self):
        self.preview()
        scope = self.approval()["scope"]
        cases = {"空白範本": {"rules_by": "", "rules_at": "", "evidence": "", "preview": {}},
                 "不是核准人": {"rules_by": "unconfirmed"}, "時間亂填": {"rules_at": "invalid"},
                 "缺時區": {"rules_at": "2026-12-30T21:00:00"}, "未來時間": {"rules_at": "2027-01-01T08:00:00+08:00"},
                 "沒有依據": {"evidence": " "}, "別季": {"scope": dict(scope, quarter="2026Q4")},
                 "別版公式": {"scope": dict(scope, scorer_version="Q1-0.9")}, "沒寫範圍": {"scope": None},
                 "沒記預覽雜湊": {"preview": {"base_date": "2026-12-30", "content_hash": ""}},
                 "沒記原檔雜湊": {"preview": {k: v for k, v in self.seen.items() if k != "file_sha256"}}}
        n = len(self.src.calls)
        for name, change in cases.items():
            with self.subTest(name):
                self.put("approval_2027Q1.json", self.approval(**change))
                self.refused("缺有效的 JW 核准紀錄")
        self.assertEqual(len(self.src.calls), n)

    def test_manual_check_must_be_today_and_complete(self):
        self.preview()
        good = {"checked_by": "TEST", "checked_at": "2026-12-31T14:30:00+08:00", "checked_ids": SIDS, "excluded": []}
        row = {"stock_id": "6224", "reason": "曾處置", "official_ref": "公告"}
        cases = {"隔日": {"checked_at": "2027-01-01T08:00:00+08:00"}, "當天但還沒到": {"checked_at": "2026-12-31T19:00:00+08:00"},
                 "前一日": {"checked_at": "2026-12-30T14:30:00+08:00"}, "缺時區": {"checked_at": "2026-12-31T14:30:00"},
                 "台北已是隔日": {"checked_at": "2026-12-31T12:30:00-05:00"},
                 "台北還是前日": {"checked_at": "2026-12-31T00:30:00+09:00"},
                 "沒有核對人": {"checked_by": ""}, "代碼寫成數字": {"checked_ids": [int(s) for s in SIDS]},
                 "排除只填代碼": {"excluded": [{"stock_id": "6224"}]}, "排除缺依據": {"excluded": [dict(row, official_ref=" ")]},
                 "排除代碼是數字": {"excluded": [dict(row, stock_id=6224)]}}
        for name, change in cases.items():
            with self.subTest(name):
                self.put("manual_exclusions_2027Q1.json", dict(good, **change))
                self.refused("人工核對")
        self.put("manual_exclusions_2027Q1.json", dict(good, checked_at="2026-12-31T06:30:00+00:00", excluded=[row]))
        self.assertEqual(self.run_(), 0, self.out)                           # 換算台北為 14:30，可用

    def test_source_backup_needs_today_and_link(self):
        self.preview()
        self.src.status["tpex_cmode"] = None
        good = {"source": "tpex_cmode", "by": "TEST", "at": "2026-12-31T14:40:00+08:00", "url": "https://www.tpex.org.tw/x"}
        man = self.doc("manual_exclusions_2027Q1.json")
        for name, change in {"未來": {"at": "2026-12-31T20:00:00+08:00"}, "前一日": {"at": "2026-12-30T14:40:00+08:00"},
                             "只有日期": {"at": BASE}, "沒有網址": {"url": ""}, "不是網址": {"url": "看過了"},
                             "沒有核對人": {"by": " "}, "來源打錯": {"source": "tpex"}}.items():
            with self.subTest(name):
                self.put("manual_exclusions_2027Q1.json", dict(man, source_backup=[dict(good, **change)]))
                self.refused("未完成處置股查核")
        self.put("manual_exclusions_2027Q1.json", dict(man, source_backup=[good]))
        self.assertEqual(self.run_(), 0, self.out)

    def test_preview_must_be_the_reviewed_one(self):
        prev = self.preview()
        for name, change in {"錯月份": {"base_date": "2026-11-01"}, "同日覆蓋": {"base_date": BASE},
                             "別季": {"quarter": "2026Q4"}, "不是預覽": {"status": "frozen"}, "空名單": {"members": []},
                             "別版公式": {"scorer_version": "Q1-0.9"},
                             "核准早於預覽": {"frozen_at": "2026-12-30T22:00:00+08:00"}}.items():
            with self.subTest(name):
                self.sign(prev, **change)
                self.refused("預覽")
        self.sign(prev)
        self.put("2027Q1.preview.json", dict(prev, members=prev["members"][1:]))             # 內容被改、雜湊沒改
        self.refused("內容與自己的雜湊不符")
        other = dict(prev, members=prev["members"][1:])
        other["content_hash"] = QP.canonical_content_hash(other)
        self.put("2027Q1.preview.json", other)                                               # 換成另一份完整的預覽
        self.refused("不是核准時看的那一份")
        for name, change in {"規則版本": {"rule_version": "Q-0.1"}, "產生時間": {"frozen_at": "2026-12-30T16:00:00+08:00"},
                             "合成": {"synthetic": True}, "提醒文字": {"warnings": ["改過"]}}.items():
            with self.subTest("核准後改" + name):                                             # 名單雜湊不含這些欄位，靠整檔雜湊擋
                self.put("2027Q1.preview.json", dict(prev, **change))
                self.refused("整檔 SHA-256 不符")
        os.remove(os.path.join(self.w, "2027Q1.preview.json"))
        self.refused("缺預覽檔")
        self.sign(prev)
        self.assertEqual(self.run_(), 0, self.out)

    def test_preview_content_even_when_resealed(self):
        """53-03：重新封存、核准檔也同步更新，內容不對仍要擋。"""
        prev = self.preview()
        cards = prev["members"]
        cases = {"合成名單": ({"synthetic": True}, "用途不符"), "乾跑產物": ({"mode": "dry-run"}, "用途不符"),
                 "沒寫用途": ({"mode": None}, "用途不符"), "舊規則": ({"rule_version": "Q-0.1"}, "規則版本"),
                 "上個月產生": ({"frozen_at": "2026-11-01T10:00:00+08:00"}, "產生時間"),
                 "收盤前產生": ({"frozen_at": "2026-12-30T13:29:00+08:00"}, "產生時間"),
                 "沒有時區": ({"frozen_at": "2026-12-30T15:00:00"}, "產生時間"),
                 "只剩代碼": ({"members": [{"stock_id": m["stock_id"]} for m in cards]}, "名單內容不完整"),
                 "名次跳號": ({"members": cards[1:]}, "名單內容不完整"),
                 "少了分數": ({"members": [dict(cards[0], q_score={})] + cards[1:]}, "名單內容不完整"),
                 "凍結日不同": ({"members": [dict(cards[0], freeze_date="2026-12-29")] + cards[1:]}, "名單內容不完整")}
        for name, (change, word) in cases.items():
            with self.subTest(name):
                self.sign(prev, **change)
                self.refused(word)
        lack = {k: v for k, v in prev.items() if k != "reserves"}
        self.sign(lack)
        self.refused("缺必要欄位：reserves")
        self.sign(prev, frozen_at="2026-12-30T07:00:00+00:00")                # 換算台北 15:00，可用
        self.assertEqual(self.run_(), 0, self.out)

    def test_preview_reserves_are_checked_like_members(self):
        """54-03：預覽的候補卡缺欄、重複、重疊、沒價格或沒寫可替換誰，重新封存後仍要擋。"""
        prev = self.preview()
        r, cards = prev["reserves"], prev["members"]
        self.assertGreaterEqual(len(r), 2)
        first = lambda **kw: {"reserves": [dict(r[0], **kw)] + r[1:]}
        cases = {"只剩代碼": ({"reserves": [{"stock_id": x["stock_id"]} for x in r]}, "候補內容不完整"),
                 "空卡": ({"reserves": [{}] + r[1:]}, "候補空白、重複"), "不是清單": ({"reserves": {}}, "候補不是清單"),
                 "重複": ({"reserves": [r[0], dict(r[0], rank=r[1]["rank"])] + r[2:]}, "候補空白、重複"),
                 "數字代碼": (first(stock_id=2327), "候補空白、重複"),
                 "與精選重疊": (first(stock_id=cards[0]["stock_id"]), "與精選或自選重疊"),
                 "與自選重疊": (first(stock_id=prev["self_snapshot"][0]), "與精選或自選重疊"),
                 "沒有凍結價": (first(freeze_price=None), "候補內容不完整"), "凍結價為零": (first(freeze_price=0), "候補內容不完整"),
                 "凍結日不同": (first(freeze_date="2026-12-29"), "候補內容不完整"), "名次跳號": ({"reserves": r[1:]}, "候補內容不完整"),
                 "沒寫可替換誰": (first(swap_ok_for=[]), "可替換"), "可替換對象不在精選": (first(swap_ok_for=["9999"]), "可替換"),
                 "精選凍結價為零": ({"members": [dict(cards[0], freeze_price=0)] + cards[1:]}, "名單內容不完整"),
                 "精選凍結價為負": ({"members": [dict(cards[0], freeze_price=-1)] + cards[1:]}, "名單內容不完整")}
        for name, (change, word) in cases.items():
            with self.subTest(name):
                self.sign(prev, **change)
                self.refused(word)
        self.assertEqual(B.reserve_problems(dict(prev, reserves=r[:1])), [])     # 檔數不足仍只警告，由 JW 決定
        # 59-R5：可替換對象須是依標籤與上限重算的完整集合
        full = r[0]["swap_ok_for"]
        spare = next((m["stock_id"] for m in cards if m["stock_id"] not in full), None)
        swaps = {"數字代碼": [int(full[0])], "重複": full + full[:1], "混入 None": full + [None], "不是清單": full[0], "全形數字": ["３０２９"]}
        if len(full) > 1:
            swaps["漏列"] = full[:-1]
        if spare:
            swaps.update({"多列": full + [spare], "換成別檔": [spare]})
        self.assertGreaterEqual(len(swaps), 6)
        for name, v in swaps.items():
            with self.subTest("可替換｜" + name):
                self.sign(prev, **first(swap_ok_for=v))
                self.refused("可替換")
        for name, change, word in (("上限被改", {"params": dict(prev["params"], subcat_cap=3)}, "上限參數與程式不同"),
                                   ("成員標籤多一格", {"members": [dict(cards[0], subcat_final=cards[0]["subcat_final"] + " ")] + cards[1:]}, "前後空白")):
            with self.subTest(name):
                self.sign(prev, **change)
                self.refused(word)
        self.sign(prev, **first(swap_ok_for=full[::-1]))                                        # 順序不影響
        self.assertEqual(B.reserve_problems(self.doc("2027Q1.preview.json")), [])
        self.sign(prev)
        self.assertEqual(self.run_(), 0, self.out)

    def test_theme_override_conflict_and_draft(self):
        prev = self.preview()
        sid = prev["members"][0]["stock_id"]
        base = self.doc("theme_override_2027Q1.json")["overrides"]
        one = {"stock_id": "2308", "theme": "X", "subcat": "X", "by": "JW", "at": BASE, "reason": "r"}
        for name, rows, word in (
                ("衝突", base + [dict(one, stock_id=sid), dict(one, stock_id=sid, theme="Y")], "多筆補標"),
                ("相同也不收", [one, dict(one)], "多筆補標"), ("數字代碼", [dict(one, stock_id=2308)], "不合規則"),
                ("沒有理由", [dict(one, reason="")], "不合規則"), ("沒有核准人", [dict(one, by="")], "不合規則"),
                ("未來時間", [dict(one, at="2027-01-02")], "不合規則"),
                ("草案", base + [dict(one, by="Grace 草案／待 JW 核准")], "還是草案")):
            with self.subTest(name):
                self.put("theme_override_2027Q1.json", {"overrides": rows})
                self.refused(word)


class DataDates(Env):
    """53-02：計分資料逐列檢查日期；晚於基準日、缺日期、無效或早於查詢起日的列不計分，也不得凍結。"""
    SID = "2308"
    BAD = {"晚於截止日": "2027-01-04", "缺日期": "", "日期無效": "2026/12/30", "早於起始日": "2026-11-15"}

    def feed(self, day, dataset=B.INST, sid=None):
        """在一檔的資料後面多塞一筆大賣超（或同欄位的列），日期為 day。"""
        real = Fake.finmind

        def fin(ds, s, start, end):
            rows = real(self.src, ds, s, start, end)
            if ds == dataset and s == (sid or self.SID):
                rows.append(dict(rows[0], date=day, sell=10 ** 9, revenue=10 ** 9))
            return rows
        self.src.finmind = fin

    def scores(self, name="2027Q1.universe.json"):
        return {c["stock_id"]: c["q_score"]["total"] for c in self.doc(name)["candidates"]}

    def refetch(self, *keys):
        cache = self.doc(".build_cache.json")
        for k in keys:
            del cache[k]
        self.put(".build_cache.json", cache)

    def test_direct_reply(self):
        self.preview()
        base, key = self.scores("2027Q1.preview.universe.json"), f"{B.INST}_{self.SID}"
        for kind, day in self.BAD.items():
            with self.subTest(kind):
                self.refetch(key)
                self.feed(day)
                self.assertEqual(self.run_(), B.EXIT_REFUSED, self.out)
                self.assertIn(f"法人資料有 1 列日期異常（{kind} 1），已排除、不計分：{self.SID}", self.out)
                self.no_frozen()
        self.assertEqual(self.run_("--preview"), 0, self.out)                 # 預覽照出，但異常列不影響任何分數
        self.assertEqual(self.scores("2027Q1.preview.universe.json"), base)
        d = self.doc("2027Q1.preview.json")["data_dates"]["法人"]
        self.assertEqual((d["latest"], d["bad_rows"], d["bad_stocks"]), (BASE, {"早於起始日": 1}, [self.SID]))

    def test_yesterdays_row_is_still_valid(self):
        self.preview()
        self.refetch(f"{B.INST}_{self.SID}")
        self.feed("2026-12-30")
        self.assertEqual(self.run_(), 0, self.out)
        c = next(x for x in self.doc("2027Q1.universe.json")["candidates"] if x["stock_id"] == self.SID)
        self.assertLess(c["score_detail"]["raw"]["chip"], 0)

    def test_own_cache_is_checked_and_retry_only_asks_again_for_it(self):
        self.preview()
        key = f"{B.INST}_{self.SID}"
        cache = self.doc(".build_cache.json")
        cache[key]["data"].append(dict(cache[key]["data"][0], date="2027-01-04", sell=10 ** 9))
        self.put(".build_cache.json", cache)
        self.src.calls = []
        for _ in range(2):                                                   # 不帶參數重跑不會一直花額度
            self.assertEqual(self.run_(), B.EXIT_REFUSED)
            self.assertIn("晚於截止日 1", self.out)
        self.assertEqual(self.src.calls, [])
        self.assertEqual(self.run_("--retry-odd"), 0, self.out)
        self.assertEqual(self.src.calls, [(B.INST, self.SID)])

    def test_radar_cache_with_bad_rows_is_not_used(self):
        self.preview()
        self.refetch(f"{B.INST}_{self.SID}")
        good = {"date": BASE, "name": "Foreign_Investor", "buy": 1000, "sell": 0}
        key = f"{B.INST}_{self.SID}_2026-11-16_{BASE}"
        for rows, calls in (([good], []), ([good, dict(good, date="")], [(B.INST, self.SID)])):
            self.put("finmind_cache.json", {key: {"data": rows}}, self.root)
            self.src.calls = []
            self.assertEqual(self.run_("--dry-run"), 0, self.out)
            self.assertEqual(self.src.calls, calls)
            self.src.at += timedelta(minutes=1)

    def test_cache_from_a_later_base_date(self):
        """同一份營收快取可跨基準日沿用；較晚基準日留下的列不能混進較早的基準日。"""
        f = B.Fetcher(self.src, os.path.join(self.w, "c.json"), "none", "2026-12-30", 9)
        rows = [{"date": "2026-12-10"}, {"date": BASE}]
        f.store[f"{B.REVENUE}_1"] = {"ts": self.src.now().isoformat(), "end": BASE, "data": rows}
        self.assertEqual(f.get(B.REVENUE, "1", 460, 99, False), rows[:1])
        self.assertEqual((f.odd, f.calls), ({f"{B.REVENUE}_1": {"晚於截止日": 1}}, 0))

    def test_other_datasets(self):
        for ds, code in ((B.REVENUE, B.EXIT_REFUSED), (B.FINANCIAL, B.EXIT_REFUSED), (B.MARGIN, 0)):   # 融資券沒用到，只提醒
            with self.subTest(ds):
                self.preview()
                self.refetch(f"{ds}_{self.SID}")
                self.feed("2027-01-04", ds)
                self.assertEqual(self.run_(), code, self.out)
                self.assertIn(f"{B.DATED[ds]}資料有 1 列日期異常", self.out)
                self.src.finmind = lambda *a: Fake.finmind(self.src, *a)
                self.refetch(f"{ds}_{self.SID}")

    def test_rows_that_are_not_records(self):
        self.assertEqual(B.dated_rows(["x", None, {"date": 20261231}, {}], "2026-11-16", BASE),
                         ([], {"格式不對": 2, "日期無效": 1, "缺日期": 1}))
        self.assertEqual(B.dated_rows({"date": BASE}, "2026-11-16", BASE), ([], {"格式不對": 1}))

    def test_heat_source_date(self):
        self.preview()
        heat = {"source_price_date": BASE, "themes": [{"name": n, "heat": 50} for n in radar._v10_universe()]}
        for day in ("2027-01-04", "2026-12-31 ", "無", "2026-13-01"):
            with self.subTest(day):
                self.put("grace_theme_data.json", dict(heat, source_price_date=day), self.root)
                self.src.calls = []
                self.assertEqual(self.run_(), B.EXIT_REFUSED)
                self.assertIn("熱度不採用", self.out)
                self.assertEqual(self.src.calls, [])
                self.no_frozen()
        self.assertEqual(self.run_("--preview"), 0, self.out)
        c = next(x for x in self.doc("2027Q1.preview.universe.json")["candidates"] if x["in_theme_universe"])
        self.assertEqual(c["missing_dims"], ["theme"])                         # 不採用的熱度不計分
        self.put("grace_theme_data.json", heat, self.root)
        self.assertEqual(self.run_("--preview"), 0, self.out)


class BudgetAndTime(Env):
    def test_budget_stop_then_resume_without_repeating(self):
        self.assertEqual(self.run_("--preview", "--budget", "10"), B.EXIT_BUDGET)
        self.assertEqual(len(self.src.calls), 10)
        self.assertFalse(os.path.exists(os.path.join(self.w, "2027Q1.preview.json")))
        self.assertEqual(self.run_(resume=True), B.EXIT_NOT_NOW)       # 未滿 60 分鐘
        self.assertEqual(self.run_("--preview"), B.EXIT_NOT_NOW)       # 不帶 --resume 也不能繞過
        for _ in range(2):
            self.src.at += timedelta(minutes=61)
            code = self.run_(resume=True)
        self.assertEqual(code, 0, self.out)
        self.assertEqual(len(self.src.calls), 240)
        self.assertEqual(len(set(self.src.calls)), 240)                # 60 檔 × 4，無重抓
        self.assertFalse(os.path.exists(os.path.join(self.w, ".build_progress.json")))

    def test_warm_run_reuses_revenue_but_not_daily_data(self):
        self.src = Fake("2026-12-31T09:00:00+08:00")
        self.preview_with_old_cache()
        self.src.calls = []
        self.assertEqual(self.run_("--preview"), 0, self.out)
        self.assertEqual({d for d, _ in self.src.calls}, {B.MARGIN, B.INST})
        self.assertEqual(len(self.src.calls), 120)

    def preview_with_old_cache(self):
        self.assertEqual(self.run_("--preview", "--budget", "190"), B.EXIT_BUDGET)
        self.src.at += timedelta(minutes=61)
        self.assertEqual(self.run_(resume=True), 0, self.out)
        path = os.path.join(self.w, ".build_cache.json")
        with open(path, encoding="utf-8") as f:
            c = json.load(f)
        for v in c.values():
            v["end"] = "2026-12-30"
        self.put(".build_cache.json", c)

    def test_blackout(self):
        for hm, code in (("19:38", 10), ("19:39", 2), ("20:39", 2), ("21:39", 2), ("21:40", 10)):
            with self.subTest(hm):
                self.src = Fake(f"2026-12-31T{hm}:00+08:00")
                p = os.path.join(self.w, ".build_progress.json")
                if os.path.exists(p):
                    os.remove(p)
                self.assertEqual(self.run_("--preview", "--budget", "1"), code)

    def test_blackout_reached_midway(self):
        src = self.src
        src.at = datetime.fromisoformat("2026-12-31T19:30:00+08:00")
        real = src.finmind

        def slow(*a):
            src.at += timedelta(minutes=1)
            return real(*a)
        src.finmind = slow
        self.assertEqual(self.run_("--preview"), B.EXIT_BUDGET)
        self.assertEqual(len(src.calls), 9)

    def test_market_data_guard(self):
        self.src.px = {s: df for s, df in list(self.src.px.items())[:20]}
        self.assertEqual(self.run_(), B.EXIT_NO_DATA)
        self.src = Fake()
        self.assertEqual(self.run_("--preview", base="2026-12-30"), B.EXIT_NO_DATA)   # 行情已到 12-31
        self.assertEqual(self.src.calls, [])

    def test_dry_run_touches_only_its_own_folder(self):
        before = set(os.listdir(self.w))
        self.assertEqual(self.run_("--dry-run", "--budget", "190"), B.EXIT_BUDGET)
        self.src.at += timedelta(minutes=61)
        self.assertEqual(self.run_(resume=True), 0, self.out)
        self.assertEqual(set(os.listdir(self.w)) - before,
                         {"_dryrun", ".build_cache.json", f".build_px_{BASE}.npz", f".build_px_{BASE}.json"})
        folder = os.path.join(self.w, "_dryrun", os.listdir(os.path.join(self.w, "_dryrun"))[0])
        self.assertEqual(set(os.listdir(folder)), {"2027Q1.json", "2027Q1.universe.json", "status_2027Q1.json"})
        with open(os.path.join(folder, "2027Q1.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["status"], "preview")


class Screening(Env):
    def test_exclusions(self):
        px = self.src.px
        px["2308"] = bars(0.01, n=119)                                   # X3
        px["2327"] = bars(0.01).assign(Volume=[3e6] * 240 + [0] * 3 + [3e6] * 7)   # X2a
        px["1785"] = bars(0.01, vol=999_000)                             # 流動性
        px["2344"] = bars(0.01).iloc[:-1]                                # X1
        self.src.status["twse_punish"].append(
            {"Code": "6770", "DispositionPeriod": "115/12/30～116/01/06", "ReasonsOfDisposition": "z"})
        self.put("manual_exclusions_2027Q1.json", {
            "checked_by": "TEST", "checked_at": "2026-12-31T14:30:00+08:00", "checked_ids": SIDS,
            "excluded": [{"stock_id": "6224", "reason": "曾處置", "official_ref": "x"}]})
        self.preview()
        ids = {c["stock_id"] for c in self.doc("2027Q1.preview.universe.json")["candidates"]}
        self.assertFalse(ids & {"2308", "2327", "1785", "2344", "6770", "6224"})
        self.assertIn("4532", ids)
        f = self.doc("2027Q1.preview.json")["funnel"]
        self.assertEqual((f["b1_x1"], f["b1_x2"], f["b1_x3"]), (1, 3, 1))

    def test_empty_or_failed_source_needs_manual_backup(self):
        for bad, state in (([], "unverified"), (None, "error"), ([{"x": 1}], "error")):
            snap = B.parse_status(dict(self.src.status, tpex_cmode=bad), "t")
            self.assertEqual(snap["sources"]["tpex_cmode"], state)
            self.assertIsNone(QP.status_codes_for(snap, "9201", "tpex"))
            self.assertEqual(QP.status_codes_for(snap, "9200", "twse"), frozenset())
            snap = B.parse_status(dict(self.src.status, tpex_cmode=bad), "t", [{"source": "tpex_cmode"}])
            self.assertEqual(QP.status_codes_for(snap, "9201", "tpex"), frozenset())
        self.src.status["tpex_cmode"] = None
        self.assertEqual(self.run_(), B.EXIT_REFUSED)
        self.assertIn("未完成處置股查核", self.out)

    def test_status_fields(self):
        snap = B.parse_status(self.src.status, "t")
        got = {i["stock_id"]: (i["code"], i["period_from"], i["period_to"]) for i in snap["items"]}
        self.assertEqual(got["1000"], ("disposition", "2026-12-21", "2026-12-28"))
        self.assertEqual(got["1002"], ("disposition", "2026-12-24", "2026-12-31"))
        self.assertEqual(got["1003"][0], "altered_trading")
        self.assertEqual(B.roc_period("?"), (None, None))

    def test_missing_dimension_is_not_zero_and_not_ranked(self):
        real = self.src.finmind
        self.src.finmind = lambda d, s, a, b: [] if (d, s) == (B.REVENUE, "2308") else real(d, s, a, b)
        self.preview()
        c = next(x for x in self.doc("2027Q1.preview.universe.json")["candidates"] if x["stock_id"] == "2308")
        self.assertIsNone(c["q_score"]["fundamental"])
        self.assertIsNone(c["q_score"]["total"])
        self.assertEqual(c["missing_dims"], ["fundamental"])


class Scoring(unittest.TestCase):
    def test_percentile_ties_and_none(self):
        p = QS.percentile_scores({"a": 1, "b": 1, "c": 3, "d": None}, 30)
        self.assertEqual(p, {"a": 15.0, "b": 15.0, "c": 30.0, "d": None})

    def test_total(self):
        r = QS.score_candidates({"a": dict(fundamental=1, technical=1, chip=1, theme=80),
                                 "b": dict(fundamental=2, technical=2, chip=0, theme=0),
                                 "c": dict(fundamental=3, technical=3, chip=3, theme=None)})
        self.assertAlmostEqual(r["a"]["total"], 10 + 25 / 3 + 40 / 3 + 20, places=3)
        self.assertEqual(r["b"]["theme"], 0)
        self.assertIsNone(r["c"]["total"])

    def test_revenue_window_is_same_for_everyone(self):
        def rows(last, n=16, growth=20):
            return [{"revenue_year": m // 12, "revenue_month": m % 12 + 1, "revenue": 100 + (growth if i < 3 else 0)}
                    for i, m in enumerate(range(last, last - n, -1))]
        nov = 2026 * 12 + 10
        self.assertEqual([QS.revenue_month_due(d) - nov for d in ("2026-12-31", "2026-12-30", "2027-01-14", "2027-01-15")],
                         [0, 0, 0, 1])
        self.assertAlmostEqual(QS.raw_fundamental(rows(nov), "2026-12-31"), 20)
        self.assertIsNone(QS.raw_fundamental(rows(nov - 1), "2026-12-31"))         # 缺 11 月，不拿 10 月充數
        self.assertAlmostEqual(QS.raw_fundamental(rows(nov + 1, 17), "2026-12-31"), 40 / 3)   # 提早公布 12 月不列入
        self.assertIsNone(QS.raw_fundamental(rows(nov, 14), "2026-12-31"))
        self.assertIsNone(QS.raw_fundamental([], "2026-12-31"))

    def test_chip_excludes_dealers(self):
        rows = [{"name": n, "buy": b, "sell": s} for n, b, s in (
            ("Foreign_Investor", 300000, 100000), ("Investment_Trust", 0, 50000),
            ("Dealer_self", 9e9, 0), ("Dealer_Hedging", 9e9, 0))]
        self.assertAlmostEqual(QS.raw_chip(rows, 100), 1.5)
        self.assertIsNone(QS.raw_chip(rows[2:], 100))                              # 只有自營商＝缺資料，不是 0
        self.assertEqual(QS.raw_chip([dict(rows[0], sell=300000)], 100), 0)

    def test_foreign_dealer_is_not_foreign_investor(self):
        """51-02 原案例：外資 +100 張、投信 −50 張、外資自營商 +500 張、日均量 100 張 → 0.5，不是 5.5。"""
        rows = [{"name": "Foreign_Investor", "buy": 100000, "sell": 0}, {"name": "Foreign_Dealer_Self", "buy": 500000, "sell": 0},
                {"name": "Investment_Trust", "buy": 0, "sell": 50000}]
        self.assertEqual(QS.raw_chip(rows, 100), 0.5)

    def test_bad_numbers_are_missing_not_scores(self):
        good = {"name": "Foreign_Investor", "buy": 5, "sell": 5}
        self.assertEqual(QS.raw_chip([good], 100), 0)
        for bad in (None, float("nan"), float("inf"), "NaN", "x", True, [], 10 ** 400):
            with self.subTest(repr(bad)[:20]):
                self.assertIsNone(QS.raw_chip([good, dict(good, name="Investment_Trust", buy=bad)], 100))
                self.assertIsNone(QS.raw_chip([dict(good, sell=bad)], 100))
                self.assertIsNone(QS.raw_chip([good], bad))
                rev = [{"revenue_year": m // 12, "revenue_month": m % 12 + 1, "revenue": 100}
                       for m in range(2026 * 12 + 10, 2026 * 12 - 6, -1)]
                self.assertEqual(QS.raw_fundamental(rev, BASE), 0)
                for rows in (rev + [dict(rev[0], revenue=bad)], [dict(rev[0], revenue=bad)] + rev):
                    self.assertIsNone(QS.raw_fundamental(rows, BASE))
                for dim in QS.DIMS:
                    raws = {s: dict(fundamental=1, technical=1, chip=1, theme=1) for s in "ab"}
                    raws["a"][dim] = bad
                    r = QS.score_candidates(raws)
                    self.assertEqual((r["a"]["total"], r["a"]["missing_dims"], r["b"]["missing_dims"]), (None, [dim], []))
        self.assertIsNone(QS.raw_chip([{"name": "Foreign_Investor", "sell": 0}], 100))        # 缺欄
        self.assertIsNone(QS.raw_chip([good], -1))
        for heat in (-1, 101):
            self.assertIsNone(QS.score_candidates({"a": dict(fundamental=1, technical=1, chip=1, theme=heat)})["a"]["total"])

    def test_x5(self):
        def rows(v):
            return [{"type": "EPS", "date": f"{2025 + i // 4}-{(i % 4) * 3 + 3:02d}-28", "value": x} for i, x in enumerate(v)]
        self.assertIs(QS.x5_flag(rows([1, 1, 1, 1, 0, 0, -1, -1])), True)
        self.assertIs(QS.x5_flag(rows([1, 1, 1, 1, 2, 2, 0.5, 0.5])), False)      # 衰退但近四季為正
        self.assertIsNone(QS.x5_flag(rows([1] * 7)))
        self.assertIsNone(QS.x5_flag(rows([1] * 7 + [float("nan")])))              # 壞值不當成健康

    def test_relative_strength_uses_index_dates(self):
        twii = bars(0)
        s = bars(0.001).drop(DAYS[[-30, -20, -10]])                                # 停牌缺三天
        self.assertAlmostEqual(QS.relative_strength(s, twii), (1.001 ** 60 - 1) * 100, places=6)
        self.assertIsNone(QS.relative_strength(bars(0.001, n=50), twii))


if __name__ == "__main__":
    unittest.main(verbosity=1)
