"""
tests/test_quarter_pool.py — 2027Q1 L4 凍結名單讀取與季中轉出（C07；factory/line/quarter_pool.py）

依據：docs/2027Q1_impl/review_20261217/C05.2A_Right_C07啟動簽核.md §5（Right 四項開工條件）、
      C05.2_Right_介面複核.md §1.3、§1.4、§3.2；C07.1_Right_B1B4對齊.md §3、§6 L-1（HASH_FIELDS 16 鍵）；
      C07.3_Right_U2規格對齊.md §4（Q-1/2/4/6/7/10）；R-2_規格定案.md §1.2、§3、§3.1、§4、§5（R-3 對齊）。
性質：全離線、零 API、零網路、零 Git。資料全為合成。
     唯一的檔案寫入：W/tests/ 下以 tempfile.mkdtemp 建立的本次專屬唯一目錄（_tmp_c07_qp_*），結束只刪該目錄。
     預期雜湊一律以本檔獨立實作（_ihash）或手寫規範字串計算，不以受測函式同時產生預期值；stub 雜湊不寫死。
刻意「不入 run_all.py」；不修改共用 P0 測例（交 C08）。
執行：python -B -X utf8 tests/test_quarter_pool.py
"""
import copy
import hashlib
import importlib.util
import inspect
import json
import os
import re
import shutil
import sys
import tempfile
import traceback

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import pandas as pd  # noqa: E402

from factory.line import quarter_pool as QP  # noqa: E402
from factory.line import concentration as CN  # noqa: E402
from factory.warehouse import calendar as CAL  # noqa: E402

QP_PATH = os.path.join(ROOT, "factory", "line", "quarter_pool.py")
STUB_PATH = os.path.join(ROOT, "watchlist", "2027Q1.stub.json")
TODAY = "2027-01-04"
TMP = None
_checks = 0
_tests = []
_hash_log = []      # (測試名, 檔名, 前雜湊, 後雜湊)


# ------------------------------------------------------------------ 迷你框架
def ok(cond, msg):
    global _checks
    _checks += 1
    if not cond:
        raise AssertionError(msg)


def raises(exc, fn, msg):
    global _checks
    _checks += 1
    try:
        fn()
    except exc:
        return
    except Exception as e:  # noqa: BLE001
        raise AssertionError(f"{msg}：預期 {exc.__name__}，實得 {type(e).__name__}: {e}")
    raise AssertionError(f"{msg}：預期 {exc.__name__}，未丟例外")


def test(group):
    def deco(fn):
        _tests.append((group, fn))
        return fn
    return deco


# ------------------------------------------------------------------ 獨立雜湊與合成資料
_IHASH_FIELDS = ("members", "params", "preregistration", "base_date", "reserves", "theme_override",
                 "self_snapshot", "veto_status", "vetoes", "approval_ref", "universe_ref", "check_digest",
                 "quarter", "status", "effective_from", "effective_to")     # C07.1 §3 B4-3／R-2 §4.3：16 鍵


def _ihash(doc):
    """獨立實作（不呼叫受測模組）：依 Right B4 規格（C07.1 定案 16 鍵）手寫。"""
    sub = {k: doc[k] for k in _IHASH_FIELDS if k in doc}
    s = json.dumps(sub, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(s.encode("utf-8")).hexdigest()


def _fsha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def H(c):
    return "sha256:" + c * 64


THEMES = ["TA"] * 5 + ["TB"] * 4 + ["TC"] * 4 + ["TD"] * 3 + ["TE"] * 2 + ["TF"] * 2
IDS = [str(2000 + i) for i in range(20)]
PREV_IDS = [str(3000 + i) for i in range(20)]
VETO_OK = {"Tim": "declined", "Grace": "declined", "Joe": "declined", "Eric": "declined"}


def _doc(ids=IDS, quarter="2027Q1", base="2026-12-31", ef="2027-01-04", et="2027-03-31",
         rehash=True, **over):
    themes = (THEMES * 2)[:len(ids)]
    d = {
        "schema": "watchlist.v1", "quarter": quarter, "status": "frozen", "rule_version": "Q-1.0",
        "base_date": base, "effective_from": ef, "effective_to": et,
        "params": {"top_n": 20, "theme_cap": 5, "subcat_cap": 2},
        "preregistration": {"benchmark_primary": "candidate_universe_equal_weight"},
        "members": [{"rank": i + 1, "stock_id": s, "theme": themes[i], "subcat": f"S{s}",
                     "theme_final": themes[i], "subcat_final": f"S{s}",
                     "freeze_price": 100.0, "freeze_date": base} for i, s in enumerate(ids)],
        "reserves": [], "theme_override": [], "self_snapshot": ["7001", "7002"],
        "veto_status": dict(VETO_OK), "vetoes": [],
        "approval_ref": {"file": "watchlist/approval_2027Q1.json", "sha256": H("f")},
        "approved": {"rules_by": "Peter", "rules_at": "2026-12-30T21:00:00+08:00"},
        "benchmark_freeze": {"^TWII": 20000.0, "0050": 150.0},
        "universe_ref": {"file": "watchlist/2027Q1.universe.json", "sha256": H("a")},
        "check_digest": {"status_snapshot_sha256": H("b"), "manual_exclusions_sha256": H("c")},
        "changes": [], "warnings": [],
    }
    d.update(over)
    if rehash:
        d["content_hash"] = _ihash(d)
    return d


def _prev_doc(**over):
    return _doc(PREV_IDS, quarter="2026Q4", base="2026-09-30", ef="2026-10-01", et="2026-12-31", **over)


def _tr(sid="2000", date="2027-01-05", drop=(), **over):
    """合法 transfer_to_self（R-2 §4.2 六鍵）；drop 刪鍵、over 覆寫。"""
    r = {"type": "transfer_to_self", "trigger": "J1A", "stock_id": sid, "date": date,
         "approved_by": "Peter", "note": ""}
    r.update(over)
    for k in drop:
        r.pop(k, None)
    return r


def _res(sid, theme, subcat, swap, raw_theme=None, raw_subcat=None, drop=()):
    r = {"rank": 21, "stock_id": sid, "theme": raw_theme or theme, "subcat": raw_subcat or subcat,
         "theme_final": theme, "subcat_final": subcat, "swap_ok_for": swap}
    for k in drop:
        r.pop(k, None)
    return r


_seq = [0]


def _write(doc, name=None, raw=None):
    _seq[0] += 1
    p = os.path.join(TMP, name or f"wl_{_seq[0]:03d}.json")
    with open(p, "x", encoding="utf-8") as f:
        f.write(raw if raw is not None else json.dumps(doc, ensure_ascii=False))
    return p


def _snapshot_dir():
    return {n: _fsha(os.path.join(TMP, n)) for n in sorted(os.listdir(TMP))}


def _load(tname, cur, prev, today=TODAY, mod=QP, **kw):
    """呼叫讀取器並驗證：輸入檔前後雜湊相同、暫存目錄沒有新增檔案（不落盤）。"""
    files = [p for p in (cur, prev) if p and os.path.isfile(p)]
    before, fb = _snapshot_dir(), [_fsha(p) for p in files]
    wl = mod.load_watchlist(cur, prev, today, **kw)
    after, fa = _snapshot_dir(), [_fsha(p) for p in files]
    ok(before == after, f"{tname}：讀取前後暫存目錄（檔名與雜湊）須完全相同")
    for p, b, a in zip(files, fb, fa):
        _hash_log.append((tname, os.path.basename(p), b, a))
    return wl


def _fresh_module(tag):
    """新讀取實例：以獨立模組物件重新載入 quarter_pool.py，模擬跨程序重載（無任何共用狀態）。"""
    spec = importlib.util.spec_from_file_location(f"_qp_fresh_{tag}", QP_PATH)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _ids(members):
    return [m["stock_id"] for m in members]


def _errs(wl):
    return " ".join(wl["errors"]["current"] + wl["errors"]["previous"])


def _expect_hard(tname, fn, code, today=TODAY):
    """改 doc → 以獨立實作重算雜湊（確保擋下的是規則不是雜湊）→ 讀取須硬錯誤含 code、整池回退。"""
    d = _doc(rehash=False)
    fn(d)
    d["content_hash"] = _ihash(d)
    wl = _load(tname, _write(d), None, today=today)
    ok(wl["fallback"] is True and wl["members"] == [] and code in _errs(wl),
       f"{tname} → 硬錯誤 {code}，實得 {_errs(wl)[:200]}")
    return wl


def _expect_pass(tname, fn, today=TODAY, **kw):
    d = _doc(rehash=False)
    fn(d)
    d["content_hash"] = _ihash(d)
    errs = QP.validate_doc(d, today)
    ok(errs == [], f"{tname} → 應通過，實得 {errs[:3]}")
    wl = _load(tname, _write(d), None, today=today, **kw)
    ok(wl["fallback"] is False and wl["source"] == "current", f"{tname}：不回退")
    return wl


def _set(key, val):
    return lambda d: d.__setitem__(key, copy.deepcopy(val))


def _df(n=150, last="2027-01-04", zero_tail=0, vol=1000.0):
    idx = pd.bdate_range(end=last, periods=n)
    v = [vol] * n
    for i in range(zero_tail):
        v[-1 - i] = 0.0
    return pd.DataFrame({"Close": [50.0] * n, "Volume": v}, index=idx)


# =================================================================== 條件 1：簽名與 self_ids=None
@test("條件1")
def c1_signature_keyword_only():
    sig = inspect.signature(QP.load_watchlist)
    ps = list(sig.parameters.values())
    ok([p.name for p in ps] == ["path_current", "path_previous", "today", "self_ids", "transfers"],
       "參數順序須為 path_current, path_previous, today, *, self_ids, transfers")
    ok(all(p.kind == p.POSITIONAL_OR_KEYWORD for p in ps[:3]), "前三參數可位置傳入")
    ok(all(p.kind == p.KEYWORD_ONLY and p.default is None for p in ps[3:]), "self_ids／transfers 為關鍵字限定且預設 None")


@test("條件1")
def c1_three_arg_call_still_works():
    p = _write(_doc())
    wl = _load("c1_three_arg_call_still_works", p, None)
    ok(wl["fallback"] is False and wl["source"] == "current", "三參數呼叫可正常讀取當季")
    ok(len(QP.active_members(wl, TODAY)) == 20, "20 檔有效")
    ok(wl["overlap"] is None and wl["overlap_checked"] is False, "self_ids=None → overlap 為 None（未檢查），不是 []")
    ok(wl["transfer_pending"] == [], "未提供 self_ids 時不產生待記錄轉出")
    ok(any("self_ids 未提供" in w and "不代表無重疊" in w for w in wl["warnings"]), "warnings 須註記未檢查重疊")


@test("條件1")
def c1_self_ids_none_still_runs_hard_check():
    p = _write(_doc(self_snapshot=["2003"]))           # 凍結當下重疊
    wl = _load("c1_self_ids_none_still_runs_hard_check", p, None)
    ok(wl["fallback"] is True and wl["members"] == [], "self_ids=None 仍以凍結檔 self_snapshot 做硬錯誤檢查")
    ok("self_overlap_at_freeze:2003" in _errs(wl), "錯誤碼 self_overlap_at_freeze")


@test("條件1")
def c1_self_ids_type_rejected():
    p = _write(_doc())
    raises(TypeError, lambda: QP.load_watchlist(p, None, TODAY, self_ids="2000"), "self_ids 傳字串須拒絕")
    raises(TypeError, lambda: QP.load_watchlist(p, None, TODAY, self_ids=["2000"]), "self_ids 傳 list 須拒絕")
    raises(TypeError, lambda: QP.load_watchlist(p, None, TODAY, self_ids={2000}), "self_ids 元素須為字串")
    raises(ValueError, lambda: QP.load_watchlist(p, None, "2027/01/04"), "today 格式錯誤須拒絕")


# =================================================================== 條件 2：轉出狀態來源與跨程序重載
@test("條件2")
def c2_midquarter_overlap_keeps_19():
    p = _write(_doc(reserves=[]))
    wl = _load("c2_midquarter_overlap_keeps_19", p, None, self_ids={"2000", "7999"})
    act = _ids(QP.active_members(wl, TODAY))
    ok(wl["fallback"] is False, "季中重疊為軟錯誤，不得整池 fallback")
    ok(len(act) == 19 and "2000" not in act, f"有效 19 檔且不含重疊者，實得 {len(act)}")
    ok(wl["overlap"] == ["2000"], "overlap 只列與成員交集者")
    ok(wl["transfer_pending"] == ["2000"], "尚未記錄 → transfer_pending")
    t = [x for x in wl["transfers"] if x["stock_id"] == "2000"][0]
    ok(t["type"] == "transfer_to_self" and t["trigger"] == "J1A" and t["recorded"] is False, "回傳待記錄的 transfer_to_self")
    ok(any(b.startswith("transfer_pending") for b in wl["blocking"]), "待記錄轉出列入 blocking（交 L11）")
    ok(len(wl["members"]) == 20, "凍結成員原樣 20 檔（不刪、不改）")


@test("條件2")
def c2_no_backfill_from_reserves():
    rs = [_res("2100", "TG", "S2100", list(IDS))]
    d = _doc(reserves=rs)
    ok(CN.validate_frozen(d["members"], d["reserves"],
                          dict(d["params"], theme_key="theme_final", subcat_key="subcat_final")) == [],
       "前置：fixture 本身以最終標籤通過 validate_frozen")
    p = _write(d)
    wl = _load("c2_no_backfill_from_reserves", p, None, self_ids={"2000"})
    act = _ids(QP.active_members(wl, TODAY))
    ok("2100" not in act and len(act) == 19, "轉出不遞補候補")


@test("條件2")
def c2_cancel_self_with_caller_transfers_fresh_instance():
    p = _write(_doc())
    wl1 = _load("c2_cancel_caller_day1", p, None, self_ids={"2000"})
    rec = {k: v for k, v in wl1["transfers"][0].items() if k not in ("source", "recorded")}
    rec["approved_by"] = "Peter"                          # 由寫入者核可後的已記錄狀態（模擬外部紀錄）
    fresh = _fresh_module("caller")
    wl2 = _load("c2_cancel_caller_day2", p, None, today="2027-01-05", mod=fresh, self_ids=set(), transfers=[rec])
    act = _ids(fresh.active_members(wl2, "2027-01-05"))
    ok("2000" not in act and len(act) == 19, "新讀取實例＋顯式 transfers：取消自選後仍不恢復")
    ok(wl2["overlap"] == [] and wl2["transfer_pending"] == [], "取消後無重疊、無待記錄")
    ok(wl2["transfers"][0]["source"] == "caller", "轉出狀態來源標示 caller")


@test("條件2")
def c2_cancel_self_with_changes_record_fresh_instance():
    d = _doc()
    d2 = copy.deepcopy(d)
    d2["changes"] = [_tr("2000", "2027-01-04", note="季中自選重疊")]
    ok(_ihash(d2) == d["content_hash"] == d2["content_hash"], "前置：changes 不在雜湊範圍，追加後雜湊不變")
    p = _write(d2)
    fresh = _fresh_module("changes")
    wl = _load("c2_cancel_changes", p, None, today="2027-01-05", mod=fresh, self_ids=set())
    ok(wl["fallback"] is False, "追加 changes 後仍通過驗證")
    act = _ids(fresh.active_members(wl, "2027-01-05"))
    ok("2000" not in act and len(act) == 19, "凍結檔 changes[] 記錄：取消自選後仍不恢復")
    ok(wl["transfers"][0]["source"] == "changes", "轉出狀態來源標示 changes")


@test("條件2")
def c2_missing_history_no_hidden_state():
    """缺歷史：第一次偵測後沒有任何紀錄 → 第二次（同模組與新實例）都不得靠隱藏狀態排除；如實回 20 檔。
    這正是 A4 空窗（B2，L11）—— 本模組回報 transfer_pending，持久化不屬 C07。"""
    p = _write(_doc())
    _load("c2_missing_history_day1", p, None, self_ids={"2000"})
    wl_same = _load("c2_missing_history_same", p, None, self_ids=set())
    wl_new = _load("c2_missing_history_fresh", p, None, mod=_fresh_module("nohist"), self_ids=set())
    for wl in (wl_same, wl_new):
        ok(len(QP.active_members(wl, TODAY)) == 20, "無紀錄時沒有隱藏狀態可依賴（20 檔，回報介面缺口而非偽造通過）")
        ok(wl["transfers"] == [] and wl["transfer_pending"] == [], "不殘留前一次呼叫的轉出")


@test("條件2")
def c2_changes_effective_date_boundary():
    d = _doc()
    d["changes"] = [
        _tr("2001", "2027-02-01", note="n"),
        {"type": "remove", "trigger": "T4", "stock_id": "2002", "date": "2027-02-10", "approved_by": "Peter"},
    ]
    p = _write(d)
    wl_a = _load("c2_eff_0131", p, None, today="2027-01-31", self_ids=set())
    ok(len(QP.active_members(wl_a, "2027-01-31")) == 20, "生效日前一天：20 檔")
    ok(wl_a["transfers"] == [], "生效日前不列入已記錄轉出")
    wl_b = _load("c2_eff_0201", p, None, today="2027-02-01", self_ids=set())
    act_b = _ids(QP.active_members(wl_b, "2027-02-01"))
    ok(len(act_b) == 19 and "2001" not in act_b, "transfer_to_self 生效當日：19 檔")
    act_c = _ids(QP.active_members(wl_b, "2027-02-10"))
    ok(len(act_c) == 18 and "2002" not in act_c, "remove 生效當日：18 檔（active_members 依自身 today）")
    ok(len(QP.active_members(wl_b, "2027-02-09")) == 19, "remove 生效前一天：19 檔")


@test("條件2")
def c2_overlap_already_recorded_not_pending_not_double():
    d = _doc()
    d["changes"] = [_tr("2000", "2027-01-04", note="n")]
    p = _write(d)
    wl = _load("c2_recorded_overlap", p, None, today="2027-01-06", self_ids={"2000"},
               transfers=[{"stock_id": "2000", "date": "2027-01-04", "approved_by": "Peter"}])
    ok(wl["overlap"] == ["2000"] and wl["transfer_pending"] == [], "已記錄者仍列 overlap，但不再待記錄")
    two = [t for t in wl["transfers"] if t["stock_id"] == "2000"]
    ok(len(two) == 1 and two[0]["source"] == "changes", "changes 與 caller 同股不雙計，source=changes 優先（J1A-4）")
    ok(len(QP.active_members(wl, "2027-01-06")) == 19 and wl["blocking"] == [], "19 檔、無阻擋")


@test("條件2")
def c2_caller_transfers_validation():
    p = _write(_doc())
    raises(ValueError, lambda: QP.load_watchlist(p, None, TODAY, transfers=[{"stock_id": "2000", "approved_by": "Peter"}]),
           "缺 date 拒絕")
    raises(ValueError, lambda: QP.load_watchlist(p, None, TODAY, transfers=[
        {"stock_id": "2000", "date": "x", "approved_by": "Peter"}]), "date 格式錯拒絕")
    raises(ValueError, lambda: QP.load_watchlist(p, None, TODAY, transfers=[
        {"stock_id": "2000", "date": "2027-01-04", "type": "remove", "approved_by": "Peter"}]), "type 非 transfer_to_self 拒絕")
    raises(TypeError, lambda: QP.load_watchlist(p, None, TODAY, transfers="2000"), "transfers 傳字串拒絕")
    wl = _load("c2_caller_nonmember", p, None, transfers=[
        {"stock_id": "8888", "date": "2027-01-04", "approved_by": "Peter"},
        {"stock_id": "2005", "date": "2027-01-05", "approved_by": "JW"}])
    ok(len(QP.active_members(wl, TODAY)) == 20, "非成員與未來日期的 transfers 不生效")
    ok(any("8888" in w for w in wl["warnings"]), "非成員 transfers 記 warning")
    ok(any("2005" in w and "尚未套用" in w for w in wl["warnings"]), "未來日期 transfers 記 warning（R-2 B1-6）")


@test("條件2")
def c2_module_has_no_mutable_globals():
    bad = [k for k, v in vars(QP).items() if not k.startswith("__")
           and isinstance(v, (list, dict, set, bytearray))]
    ok(bad == [], f"模組層級不得有可變容器（全域快取），發現 {bad}")
    src = open(QP_PATH, encoding="utf-8").read()
    ok('open(path, "rb")' in src and src.count("open(") == 1, "模組只有一處 open，且為 rb 唯讀（不開 approval_ref.file）")
    for bad_tok in ("json.dump(", ".write(", "os.replace", "os.rename", "shutil", "global "):
        ok(bad_tok not in src, f"模組不得含寫檔／全域狀態語法：{bad_tok}")


# =================================================================== 條件 3：canonical_content_hash
@test("條件3")
def c3_known_answer():
    doc = {"members": [{"stock_id": "1101", "theme": "測"}], "params": {"top_n": 1}, "preregistration": {},
           "base_date": "2026-12-31", "reserves": [], "theme_override": {}, "self_snapshot": [],
           "veto_status": {}, "vetoes": [], "approval_ref": {"approved_by": "X", "approved_at": "Y"},
           "universe_ref": {"sha256": "u"}, "check_digest": {"a": "b"},
           "quarter": "2027Q1", "status": "frozen", "effective_from": "2027-01-04", "effective_to": "2027-03-31",
           "content_hash": "ignored", "changes": [1], "warnings": ["w"], "schema": "watchlist.v1",
           "rule_version": "Q-1.0", "synthetic": True}
    # 純雜湊已知值（內容刻意為舊格式，只驗規範化與 16 鍵範圍，不代表欄位合法）。
    literal = ('{"approval_ref":{"approved_at":"Y","approved_by":"X"},"base_date":"2026-12-31",'
               '"check_digest":{"a":"b"},"effective_from":"2027-01-04","effective_to":"2027-03-31",'
               '"members":[{"stock_id":"1101","theme":"測"}],"params":{"top_n":1},'
               '"preregistration":{},"quarter":"2027Q1","reserves":[],"self_snapshot":[],"status":"frozen",'
               '"theme_override":{},"universe_ref":{"sha256":"u"},"veto_status":{},"vetoes":[]}')
    known = "5d58354303ce579e9fc3e19dd110b6f23eb59d0d1b015d36ec44e497fb7b8679"     # C07.1 獨立手算後寫死
    old12 = "c961f583f64f3031ee4c057b350af8e8665f495896150405e3c40c1d1c728403"     # C07 舊 12 鍵已知值
    ok(hashlib.sha256(literal.encode("utf-8")).hexdigest() == known, "已知值：手寫規範字串的 SHA-256")
    ok(QP.canonical_content_hash(doc) == "sha256:" + known, "受測函式須等於已知值（sha256: 前綴＋小寫 hex）")
    ok(QP.canonical_content_hash(doc) != "sha256:" + old12, "不得仍為舊 12 鍵範圍的雜湊")
    ok(QP.HASH_FIELDS == _IHASH_FIELDS and len(QP.HASH_FIELDS) == 16, "HASH_FIELDS 與 C07.1 定案 16 鍵逐項相同")
    ok(QP.HASH_EXCLUDED == ("content_hash", "changes", "warnings"), "排除清單")
    ok("sort_keys=True" in QP.canonical_content_hash.__doc__ and '"sha256:"' in QP.canonical_content_hash.__doc__,
       "規則寫在 docstring")
    for k in ("quarter", "status", "effective_from", "effective_to", "C07.1"):
        ok(k in QP.canonical_content_hash.__doc__, f"docstring 清單同步含 {k}")


@test("條件3")
def c3_required_fields_no_duplicates():
    rf = QP.REQUIRED_FIELDS
    ok(len(rf) == len(set(rf)), f"REQUIRED_FIELDS 不得有重複鍵，實得 {rf}")
    ok(set(rf) == set(_IHASH_FIELDS) | {"schema", "content_hash"} and len(rf) == 18,
       "REQUIRED_FIELDS＝HASH_FIELDS（16 鍵）＋ schema、content_hash")
    ok(rf[:len(QP.HASH_FIELDS)] == QP.HASH_FIELDS, "REQUIRED_FIELDS 以 HASH_FIELDS 為前段")


@test("條件3")
def c3_excluded_and_order_invariance():
    d = _doc()
    h = QP.canonical_content_hash(d)
    d2 = copy.deepcopy(d)
    d2["changes"].append({"type": "note", "date": "2027-01-05"})
    d2["warnings"] = ["x"]
    d2["content_hash"] = "sha256:" + "0" * 64
    d2["frozen_at"] = "other"
    ok(QP.canonical_content_hash(d2) == h, "content_hash／changes／warnings／非 HASH_FIELDS 鍵不影響雜湊")
    d3 = dict(reversed(list(d.items())))
    ok(QP.canonical_content_hash(d3) == h == _ihash(d), "鍵順序不影響；與獨立實作一致")
    raises(TypeError, lambda: QP.canonical_content_hash([1]), "非 dict 拒絕")


@test("條件3")
def c3_stub_hash_and_stub_not_formal_input():
    raw = open(STUB_PATH, encoding="utf-8").read()
    stub = json.loads(raw)
    ok(len(stub["members"]) == 20 and stub["synthetic"] is True, "stub 為 20 檔合成名單且標 synthetic")
    ok(all(m["stock_id"].startswith("9900") and "測試假股" in m["stock_name"] for m in stub["members"]),
       "stub 代碼與名稱皆為明顯假資料")
    ok(stub["content_hash"] == _ihash(stub) == QP.canonical_content_hash(stub),
       f"stub 雜湊：獨立實作＝受測函式＝檔內值；檔內 {stub['content_hash']}，"
       f"canonical_content_hash={QP.canonical_content_hash(stub)}，_ihash={_ihash(stub)}")
    fin = dict(stub["params"], theme_key="theme_final", subcat_key="subcat_final")
    ok(CN.validate_frozen(stub["members"], stub["reserves"], fin) == [], "stub 以最終標籤通過 validate_frozen（含 swap_ok_for）")
    before = _fsha(STUB_PATH)
    wl = QP.load_watchlist(STUB_PATH, None, TODAY)
    ok(_fsha(STUB_PATH) == before, "讀 stub 前後雜湊相同")
    _hash_log.append(("c3_stub_not_formal_input", "watchlist/2027Q1.stub.json", before, _fsha(STUB_PATH)))
    ok(wl["fallback"] is True and "synthetic_stub" in _errs(wl), "stub 直接讀取 → 硬錯誤，不得成為正式輸入")
    s2 = copy.deepcopy(stub)
    del s2["synthetic"]
    p = _write(s2)
    wl2 = _load("c3_stub_copy_without_flag", p, None)
    ok(wl2["fallback"] is False and len(QP.active_members(wl2, TODAY)) == 20,
       f"移除 synthetic 的測試副本可走完整驗證，實得 {_errs(wl2)[:200]}")


TAMPERS = [
    ("審批 approval_ref.file", lambda d: d["approval_ref"].update(file="watchlist/approval_forged.json")),
    ("審批 approval_ref.sha256", lambda d: d["approval_ref"].update(sha256=H("9"))),
    ("候選快照 universe_ref", lambda d: d["universe_ref"].update(sha256=H("d"))),
    ("候選快照 universe_ref.file（R-2.1 P-2）", lambda d: d["universe_ref"].update(file="watchlist/universe_forged.json")),
    ("標籤 members.theme", lambda d: d["members"][0].update(theme="TB")),
    ("標籤 members.subcat", lambda d: d["members"][1].update(subcat="S9999")),
    ("最終標籤 members.theme_final", lambda d: d["members"][19].update(theme_final="TE")),
    ("最終標籤 members.subcat_final", lambda d: d["members"][2].update(subcat_final="S9998")),
    ("基期價 members.freeze_price", lambda d: d["members"][3].update(freeze_price=1.0)),
    ("標籤 theme_override", lambda d: d["theme_override"].append(
        {"stock_id": "2000", "theme": "TB", "subcat": "S2000", "by": "Grace", "at": "t", "reason": "r"})),
    ("查核摘要 check_digest", lambda d: d["check_digest"].update(status_snapshot_sha256=H("e"))),
    ("候補 reserves", lambda d: d.__setitem__("reserves", [_res("2100", "TG", "S2100", list(IDS))])),
    ("self_snapshot", lambda d: d["self_snapshot"].append("7003")),
    ("veto_status", lambda d: d["veto_status"].update(Tim="vetoed")),
    ("vetoes", lambda d: d["vetoes"].append({"stock_id": "5999"})),
    ("params", lambda d: d["params"].update(subcat_cap=3)),
    ("preregistration", lambda d: d["preregistration"].update(benchmark_primary="twii")),
    ("base_date", lambda d: d.__setitem__("base_date", "2026-12-30")),
    ("members 排名", lambda d: d["members"][0].update(rank=99)),
]


@test("條件3")
def c3_tamper_detected():
    for label, fn in TAMPERS:
        d = _doc()
        fn(d)                                          # 竄改但不重算雜湊
        ok(_ihash(d) != d["content_hash"], f"前置（{label}）：竄改確實改變獨立雜湊")
        wl = _load(f"c3_tamper[{label}]", _write(d), None)
        ok(wl["fallback"] is True and "content_hash_mismatch" in _errs(wl), f"竄改 {label} 須驗出")


def _check_hash_only_tamper(tname, d, today):
    """d 已竄改但保留原 content_hash。先證明：同內容以獨立實作重算雜湊後 validate_doc 全過（其他規則擋不下），
    再證明：保留原雜湊時讀取器驗出 content_hash_mismatch 並回退（不得視為可放行）。"""
    ok(_ihash(d) != d["content_hash"], f"前置（{tname}）：竄改確實改變獨立雜湊")
    d_re = copy.deepcopy(d)
    d_re["content_hash"] = _ihash(d_re)
    ok(QP.validate_doc(d_re, today) == [], f"前置（{tname}）：重算雜湊後其他規則全過，唯一防線是雜湊")
    wl = _load(tname, _write(d), None, today=today)
    ok(wl["fallback"] is True and wl["members"] == [] and wl["blocking"], f"{tname}：回退且 blocking 非空")
    ok("content_hash_mismatch" in _errs(wl), f"{tname}：須驗出 content_hash_mismatch，實得 {_errs(wl)[:120]}")


@test("條件3")
def c3_c071_a_quarter_relabel():
    """C07.1 (a)：2027Q1 檔改標 quarter=2027Q2、有效區間 04-01～06-30，today 取 Q2 內，不重算雜湊。"""
    d = _doc()
    d.update(quarter="2027Q2", effective_from="2027-04-01", effective_to="2027-06-30")
    _check_hash_only_tamper("c3_c071_a_quarter_relabel", d, "2027-04-15")


@test("條件3")
def c3_c071_b_status_preview_to_frozen():
    """C07.1 (b)：以 status=preview 建檔並以獨立實作算好雜湊，再只改 status=frozen。"""
    d = _doc(status="preview")
    ok(d["content_hash"] == _ihash(d), "前置：preview 檔雜湊由獨立實作算好")
    wl_pre = _load("c3_c071_b_preview_itself", _write(d), None)
    ok(wl_pre["fallback"] is True and "status_preview" in _errs(wl_pre)
       and "content_hash_mismatch" not in _errs(wl_pre), "前置：preview 檔本身被 status_preview 擋下（雜湊相符）")
    d["status"] = "frozen"
    _check_hash_only_tamper("c3_c071_b_status_preview_to_frozen", d, TODAY)


@test("條件3")
def c3_c071_c_effective_from_shift():
    """C07.1 (c)：effective_from 在季內平移 01-04 → 01-05。"""
    d = _doc()
    d["effective_from"] = "2027-01-05"
    _check_hash_only_tamper("c3_c071_c_effective_from_shift", d, "2027-01-05")


@test("條件3")
def c3_c071_d_effective_to_shift():
    """C07.1 (d)：effective_to 在季內平移 03-31 → 03-30。"""
    d = _doc()
    d["effective_to"] = "2027-03-30"
    _check_hash_only_tamper("c3_c071_d_effective_to_shift", d, TODAY)


@test("條件3")
def c3_c071_ref_objects_whole_value():
    """C07.1 B4-1／B4-2：approval_ref、universe_ref 取整個頂層物件；非主鍵被加入或改動都要驗出。"""
    ur = {"file": "watchlist/2027Q1.universe.json", "sha256": H("a"), "source": "L8-build", "built_at": "2026-12-31T20:00:00+08:00"}
    ap = {"file": "watchlist/approval_2027Q1.json", "sha256": H("f"), "ticket": "APR-001"}
    cases = [
        ("universe_ref 加入非 sha256 鍵", {}, lambda d: d["universe_ref"].update(note="added")),
        ("universe_ref 改動非 sha256 鍵", {"universe_ref": ur}, lambda d: d["universe_ref"].update(source="other")),
        ("approval_ref 加入其他鍵", {}, lambda d: d["approval_ref"].update(ticket="APR-999")),
        ("approval_ref 改動其他鍵", {"approval_ref": ap}, lambda d: d["approval_ref"].update(ticket="APR-002")),
    ]
    for label, over, fn in cases:
        d = _doc(**copy.deepcopy(over))
        ok(QP.validate_doc(d, TODAY) == [], f"前置（{label}）：原檔通過")
        fn(d)
        _check_hash_only_tamper(f"c3_c071_ref[{label}]", d, TODAY)


@test("條件3")
def c3_hash_format_and_legacy_rejected():
    d = _doc()
    hexonly = d["content_hash"][len("sha256:"):]
    for label, val in (("純 hex", hexonly), ("大寫", "sha256:" + hexonly.upper()), ("錯前綴", "SHA256:" + hexonly),
                       ("短", "sha256:" + hexonly[:10]), ("非字串", 123)):
        wl = _load(f"c3_format[{label}]", _write(dict(d, content_hash=val)), None)
        ok(wl["fallback"] is True and "content_hash_format" in _errs(wl), f"{label} 格式須拒絕")
    legacy_body = json.dumps({k: d[k] for k in ("members", "params", "preregistration", "base_date")},
                             sort_keys=True, ensure_ascii=False)
    legacy = hashlib.sha256(legacy_body.encode("utf-8")).hexdigest()
    wl = _load("c3_legacy_pure_hex", _write(dict(d, content_hash=legacy)), None)
    ok(wl["fallback"] is True and "content_hash_format" in _errs(wl), "舊四欄純 hex 拒絕")
    wl = _load("c3_legacy_prefixed", _write(dict(d, content_hash="sha256:" + legacy)), None)
    ok(wl["fallback"] is True and "content_hash_mismatch" in _errs(wl), "舊四欄範圍加前綴仍不符")


# =================================================================== 條件 4：classify_exclusion 呼叫端斷言與 t4_watch
_T4_KW = dict(latest_trade_date="2027-01-04", industry_category="半導體業")


@test("條件4")
def c4_L1_L2_L3_type_assertions():
    df = _df()
    raises(TypeError, lambda: QP.t4_watch("2330", df, status_codes="disposition", manual_codes=set(), **_T4_KW), "L1 status_codes 字串拒絕")
    raises(TypeError, lambda: QP.t4_watch("2330", df, status_codes=set(), manual_codes="2330", **_T4_KW), "L2 manual_codes 字串拒絕")
    raises(TypeError, lambda: QP.t4_watch("2330", df, status_codes={"2330": ["disposition"]}, manual_codes=set(), **_T4_KW),
           "L3 整份快照 dict 拒絕")
    raises(TypeError, lambda: QP.t4_watch("2330", df, status_codes=["disposition"], manual_codes=set(), **_T4_KW), "list 拒絕（須 set／frozenset）")
    raises(TypeError, lambda: QP.t4_watch("2330", df, status_codes=set(), manual_codes={2330}, **_T4_KW), "元素非字串拒絕")
    raises(TypeError, lambda: QP.assert_exclusion_inputs(status_codes=b"x", manual_codes=None, latest_trade_date="2027-01-04"),
           "bytes 拒絕")
    QP.assert_exclusion_inputs(status_codes=frozenset({"disposition"}), manual_codes=None, latest_trade_date="2027-01-04")
    ok(True, "frozenset／None 合法")


@test("條件4")
def c4_L7_latest_trade_date():
    df = _df()
    for bad in (None, "", "2027/01/04", "20270104"):
        raises(ValueError, lambda b=bad: QP.t4_watch("2330", df, latest_trade_date=b, industry_category="x",
                                                       status_codes=set(), manual_codes=set()),
               f"L7 latest_trade_date={bad!r} 須於呼叫前拒絕")


def _item(sid, code, source="twse_punish"):
    return {"stock_id": sid, "code": code, "period": "合成期間", "period_from": "2027-01-02",
            "period_to": "2027-01-15", "source": source, "raw_reason": "合成"}


def _snap(**src):
    s = {"twse_punish": "ok", "twse_change_trading": "ok", "tpex_disposal": "ok", "tpex_cmode": "ok"}
    s.update(src)
    return {"schema": "status.v1", "fetched_at": "2027-01-04T07:00:00+08:00", "sources": s,
            "items": [_item("2330", "disposition"), _item("2303", "attention"),
                      _item("2317", "attention", "twse_change_trading"),
                      _item("2317", "full_delivery", "twse_change_trading"),
                      _item("6488", "altered_trading", "tpex_cmode")]}


@test("條件4")
def c4_L6_snapshot_helpers_return_none_when_unverified():
    """status.v1（R-2 §3.1／D-12）：items 為清單；舊 dict 格式改為「結構錯 → None」（C07.3 Q-10 反轉依據）。"""
    good = _snap()
    ok(QP.status_codes_for(None, "2330", "twse") is None, "快照不存在 → None")
    ok(QP.status_codes_for(dict(good, schema="status.v0"), "2330", "twse") is None, "schema 不符 → None")
    ok(QP.status_codes_for(good, "2330", "otc") is None, "未知市場 → None")
    ok(QP.status_codes_for(good, "2330", "twse") == frozenset({"disposition"}), "可用快照：依代碼彙整單檔集合")
    ok(QP.status_codes_for(good, "2412", "twse") == frozenset(), "全 ok 且無該股資料 → 空集合（已查核）")
    ok(QP.status_codes_for(dict(good, items={"2330": ["disposition"]}), "2330", "twse") is None,
       "舊格式 items 為 dict → 結構錯 → None")
    ok(QP.manual_codes_for(None, {"2330"}, "2330") is None, "人工清單缺 → None")
    ok(QP.manual_codes_for({"2330"}, None, "2330") is None, "核對範圍缺 → None")
    ok(QP.manual_codes_for({"2330"}, {"2317"}, "2330") is None, "不在核對範圍 → None")
    ok(QP.manual_codes_for({"2330"}, {"2330"}, "2330") == frozenset({"2330"}), "核對範圍內 → 代碼集合")
    raises(TypeError, lambda: QP.manual_codes_for("2330", {"2330"}, "2330"), "人工清單字串拒絕")


@test("條件4")
def c4_t4_watch_flag_mode():
    card = {"stock_id": "2330", "action": "買入加碼"}
    card0 = copy.deepcopy(card)
    df = _df()
    r_clear = QP.t4_watch("2330", df, status_codes=frozenset(), manual_codes=frozenset(), **_T4_KW)
    ok(r_clear["status"] == "clear" and r_clear["flags"] == [] and r_clear["mode"] == "flag", "已查核且無命中 → clear")
    r_unv = QP.t4_watch("2330", df, status_codes=None, manual_codes=None, **_T4_KW)
    ok(r_unv["status"] == "unverified" and r_unv["unverified"] == ["X2b", "X2c"], "缺證 → unverified 另外標示，不是 clear")
    r_hit = QP.t4_watch("2330", df, status_codes=frozenset({"disposition"}), manual_codes=None, **_T4_KW)
    ok(r_hit["status"] == "risk" and r_hit["flags"] == ["X2b"] and r_hit["unverified"] == ["X2c"], "命中＋缺證 → risk 且保留 unverified")
    r_x1 = QP.t4_watch("2330", _df(last="2026-12-24"), status_codes=frozenset(), manual_codes=frozenset(), **_T4_KW)
    ok("X1" in r_x1["flags"], "股價落後 → X1（latest_trade_date 已斷言非空，不會略過）")
    r_x2a = QP.t4_watch("2330", _df().assign(Volume=[1000.0] * 140 + [0.0] * 3 + [1000.0] * 7),
                        status_codes=frozenset(), manual_codes=frozenset({"2330"}), **_T4_KW)
    ok(r_x2a["flags"] == ["X2a", "X2c"], "X2a 連續零量、X2c 人工排除")
    for r in (r_clear, r_unv, r_hit, r_x1, r_x2a):
        ok("action" not in r, "t4_watch 回傳不含 action（只標示）")
    ok(card == card0, "卡片未被改動")


# =================================================================== A：卡片欄位與事件窗口
@test("A 卡片與事件")
def a_quarter_card_fields_returns():
    """Q-6／D-10：freeze_price 基期、S:183 輸出鍵、S:356–357 簽名（舊 base_close／frozen_return_pct 依 C07.3 Q-6 改）。"""
    sig = [p.name for p in inspect.signature(QP.quarter_card_fields).parameters.values()]
    ok(sig == ["member", "card", "twii_close_freeze", "twii_close_now"], f"簽名依 S:356–357，實得 {sig}")
    m = {"stock_id": "2000", "rank": 1, "theme_final": "TA", "freeze_price": 100.0, "freeze_date": "2026-12-31"}
    card = {"stock_id": "2000", "close": 110.0, "action": "買入加碼"}
    m0, card0 = copy.deepcopy(m), copy.deepcopy(card)
    f = QP.quarter_card_fields(m, card, 20000.0, 21000.0)
    ok(f["q_return_since_freeze"] == 10.0 and f["q_excess_vs_twii"] == 5.0 and f["freeze_price"] == 100.0,
       f"季報酬 10%、超額 +5 百分點，實得 {f}")
    ok(f["freeze_date"] == "2026-12-31" and f["missing"] == [], "freeze_date 原樣帶出、無缺值")
    ok(set(f) == {"stock_id", "rank", "freeze_price", "freeze_date", "q_return_since_freeze", "q_excess_vs_twii",
                  "missing"}, f"輸出鍵對齊 S:183，實得 {sorted(f)}")
    for old in ("base_close", "frozen_return_pct", "index_return_pct", "relative_index_pct"):
        ok(old not in f, f"舊輸出鍵 {old} 已移除")
    f2 = QP.quarter_card_fields(dict(m, freeze_price=120.0), dict(card, close=90.0), 20000.0, 22000.0)
    ok(f2["q_return_since_freeze"] == -25.0 and f2["q_excess_vs_twii"] == -35.0, "下跌與指數上漲：-25%、-35 百分點")
    ok(m == m0 and card == card0 and "action" not in f, "不改傳入 member／card、不含 action")


@test("A 卡片與事件")
def a_event_window_pre3_post2():
    ev = {"id": "E1", "title": "合成法說", "date": "2027-01-13", "confirmed": True,
          "scope": {"pools": [], "themes": [], "stock_ids": ["2000"]}, "effect": "warn_only"}
    card = {"stock_id": "2000", "theme_final": "TA"}
    ok(CAL.shift_trading_days("2027-01-13", -3, set()) == "2027-01-08", "前置：前 3 交易日＝01-08（跨週末）")
    exp = {"2027-01-07": None, "2027-01-08": "pre", "2027-01-12": "pre", "2027-01-13": "day",
           "2027-01-14": "post", "2027-01-15": "post", "2027-01-18": None}
    for day, ph in exp.items():
        fl = QP.event_flags_for(card, "jingxuan", [ev], day, set())
        ok(len(fl) == (0 if ph is None else 1), f"{day} 旗標數應為 {0 if ph is None else 1}")
        if ph:
            ok(fl[0] == {"id": "E1", "title": "合成法說", "phase": ph, "confirmed": True},
               f"{day} 輸出須為 {{id,title,phase,confirmed}} 且 phase={ph}，實得 {fl[0]}")
    r_h = QP.event_flags_report(card, "jingxuan", [ev], "2027-01-07", {"2027-01-11", "2027-01-01"})
    ok(len(r_h["flags"]) == 1 and r_h["flags"][0]["phase"] == "pre", "假日 01-11 不計 → 窗口起點前移至 01-07")
    ok(r_h["warnings"] == [], "假日檔涵蓋該年度時無警告")


@test("A 卡片與事件")
def a_event_scope_and_unconfirmed():
    """Q-7／D-11：events.v1 scope{pools,themes,stock_ids}、"*"、date_window、confirmed、effect。"""
    def ev(eid, **kw):
        e = {"id": eid, "title": eid, "date": "2027-01-14", "confirmed": True,
             "scope": {"pools": [], "themes": [], "stock_ids": []}, "effect": "warn_only"}
        e.update(kw)
        return e
    evs = [ev("他股", scope={"stock_ids": ["2999"]}),
           ev("全部池", scope={"pools": ["*"]}),
           ev("本池", scope={"pools": ["jingxuan"]}),
           ev("他池", scope={"pools": ["other_pool"]}),
           ev("同題材", scope={"themes": ["TA"]}),
           ev("他題材", scope={"themes": ["TB"]}),
           ev("待確認", confirmed=False, scope={"stock_ids": ["2000"]}),
           ev("區間", date=None, date_window={"from": "2027-02-01", "to": "2027-02-10"}, confirmed=True,
              scope={"stock_ids": ["2000"]}),
           ev("壞effect", effect="block", scope={"pools": ["*"]}),
           ev("缺effect", scope={"pools": ["*"]}),
           ev("缺日期", date=None, scope={"pools": ["*"]}),
           ev("壞scope", scope="market"),
           ev("壞window", window={"pre": -1, "post": 2}, scope={"pools": ["*"]})]
    del evs[9]["effect"]
    evs0 = copy.deepcopy(evs)
    card = {"stock_id": "2000", "theme_final": "TA", "action": "靜候觀察"}
    card0 = copy.deepcopy(card)
    r = QP.event_flags_report(card, "jingxuan", evs, "2027-01-14", set())
    titles = sorted(f["title"] for f in r["flags"])
    # R-3.1 C-2（取代 R-3 舊預期）：舊預期「壞effect／缺effect 事件略過、不標」＝少警示，違反 Right 複核 R-3 §5 G-2(1)
    # 與 fail-closed（事件系統只警示、不改 action，多警示無害）；日期／window／scope 有效且命中者一律仍標。
    ok(titles == sorted(["全部池", "本池", "同題材", "待確認", "壞effect", "缺effect"]),
       f"範圍：他股／他池／他題材不標；壞effect、缺effect 命中仍標，實得 {titles}")
    ok([f for f in r["flags"] if f["title"] == "待確認"][0]["confirmed"] is False, "confirmed=False → 輸出 False")
    ok(sum("略過" in w for w in r["warnings"]) == 3, f"缺日期、壞 scope、壞 window → 警告略過（共 3），實得 {r['warnings']}")
    ok(sum("effect 缺漏或非 warn_only" in w and "已依只警示處理" in w for w in r["warnings"]) == 2,
       f"壞effect、缺effect 各留一則明確原因（共 2），實得 {r['warnings']}")
    r_none = QP.event_flags_for(card, None, evs, "2027-01-14", set())
    ok(sorted(f["title"] for f in r_none) == sorted(["全部池", "同題材", "待確認", "壞effect", "缺effect"]),
       "pool_key=None：只有 \"*\" 命中池範圍（含壞／缺 effect 仍標）")
    r2 = QP.event_flags_for(card, "jingxuan", evs, "2027-02-12", set())
    f2 = [f for f in r2 if f["title"] == "區間"]
    ok(len(f2) == 1 and f2[0]["phase"] == "post" and f2[0]["confirmed"] is False,
       "date=null 用 date_window：迄日後 2 交易日內為 post，且未確認（confirmed=True 也不採）")
    ok([f["phase"] for f in QP.event_flags_for(card, "jingxuan", evs, "2027-01-27", set()) if f["title"] == "區間"] == ["pre"],
       "date_window 起日前 3 交易日（01-27）＝pre")
    ok([f for f in QP.event_flags_for(card, "jingxuan", evs, "2027-01-26", set()) if f["title"] == "區間"] == [],
       "窗口外不標")
    ok([f["phase"] for f in QP.event_flags_for(card, "jingxuan", evs, "2027-02-05", set()) if f["title"] == "區間"] == ["day"],
       "date_window 期間＝day")
    ok(evs == evs0 and card == card0 and all("action" not in f for f in r["flags"]), "不改傳入事件與卡片、不含 action（只警示）")


@test("A 卡片與事件")
def a_holiday_file_missing_warning():
    ev = {"id": "E1", "title": "合成法說", "date": "2027-01-13", "confirmed": True,
          "scope": {"stock_ids": ["2000"]}, "effect": "warn_only"}
    card = {"stock_id": "2000"}
    missing = os.path.join(TMP, "no_holidays.txt")
    hol, warns = CAL.load_holidays_checked(missing)
    ok(hol == set() and any("假日檔缺失" in w for w in warns), "前置：calendar 回報假日檔缺失")
    r = QP.event_flags_report(card, "p", [ev], "2027-01-08", None)
    ok(len(r["flags"]) == 1 and any("假日檔缺失" in w for w in r["warnings"]), "holidays=None → 仍以週末計算並警告")
    r2 = QP.event_flags_report(card, "p", [ev], "2027-01-08", {"2026-12-31"})
    ok(any("2027" in w for w in r2["warnings"]), "假日檔缺該年度 → 年度涵蓋警告")
    ok(not os.path.exists(missing), "未建立任何假日檔")


# =================================================================== B：凍結檔驗證與回退
@test("B 驗證回退")
def b_valid_doc_and_19_members_not_g3():
    ok(QP.validate_doc(_doc(), TODAY) == [], "完整合成凍結檔通過")
    wl = _load("b_19_members", _write(_doc(IDS[:19])), None)
    ok(wl["fallback"] is False and len(QP.active_members(wl, TODAY)) == 19,
       "首日 19 檔：讀取器只驗上限、不判最低檔數（G3 交 C08／L11）")
    ok(not any("g3" in k.lower() for k in wl), "讀取器不輸出 G3 判定")


@test("B 驗證回退")
def b_hard_errors_each():
    """舊預期更正（依據）：核准改驗 approval_ref.file／sha256＋approved（D-4）；veto_status 以研究員為鍵（D-5）；
    theme_override dict 反轉為硬錯誤（D-6，原 TQP:714 把 list 當錯）；集中度改以最終標籤（D-7）。"""
    cases = [
        ("schema", lambda d: d.__setitem__("schema", "watchlist.v0"), "schema_invalid"),
        ("quarter 格式", lambda d: d.__setitem__("quarter", "2027Q5"), "quarter_invalid"),
        ("quarter 與日期不符", lambda d: d.__setitem__("quarter", "2027Q2"), "quarter_mismatch"),
        ("status preview", lambda d: d.__setitem__("status", "preview"), "status_preview"),
        ("status 其他", lambda d: d.__setitem__("status", "draft"), "status_invalid"),
        ("日期格式", lambda d: d.__setitem__("effective_to", "2027-02-30"), "date_invalid"),
        ("代碼為 int", lambda d: d["members"][0].update(stock_id=2000), "member_invalid"),
        ("代碼含空白", lambda d: d["members"][0].update(stock_id="2000 "), "member_invalid"),
        ("代碼過短", lambda d: d["members"][0].update(stock_id="200"), "member_invalid"),
        ("成員重複", lambda d: d["members"][1].update(stock_id="2000"), "frozen_invalid:duplicate"),
        ("成員空", lambda d: d.__setitem__("members", []), "members_invalid"),
        ("超過上限 21", lambda d: d["members"].append({"rank": 21, "stock_id": "2020", "theme": "TG", "subcat": "S2020",
                                                     "theme_final": "TG", "subcat_final": "S2020"}),
         "frozen_invalid:cap"),
        ("題材上限（最終標籤）", lambda d: d["members"][19].update(theme_final="TA"), "frozen_invalid:cap"),
        ("未分類成員（最終標籤）", lambda d: d["members"][19].update(theme_final="📌 其他"),
         "frozen_invalid:unclassified_member"),
        ("params 非法", lambda d: d["params"].update(top_n="20"), "frozen_invalid:params_invalid"),
        ("候補 swap 不符", lambda d: d.__setitem__("reserves", [_res("2100", "TA", "S2100", list(IDS))]),
         "frozen_invalid:swap_mismatch"),
        ("self_snapshot 結構", lambda d: d.__setitem__("self_snapshot", "7001"), "self_snapshot_invalid"),
        ("凍結當下重疊", lambda d: d.__setitem__("self_snapshot", ["2005"]), "self_overlap_at_freeze"),
        ("核准缺", lambda d: d.__setitem__("approval_ref", {}), "approval_missing"),
        ("核准 file 空白", lambda d: d["approval_ref"].update(file=" "), "approval_missing"),
        ("否決 pending", lambda d: d["veto_status"].update(Grace="pending"), "veto_pending:Grace"),
        ("否決狀態舊名 done", lambda d: d["veto_status"].update(Joe="done"), "veto_status_invalid"),
        ("vetoes 型別", lambda d: d.__setitem__("vetoes", {}), "vetoes_invalid"),
        ("theme_override 型別 dict（D-6 反轉）", lambda d: d.__setitem__("theme_override", {}), "theme_override_invalid"),
        ("universe_ref 缺 sha256", lambda d: d.__setitem__("universe_ref", {}), "universe_ref_invalid"),
        ("universe_ref 缺 file（R-2.1 P-2）", lambda d: d["universe_ref"].pop("file"), "universe_ref_invalid"),
        ("check_digest 缺鍵", lambda d: d["check_digest"].pop("manual_exclusions_sha256"), "check_digest_invalid"),
        ("changes 未知 type", lambda d: d.__setitem__("changes", [{"type": "swap", "date": "2027-01-05"}]), "changes_invalid"),
        ("transfer 缺 approved_by", lambda d: d.__setitem__("changes", [_tr(drop=("approved_by",))]), "changes_invalid"),
        ("transfer trigger 錯", lambda d: d.__setitem__("changes", [_tr(trigger="T4")]), "changes_invalid"),
        ("transfer 非成員", lambda d: d.__setitem__("changes", [_tr("8888")]), "changes_invalid"),
    ]
    for label, fn, code in cases:
        _expect_hard(f"b_hard[{label}]", fn, code)
    for k in QP.REQUIRED_FIELDS:
        d = _doc()
        del d[k]
        wl = _load(f"b_missing[{k}]", _write(d), None)
        ok(wl["fallback"] is True and f"missing_field" in _errs(wl) and k in _errs(wl), f"缺必要欄位 {k} → 硬錯誤")


@test("B 驗證回退")
def b_hard_beats_soft_and_dates():
    d = _doc(schema="bogus")
    wl = _load("b_hard_beats_soft", _write(d), None, self_ids={"2000"})
    ok(wl["fallback"] is True and wl["members"] == [] and wl["overlap"] is None, "硬錯誤優先於季中重疊（不做軟錯誤）")
    ok(wl["blocking"], "fallback 必有 blocking（不得視為可放行）")
    p = _write(_doc())
    wl_exp = _load("b_expired", p, None, today="2027-04-01")
    ok(wl_exp["fallback"] is True and "expired" in _errs(wl_exp), "過了 effective_to → 當季無效")
    wl_pre = _load("b_not_yet_effective", p, None, today="2026-12-31")
    ok(wl_pre["fallback"] is False and any("尚未生效" in w for w in wl_pre["warnings"]), "凍結日讀取：可讀但警告尚未生效")


@test("B 驗證回退")
def b_preview_filename_rejected_before_read():
    from pathlib import Path

    cur = Path(_write(_doc(), name="2027Q1.PrEvIeW.JsOn"))
    prev = _write(_prev_doc(), name="2026Q4.preview.json")
    valid = Path(_write(_doc(), name="2027Q1.json"))
    wl = _load("preview_name_both", cur, prev)
    ok(wl["fallback"] and wl["source"] == "none" and not wl["members"] and wl["blocking"],
       "兩季 preview 檔即使內容完全合法仍回空池並阻擋")
    for role in ("current", "previous"):
        ok("preview_filename" in " ".join(wl["errors"][role]), f"{role} 明列預覽檔名錯誤")
    wl = _load("preview_name_current", os.fsencode(cur), _write(_prev_doc()))
    ok(wl["fallback"] and wl["source"] == "previous" and _ids(wl["members"]) == PREV_IDS,
       "當季 bytes 路徑預覽檔只可回退合法上季")
    wl = _load("preview_name_valid", valid, prev)
    ok(not wl["fallback"] and wl["source"] == "current" and _ids(wl["members"]) == IDS,
       "正式 Path 檔照常讀取")
    wl = _load("preview_name_missing", Path(TMP) / "missing.preview.json", None)
    ok("preview_filename" in _errs(wl), "檔名檢查早於開檔")


@test("B 驗證回退")
def b_fallback_to_previous_only():
    prev = _write(_prev_doc())
    for label, cur in (("缺檔", os.path.join(TMP, "nope.json")),
                       ("損壞", _write(None, raw="{bad json")),
                       ("非物件", _write(None, raw="[1,2]")),
                       ("preview", _write(_doc(status="preview"))),
                       ("硬錯誤", _write(_doc(self_snapshot=["2000"])))):
        wl = _load(f"b_fallback[{label}]", cur, prev)
        ok(wl["fallback"] is True and wl["source"] == "previous" and wl["quarter"] == "2026Q4", f"{label} → 回退上季")
        ok(_ids(wl["members"]) == PREV_IDS and wl["blocking"] and wl["fallback_reasons"], f"{label}：上季成員、原因與 blocking")
    wl = _load("b_fallback_prev_overlap", _write(_doc(status="preview")), prev, self_ids={"3000"})
    ok(len(QP.active_members(wl, TODAY)) == 19 and wl["transfer_pending"] == ["3000"], "回退上季後仍做季中重疊軟檢查")


@test("B 驗證回退")
def b_both_invalid_empty_pool():
    cur = _write(_doc(status="preview"))
    for label, prev in (("上季缺", None),
                        ("上季同季", _write(_doc())),
                        ("上季雜湊錯", _write(dict(_prev_doc(), content_hash="sha256:" + "0" * 64))),
                        ("上季 stub", STUB_PATH),
                        ("上季 preview", _write(_prev_doc(status="preview")))):
        wl = _load(f"b_both_invalid[{label}]", cur, prev)
        ok(wl["fallback"] is True and wl["source"] == "none" and wl["members"] == [], f"{label} → 空池")
        ok(len(wl["fallback_reasons"]) == 2 and any("兩季皆無效" in w for w in wl["warnings"]), f"{label}：兩季原因與警告")
        ok(QP.active_members(wl, TODAY) == [], f"{label}：有效成員為空")
    wl = _load("b_both_invalid_quarter_order", cur, _write(_doc()))
    ok("quarter_not_previous" in _errs(wl), "上季須早於當季")


# =================================================================== R-2：J1A（B1-5、B1-10、B1-6、J1A-1～5）
@test("R-2 J1A")
def r2_j1a_approved_by_only_peter_or_jw():
    """J1A-1／D-1／D-2：transfer_to_self 核准人完全等於 Peter 或 JW；其他類型不擴及。"""
    for who in ("Peter", "JW"):
        _expect_pass(f"r2_approver_ok[{who}]", lambda d, w=who: d.__setitem__("changes", [_tr(approved_by=w)]))
    for bad in ("rule-X5", "peter", "Peter ", " JW", "", None, "Grace", "jw", "PETER", 1):
        _expect_hard(f"r2_approver_bad[{bad!r}]", lambda d, b=bad: d.__setitem__("changes", [_tr(approved_by=b)]),
                     "changes_invalid")
    # 未擴及其他異動類型（remove／veto／note／add 照舊）
    _expect_pass("r2_remove_rule_x5", _set("changes", [{"type": "remove", "trigger": "X5", "stock_id": "2001",
                                                        "date": "2027-01-05", "approved_by": "rule-X5"}]))
    _expect_pass("r2_veto_other_approver", _set("changes", [{"type": "veto", "stock_id": "2001", "date": "2027-01-05",
                                                             "approved_by": "Grace"}]))
    _expect_pass("r2_note_rule_x5", _set("changes", [{"type": "note", "stock_id": "2001", "date": "2027-01-05",
                                                      "approved_by": "rule-X5"}]))
    _expect_pass("r2_add_other_approver", _set("changes", [{"type": "add", "trigger": "J1A", "stock_id": "2100",
                                                            "date": "2027-01-05", "approved_by": "Grace"}]))
    _expect_hard("r2_type_restore", _set("changes", [_tr(type="restore")]), "changes_invalid")
    _expect_hard("r2_transfer_trigger_T4", _set("changes", [_tr(trigger="T4")]), "changes_invalid")
    ok(QP.TRANSFER_APPROVERS == ("Peter", "JW"), "核准人常數只有 Peter、JW")


@test("R-2 J1A")
def r2_transfer_note_evidence_replaced_by():
    """R-2 §4.2：note 必填字串（可空）；evidence 選填字串、不能代替 note；replaced_by 若有必須 null。"""
    _expect_hard("r2_note_missing", _set("changes", [_tr(drop=("note",))]), "changes_invalid")
    _expect_pass("r2_note_empty", _set("changes", [_tr(note="")]))
    _expect_pass("r2_note_text", _set("changes", [_tr(note="季中自選重疊")]))
    _expect_hard("r2_note_not_str", _set("changes", [_tr(note=123)]), "changes_invalid")
    _expect_hard("r2_note_null", _set("changes", [_tr(note=None)]), "changes_invalid")
    _expect_hard("r2_evidence_without_note", _set("changes", [_tr(drop=("note",), evidence="截圖")]), "changes_invalid")
    _expect_pass("r2_evidence_str", _set("changes", [_tr(evidence="")]))
    _expect_hard("r2_evidence_int", _set("changes", [_tr(evidence=123)]), "changes_invalid")
    _expect_hard("r2_replaced_by_value", _set("changes", [_tr(replaced_by="2100")]), "changes_invalid")
    _expect_hard("r2_replaced_by_empty_str", _set("changes", [_tr(replaced_by="")]), "changes_invalid")
    _expect_pass("r2_replaced_by_null", _set("changes", [_tr(replaced_by=None)]))
    _expect_pass("r2_replaced_by_absent", _set("changes", [_tr()]))
    _expect_pass("r2_full_d1_example", _set("changes", [_tr(note="", evidence="", replaced_by=None)]))
    ok(QP.TRANSFER_REQUIRED == ("type", "trigger", "stock_id", "date", "approved_by", "note"), "六鍵常數")


@test("R-2 J1A")
def r2_transfer_date_closed_interval():
    """B1-6：effective_from ≤ date ≤ effective_to（兩端含）；區間外與非曆日＝changes_invalid。"""
    for dt in ("2027-01-04", "2027-03-31", "2027-02-15"):
        _expect_pass(f"r2_date_ok[{dt}]", _set("changes", [_tr(date=dt)]), today="2027-03-31")
    for dt in ("2027-01-03", "2027-04-01", "2026-12-31", "2027-02-30", "2027/02/01", None):
        _expect_hard(f"r2_date_bad[{dt}]", _set("changes", [_tr(date=dt)]), "changes_invalid")
    # 上季檔以上季自身區間驗
    prev_ok = _prev_doc(changes=[_tr("3001", "2026-10-01")])
    wl = _load("r2_prev_own_range_ok", _write(_doc(status="preview")), _write(prev_ok))
    ok(wl["source"] == "previous" and "3001" not in _ids(QP.active_members(wl, TODAY)), "上季檔：上季區間內轉出有效")
    prev_bad = _prev_doc(changes=[_tr("3001", "2027-01-05")])
    wl = _load("r2_prev_own_range_bad", _write(_doc(status="preview")), _write(prev_bad))
    ok(wl["source"] == "none" and "changes_invalid" in _errs(wl), "上季檔：日期在上季區間外 → 上季無效")
    # remove 不受區間規則影響（不擴及）
    _expect_pass("r2_remove_any_date", _set("changes", [{"type": "remove", "trigger": "T4", "stock_id": "2001",
                                                         "date": "2027-04-15", "approved_by": "Peter"}]))


@test("R-2 J1A")
def r2_transfer_future_date_warns_and_pending():
    """B1-6：date > today 不套用並警告；當日若重疊仍判 transfer_pending 進 blocking；到期才套用。"""
    d = _doc()
    d["changes"] = [_tr("2003", "2027-02-11")]
    p = _write(d)
    wl = _load("r2_future_no_overlap", p, None, today="2027-02-10", self_ids=set())
    ok(wl["fallback"] is False and len(QP.active_members(wl, "2027-02-10")) == 20, "未到期：不套用、20 檔、不判錯")
    ok(any("2003" in w and "尚未套用" in w for w in wl["warnings"]), "未到期轉出須警告")
    ok(wl["transfers"] == [] and wl["blocking"] == [], "未到期不列已記錄、無阻擋")
    wl2 = _load("r2_future_with_overlap", p, None, today="2027-02-10", self_ids={"2003"})
    ok(wl2["transfer_pending"] == ["2003"] and any(b.startswith("transfer_pending") for b in wl2["blocking"]),
       "未到期但當日重疊 → transfer_pending＋blocking")
    wl3 = _load("r2_future_due", p, None, today="2027-02-11", self_ids=set())
    act = _ids(QP.active_members(wl3, "2027-02-11"))
    ok(len(act) == 19 and "2003" not in act and wl3["transfers"][0]["source"] == "changes", "到期當日套用：19 檔")


@test("R-2 J1A")
def r2_no_backfill_no_double_no_restore():
    """J1A-3～5：20 檔轉出 1 檔剩 19、候補不上、不雙計、取消自選不恢復。"""
    d = _doc(reserves=[_res("2100", "TG", "S2100", list(IDS))])
    d["changes"] = [_tr("2007", "2027-01-04", replaced_by=None)]
    p = _write(d)
    wl = _load("r2_no_backfill", p, None, today="2027-01-10", self_ids=set(),
               transfers=[{"stock_id": "2007", "date": "2027-01-04", "approved_by": "JW"}])
    act = _ids(QP.active_members(wl, "2027-01-10"))
    ok(wl["fallback"] is False and len(act) == 19 and "2100" not in act and "2007" not in act, "19 檔、候補不上、不整池 fallback")
    ok(len(wl["members"]) == 20, "凍結成員原樣 20 檔")
    ok([t["source"] for t in wl["transfers"] if t["stock_id"] == "2007"] == ["changes"], "同股雙來源只一筆，changes 優先")
    wl_new = _load("r2_no_restore_fresh", p, None, today="2027-02-01", mod=_fresh_module("r2_restore"), self_ids=set())
    ok("2007" not in _ids(QP.active_members(wl_new, "2027-02-01")), "新實例、self_ids 已不含該股：仍排除（不恢復）")


@test("R-2 J1A")
def r2_caller_transfers_approver_and_range():
    """J-2（Peter 知悉）：呼叫端 transfers 必帶 approved_by∈{Peter,JW}，缺或不符 ValueError；區間外警告忽略。"""
    p = _write(_doc())
    for bad in (None, "rule-X5", "peter", "Peter ", "", "Grace"):
        t = {"stock_id": "2001", "date": "2027-01-04"}
        if bad is not None:
            t["approved_by"] = bad
        raises(ValueError, lambda tt=t: QP.load_watchlist(p, None, TODAY, transfers=[tt]),
               f"transfers approved_by={bad!r} 須 ValueError")
    wl = _load("r2_caller_jw", p, None, transfers=[{"stock_id": "2001", "date": "2027-01-04", "approved_by": "JW"}])
    ok("2001" not in _ids(QP.active_members(wl, TODAY)) and wl["transfers"][0]["source"] == "caller", "JW 核准的 transfers 生效")
    wl2 = _load("r2_caller_out_of_range", p, None, today="2027-01-10", transfers=[
        {"stock_id": "2002", "date": "2026-12-31", "approved_by": "Peter"},
        {"stock_id": "2003", "date": "2027-04-01", "approved_by": "Peter"}])
    ok(len(QP.active_members(wl2, "2027-01-10")) == 20 and wl2["fallback"] is False, "區間外 transfers 不生效、不拋錯")
    ok(sum("不在有效區間" in w for w in wl2["warnings"]) == 2, "區間外 transfers 各記一則警告")
    wl3 = _load("r2_caller_future_overlap", p, None, self_ids={"2005"}, transfers=[
        {"stock_id": "2005", "date": "2027-01-05", "approved_by": "Peter"}])
    ok(wl3["transfer_pending"] == ["2005"], "呼叫端未到期轉出＋當日重疊 → 仍 transfer_pending")


@test("R-2 J1A")
def r2_add_keeps_members_and_warns():
    """J1A-2／B1-10：add 合法、不改本季成員、加警告、不判錯（含 trigger=J1A；P-6 不採納）。"""
    chg = [{"type": "add", "trigger": "J1A", "stock_id": "2100", "date": "2027-01-04", "approved_by": "Peter"},
           {"type": "add", "trigger": "X5", "stock_id": "2101", "date": "2027-01-04", "approved_by": "rule-X5"}]
    wl = _expect_pass("r2_add_ok", _set("changes", chg))
    act = _ids(QP.active_members(wl, TODAY))
    ok(len(act) == 20 and "2100" not in act and "2101" not in act, "add 不改成員（不遞補）")
    ok(sum("add 不改本季成員" in w for w in wl["warnings"]) == 2, "每筆 add 各一則警告，不得靜默失效")
    ok(wl["errors"]["current"] == [] and wl["blocking"] == [], "add 不判錯、無阻擋")


@test("R-2 J1A")
def r2_duplicate_transfer_same_stock_not_error():
    """P-7 不採納：同股兩筆 transfer_to_self 不判錯，只排除一次（依陣列序取第一筆 date ≤ today）。"""
    wl = _expect_pass("r2_dup_transfer", _set("changes", [_tr("2004", "2027-01-05"), _tr("2004", "2027-01-04")]),
                      today="2027-01-06")
    act = _ids(QP.active_members(wl, "2027-01-06"))
    ok(len(act) == 19 and "2004" not in act, "只排除一次：19 檔")
    rec = [t for t in wl["transfers"] if t["stock_id"] == "2004"]
    ok(len(rec) == 1 and rec[0]["date"] == "2027-01-05", "不雙計：取陣列中第一筆 date ≤ today")


# =================================================================== R-2：D-4／D-5／D-6／D-7／D-8
@test("R-2 欄位")
def r2_approval_and_ref_hash_format_d4():
    """D-4：approval_ref={file, sha256}；approved.rules_by／rules_at；五處 sha256: 格式；舊鍵不接受。"""
    wl = _expect_pass("r2_d4_ok", lambda d: None)
    ok("未於讀取器重算" in wl["meta"]["ref_note"], "meta 標示 ref 內容未於讀取器重算")
    ok(not os.path.exists(os.path.join(ROOT, "watchlist", "approval_2027Q1.json")),
       "前置：approval_ref.file 指向的檔不存在，讀取仍通過 → 讀取器不開外部檔")
    _expect_pass("r2_d4_extra_key", lambda d: d["approval_ref"].update(ticket="APR-1"))
    _expect_pass("r2_d4_universe_extra_key", lambda d: d["universe_ref"].update(source="L8"))
    hexonly = "f" * 64
    hard = [
        ("sha256 空字串", lambda d: d["approval_ref"].update(sha256=""), "approval_missing"),
        ("sha256 缺", lambda d: d["approval_ref"].pop("sha256"), "approval_missing"),
        ("file 空字串", lambda d: d["approval_ref"].update(file=""), "approval_missing"),
        ("file 缺", lambda d: d["approval_ref"].pop("file"), "approval_missing"),
        ("file 非字串", lambda d: d["approval_ref"].update(file=123), "approval_missing"),
        ("approval_ref 非物件", _set("approval_ref", "watchlist/approval.json"), "approval_missing"),
        ("只有舊鍵", _set("approval_ref", {"approved_by": "Peter", "approved_at": "2026-12-30T21:00:00+08:00"}),
         "approval_missing"),
        ("sha256 純 hex", lambda d: d["approval_ref"].update(sha256=hexonly), "approval_ref_hash_format"),
        ("sha256 大寫", lambda d: d["approval_ref"].update(sha256="sha256:" + "F" * 64), "approval_ref_hash_format"),
        ("sha256 63 位", lambda d: d["approval_ref"].update(sha256="sha256:" + "f" * 63), "approval_ref_hash_format"),
        ("sha256 65 位", lambda d: d["approval_ref"].update(sha256="sha256:" + "f" * 65), "approval_ref_hash_format"),
        ("sha256 他前綴", lambda d: d["approval_ref"].update(sha256="sha512:" + hexonly), "approval_ref_hash_format"),
        ("缺 approved", lambda d: d.pop("approved"), "approval_missing"),
        ("approved 非物件", _set("approved", "Peter"), "approval_missing"),
        ("rules_by 空", lambda d: d["approved"].update(rules_by=""), "approval_missing"),
        ("rules_by 空白", lambda d: d["approved"].update(rules_by="  "), "approval_missing"),
        ("rules_at 缺", lambda d: d["approved"].pop("rules_at"), "approval_missing"),
        ("approved 舊鍵", _set("approved", {"approved_by": "Peter", "approved_at": "t"}), "approval_missing"),
        ("universe_ref 純 hex", lambda d: d["universe_ref"].update(sha256=hexonly), "universe_ref_invalid"),
        ("universe_ref.file 空字串（R-2.1 P-2）", lambda d: d["universe_ref"].update(file=""), "universe_ref_invalid"),
        ("universe_ref.file 空白（R-2.1 P-2）", lambda d: d["universe_ref"].update(file="  "), "universe_ref_invalid"),
        ("universe_ref.file None（R-2.1 P-2）", lambda d: d["universe_ref"].update(file=None), "universe_ref_invalid"),
        ("universe_ref.file 非字串 123（R-2.1 P-2）", lambda d: d["universe_ref"].update(file=123), "universe_ref_invalid"),
        ("universe_ref.file 非字串 list（R-2.1 P-2）", lambda d: d["universe_ref"].update(file=["a"]), "universe_ref_invalid"),
        ("universe_ref 只有 file（R-2.1 P-2）", _set("universe_ref", {"file": "watchlist/2027Q1.universe.json"}),
         "universe_ref_invalid"),
        ("universe_ref 大寫", lambda d: d["universe_ref"].update(sha256="sha256:" + "A" * 64), "universe_ref_invalid"),
        ("universe_ref 空", lambda d: d["universe_ref"].update(sha256=""), "universe_ref_invalid"),
        ("universe_ref 非物件", _set("universe_ref", H("a")), "universe_ref_invalid"),
        ("check_digest status 純 hex", lambda d: d["check_digest"].update(status_snapshot_sha256=hexonly),
         "check_digest_invalid"),
        ("check_digest manual 大寫", lambda d: d["check_digest"].update(manual_exclusions_sha256="sha256:" + "C" * 64),
         "check_digest_invalid"),
        ("check_digest 空", lambda d: d["check_digest"].update(status_snapshot_sha256=""), "check_digest_invalid"),
    ]
    for label, fn, code in hard:
        _expect_hard(f"r2_d4[{label}]", fn, code)
    d = _doc()
    d2 = copy.deepcopy(d)
    d2["approved"]["rules_by"] = "JW"
    ok(_ihash(d2) == d["content_hash"] == QP.canonical_content_hash(d2), "approved 不入雜湊（R-5 另案，未擴大）")


@test("R-2 欄位")
def r2_veto_status_four_researchers_d5():
    _expect_pass("r2_d5_all_declined", lambda d: None)
    _expect_pass("r2_d5_mixed", _set("veto_status", {"Tim": "vetoed", "Grace": "declined", "Joe": "vetoed",
                                                     "Eric": "declined"}))
    hard = [
        ("缺 Eric", lambda d: d["veto_status"].pop("Eric"), "veto_status_invalid"),
        ("多一個代碼鍵", lambda d: d["veto_status"].update({"5999": "declined"}), "veto_status_invalid"),
        ("空 {}（反轉 TQP:347）", _set("veto_status", {}), "veto_status_invalid"),
        ("小寫鍵 tim", _set("veto_status", {"tim": "declined", "Grace": "declined", "Joe": "declined",
                                           "Eric": "declined"}), "veto_status_invalid"),
        ("舊格式以股票為鍵", _set("veto_status", {"5999": "declined"}), "veto_status_invalid"),
        ("值 done", lambda d: d["veto_status"].update(Tim="done"), "veto_status_invalid"),
        ("值 null", lambda d: d["veto_status"].update(Tim=None), "veto_status_invalid"),
        ("非物件", _set("veto_status", ["Tim"]), "veto_status_invalid"),
        ("Grace pending", lambda d: d["veto_status"].update(Grace="pending"), "veto_pending:Grace"),
        ("兩位 pending", lambda d: d["veto_status"].update(Tim="pending", Joe="pending"), "veto_pending:Tim,Joe"),
    ]
    for label, fn, code in hard:
        _expect_hard(f"r2_d5[{label}]", fn, code)
    ok(QP.VETO_RESEARCHERS == ("Tim", "Grace", "Joe", "Eric"), "研究員鍵常數")


@test("R-2 欄位")
def r2_theme_override_list_d6():
    el = {"stock_id": "2000", "theme": "TA", "subcat": "S2000", "by": "Grace", "at": "2026-12-30T20:00:00+08:00",
          "reason": "改判"}
    _expect_pass("r2_d6_empty_list", _set("theme_override", []))
    _expect_pass("r2_d6_one_element", _set("theme_override", [el]))
    _expect_pass("r2_d6_two_elements", _set("theme_override", [el, dict(el, stock_id="2001", subcat="S2001")]))
    bad_el = dict(el)
    del bad_el["reason"]
    hard = [
        ("dict（TQP:714 反轉）", _set("theme_override", {}), "theme_override_invalid"),
        ("非空 dict", _set("theme_override", {"2000": "TA"}), "theme_override_invalid"),
        ("字串", _set("theme_override", "TA"), "theme_override_invalid"),
        ("null", _set("theme_override", None), "theme_override_invalid"),
        ("元素缺 reason", _set("theme_override", [bad_el]), "theme_override_invalid"),
        ("元素非物件", _set("theme_override", ["2000"]), "theme_override_invalid"),
        ("第二個元素缺鍵", _set("theme_override", [el, {"stock_id": "2001"}]), "theme_override_invalid"),
    ]
    for label, fn, code in hard:
        _expect_hard(f"r2_d6[{label}]", fn, code)


@test("R-2 欄位")
def r2_concentration_uses_final_labels_d7():
    """Q-8／D-7（Grace 待知悉）：成員與候補一律以 theme_final／subcat_final 驗；params 鍵只准最終標籤。"""
    # 6 檔最終題材相同、原始標籤分散 → cap
    _expect_hard("r2_d7_final_concentrated", lambda d: d["members"][19].update(theme_final="TA"), "frozen_invalid:cap")
    # 原始集中、最終分散 → 通過；並證明若以原始標籤驗會違規（兩組標籤確有差別）
    wl = _expect_pass("r2_d7_raw_concentrated", lambda d: d["members"][19].update(theme="TA"))
    d = _doc()
    d["members"][19]["theme"] = "TA"
    ok(any(v["code"] == "cap" for v in CN.validate_frozen(d["members"], [], d["params"])),
       "對照：以 L3 預設原始標籤驗會判 cap（證明 L4 已改傳最終標籤）")
    ok(wl["params"] == {"top_n": 20, "theme_cap": 5, "subcat_cap": 2}, "凍結檔 params 本體未被注入 theme_key（只用副本）")
    _expect_hard("r2_d7_subcat_final", lambda d: [m.update(subcat_final="SX") for m in d["members"][:3]],
                 "frozen_invalid:cap")
    _expect_pass("r2_d7_subcat_raw", lambda d: [m.update(subcat="SX") for m in d["members"][:3]])
    _expect_hard("r2_d7_params_theme_key_raw", lambda d: d["params"].update(theme_key="theme"), "params_invalid")
    _expect_hard("r2_d7_params_subcat_key_raw", lambda d: d["params"].update(subcat_key="subcat"), "params_invalid")
    _expect_hard("r2_d7_params_theme_key_other", lambda d: d["params"].update(theme_key="grace_tag"), "params_invalid")
    _expect_pass("r2_d7_params_keys_final", lambda d: d["params"].update(theme_key="theme_final",
                                                                       subcat_key="subcat_final"))
    _expect_hard("r2_d7_member_missing_final", lambda d: d["members"][5].pop("theme_final"),
                 "frozen_invalid:unclassified_member")
    _expect_hard("r2_d7_member_subcat_final_other", lambda d: d["members"][5].update(subcat_final="📌 其他"),
                 "frozen_invalid:unclassified_member")
    _expect_pass("r2_d7_member_raw_other_ok", lambda d: d["members"][5].update(theme="📌 其他"))
    _expect_hard("r2_d7_reserve_missing_final", _set("reserves", [_res("2100", "TG", "S2100", list(IDS),
                                                                       drop=("theme_final",))]),
                 "frozen_invalid:unclassified_reserve")
    _expect_hard("r2_d7_reserve_final_other", _set("reserves", [_res("2100", "📌 其他", "S2100", list(IDS))]),
                 "frozen_invalid:unclassified_reserve")
    _expect_hard("r2_d7_reserve_missing_swap", _set("reserves", [_res("2100", "TG", "S2100", [], drop=("swap_ok_for",))]),
                 "frozen_invalid:swap_missing")
    _expect_hard("r2_d7_reserve_swap_not_list", _set("reserves", [_res("2100", "TG", "S2100", "2000")]),
                 "reserve_invalid")
    _expect_pass("r2_d7_reserve_raw_differs", _set("reserves", [_res("2100", "TG", "S2100", list(IDS),
                                                                     raw_theme="TA")]))
    _expect_hard("r2_d7_reserve_final_TA", _set("reserves", [_res("2100", "TA", "S2100", list(IDS), raw_theme="TG")]),
                 "frozen_invalid:swap_mismatch")


@test("R-2 欄位")
def r2_required_fields_and_synthetic_d8():
    ok("approved" not in QP.REQUIRED_FIELDS and "approved" not in QP.HASH_FIELDS, "approved 不列 18 鍵、不入雜湊")
    ok("benchmark_freeze" not in QP.REQUIRED_FIELDS and "benchmark_freeze" not in QP.HASH_FIELDS,
       "benchmark_freeze 非必要、不入雜湊（R-5 另案）")
    _expect_hard("r2_d8_no_approved", lambda d: d.pop("approved"), "approval_missing")
    _expect_pass("r2_d8_no_benchmark_freeze", lambda d: d.pop("benchmark_freeze"))
    _expect_hard("r2_d8_synthetic_true", _set("synthetic", True), "synthetic_stub")
    for k in ("schema", "content_hash"):
        d = _doc()
        del d[k]
        ok(any(e.startswith("missing_field") and k in e for e in QP.validate_doc(d, TODAY)), f"刪 {k} → missing_field")


@test("R-2 欄位")
def r2_known_answer_new_format():
    """新格式（R-2 §4）的規範化已知答案：手寫規範字串由 hashlib 直接計算，不經受測函式。"""
    doc = {"members": [{"stock_id": "1101", "theme": "測", "theme_final": "測"}], "params": {"top_n": 1},
           "preregistration": {}, "base_date": "2026-12-31", "reserves": [],
           "theme_override": [{"stock_id": "1101", "theme": "測", "subcat": "子", "by": "Grace", "at": "t", "reason": "r"}],
           "self_snapshot": [], "veto_status": dict(VETO_OK), "vetoes": [],
           "approval_ref": {"file": "f.json", "sha256": H("1")},
           "universe_ref": {"file": "u.json", "sha256": H("2")},
           "check_digest": {"status_snapshot_sha256": H("3"), "manual_exclusions_sha256": H("4")},
           "quarter": "2027Q1", "status": "frozen", "effective_from": "2027-01-04", "effective_to": "2027-03-31",
           "approved": {"rules_by": "Peter", "rules_at": "t"}, "benchmark_freeze": {"^TWII": 1.0},
           "content_hash": "x", "changes": [1], "warnings": ["w"], "schema": "watchlist.v1"}
    literal = ('{"approval_ref":{"file":"f.json","sha256":"sha256:' + "1" * 64 + '"},'
               '"base_date":"2026-12-31",'
               '"check_digest":{"manual_exclusions_sha256":"sha256:' + "4" * 64
               + '","status_snapshot_sha256":"sha256:' + "3" * 64 + '"},'
               '"effective_from":"2027-01-04","effective_to":"2027-03-31",'
               '"members":[{"stock_id":"1101","theme":"測","theme_final":"測"}],'
               '"params":{"top_n":1},"preregistration":{},"quarter":"2027Q1","reserves":[],"self_snapshot":[],'
               '"status":"frozen",'
               '"theme_override":[{"at":"t","by":"Grace","reason":"r","stock_id":"1101","subcat":"子","theme":"測"}],'
               '"universe_ref":{"file":"u.json","sha256":"sha256:' + "2" * 64 + '"},'
               '"veto_status":{"Eric":"declined","Grace":"declined","Joe":"declined","Tim":"declined"},"vetoes":[]}')
    exp = "sha256:" + hashlib.sha256(literal.encode("utf-8")).hexdigest()
    ok(QP.canonical_content_hash(doc) == exp, "新格式：受測函式＝手寫規範字串雜湊（approved／benchmark_freeze 不入）")
    ok(_ihash(doc) == exp, "新格式：獨立實作＝手寫規範字串雜湊")


# =================================================================== R-2：D-10／D-11／D-12（只修程式）
@test("R-2 卡片事件狀態")
def r2_card_fields_none_not_zero_d10():
    m = {"stock_id": "2000", "rank": 1, "freeze_price": 100.0, "freeze_date": "2026-12-31"}
    card = {"stock_id": "2000", "close": 110.0}
    f = QP.quarter_card_fields(m, card, None, 21000.0)
    ok(f["q_return_since_freeze"] == 10.0 and f["q_excess_vs_twii"] is None and f["missing"] == ["q_excess_vs_twii"],
       "缺指數基期：季報酬照算、超額為 None")
    f = QP.quarter_card_fields(m, dict(card, close="無資料"), 20000.0, 21000.0)
    ok(f["q_return_since_freeze"] is None and f["q_excess_vs_twii"] is None
       and f["missing"] == ["q_return_since_freeze", "q_excess_vs_twii"], "現價「無資料」→ 兩者 None，不以 0 冒充")
    for label, mm, cc, tf, tn in (("缺 freeze_price", {"stock_id": "2000"}, card, 20000.0, 21000.0),
                                  ("freeze_price=0", dict(m, freeze_price=0), card, 20000.0, 21000.0),
                                  ("freeze_price=bool", dict(m, freeze_price=True), card, 20000.0, 21000.0),
                                  ("freeze_price 字串", dict(m, freeze_price="100"), card, 20000.0, 21000.0),
                                  ("card 缺 close", m, {"stock_id": "2000"}, 20000.0, 21000.0),
                                  ("card 非物件", m, None, 20000.0, 21000.0)):
        f = QP.quarter_card_fields(mm, cc, tf, tn)
        ok(f["q_return_since_freeze"] is None and f["q_excess_vs_twii"] is None, f"{label} → None")
    for label, tf, tn in (("指數基期 0", 0, 21000.0), ("指數基期 bool", True, 21000.0), ("指數現值 None", 20000.0, None)):
        f = QP.quarter_card_fields(m, card, tf, tn)
        ok(f["q_excess_vs_twii"] is None and f["q_return_since_freeze"] == 10.0, f"{label} → 超額 None")
    ok(QP.twii_freeze_of({"^TWII": 20000.0, "0050": 150.0}) == 20000.0, "指數基期取 benchmark_freeze['^TWII']")
    for bad in (None, {}, {"0050": 150.0}, {"^TWII": 0}, {"^TWII": True}, {"^TWII": "20000"}, {"^TWII": -1.0}, [1]):
        ok(QP.twii_freeze_of(bad) is None, f"twii_freeze_of({bad!r}) → None")
    wl = _load("r2_d10_benchmark", _write(_doc()), None)
    ok(wl["benchmark_freeze"] == {"^TWII": 20000.0, "0050": 150.0} and QP.twii_freeze_of(wl["benchmark_freeze"]) == 20000.0,
       "load_watchlist 帶出 benchmark_freeze 複本")
    d = _doc()
    del d["benchmark_freeze"]
    wl3 = _load("r2_d10_benchmark_missing", _write(d), None)
    ok(wl3["benchmark_freeze"] is None and QP.twii_freeze_of(wl3["benchmark_freeze"]) is None,
       "缺 benchmark_freeze → None（超額不得以 0 冒充）")
    f = QP.quarter_card_fields(wl3["members"][0], card, QP.twii_freeze_of(wl3["benchmark_freeze"]), 21000.0)
    ok(f["q_excess_vs_twii"] is None, "串接：缺指數基期 → 超額 None")


@test("R-2 卡片事件狀態")
def r2_events_v1_document_and_window_d11():
    ev = {"id": "E9", "title": "合成股東會", "date": "2027-01-13", "confirmed": True, "window": {"pre": 0, "post": 0},
          "scope": {"pools": ["*"], "themes": [], "stock_ids": []}, "effect": "warn_only"}
    card = {"stock_id": "2000", "theme": "TA"}
    doc = {"schema": "events.v1", "events": [ev]}
    ok(len(QP.event_flags_for(card, "p", doc, "2027-01-13", set())) == 1, "events.v1 文件格式可讀；window{0,0} 只標當日")
    ok(QP.event_flags_for(card, "p", doc, "2027-01-12", set()) == [], "window pre=0：前一日不標")
    ok(QP.event_flags_for(card, "p", doc, "2027-01-14", set()) == [], "window post=0：後一日不標")
    r = QP.event_flags_report(card, "p", {"schema": "events.v0", "events": [ev]}, "2027-01-13", set())
    ok(r["flags"] == [] and any("events.v1" in w for w in r["warnings"]), "schema 非 events.v1 → 不採用並警告")
    ev2 = dict(ev, window={"pre": 1, "post": 1}, scope={"themes": ["TA"]})
    ok([f["phase"] for f in QP.event_flags_for(card, None, [ev2], "2027-01-12", set())] == ["pre"],
       "window 覆寫預設；themes 以卡片 theme（無 theme_final 時）比對")
    ok(QP.event_flags_for(card, None, [ev2], "2027-01-11", set()) == [], "window pre=1：前 2 日不標")
    ev3 = dict(ev, scope={"pools": [], "themes": [], "stock_ids": [2000]})
    r3 = QP.event_flags_report(card, "p", [ev3], "2027-01-13", set())
    ok(r3["flags"] == [] and any("scope" in w for w in r3["warnings"]), "scope 清單元素非字串 → 略過並警告")
    ev4 = dict(ev, date=None, date_window={"from": "2027-02-10", "to": "2027-02-01"})
    r4 = QP.event_flags_report(card, "p", [ev4], "2027-02-05", set())
    ok(r4["flags"] == [] and len(r4["warnings"]) == 1, "date_window from > to → 略過並警告")
    raises(ValueError, lambda: QP.event_flags_for(card, "p", [ev], "2027/01/13", set()), "today 格式錯拒絕")


@test("R-2 卡片事件狀態")
def r2_status_v1_market_source_priority_d12():
    """D-12 測例逐條（R-2 §5）。"""
    s = _snap()
    ok(QP.status_codes_for(s, "2412", "twse") == frozenset(), "twse 全 ok 無排除碼 → frozenset（已查核）")
    ok(QP.status_codes_for(s, "2303", "twse") == frozenset({"attention"}), "全 ok 僅 attention → 已查核，attention 不排除")
    ok(QP.status_codes_for(s, "2317", "twse") == frozenset({"attention", "full_delivery"}), "同股多碼彙整")
    u = _snap(twse_change_trading="unverified")
    ok(QP.status_codes_for(u, "2330", "twse") == frozenset({"disposition"}), "一來源 unverified、命中來自 twse_punish → 仍算命中")
    ok(QP.status_codes_for(u, "2412", "twse") is None, "同上但該股無 items → None（未查核）")
    ok(QP.status_codes_for(u, "2303", "twse") is None, "來源 unverified 且只有 attention → None（attention 不證明已查核）")
    e = _snap(twse_punish="error")
    ok(QP.status_codes_for(e, "2412", "twse") is None, "twse_punish=error → 無命中者 None")
    ok(QP.status_codes_for(e, "2330", "twse") == frozenset({"disposition"}), "命中來源為 error → 仍算命中")
    t = _snap(tpex_disposal="error")
    ok(QP.status_codes_for(t, "2412", "twse") == frozenset(), "tpex 來源 error 查 twse 股 → 不受影響")
    ok(QP.status_codes_for(t, "9999", "tpex") is None, "tpex 來源 error 查 tpex 無命中股 → None")
    ok(QP.status_codes_for(t, "6488", "tpex") == frozenset({"altered_trading"}), "tpex 來源 error 但有命中 → 命中")
    for mk in (None, "emerging", "otc", "", 1):
        ok(QP.status_codes_for(s, "2330", mk) is None, f"market={mk!r}（不明／興櫃）→ None")
    miss = _snap()
    del miss["sources"]["twse_change_trading"]
    ok(QP.status_codes_for(miss, "2412", "twse") is None, "來源缺鍵 → None")
    for v in ("OK", "pending", None, 1):
        ok(QP.status_codes_for(_snap(twse_punish=v), "2412", "twse") is None, f"來源值 {v!r} 不明 → None")
    # 結構錯：整份 None（先於命中判斷）
    bads = {"items 為 dict": dict(s, items={"2330": ["disposition"]}),
            "item 缺 code": dict(s, items=s["items"] + [{"stock_id": "2412"}]),
            "item 缺 stock_id": dict(s, items=s["items"] + [{"code": "attention"}]),
            "item code 不明": dict(s, items=s["items"] + [_item("2412", "suspended")]),
            "item 非物件": dict(s, items=s["items"] + ["2330"]),
            "item stock_id 非字串": dict(s, items=s["items"] + [dict(_item("2412", "attention"), stock_id=2412)]),
            "schema 錯": dict(s, schema="status.v2"),
            "sources 非物件": dict(s, sources=["twse_punish"]),
            "items 缺": {k: v for k, v in s.items() if k != "items"}}
    for label, snap in bads.items():
        ok(QP.status_codes_for(snap, "2330", "twse") is None, f"{label} → 整份 None（含已知命中股 2330）")
        ok(QP.status_codes_for(snap, "2412", "twse") is None, f"{label} → 整份 None（無命中股）")
    ok(QP.status_codes_for("status.v1", "2330", "twse") is None, "快照非物件 → None")
    # X2b 介面串接（L3 classify_exclusion 未改）
    df = _df()
    r_u = QP.t4_watch("2412", df, status_codes=QP.status_codes_for(u, "2412", "twse"), manual_codes=frozenset(), **_T4_KW)
    ok(r_u["status"] == "unverified" and "X2b" in r_u["unverified"], "未查核 → t4_watch unverified（X2b）")
    r_h = QP.t4_watch("2330", df, status_codes=QP.status_codes_for(u, "2330", "twse"), manual_codes=frozenset(), **_T4_KW)
    ok(r_h["status"] == "risk" and r_h["flags"] == ["X2b"], "命中 → risk X2b")
    r_a = QP.t4_watch("2303", df, status_codes=QP.status_codes_for(s, "2303", "twse"), manual_codes=frozenset(), **_T4_KW)
    ok(r_a["status"] == "clear" and r_a["flags"] == [], "已查核僅 attention → clear（attention 不排除）")


# =================================================================== R-3：stub、清理、受保護檔
@test("R-3 同步")
def r3_stub_new_format():
    stub = json.load(open(STUB_PATH, encoding="utf-8"))
    ok(stub["synthetic"] is True and "永不作為正式輸入" in stub["notice"], "stub 維持 synthetic=true 與聲明")
    ok(re.match(r"^sha256:[0-9a-f]{64}$", stub["content_hash"]) and stub["content_hash"] != H("0"),
       "stub content_hash 為合法格式且非佔位值")
    ok(stub["content_hash"] == _ihash(stub), "stub content_hash＝獨立重算（非寫死）")
    ok(set(stub["approval_ref"]) == {"file", "sha256"} and re.match(r"^sha256:[0-9a-f]{64}$", stub["approval_ref"]["sha256"]),
       "stub approval_ref＝{file, sha256}")
    ok(_nonempty(stub["approved"].get("rules_by")) and _nonempty(stub["approved"].get("rules_at")), "stub 有 approved")
    ok(set(stub["veto_status"]) == {"Tim", "Grace", "Joe", "Eric"}, "stub veto_status 以研究員為鍵")
    ok(isinstance(stub["theme_override"], list) and all(
        set(QP.THEME_OVERRIDE_KEYS) <= set(e) for e in stub["theme_override"]), "stub theme_override 為合法 list")
    ok(all({"theme_final", "subcat_final", "freeze_price", "freeze_date"} <= set(m) and "base_close" not in m
           for m in stub["members"]), "stub members 有最終標籤與 freeze_price，無 base_close")
    ok(all({"theme_final", "subcat_final", "swap_ok_for"} <= set(r) for r in stub["reserves"]), "stub reserves 有最終標籤與 swap_ok_for")
    ok(QP.twii_freeze_of(stub.get("benchmark_freeze")) == 20000.0, "stub benchmark_freeze['^TWII']")
    ok(any(v["code"] == "cap" for v in CN.validate_frozen(stub["members"], stub["reserves"], stub["params"])),
       "stub 以原始標籤驗會超限（990020 覆寫範例）")
    s2 = copy.deepcopy(stub)
    del s2["synthetic"]
    ok(QP.validate_doc(s2, TODAY) == [], f"stub 去 synthetic 後全部規則通過，實得 {QP.validate_doc(s2, TODAY)[:3]}")
    ok(QP.validate_doc(stub, TODAY) == ["synthetic_stub:合成測試名單不得作為正式輸入"], "stub 本身只因 synthetic 被擋")


def _nonempty(v):
    return isinstance(v, str) and v.strip() != ""


@test("R-3 同步")
def r3_cleanup_and_no_unadopted_rules():
    src = open(QP_PATH, encoding="utf-8").read()
    ok("待補" not in src, "C07.3 Q-3／舊 U1/U2「待補」字樣已清理")
    ok("雜湊範圍取 universe_ref 整個頂層值" in src, "C07.2 N-1：universe_ref 註解改為不致誤讀雜湊範圍")
    ok("label_mismatch" not in src, "P-8 label_mismatch 未實作")
    ok("APPROVAL_REQUIRED_KEYS" not in src and not hasattr(QP, "APPROVAL_REQUIRED_KEYS"), "舊核准鍵常數已移除")


# =================================================================== R-3.1：C-1、C-2 補修
def _bad_sid_cases():
    return [("list", ["2000"]), ("dict", {"a": 1}), ("int", 2000), ("float", 2000.0), ("bool", True),
            ("None", None), ("空字串", ""), ("非法代碼", "ABC"), ("3碼", "200"), ("7碼", "2000000"),
            ("MISSING", "<MISSING>")]


def _change_with_sid(typ, v):
    ch = _tr("2000") if typ == "transfer_to_self" else {"type": "remove", "date": "2027-01-05", "stock_id": "2000"}
    if v == "<MISSING>":
        ch.pop("stock_id")
    else:
        ch["stock_id"] = v
    return ch


@test("R-3.1 補修")
def r31_c1_changes_stock_id_validate_doc():
    """C-1：transfer_to_self、remove 的 stock_id 在集合成員比對前先驗；不丟 TypeError；輸入不被改。"""
    for typ in ("transfer_to_self", "remove"):
        for name, v in _bad_sid_cases():
            d = _doc(rehash=False, changes=[_change_with_sid(typ, v)])
            d["content_hash"] = _ihash(d)
            d0 = copy.deepcopy(d)
            try:
                errs = QP.validate_doc(d, TODAY)
            except Exception as e:  # noqa: BLE001
                raise AssertionError(f"C-1 {typ}／{name}：validate_doc 不得丟例外，實得 {type(e).__name__}: {e}")
            ok(any(e.startswith("changes_invalid:#0") for e in errs), f"C-1 {typ}／{name} → changes_invalid，實得 {errs[:3]}")
            ok(not any(e.startswith("content_hash") for e in errs), f"C-1 {typ}／{name}：雜湊已重算，錯誤只來自 changes")
            ok(d == d0, f"C-1 {typ}／{name}：validate_doc 不改傳入 doc")
    # 對照：合法的 transfer_to_self、remove、add 仍通過（保留合法異動）
    good = [_tr("2000"), {"type": "remove", "date": "2027-01-05", "stock_id": "2001"},
            {"type": "add", "date": "2027-01-05", "stock_id": "9999"}]
    d = _doc(rehash=False, changes=copy.deepcopy(good))
    d["content_hash"] = _ihash(d)
    ok(QP.validate_doc(d, TODAY) == [], "C-1 對照：合法 transfer_to_self／remove／add 不誤判")
    # 混合：只指出壞的那一筆
    d = _doc(rehash=False, changes=[_tr("2000"), _change_with_sid("remove", ["2001"]), _tr("2002", date="2027-01-06")])
    d["content_hash"] = _ihash(d)
    errs = [e for e in QP.validate_doc(d, TODAY) if e.startswith("changes_invalid")]
    ok(len(errs) == 1 and errs[0].startswith("changes_invalid:#1 remove"), f"C-1 混合：只標 #1，實得 {errs}")
    # 非成員但格式合法：維持原「不是成員」訊息（行為不變）
    d = _doc(rehash=False, changes=[_tr("9998")])
    d["content_hash"] = _ihash(d)
    ok(any("不是成員" in e for e in QP.validate_doc(d, TODAY)), "C-1：合法格式的非成員仍判不是成員")


@test("R-3.1 補修")
def r31_c1_changes_stock_id_load_watchlist():
    """C-1：load_watchlist 對上述壞 stock_id 走「硬錯誤→fallback＋blocking」；有效上季可讀、無上季則空池。"""
    prev_p = _write(_prev_doc())
    for typ in ("transfer_to_self", "remove"):
        for name, v in _bad_sid_cases():
            d = _doc(rehash=False, changes=[_change_with_sid(typ, v)])
            d["content_hash"] = _ihash(d)
            d0 = copy.deepcopy(d)
            cur_p = _write(d)
            tn = f"r31_c1_{typ}_{name}"
            try:
                wl = _load(tn, cur_p, prev_p)
            except Exception as e:  # noqa: BLE001
                raise AssertionError(f"C-1 {typ}／{name}：load_watchlist 不得丟例外，實得 {type(e).__name__}: {e}")
            ok(wl["fallback"] is True and wl["source"] == "previous" and wl["quarter"] == "2026Q4",
               f"{tn}：當季錯誤 → fallback 至有效上季")
            ok(_ids(wl["members"]) == PREV_IDS and wl["blocking"], f"{tn}：讀到上季成員且 blocking 非空")
            ok(any(e.startswith("changes_invalid") for e in wl["errors"]["current"]), f"{tn}：當季錯誤含 changes_invalid")
            ok(wl["errors"]["previous"] == [], f"{tn}：上季無錯")
            ok(any("當季無效" in r for r in wl["fallback_reasons"]), f"{tn}：fallback_reasons 列當季原因")
            # 無有效上季（缺檔）→ 空池
            wl2 = _load(tn + "_noprev", cur_p, None)
            ok(wl2["fallback"] is True and wl2["source"] == "none" and wl2["members"] == [] and wl2["blocking"],
               f"{tn}：無有效上季 → 空池、blocking")
            wl3 = _load(tn + "_badprev", cur_p, _write(None, raw="{not json"))
            ok(wl3["members"] == [] and wl3["source"] == "none" and wl3["blocking"], f"{tn}：上季損壞 → 空池、blocking")
            ok(json.loads(open(cur_p, encoding="utf-8").read()) == d0, f"{tn}：輸入檔內容與原 doc 深比對一致")
    # 保留合法異動：合法 changes 的當季可讀、changes 原樣保留、轉出被採計
    good = [_tr("2000", date=TODAY), {"type": "remove", "date": "2027-01-05", "stock_id": "2001"}]
    d = _doc(rehash=False, changes=copy.deepcopy(good))
    d["content_hash"] = _ihash(d)
    wl = _load("r31_c1_good", _write(d), prev_p)
    ok(wl["fallback"] is False and wl["source"] == "current" and wl["changes"] == good, "C-1 對照：合法 changes 讀取成功且原樣保留")
    ok([t["stock_id"] for t in wl["transfers"] if t["recorded"]] == ["2000"], "C-1 對照：合法 transfer_to_self 被記錄")


@test("R-3.1 補修")
def r31_c2_event_effect_still_flags():
    """C-2：日期、window、scope 有效且命中的事件，effect 缺漏或非 warn_only 仍標旗標（只警示），並留明確原因。"""
    card = {"stock_id": "2000", "theme_final": "TA", "action": "靜候觀察"}
    card0 = copy.deepcopy(card)
    base = {"id": "E1", "title": "合成事件", "date": "2027-01-14", "confirmed": True,
            "scope": {"pools": ["*"], "themes": [], "stock_ids": []}}
    day = "2027-01-14"
    reason = "effect 缺漏或非 warn_only"
    # 缺漏、各種非 warn_only（含不可雜湊值）一律仍標
    variants = [("缺漏", None), ("block", "block"), ("大小寫", "WARN_ONLY"), ("尾空白", "warn_only "),
                ("None", "<NONE>"), ("int", 1), ("list", ["warn_only"]), ("dict", {"x": 1}), ("空字串", "")]
    for name, v in variants:
        ev = copy.deepcopy(base)
        if v is not None:
            ev["effect"] = None if v == "<NONE>" else v
        ev0 = copy.deepcopy(ev)
        r = QP.event_flags_report(card, "p", [ev], day, set())
        ok(len(r["flags"]) == 1 and set(r["flags"][0]) == {"id", "title", "phase", "confirmed"},
           f"C-2 {name}：命中仍標且旗標鍵不變（不含 action／阻擋鍵），實得 {r['flags']}")
        ok(r["flags"][0]["phase"] == "day" and r["flags"][0]["confirmed"] is True, f"C-2 {name}：phase／confirmed 照常")
        rs = [w for w in r["warnings"] if reason in w]
        ok(len(rs) == 1 and "#0" in rs[0] and "只警示" in rs[0], f"C-2 {name}：恰一則明確原因（含事件序號、只警示），實得 {r['warnings']}")
        ok(ev == ev0 and card == card0, f"C-2 {name}：不改傳入事件與卡片（action 不變）")
        ok(QP.event_flags_for(card, "p", [ev], day, set()) == r["flags"], f"C-2 {name}：event_flags_for 與 report 旗標一致")
    # 合法 warn_only：照舊，無 effect 警告
    r = QP.event_flags_report(card, "p", [dict(base, effect="warn_only")], day, set())
    ok(len(r["flags"]) == 1 and not any(reason in w for w in r["warnings"]), "C-2 對照：warn_only 不產生 effect 警告")
    # 不命中：不標、不誤報 effect 警告（scope／池／題材／股票皆不中）
    for name, sc in [("他股", {"stock_ids": ["2999"]}), ("他池", {"pools": ["other_pool"]}), ("他題材", {"themes": ["TB"]}),
                     ("空scope", {"pools": [], "themes": [], "stock_ids": []})]:
        for eff in (None, "block"):
            ev = dict(base, scope=sc)
            if eff:
                ev["effect"] = eff
            r = QP.event_flags_report(card, "p", [ev], day, set())
            ok(r["flags"] == [] and not any(reason in w or "略過" in w for w in r["warnings"]),
               f"C-2 不命中 {name}／effect={eff!r}：無旗標、無 effect／略過警告，實得 {r['warnings']}")
    # 命中但不在窗口內：不標、不誤報
    r = QP.event_flags_report(card, "p", [dict(base, date="2027-03-01")], day, set())
    ok(r["flags"] == [] and not any(reason in w for w in r["warnings"]), "C-2 窗口外（effect 缺漏）：不標、不誤報")
    # 範圍無法判別：略過並警告（不因 effect 缺漏而標）
    for name, ev in [("scope 缺", {k: v for k, v in base.items() if k != "scope"}), ("scope 字串", dict(base, scope="market")),
                     ("scope 元素非字串", dict(base, scope={"pools": [1]})), ("日期壞", dict(base, date="2027-02-30")),
                     ("日期缺", dict(base, date=None)), ("window 負", dict(base, window={"pre": -1, "post": 0})),
                     ("window 非 dict", dict(base, window="x")),
                     ("date_window 倒置", dict(base, date=None, date_window={"from": "2027-02-10", "to": "2027-02-01"}))]:
        r = QP.event_flags_report(card, "p", [ev], day, set())
        ok(r["flags"] == [] and any("略過" in w for w in r["warnings"]), f"C-2 無法判別 {name}（缺 effect）：略過並警告，實得 {r}")
    # 混合：好、壞 effect 命中、壞 effect 不命中、壞結構
    evs = [dict(base, id="G", effect="warn_only"), dict(base, id="B"), dict(base, id="N", scope={"stock_ids": ["2999"]}),
           dict(base, id="X", scope="bad")]
    r = QP.event_flags_report(card, "p", evs, day, set())
    ok(sorted(f["id"] for f in r["flags"]) == ["B", "G"], f"C-2 混合：只標 G、B，實得 {r['flags']}")
    ok(sum(reason in w for w in r["warnings"]) == 1 and sum("略過" in w for w in r["warnings"]) == 1, "C-2 混合：effect 警告 1、略過警告 1")
    # holidays=None：假日缺失警告與 effect 警告並存（warnings 保留）
    r = QP.event_flags_report(card, "p", [dict(base)], day, None)
    ok(any("假日檔缺失" in w for w in r["warnings"]) and any(reason in w for w in r["warnings"]) and len(r["flags"]) == 1,
       "C-2：holidays=None 時兩種警告並存、仍標")


@test("R-3.1 補修")
def r31_c2_event_outer_formats_and_invalid_file():
    """C-2：list 與合法 events.v1 外層行為一致；整份 schema 無效須明示「事件檔無效，事件警示未查核」。"""
    card = {"stock_id": "2000", "theme_final": "TA"}
    ev = {"id": "E1", "title": "合成事件", "date": "2027-01-14", "scope": {"pools": ["*"]}}      # 缺 effect
    day = "2027-01-14"
    r_list = QP.event_flags_report(card, "p", [ev], day, set())
    r_doc = QP.event_flags_report(card, "p", {"schema": "events.v1", "events": [ev]}, day, set())
    ok(r_list == r_doc and len(r_doc["flags"]) == 1, "C-2：list 與 events.v1 外層結果完全相同")
    ok(any("effect 缺漏或非 warn_only" in w for w in r_doc["warnings"]), "C-2：events.v1 外層同樣留 effect 原因")
    # events.v1 外層但 events 為空 list：無旗標、無「未查核」字樣（確實為無事件）
    r = QP.event_flags_report(card, "p", {"schema": "events.v1", "events": []}, day, set())
    ok(r["flags"] == [] and not any("未查核" in w for w in r["warnings"]), "合法空 events.v1：無事件，不誤報未查核")
    msg = "事件檔無效，事件警示未查核"
    bad_docs = [("schema v0", {"schema": "events.v0", "events": [ev]}), ("schema 缺", {"events": [ev]}),
                ("events 非 list", {"schema": "events.v1", "events": "x"}), ("events 缺", {"schema": "events.v1"}),
                ("events dict", {"schema": "events.v1", "events": {"a": 1}}), ("空 dict", {}),
                ("字串", "events.v1"), ("整數", 5)]
    for name, doc in bad_docs:
        doc0 = copy.deepcopy(doc)
        r = QP.event_flags_report(card, "p", doc, day, set())
        ok(r["flags"] == [] and any(msg in w for w in r["warnings"]), f"C-2 整份無效 {name}：flags 空且明示「{msg}」，實得 {r}")
        ok(doc == doc0, f"C-2 整份無效 {name}：不改傳入")
    # None（未提供事件）維持既有行為：無旗標；不是「無效檔」
    r = QP.event_flags_report(card, "p", None, day, set())
    ok(r["flags"] == [] and not any(msg in w for w in r["warnings"]), "events=None 維持既有行為（非無效檔）")
    ok(QP.event_flags_for(card, "p", {"schema": "x"}, day, set()) == [],
       "event_flags_for 只回 flags：整份無效時為空 list（警告須由 event_flags_report 取得；L8／L11 接線列待辦）")


# C08 第二輪複核後固定 L3 修補與共用測例版本。其餘保護檔沿用 C07。
_PROTECTED_FULL = {
    "factory/line/concentration.py": "6ee46c882ccd53bab0dee47808f55a86495ccea83a63f3839a29ba2411ac7357",
    "factory/qc/exclusion.py": "cd70c3de31e3242470c4e866b3419fdd1475fdf53c03cc06533308b4ba158e87",
    "factory/qc/liquidity.py": "31fad180017cf2672a66e2e8ab2611f5d033e5d0d51243bdb8a4f996d5d31010",
    "factory/warehouse/api_budget.py": "6cfd897d22a307e32013acc2fe703f6660e9d2b9f9c8e5c383a3475fb7621024",
    "factory/warehouse/calendar.py": "134fce79edc78fe14da2b9fba9e2aa94b99fe0157af0f1ab8316828d0ce5cb4d",
    "tests/test_l3_common.py": "a9be36d1ee09442b95c2bbd437f0c34c5cbd4809809e37d764b421b432f9bd35",
    "tests/test_2027q1_p0_expectations.py": "4e09dc69a1ed377cdb1e1deb530de6bcc5a83cfa33eebe772e760bdf0ea447e6",
}
_PROTECTED_PREFIX = {
    "tests/test_gates.py": "318d69ae2d2fce5b",
    "tests/run_all.py": "1747200ad504ce0e",
    "tests/fixtures/golden_v98.json": "d538e66ec53e7402",
}


@test("R-3 同步")
def r3_protected_l3_and_p0_unchanged():
    for rel, h in _PROTECTED_FULL.items():
        ok(_fsha(os.path.join(ROOT, rel)) == h, f"L3／共用檔 {rel} SHA-256 須等於基準")
    for rel, h in _PROTECTED_PREFIX.items():
        ok(_fsha(os.path.join(ROOT, rel)).startswith(h), f"共用 P0 {rel} SHA-256 前 16 碼須等於基準")


# =================================================================== R-2.1：P-2／P-10／S:559 補測
@test("R-2.1 P-2")
def r21_p2_universe_ref_file_required():
    """P-2：universe_ref.file、sha256 皆必填；讀取器不開外部檔；整物件入雜湊；stub 與 fixture 一致。"""
    ok(QP.UNIVERSE_REF_KEYS == ("file", "sha256"), "UNIVERSE_REF_KEYS 含 file、sha256")
    d = _doc()
    ok(set(d["universe_ref"]) == {"file", "sha256"} and QP.validate_doc(d, TODAY) == [], "合法 {file, sha256} 通過")
    ok(not os.path.exists(os.path.join(ROOT, d["universe_ref"]["file"])),
       "前置：universe_ref.file 指向的檔不存在，讀取仍通過 → 讀取器不開外部檔、不重算")
    _expect_pass("r21_p2_nonexistent_file_ok", lambda d: None)
    _expect_pass("r21_p2_extra_key_ok", lambda d: d["universe_ref"].update(source="L8", built_at="t"))
    for label, fn in (("缺 file", lambda d: d["universe_ref"].pop("file")),
                      ("file 空", lambda d: d["universe_ref"].update(file="")),
                      ("file None", lambda d: d["universe_ref"].update(file=None)),
                      ("file 123", lambda d: d["universe_ref"].update(file=123))):
        d = _doc(rehash=False)
        fn(d)
        d["content_hash"] = _ihash(d)
        errs = QP.validate_doc(d, TODAY)
        ok(any(e.startswith("universe_ref_invalid") for e in errs), f"{label} → universe_ref_invalid，實得 {errs[:2]}")
    # file 改動、sha256 不變 → 整物件入雜湊 → content_hash_mismatch（TAMPERS 已含，這裡明確斷言 sha256 未動）
    d = _doc()
    sha0 = d["universe_ref"]["sha256"]
    d["universe_ref"]["file"] = "watchlist/other.json"
    ok(d["universe_ref"]["sha256"] == sha0, "前置：只改 file，sha256 不變")
    wl = _load("r21_p2_file_tamper", _write(d), None)
    ok(wl["fallback"] is True and "content_hash_mismatch" in _errs(wl), "file 改動（sha256 不變）→ content_hash_mismatch")
    # stub：含 file，且雜湊由獨立實作重算
    stub = json.load(open(STUB_PATH, encoding="utf-8"))
    ok(isinstance(stub["universe_ref"].get("file"), str) and stub["universe_ref"]["file"].strip() != ""
       and re.match(r"^sha256:[0-9a-f]{64}$", stub["universe_ref"]["sha256"]), "stub universe_ref 含非空 file 與合法 sha256")
    ok(stub["content_hash"] == _ihash(stub) == QP.canonical_content_hash(stub), "stub content_hash 以含 file 的內容重算一致")


@test("R-2.1 P-10")
def r21_p10_single_rounding_and_units():
    """P-10：q_return 百分比、q_excess 百分點；完整精度、各自單次捨入；缺漏 None 不為 0。"""
    m = {"stock_id": "2000", "rank": 1, "freeze_price": 1000.0, "freeze_date": "2026-12-31"}
    # 手算：q 10.006→10.01；指數 5.004；未捨入差 5.002→5.0；舊算法 10.01−5.0=5.01
    f = QP.quarter_card_fields(m, {"close": 1100.06}, 20000.0, 21000.8)
    ok(f["q_return_since_freeze"] == 10.01 and f["q_excess_vs_twii"] == 5.0, f"單次捨入案例 1，實得 {f}")
    ok(round(round((1100.06 / 1000.0 - 1) * 100, 2) - round((21000.8 / 20000.0 - 1) * 100, 2), 2) == 5.01,
       "前置：舊算法（二次捨入）此案例會得 5.01，與新結果不同")
    # 反向：q 10.004→10.0；指數 5.006→5.01；未捨入差 4.998→5.0；舊算法 10.0−5.01=4.99
    f = QP.quarter_card_fields(m, {"close": 1100.04}, 20000.0, 21001.2)
    ok(f["q_return_since_freeze"] == 10.0 and f["q_excess_vs_twii"] == 5.0, f"單次捨入案例 2，實得 {f}")
    ok(round(round((1100.04 / 1000.0 - 1) * 100, 2) - round((21001.2 / 20000.0 - 1) * 100, 2), 2) == 4.99,
       "前置：舊算法此案例會得 4.99，與新結果不同")
    # 整數案例回歸
    f = QP.quarter_card_fields(dict(m, freeze_price=100.0), {"close": 110.0}, 20000.0, 21000.0)
    ok(f["q_return_since_freeze"] == 10.0 and f["q_excess_vs_twii"] == 5.0 and f["missing"] == [], "整數案例 10.0／5.0")
    f = QP.quarter_card_fields(dict(m, freeze_price=100.0), {"close": 75.0}, 20000.0, 22000.0)
    ok(f["q_return_since_freeze"] == -25.0 and f["q_excess_vs_twii"] == -35.0, f"整數案例 −25.0／−35.0，實得 {f}")
    # 單位：百分比（非 0.10）、百分點（非 0.05）
    f = QP.quarter_card_fields(dict(m, freeze_price=100.0), {"close": 110.0}, 20000.0, 21000.0)
    ok(f["q_return_since_freeze"] > 1 and f["q_excess_vs_twii"] > 1, "單位為百分比／百分點，不是小數")
    # 缺漏 → None，不為 0
    f = QP.quarter_card_fields(m, {"close": 1100.0}, None, 21000.0)
    ok(f["q_return_since_freeze"] == 10.0 and f["q_excess_vs_twii"] is None and f["missing"] == ["q_excess_vs_twii"],
       "缺指數基期：報酬照算、超額 None")
    f = QP.quarter_card_fields(m, {"close": "無資料"}, 20000.0, 21000.0)
    ok(f["q_return_since_freeze"] is None and f["q_excess_vs_twii"] is None, "現價無資料：兩者 None，不為 0")
    f = QP.quarter_card_fields(m, {"close": 1100.0}, 20000.0, None)
    ok(f["q_return_since_freeze"] == 10.0 and f["q_excess_vs_twii"] is None, "缺指數現價：超額 None")
    f = QP.quarter_card_fields({"stock_id": "2000"}, {"close": 1100.0}, 20000.0, 21000.0)
    ok(f["q_return_since_freeze"] is None and f["q_excess_vs_twii"] is None, "缺 freeze_price：兩者 None")


@test("R-2.1 S:559")
def r21_s559_abnormal_effect_does_not_change_action():
    """S:559：異常 effect 仍留事件警示並記異常，不得改變卡片 action／欄位，輸出不含 action／阻擋鍵。"""
    base = {"id": "E1", "title": "合成事件", "date": "2027-01-14", "confirmed": True,
            "scope": {"pools": ["*"], "themes": [], "stock_ids": []}}
    day = "2027-01-14"
    variants = [("block", "block"), ("大小寫", "Warn_Only"), ("空字串", ""), ("非字串 1", 1), ("None", None),
                ("list", ["warn_only"]), ("缺漏", "<ABSENT>")]
    for action in ("買入加碼", "靜候觀察"):
        card = {"stock_id": "2000", "theme_final": "TA", "action": action, "close": 123.4, "blocking": []}
        card0 = copy.deepcopy(card)
        for name, v in variants:
            ev = dict(base)
            if v != "<ABSENT>":
                ev["effect"] = v
            ev0 = copy.deepcopy(ev)
            r = QP.event_flags_report(card, "p", [ev], day, set())
            ok(set(r) == {"flags", "warnings"} and len(r["flags"]) == 1, f"{action}／{name}：仍標旗標，結果只含 flags／warnings")
            ok(set(r["flags"][0]) == {"id", "title", "phase", "confirmed"}, f"{action}／{name}：旗標不含 action／blocking 類欄位")
            ok(any("effect 缺漏或非 warn_only" in w for w in r["warnings"]), f"{action}／{name}：記錄 effect 異常")
            ok(card == card0 and card["action"] == action and card["blocking"] == [], f"{action}／{name}：卡片深比對前後相等")
            ok(ev == ev0, f"{action}／{name}：傳入事件未被改動")
    # 讀取結果不受事件 effect 影響：事件函式不接觸 watchlist 讀取，blocking 恆由名單本身決定
    wl = _expect_pass("r21_s559_wl_blocking_unaffected", lambda d: None)
    blk0 = copy.deepcopy(wl["blocking"])
    QP.event_flags_report({"stock_id": "2000", "theme_final": "TA"}, "p", [dict(base, effect="block")], day, set())
    ok(wl["blocking"] == blk0 == [], "異常 effect 事件不使 load_watchlist 結果的 blocking 增加")


# ------------------------------------------------------------------ 執行
def main():
    global TMP
    TMP = tempfile.mkdtemp(prefix="_tmp_c07_qp_", dir=os.path.join(ROOT, "tests"))
    fails = []
    try:
        group = None
        for g, fn in _tests:
            if g != group:
                print(f"\n── {g}")
                group = g
            n0 = _checks
            try:
                fn()
                print(f"  ✅ {fn.__name__}（{_checks - n0} 斷言）")
            except Exception as e:  # noqa: BLE001
                fails.append(fn.__name__)
                print(f"  ❌ {fn.__name__}：{type(e).__name__}: {e}")
                traceback.print_exc(limit=2)
    finally:
        if os.path.isdir(TMP) and not os.path.islink(TMP) and os.path.basename(TMP).startswith("_tmp_c07_qp_"):
            shutil.rmtree(TMP)
    mism = [h for h in _hash_log if h[2] != h[3]]
    print(f"\n輸入檔前後雜湊比對：{len(_hash_log)} 筆，不一致 {len(mism)} 筆")
    for t, n, b, a in _hash_log[:8]:
        print(f"  {t} | {n} | {b[:16]}… → {a[:16]}…")
    print(f"\n測試函式 {len(_tests)} 個、斷言 {_checks} 項、失敗 {len(fails)} 個")
    if fails or mism or _checks == 0:
        print("C07 quarter_pool 測試未通過：" + ", ".join(fails))
        return 1
    print(f"C07 quarter_pool 測試全過：{len(_tests)} 個測試函式、{_checks} 項斷言")
    return 0


if __name__ == "__main__":
    sys.exit(main())
