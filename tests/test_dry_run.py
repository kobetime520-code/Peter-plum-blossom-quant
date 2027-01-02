"""
tests/test_dry_run.py — 2027Q1 L2 乾跑模式 RADAR_DRY_RUN=1（right_tech_spec.md §7、§10.4）

性質：全離線、零 API、零網路、不碰 GitHub。以替身取代 radar 模組內的 yf／requests／time／subprocess／datetime，
在暫存目錄端到端跑 radar.main()：
  D1 out_path／in_path：正式模式原樣回傳檔名（V9.8 行為不變）、乾跑切到 OUT_DIR／INPUT_DIR
  D2 乾跑全程：所有輸出落在 RADAR_OUT_DIR；INPUT_DIR（模擬主工作樹）檔案位元組不變、無新檔；cwd 無任何寫入
  D3 記憶海只寫 ocean_history.preview.json；SHA-256 前後一致（G9）
  D4 不呼叫 git_sync（subprocess.run 一呼叫即失敗）、不寫 push_status.json
  D5 週六不跳出（v3 §14）
  D6 dryrun_summary.json 欄位齊全、legacy 覆蓋無缺漏、主身分唯一
  D7 空跑保護中止時仍寫摘要、不寫戰報
執行：python tests/run_all.py     （或 python tests/test_dry_run.py）
"""
import copy
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time as _real_time
from datetime import datetime as _real_datetime

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

import radar  # noqa: E402
from factory import config                            # noqa: E402
from factory.warehouse import paths  # noqa: E402
from factory.pool_keys import LEGACY_MEMBERSHIP  # noqa: E402

_checks = 0


def ok(cond, msg):
    global _checks
    _checks += 1
    if not cond:
        raise AssertionError(msg)
    print(f"  ✅ {msg}")


def _section(t):
    print(f"\n── {t} " + "─" * max(4, 60 - len(t) * 2))


# ---------------------------------------------------------------- 替身
SATURDAY_UTC = _real_datetime(2026, 12, 19, 12, 0, 0)   # 台灣 2026-12-19（六）20:00


class _FakeDatetime(_real_datetime):
    @classmethod
    def utcnow(cls):
        return SATURDAY_UTC

    @classmethod
    def now(cls, tz=None):
        return SATURDAY_UTC if tz is None else super().now(tz)


class _FakeTime:
    sleep = staticmethod(lambda *_a, **_k: None)
    time = staticmethod(_real_time.time)


_DATES = pd.bdate_range(end="2026-12-18", periods=60)


def _price_df(seed):
    rng = np.random.default_rng(seed)
    steps = np.where(np.arange(60) % 3 == 2, -0.01, 0.02) + rng.normal(0, 0.002, 60)
    steps[-1] = 0.03
    close = 50 * np.cumprod(1 + steps)
    vol = np.full(60, 3_000_000.0)
    vol[-1] = 7_000_000.0
    return pd.DataFrame({"Open": close, "High": close * 1.01, "Low": close * 0.99,
                         "Close": close, "Volume": vol}, index=_DATES)


class _FakeTicker:
    def __init__(self, sym):
        self.sym = sym
        self.info = {}

    def history(self, period="60d"):
        return pd.DataFrame()


class _FakeYF:
    def __init__(self, empty=False):
        self.empty = empty

    def download(self, chunk, **_kw):
        if self.empty:
            return pd.DataFrame()
        return pd.concat({t: _price_df(sum(map(ord, t))) for t in chunk}, axis=1)

    Ticker = _FakeTicker


class _FakeResp:
    def __init__(self, payload):
        self._p = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self._p


class _FakeRequests:
    def __init__(self):
        self.calls = 0

    def get(self, url, params=None, timeout=None):
        self.calls += 1
        data = []
        if params and params.get("dataset") == "TaiwanStockInstitutionalInvestorsBuySell":
            data = [{"date": "2026-12-18", "stock_id": params["data_id"], "name": "Foreign_Investor",
                     "buy": 3_000_000, "sell": 0},
                    {"date": "2026-12-18", "stock_id": params["data_id"], "name": "Investment_Trust",
                     "buy": 1_000_000, "sell": 0}]
        return _FakeResp({"msg": "success", "data": data})


class _NoSubprocess:
    called = False

    def run(self, *a, **k):
        _NoSubprocess.called = True
        raise AssertionError("乾跑不得呼叫 git_sync（subprocess.run）")

    TimeoutExpired = TimeoutError


# ---------------------------------------------------------------- 環境
def _core_sids():
    s = []
    for v in radar.POOL_SETTINGS.values():
        s.extend(v)
    s.extend(radar.JIEFU_ETF_POOL)
    s.extend(x for t in radar.PASSIVE_KAWA_TIERS.values() for x in t)
    s.extend(radar._theme_watch_sids())
    return list(dict.fromkeys(s))


def _make_input_dir(d):
    sids = [str(9000 + i) for i in range(150)] + _core_sids()
    info = [{"stock_id": s, "stock_name": f"股{s}", "type": "twse",
             "industry_category": "ETF" if not (len(s) == 4 and s.isdigit()) else "電子工業"}
            for s in dict.fromkeys(sids)]
    today = "2026-12-19"
    files = {
        "finmind_info_cache.json": {"date": today, "data": info},
        "yf_info_cache.json": {"date": today, "industry": {}, "sector": {}},
        "finmind_cache.json": {},
        "ocean_history.json": {"2330": {"count": 3, "last_date": "2026-12-10",
                                        "dates": ["2026-12-08", "2026-12-09", "2026-12-10"]}},
        "log_report.json": {"status": "Success", "last_update": "2026-12-18 20:50:00"},
        "plum_blossom_data.json": {"pools": {}, "last_updated": "正式戰報（不得被覆寫）"},
        "premarket_brief.json": {"brief": "正式盤前簡報（不得被覆寫）"},
        "grace_theme_data.json": {"themes": "正式題材資料（不得被覆寫）"},
        "golden_v98.json": {"golden": "黃金樣本（不得被覆寫）"},
    }
    for n, obj in files.items():
        with open(os.path.join(d, n), "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False)


_GUARD_FILES = ("plum_blossom_data.json", "ocean_history.json", "log_report.json",
                "premarket_brief.json", "grace_theme_data.json", "tests/fixtures/golden_v98.json")


def _repo_guard():
    """P0-09：開發分支工作樹六類正式檔 SHA-256＋git HEAD＋工作樹狀態（乾跑前後須一致）。"""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    h = {}
    for n in _GUARD_FILES:
        fp = os.path.join(root, n)
        h[n] = hashlib.sha256(open(fp, "rb").read()).hexdigest() if os.path.exists(fp) else ""
    git = lambda *a: subprocess.run(["git", "-C", root, *a], capture_output=True, text=True).stdout.strip()
    h["HEAD"] = git("rev-parse", "HEAD")
    h["STATUS"] = git("status", "--porcelain", "--untracked-files=no")
    return h


def _snapshot(d):
    out = {}
    for n in sorted(os.listdir(d)):
        with open(os.path.join(d, n), "rb") as f:
            out[n] = hashlib.sha256(f.read()).hexdigest()
    return out


class _Patched:
    """替換 radar 模組相依、保存並還原全域狀態與環境變數。"""

    def __init__(self, env, yf_empty=False):
        self.env = env
        self.yf_empty = yf_empty

    def __enter__(self):
        self.saved = {n: getattr(radar, n) for n in ("yf", "requests", "time", "subprocess", "datetime",
                                                     "_finmind_cache", "_api_calls_count", "_cache_hits_count",
                                                     "_stocks_processed_count", "_SCORE_FACTOR")}
        self.pool_settings = copy.deepcopy(radar.POOL_SETTINGS)
        self.env_saved = {k: os.environ.get(k) for k in
                          ("RADAR_DRY_RUN", "RADAR_OUT_DIR", "RADAR_INPUT_DIR", "GITHUB_ACTIONS", "FORCE_RUN")}
        for k in self.env_saved:
            os.environ.pop(k, None)
        os.environ.update(self.env)
        paths.reset()
        self.qc_fetch, config.QC_STATUS_FETCH = config.QC_STATUS_FETCH, False      # 官方狀態抓取另由 test_status_source.py 測
        self.req = _FakeRequests()
        radar.yf = _FakeYF(self.yf_empty)
        radar.requests = self.req
        radar.time = _FakeTime
        radar.subprocess = _NoSubprocess()
        radar.datetime = _FakeDatetime
        radar._finmind_cache = {}
        radar._api_calls_count = radar._cache_hits_count = radar._stocks_processed_count = 0
        return self

    def __exit__(self, *exc):
        config.QC_STATUS_FETCH = self.qc_fetch
        for n, v in self.saved.items():
            setattr(radar, n, v)
        radar.POOL_SETTINGS.clear()
        radar.POOL_SETTINGS.update(self.pool_settings)
        for k, v in self.env_saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        paths.reset()
        return False


# ---------------------------------------------------------------- 測試
def test_paths():
    _section("D1 out_path／in_path")
    saved = {k: os.environ.get(k) for k in ("RADAR_DRY_RUN", "RADAR_OUT_DIR", "RADAR_INPUT_DIR")}
    try:
        for k in saved:
            os.environ.pop(k, None)
        paths.reset()
        ok(not paths.is_dry_run(), "未設 RADAR_DRY_RUN → 正式模式")
        ok(paths.out_path("finmind_cache.json") == "finmind_cache.json", "正式 out_path 原樣回傳（V9.8 相對路徑）")
        ok(paths.in_path("ocean_history.json") == "ocean_history.json", "正式 in_path 原樣回傳")
        os.environ["RADAR_DRY_RUN"] = "0"
        ok(not paths.is_dry_run(), "RADAR_DRY_RUN=0 不啟用")
        with tempfile.TemporaryDirectory() as td:
            o, i = os.path.join(td, "o"), os.path.join(td, "i")
            os.makedirs(i)
            with open(os.path.join(i, "a.json"), "w") as f:
                f.write("{}")
            os.environ.update({"RADAR_DRY_RUN": "1", "RADAR_OUT_DIR": o, "RADAR_INPUT_DIR": i})
            paths.reset()
            ok(paths.out_path("x.json") == os.path.join(os.path.abspath(o), "x.json"), "乾跑 out_path → OUT_DIR")
            ok(paths.in_path("a.json") == os.path.join(os.path.abspath(i), "a.json"), "乾跑 in_path：OUT 無檔 → INPUT_DIR")
            with open(paths.out_path("a.json"), "w") as f:
                f.write("{}")
            ok(paths.in_path("a.json").startswith(os.path.abspath(o)), "乾跑 in_path：OUT 已有檔 → OUT_DIR 優先")
            ok(paths.sha256_of(os.path.join(td, "none")) == "", "sha256_of 不存在 → 空字串")
        os.environ.pop("RADAR_OUT_DIR", None)
        paths.reset()
        d = paths.out_dir()
        ok(os.path.dirname(d) == os.path.join(paths._REPO_DIR, "_dryrun"), "預設輸出 <repo>/_dryrun/<時間戳>/")
        try:
            os.rmdir(d)
        except OSError:
            pass
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        paths.reset()


def test_full_dry_run():
    _section("D2–D6 乾跑端到端（替身資料，零 API）")
    cwd = os.getcwd()
    with tempfile.TemporaryDirectory() as td:
        ind, outd, work = (os.path.join(td, x) for x in ("input", "out", "cwd"))
        for d in (ind, work):
            os.makedirs(d)
        _make_input_dir(ind)
        before = _snapshot(ind)
        guard_before = _repo_guard()
        os.chdir(work)
        try:
            with _Patched({"RADAR_DRY_RUN": "1", "RADAR_OUT_DIR": outd, "RADAR_INPUT_DIR": ind}) as p:
                radar.main()
                mock_calls = p.req.calls
                api_count = radar._api_calls_count
        finally:
            os.chdir(cwd)

        ok(_snapshot(ind) == before, "INPUT_DIR（主工作樹）檔案位元組不變、無新增檔")
        ok(os.listdir(work) == [], "cwd 無任何寫入")
        guard_after = _repo_guard()
        for n in _GUARD_FILES:
            ok(guard_before[n] == guard_after[n], f"P0-09 六類正式檔雜湊不變：{n}")
        ok(guard_before["HEAD"] == guard_after["HEAD"] and guard_before["HEAD"], "P0-09 git HEAD 不變")
        ok(guard_before["STATUS"] == guard_after["STATUS"], "P0-09 工作樹追蹤檔狀態不變")
        outs = set(os.listdir(outd))
        for n in ("plum_blossom_data.json", "ocean_history.preview.json", "finmind_cache.json",
                  "log_report.json", "dryrun_summary.json", "stock_result_cache.json"):
            ok(n in outs, f"OUT_DIR 有 {n}")
        ok("ocean_history.json" not in outs and "push_status.json" not in outs,
           "不寫 ocean_history.json、push_status.json")
        ok(not _NoSubprocess.called, "未呼叫 git_sync")
        with open(os.path.join(outd, "plum_blossom_data.json"), encoding="utf-8") as f:
            plum = json.load(f)
        ok(plum.get("dry_run") is True, "戰報頂層 dry_run: true")
        ok(plum.get("pools"), "週六未跳出，完整產出魚池（v3 §14）")
        with open(os.path.join(outd, "ocean_history.preview.json"), encoding="utf-8") as f:
            prev = json.load(f)
        ok("2330" in prev, "記憶海 preview 保留既有累計（真·僅追加語意）")
        with open(os.path.join(outd, "log_report.json"), encoding="utf-8") as f:
            ok(json.load(f).get("status") == "Success", "乾跑 log_report 寫在 OUT_DIR")
        with open(os.path.join(outd, "dryrun_summary.json"), encoding="utf-8") as f:
            sm = json.load(f)
        keys = {"dry_run", "started_at", "finished_at", "exit", "status", "api_calls", "cache_hits",
                "latest_trade_date", "pool_counts", "run_stats_present", "primary_unique",
                "unknown_pool_keys", "legacy_coverage", "ocean_sha256_before", "ocean_sha256_after", "watchlist"}
        ok(keys <= set(sm), "dryrun_summary 欄位齊全")
        ok(sm["dry_run"] is True and sm["status"] == "Success" and sm["exit"] == 0, "摘要狀態 Success")
        ok(sm["ocean_sha256_before"] and sm["ocean_unchanged"] is True, "G9：記憶海 SHA-256 前後一致")
        ok(sm["latest_trade_date"] == "2026-12-18", "latest_trade_date 帶入")
        ok(sm["primary_unique"] is True and sm["unknown_pool_keys"] == [], "主身分唯一、無未知池鍵")
        ok(sm["legacy_coverage"]["missing"] == [], "G6：V9.8 舊名單全數出現")
        ok(sm["pool_counts"].get("theme_watch") == len(LEGACY_MEMBERSHIP["theme_watch"]), "pool_counts 題材 55")
        ok(sm["api_calls"] == api_count == mock_calls, f"api_calls 與替身計數一致（{mock_calls} 次，全為替身、非 FinMind）")


def test_abort_dry_run():
    _section("D7 空跑保護中止")
    cwd = os.getcwd()
    with tempfile.TemporaryDirectory() as td:
        ind, outd, work = (os.path.join(td, x) for x in ("input", "out", "cwd"))
        for d in (ind, work):
            os.makedirs(d)
        _make_input_dir(ind)
        before = _snapshot(ind)
        os.chdir(work)
        try:
            with _Patched({"RADAR_DRY_RUN": "1", "RADAR_OUT_DIR": outd, "RADAR_INPUT_DIR": ind}, yf_empty=True):
                radar.main()
        finally:
            os.chdir(cwd)
        ok(_snapshot(ind) == before and os.listdir(work) == [], "中止時主工作樹與 cwd 不動")
        outs = set(os.listdir(outd))
        ok("plum_blossom_data.json" not in outs, "中止不寫戰報")
        with open(os.path.join(outd, "dryrun_summary.json"), encoding="utf-8") as f:
            sm = json.load(f)
        ok(sm["status"] == "Failed-NoData" and sm["pool_counts"] == {}, "摘要記錄 Failed-NoData")
        with open(os.path.join(outd, "log_report.json"), encoding="utf-8") as f:
            ok(json.load(f)["status"] == "Failed-NoData", "Failed-NoData 日誌寫 OUT_DIR（moly.py 不會誤讀）")


def main():
    test_paths()
    test_full_dry_run()
    test_abort_dry_run()
    print(f"\n✅ 2027Q1 乾跑模式：{_checks} 項全過")
    return _checks


if __name__ == "__main__":
    main()
