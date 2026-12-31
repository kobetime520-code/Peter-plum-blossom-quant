"""
tests/test_2027q1_p0_expectations.py — 2027Q1 P0 修正後預期結果（X-01：T01／T02／T05／T13 改寫版）

依據：review_20261217\\02_Architecture_Risk_Review.md（P0-1／2／3／5）、06_Codex_JW_Decision_Review.md（J1A、§三）、
      05_JW_Decision_Summary.md §14.3；改寫說明見 closeout_20261218\\wesley_test_expectations.md。

性質：全離線、零 API、不寫主工作樹（只用暫存目錄）。
三種結果：
  PASS   已存在的功能，直接斷言（不得降低標準）。
  XFAIL  功能尚未實作 → 斷言「正確行為」，目前預期失敗，標明 P0 編號與原因。
         不得把缺陷行為寫成通過；功能完成後 XFAIL 會變 XPASS → 視為失敗，提醒移除標記（strict）。
  FAIL／XPASS 讓整檔結束碼非 0。
本檔暫不納入 run_all.py（含未實作項，納入會使批次變紅）；待全部 XFAIL 清零後再入批次。
執行：python tests/test_2027q1_p0_expectations.py
"""
import copy
import hashlib
import importlib
import importlib.util
import json
import os
import sys
import tempfile

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import radar  # noqa: E402
import premarket as pm  # noqa: E402
from factory import pool_keys as K  # noqa: E402
from factory import config as C  # noqa: E402
from factory.line import pool_identity as PI  # noqa: E402
from factory.shipping.dryrun_summary import build_dryrun_summary  # noqa: E402
from aftersales import replay_loader as RL  # noqa: E402

RESULTS = []          # (狀態, 名稱, 附註)
TODAY = "2027-01-04"


# ------------------------------------------------------------------ 小型測試框架
def _record(status, name, note=""):
    RESULTS.append((status, name, note))
    mark = {"PASS": "✅", "XFAIL": "🟡", "XPASS": "❌", "FAIL": "❌"}[status]
    print(f"  {mark} {status:5} {name}" + (f"  ← {note}" if note else ""))


def direct(fn):
    """已存在的功能：直接斷言。"""
    try:
        fn()
        _record("PASS", fn.__name__)
    except Exception as e:  # noqa: BLE001
        _record("FAIL", fn.__name__, f"{type(e).__name__}: {e}")
    return fn


def expected_failure(p0, reason):
    """未實作功能：斷言正確行為；目前預期失敗。通過了反而是 XPASS（strict，須移除標記）。"""
    def deco(fn):
        name = f"{fn.__name__} [{p0}]"
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            _record("XFAIL", name, f"{reason}（{type(e).__name__}: {str(e)[:70]}）")
        else:
            _record("XPASS", name, "已能通過：請移除 expected_failure 標記並併入直接斷言")
        return fn
    return deco


def need(cond, msg):
    if not cond:
        raise AssertionError(msg)


def _section(t):
    print(f"\n── {t} " + "─" * max(4, 60 - len(t) * 2))


# ------------------------------------------------------------------ 共用資料
def _card(sid, action="靜候觀察", score=50, **kw):
    c = {"stock_id": sid, "stock_name": f"名{sid}", "action": action, "strength_score": score,
         "close": 100.0, "stop_loss": 90.0, "sweet_buy_low": 95.0, "sweet_buy_high": 101.0,
         "rsi14": 55, "vol_ratio": 1.2, "chip_signal": "穩固", "theme_tag": "🔬 半導體",
         "price_date": "2027-01-03"}
    c.update(kw)
    return c


def _brief(report):
    """以新池鍵常數驅動 premarket.build_brief（現行 premarket 的注入點；正式執行時取自 radar 舊常數）。"""
    return pm.build_brief(
        report, {}, {}, TODAY, set(),
        pool_layers=K.POOL_LAYERS,
        assign_primary_fn=lambda pools, tw: PI.assign_primary_pool(pools, tw, K.POOL_LAYERS, K.POOL_PRIORITY),
        window_hits_fn=radar._window_hits, display_names=K.POOL_DISPLAY_NAMES,
        engine_version="test", generated_at="test")


def _wl_ids(brief):
    return [r["stock_id"] for r in brief["watchlist"]]


def _import_or_fail(modname):
    return importlib.import_module(modname)   # 不存在 → ModuleNotFoundError（XFAIL 的明確原因）


def _load_tool(relpath):
    p = os.path.join(ROOT, relpath)
    need(os.path.isfile(p), f"{relpath} 尚未建立")
    spec = importlib.util.spec_from_file_location("_tool_" + os.path.basename(p), p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _frozen_doc(member_ids, **over):
    """依 R-2／R-2.1 獨立建構 16 鍵，合成檔僅放測試暫存區。"""
    doc = {
        "schema": "watchlist.v1", "quarter": "2027Q1", "status": "frozen", "rule_version": "Q-1.0",
        "base_date": "2026-12-31", "effective_from": "2027-01-04", "effective_to": "2027-03-31",
        "frozen_at": "2026-12-31T15:40:00+08:00",
        "approved": {"rules_by": "JW", "rules_at": "2026-12-30T21:00:00+08:00"},
        "params": {"top_n": 20, "theme_cap": 5, "subcat_cap": 2},
        "preregistration": {"benchmark_primary": "candidate_universe_equal_weight"},
        "members": [{"rank": i + 1, "stock_id": s, "theme": f"T{i % 6}", "subcat": f"S{i}"}
                    for i, s in enumerate(member_ids)],
        "reserves": [], "vetoes": [], "changes": [], "warnings": [],
    }
    for m in doc["members"]:
        m.update(theme_final=m["theme"], subcat_final=m["subcat"],
                 freeze_price=100, freeze_date=doc["base_date"])
    doc.update(theme_override=[], self_snapshot=["9000"],
               veto_status=dict.fromkeys(("Tim", "Grace", "Joe", "Eric"), "declined"),
               approval_ref={"file": "approval.fake", "sha256": "sha256:" + "1"*64},
               universe_ref={"file": "universe.fake", "sha256": "sha256:" + "2"*64},
               check_digest={"status_snapshot_sha256": "sha256:" + "3"*64,
                             "manual_exclusions_sha256": "sha256:" + "4"*64})
    doc.update(over)
    keys = ("members params preregistration base_date reserves theme_override self_snapshot "
            "veto_status vetoes approval_ref universe_ref check_digest quarter status "
            "effective_from effective_to").split()
    body = json.dumps({k: doc[k] for k in keys},
                      sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    doc.setdefault("content_hash", "sha256:" + hashlib.sha256(body.encode("utf-8")).hexdigest())
    return doc


def _write(td, name, doc):
    p = os.path.join(td, name)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False)
    return p


def _load_wl(ql, cur, prev=None, self_ids=()):
    """呼叫介面以 right_tech_spec §3.6 為準；self_ids 為 J1A 軟錯誤所需。"""
    return ql.load_watchlist(cur, prev, TODAY, self_ids=set(self_ids))


QUARTER_IDS = [f"{2000 + i}" for i in range(20)]       # 凍結 20 檔：2000～2019


# =================================================================== T01 自選與精選季中重疊（J1A）
def t01():
    _section("T01 自選與精選季中重疊（J1A；02 P0-2）")

    @direct
    def t01_primary_goes_to_self():
        """重疊一檔：主身分序 自選(2) ＜ 精選(3) → 該檔主身分＝自選（已實作的 pool_identity）。"""
        pools = {K.KEY_SELF: [_card("2000")], K.KEY_QUARTER: [_card(s) for s in QUARTER_IDS]}
        prim = PI.assign_primary_pool(pools, {}, K.POOL_LAYERS, K.POOL_PRIORITY)
        need(prim["2000"] == K.KEY_SELF, f"重疊者主身分應為自選，實得 {prim['2000']}")
        need(all(prim[s] == K.KEY_QUARTER for s in QUARTER_IDS[1:]), "其餘 19 檔主身分應為精選")
        need(K.POOL_PRIORITY[K.KEY_SELF] < K.POOL_PRIORITY[K.KEY_QUARTER], "自選優先序須高於精選")
        need(K.POOL_CAPS[K.KEY_QUARTER] == 20, "精選上限 20")

    @direct
    def t01_g3_feed_counts_cards():
        """G3 的資料來源 dryrun_summary.pool_counts 如實反映精選卡張數（19 張→19，不自行補成 20）。"""
        out = {"pool_scheme": K.POOL_SCHEME,
               "pools": {K.KEY_SELF: [_card("2000")], K.KEY_QUARTER: [_card(s, primary_pool=K.KEY_QUARTER)
                                                                      for s in QUARTER_IDS[1:]]}}
        s = build_dryrun_summary(out, started_at="", finished_at="", exit_code=0, status="ok", api_calls=0,
                                 cache_hits=0, latest_trade_date="2027-01-03", pool_layers=K.POOL_LAYERS,
                                 legacy_membership={}, ocean_sha256_before="a", ocean_sha256_after="a")
        need(s["pool_counts"][K.KEY_QUARTER] == 19, f"精選卡應 19 張，實得 {s['pool_counts']}")

    @direct
    def t01_midquarter_overlap_keeps_19_cards():
        """J1A 季中重疊一檔：精選仍 19 張有效成員、無 fallback、overlap 有紀錄；不遞補；凍結檔不被改寫。"""
        ql = _import_or_fail("factory.line.quarter_pool")
        with tempfile.TemporaryDirectory() as td:
            p = _write(td, "2027Q1.json", _frozen_doc(QUARTER_IDS))
            before = open(p, "rb").read()
            wl = _load_wl(ql, p, None, self_ids={"2000"})
            need(wl["transfer_pending"] == ["2000"] and wl["blocking"], "缺轉出證據必須阻擋")
            transfer = dict(type="transfer_to_self", date=TODAY, stock_id="2000",
                            trigger="J1A", approved_by="JW", note="test")
            future = ql.load_watchlist(p, None, TODAY, self_ids=set(),
                                       transfers=[dict(transfer, date="2027-01-05")])
            need(not future["fallback"] and len(ql.active_members(future, TODAY)) == 20, "未生效不得轉出")
            wl = ql.load_watchlist(p, None, TODAY, self_ids={"2000"}, transfers=[transfer])
            need(not wl["blocking"] and len(wl["transfers"]) == 1, "合法轉出不得重複計入")
            need(wl["fallback"] is False, "季中重疊為軟錯誤，不得整池 fallback")
            ids = [m["stock_id"] for m in ql.active_members(wl, TODAY)]
            need(len(ids) == 19 and "2000" not in ids, f"應 19 檔且不含重疊者，實得 {len(ids)} 檔")
            need("2000" in (wl.get("overlap") or []), "overlap 須記錄轉出代碼")
            need(not any(r in ids for r in ("2020", "2021")), "轉出不遞補")
            need(open(p, "rb").read() == before, "radar 唯讀，不得改寫凍結檔")

    @direct
    def t01_hard_error_beats_overlap():
        """重疊同時 schema 損壞 → 仍 fallback（硬錯誤優先）。"""
        ql = _import_or_fail("factory.line.quarter_pool")
        with tempfile.TemporaryDirectory() as td:
            p = _write(td, "2027Q1.json", _frozen_doc(QUARTER_IDS, schema="bogus"))
            wl = _load_wl(ql, p, None, self_ids={"2000"})
            need(wl["fallback"] is True and wl["members"] == [], "schema 損壞須 fallback、members=[]")

    @direct
    def t01_cancel_self_does_not_restore():
        """凍結後新增自選→轉出；之後取消自選，該檔不得自動回到精選有效成員。"""
        ql = _import_or_fail("factory.line.quarter_pool")
        with tempfile.TemporaryDirectory() as td:
            p = _write(td, "2027Q1.json", _frozen_doc(QUARTER_IDS))
            wl1 = _load_wl(ql, p, None, self_ids={"2000"})
            need(wl1["transfer_pending"] == ["2000"], "未核准不得當作已轉出")
            history = [dict(wl1["transfers"][0], approved_by="Peter", recorded=True, source="caller")]
            wl2 = ql.load_watchlist(p, None, TODAY, self_ids=set(), transfers=history)
            need(not wl2["fallback"] and not wl2["blocking"] and len(ql.active_members(wl2, TODAY)) == 19,
                 "取消自選後仍應有 19 檔")
            ids2 = [m["stock_id"] for m in ql.active_members(wl2, TODAY)]
            need("2000" not in ids2, "取消自選不得自動恢復精選")
            need(wl1.get("transfers") or wl2.get("transfers"), "須留下轉出紀錄（transfer_to_self）")

    @direct
    def t01_g3_rejects_19_cards_on_freeze_day():
        """J1A：凍結首日（12-31 乾跑／正式）精選只有 19 張 → 不得通過 G3（20 為首季通過條件）。"""
        gc = _load_tool("tools/go_check.py")
        need(gc.check_g3({"pool_counts": {K.KEY_SELF: 9, K.KEY_HEDGE: 4, K.KEY_QUARTER: 19}})["pass"] is False,
             "首日 19 張不得通過 G3")
        need(gc.check_g3({"pool_counts": {K.KEY_SELF: 9, K.KEY_HEDGE: 4, K.KEY_QUARTER: 20}})["pass"] is True,
             "首日 20 張（自選 9、避險 4）應通過 G3")


# =================================================================== T02 題材影子與動能正式訊號重疊（X1）
def t02():
    _section("T02 題材影子與動能正式訊號重疊（X1；02 P0-1）")
    shadow = _card("3001", "靜候觀察", signal_mode="shadow", line_action="買入加碼")
    live_buy = _card("3001", "買入加碼", signal_mode="live", strength_score=70)

    def rep(pools):
        return {"last_updated": "2027-01-03", "pools": pools, "theme_watch": {},
                "pool_scheme": K.POOL_SCHEME}

    @direct
    def t02_primary_is_theme_line():
        """展示身分仍依優先序：題材輪動(4) ＞ 動能(5)（JW 已拍板，不改）。"""
        pools = {K.KEY_THEME_LINE: [copy.deepcopy(shadow)], K.KEY_MOMENTUM: [copy.deepcopy(live_buy)]}
        need(PI.assign_primary_pool(pools, {}, K.POOL_LAYERS, K.POOL_PRIORITY)["3001"] == K.KEY_THEME_LINE,
             "同股展示身分應為題材輪動")

    @direct
    def t02_shadow_alone_not_in_watchlist():
        """影子卡單獨存在 → 不得入盤前 watchlist（影子不冒充訊號）。"""
        b = _brief(rep({K.KEY_THEME_LINE: [copy.deepcopy(shadow)]}))
        need("3001" not in _wl_ids(b), "影子卡單獨存在不得入 watchlist")

    @direct
    def t02_core_primary_not_listed_premarket():
        """自選為主身分＋動能 live 買入：核心身分不得被改列盤前（06 §三），不入排序。"""
        b = _brief(rep({K.KEY_SELF: [_card("3002", "靜候觀察")],
                        K.KEY_MOMENTUM: [_card("3002", "買入加碼", signal_mode="live")]}))
        need("3002" not in _wl_ids(b), "核心身分不得改列盤前排序")

    @direct
    def t02_shadow_does_not_mask_momentum_signal():
        """同股影子(靜候)＋動能 live 買入 → watchlist 必含該股，primary_pool=題材輪動、signal_pool=動能。"""
        report = rep({K.KEY_THEME_LINE: [copy.deepcopy(shadow)], K.KEY_MOMENTUM: [copy.deepcopy(live_buy)]})
        missing = copy.deepcopy(report)
        del missing["pool_scheme"]
        try:
            _brief(missing)
        except ValueError as exc:
            need("pool_scheme" in str(exc), "缺版本應明確指出 pool_scheme")
        else:
            raise AssertionError("同份新池資料缺版本時必須拒絕")
        b = _brief(report)
        rows = [r for r in b["watchlist"] if r["stock_id"] == "3001"]
        need(len(rows) == 1, "動能正式買入不得被影子遮蔽而無聲漏列")
        need(rows[0]["primary_pool"] == K.KEY_THEME_LINE, "展示身分仍為題材輪動")
        need(rows[0].get("signal_pool") == K.KEY_MOMENTUM, "signal_pool 應為動能（正式訊號所屬池）")
        need(rows[0]["action"] == "買入加碼", "action 原樣抄錄正式卡，不得取影子卡")

    @direct
    def t02_core_primary_with_live_buy_goes_to_conflicts():
        """自選主身分＋動能 live 買入 → 入 conflicts[]（只記錄、不排序）；且不得用 signal_paused 表示。"""
        b = _brief(rep({K.KEY_SELF: [_card("3002", "靜候觀察")],
                        K.KEY_MOMENTUM: [_card("3002", "買入加碼", signal_mode="live")]}))
        need(any(c.get("stock_id") == "3002" for c in b.get("conflicts", [])), "應記入 conflicts[]")
        need("3002" not in _wl_ids(b), "conflicts 只記錄，不入排序")

    @direct
    def t02_shadow_buy_never_becomes_signal_card():
        """shadow 卡即使 line_action 為買入加碼，也不得成為訊號卡；影子與動能同列時 signal_pool 不得是題材輪動。"""
        shadow_buy = _card("3001", "買入加碼", signal_mode="shadow")           # 最壞情形：影子卡被標成買入
        b = _brief(rep({K.KEY_THEME_LINE: [shadow_buy], K.KEY_MOMENTUM: [copy.deepcopy(live_buy)]}))
        rows = [r for r in b["watchlist"] if r["stock_id"] == "3001"]
        need(len(rows) == 1 and rows[0].get("signal_pool") == K.KEY_MOMENTUM, "訊號卡只能取 live 卡")


# =================================================================== T05 否決後遞補與集中度（06 §三）
def t05():
    _section("T05 研究員否決後遞補／集中度（02 P0-3；06 §三）")
    kw = dict(total_cap=C.Q_TOTAL_CAP if hasattr(C, "Q_TOTAL_CAP") else 20,
              theme_cap=C.Q_THEME_CAP, subcat_cap=C.Q_SUBCAT_CAP)

    @direct
    def t05_cap_constants():
        """上限常數（P15）：題材 5、子類 2、精選總數 20。"""
        need(C.Q_THEME_CAP == 5 and C.Q_SUBCAT_CAP == 2, "題材 5／子類 2")
        need(K.POOL_CAPS[K.KEY_QUARTER] == 20, "精選總數 20")

    def mk(sid, theme, subcat, score):
        return {"stock_id": sid, "theme": theme, "subcat": subcat, "score": score}

    params = dict(top_n=20, theme_cap=5, subcat_cap=2)

    def final20():
        # theme A 5 檔（子類各異）＋ 其他題材共 15 檔；皆不超限
        base = [mk(f"A{i}", "A", f"a{i}", 90 - i) for i in range(5)]
        base += [mk(f"B{i}", "B", f"b{i}", 80 - i) for i in range(5)]
        base += [mk(f"C{i}", "C", f"c{i}", 70 - i) for i in range(5)]
        base += [mk(f"D{i}", "D", f"d{i}", 60 - i) for i in range(5)]
        return base

    @direct
    def t05_boundaries():
        """同題材 6 檔 → 第 6 檔 上限排除:theme；同子類 3 檔 → 第 3 檔 上限排除:subcat。"""
        cc = _import_or_fail("factory.line.concentration")
        sel, over = cc.apply_caps([mk(f"X{i}", "X", f"x{i}", 90 - i) for i in range(6)], **kw)
        need(len(sel) == 5 and over[0]["line_status"] == "上限排除:theme", "題材第 6 檔應被排除")
        sel, over = cc.apply_caps([mk(f"Y{i}", f"T{i}", "same", 90 - i) for i in range(3)], **kw)
        need(len(sel) == 2 and over[0]["line_status"] == "上限排除:subcat", "子類第 3 檔應被排除")

    @direct
    def t05_replacement_must_not_breach_caps():
        """否決 B0 後，候補第一名屬已滿題材 A（5 檔）→ 必須跳過並遞補下一名，不得超限。"""
        cc = _import_or_fail("factory.line.concentration")
        sel0 = final20()
        vetoed = "B0"
        reserves = [mk("R1", "A", "r1", 55), mk("R2", "E", "e1", 54)]
        ranked = [m for m in sel0 if m["stock_id"] != vetoed] + reserves
        sel, over = cc.apply_caps(ranked, **kw)
        ids = [m["stock_id"] for m in sel]
        need("R1" not in ids, "題材 A 已滿，R1 不得遞補")
        need("R2" in ids and len(ids) == 20, "應跳至 R2 補滿 20")
        need(any(o["stock_id"] == "R1" and o["line_status"] == "上限排除:theme" for o in over), "R1 須標上限排除")

    @direct
    def t05_reserves_exhausted_gives_19():
        """候補全部超限 → 名單 19 檔，不補湊、不降標；呼叫端須帶 warning（見 P0-05 精選不足）。"""
        cc = _import_or_fail("factory.line.concentration")
        ranked = [m for m in final20() if m["stock_id"] != "B0"] + [mk("R1", "A", "r1", 55), mk("R2", "A", "r2", 54)]
        sel, _ = cc.apply_caps(ranked, **kw)
        need(len(sel) == 19, f"候補耗盡應為 19 檔，實得 {len(sel)}")

    @direct
    def t05_unclassified_not_merged_not_exempt():
        """C05.2 未分類先暫排，補標後方可依 5／2 上限重新評選。"""
        cc = _import_or_fail("factory.line.concentration")
        for n, same in ((5, False), (6, True)):
            cards = [mk(f"U{i}", "X" if same else f"T{i}", "📌 其他", 90-i) for i in range(n)]
            sel, over = cc.apply_caps(cards, **kw)
            need(not sel and len(over) == n and all(o["line_status"] == "未分類暫排" for o in over),
                 "未分類不得混入正選")
            need(not cc.eligible_reserves(over), "未分類不得遞補")
            sel, over = cc.apply_caps([dict(c, subcat=c["stock_id"]) for c in cards], **kw)
            need(len(sel) == 5, "補標後仍按題材上限挑選")
            if same:
                need(over[0]["line_status"] == "上限排除:theme", "同題材第六檔必須排除")

    @direct
    def t05_validate_frozen_independent_recount():
        """最終 20 檔獨立重算：題材 6 檔 → 違規；乾淨 20 檔 → 無違規；違規清單供建表以非 0 結束碼退出。"""
        cc = _import_or_fail("factory.line.concentration")
        ok20 = final20()
        need(cc.validate_frozen(ok20, [], params) == [], "乾淨 20 檔不應有違規")
        need("total_cap_conflict" in str(cc.validate_frozen(ok20, [], dict(params, total_cap=19))),
             "衝突上限必須拒絕")
        bad = copy.deepcopy(ok20)
        bad[-1]["theme"] = "A"
        bad[-1]["subcat"] = "a9"
        v = cc.validate_frozen(bad, [], params)
        need(any("theme" in str(x) for x in v), "題材 A 6 檔應被抓出")

    @direct
    def t05_unclassified_must_be_labelled_before_freeze():
        """06 §三：未分類只能暫排；凍結的最終名單仍含未補標者 → 違規（不得靜默放行）。"""
        cc = _import_or_fail("factory.line.concentration")
        sel = final20()
        need("unclassified_reserve" in str(cc.validate_frozen(sel, [mk("U0", "A", "其他", 90)], params)),
             "候補也不得未分類")
        sel[0] = mk("U0", "A", "📌 其他", 90)
        need(cc.validate_frozen(sel, [], params), "凍結名單含未補標「📌 其他」須回報違規")

    @direct
    def t05_invalid_label_type():
        cc = _import_or_fail("factory.line.concentration")
        need(not cc.validate_frozen(final20(), [], params), "標籤正常的對照組應通過")
        for key in ("theme", "subcat"):
            for value in ([], {}, 7, True):
                sel = final20()
                sel[0][key] = value
                errors = cc.validate_frozen(sel, [], params)
                need(any("A0" in v["stock_ids"] for v in errors),
                     f"{key}={value!r} 須回報違規成員 A0")

    @direct
    def t05_veto_pending_is_not_done():
        """每位研究員須明示『已否決』或『不否決(declined)』；pending 不得冒充完成，建表拒絕凍結。"""
        bq = _load_tool("tools/build_quarter_watchlist.py")
        done = {"Tim": "vetoed", "Grace": "declined", "Joe": "declined", "Eric": "vetoed"}
        need(bq.vetoes_complete(done) is True, "四人皆 vetoed／declined → 完成")
        need(bq.vetoes_complete(dict(done, Joe="pending")) is False, "任一 pending → 未完成")
        need(bq.vetoes_complete({"Tim": "vetoed"}) is False, "缺人 → 未完成")


# =================================================================== T13 誤讀 preview（首季）＋ 凍結檔有效性
def t13():
    _section("T13 誤讀 preview 檔（首季無上一季；02 P0-5）")

    @direct
    def t13_preview_equals_missing_first_quarter():
        """status=preview 視同缺檔；首季無上一季 → members=[]、fallback=true（不是『走上季 fallback』）。"""
        ql = _import_or_fail("factory.line.quarter_pool")
        with tempfile.TemporaryDirectory() as td:
            p = _write(td, "2027Q1.preview.json", _frozen_doc(QUARTER_IDS, status="preview"))
            wl = _load_wl(ql, p, None)
            need(wl["fallback"] is True and wl["members"] == [], "preview 須視同缺檔且首季為空池")
            need(wl.get("warnings"), "須有 warning 記原因")

    @direct
    def t13_missing_file_first_quarter_is_empty_not_error():
        """T11：缺檔且無上一季 → 精選空池、fallback=true、主流程不中斷（不拋例外）。"""
        ql = _import_or_fail("factory.line.quarter_pool")
        wl = _load_wl(ql, os.path.join(tempfile.gettempdir(), "no_such_2027Q1.json"), None)
        need(wl["fallback"] is True and wl["members"] == [], "缺檔首季應為空池 fallback")

    @direct
    def t13_preview_filename_with_frozen_status_rejected():
        """雙重檢查：檔名為 .preview.json 即使 status 被改成 frozen 也拒絕。"""
        ql = _import_or_fail("factory.line.quarter_pool")
        with tempfile.TemporaryDirectory() as td:
            doc = _frozen_doc(QUARTER_IDS)
            normal = _write(td, "2027Q1.json", doc)
            need(_load_wl(ql, normal)["fallback"] is False, "同內容正式檔應通過")
            p = _write(td, "2027Q1.preview.json", doc)
            wl = _load_wl(ql, p)
            need(wl["fallback"] is True and wl["members"] == [] and wl["source"] == "none",
                 "preview 檔名不得被當正式凍結檔")
            status_only = _write(td, "other.json", _frozen_doc(QUARTER_IDS, status="preview"))
            need(_load_wl(ql, status_only)["fallback"] is True, "一般檔名仍須查核 preview 狀態")

    @direct
    def t13_frozen_without_approval_rejected():
        """approved.rules_by 為空 → 拒絕為 frozen（JW 核准紀錄缺失不得凍結）。"""
        ql = _import_or_fail("factory.line.quarter_pool")
        with tempfile.TemporaryDirectory() as td:
            p = _write(td, "2027Q1.json", _frozen_doc(QUARTER_IDS, approved={"rules_by": ""}))
            need(_load_wl(ql, p, None)["fallback"] is True, "無核准來源不得視為凍結")

    @direct
    def t13_tampered_content_hash_rejected():
        """T12：內容被竄改（content_hash 不符）→ fallback＋warning。"""
        ql = _import_or_fail("factory.line.quarter_pool")
        with tempfile.TemporaryDirectory() as td:
            doc = _frozen_doc(QUARTER_IDS)
            doc["members"][3]["stock_id"] = "9999"                            # 竄改一檔，雜湊不更新
            p = _write(td, "2027Q1.json", doc)
            wl = _load_wl(ql, p, None)
            need(wl["fallback"] is True and wl.get("warnings"), "雜湊不符須 fallback＋warning")

    @direct
    def t13_hash_scope():
        ql = _import_or_fail("factory.line.quarter_pool")
        doc = _frozen_doc(QUARTER_IDS)
        need(ql.validate_doc(doc, TODAY) == [], "有效基準樣本應通過")
        preview = _frozen_doc(QUARTER_IDS, status="preview")
        old = {k: doc[k] for k in ("members", "params", "preregistration", "base_date")}
        old_hash = hashlib.sha256(json.dumps(old, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        for changed in (dict(doc, quarter="2027Q2"), dict(preview, status="frozen"),
                        dict(doc, effective_from="2027-01-05"), dict(doc, content_hash="sha256:"+old_hash),
                        dict(doc, approval_ref=dict(doc["approval_ref"], file="other")),
                        dict(doc, universe_ref=dict(doc["universe_ref"], file="other"))):
            need("content_hash_mismatch" in ql.validate_doc(changed, TODAY), "異動應破壞雜湊")

    @direct
    def t13_corrupt_json_does_not_crash():
        """T12：JSON 截斷／損壞 → fallback，不拋例外。"""
        ql = _import_or_fail("factory.line.quarter_pool")
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "2027Q1.json")
            with open(p, "w", encoding="utf-8") as f:
                f.write('{"schema": "watchlist.v1", "members": [')
            need(_load_wl(ql, p, None)["fallback"] is True, "損壞檔須 fallback")


# =================================================================== P0-04 下游分流（06 §三）
def p004():
    _section("P0-04 pool_scheme 分流（06 §三；T15 配套）")
    legacy_cards = {K.LEGACY_KEY_OCEAN: [_card("4001", "買入加碼")]}

    def report(pools, scheme=None):
        r = {"last_updated": "2027-01-03", "pools": pools, "theme_watch": {}}
        if scheme is not None:
            r["pool_scheme"] = scheme
        return r

    def rows(rep):
        return RL.rows_from_report(rep, "2027-01-03", "abc123")

    @direct
    def p004_missing_scheme_only_legacy_keys_ok():
        """缺 pool_scheme 且只有已知舊鍵 → 走舊版，不報錯，主身分以 LEGACY 常數重算。"""
        r = rows(report(copy.deepcopy(legacy_cards)))
        need(r and r[0]["pool_scheme"] is None and r[0]["primary_pool"] == K.LEGACY_KEY_OCEAN, "舊戰報應走舊版")
        need(K.scheme_constants(None)[0] is K.LEGACY_POOL_LAYERS, "缺欄位＝LEGACY 常數")
        need(K.scheme_constants(K.POOL_SCHEME)[0] is K.POOL_LAYERS, "2027Q1＝新常數")

    @direct
    def p004_same_key_peshen_segmented_by_scheme():
        """『🌟 彼神黃金魚池』新舊同鍵：戰報列帶 pool_scheme，下游可分段（不跨段合併績效）。"""
        old = rows(report({K.LEGACY_KEY_PESHEN: [_card("4002")]}))
        new = rows(report({K.KEY_SELF: [_card("4002")]}, scheme=K.POOL_SCHEME))
        need(K.LEGACY_KEY_PESHEN == K.KEY_SELF, "前提：新舊同鍵")
        need(old[0]["pool_scheme"] is None and new[0]["pool_scheme"] == K.POOL_SCHEME, "兩段須可由 pool_scheme 區分")

    @direct
    def p004_missing_scheme_with_new_keys_rejected():
        """缺 pool_scheme 卻混入新鍵 → 明確拒絕（不猜測、不誤分類）。"""
        try:
            rows(report({K.KEY_QUARTER: [_card("4003")], K.LEGACY_KEY_OCEAN: [_card("4001")]}))
        except (ValueError, KeyError):
            return
        raise AssertionError("缺 pool_scheme 且含新鍵應拒絕，但被靜默接受")

    @direct
    def p004_scheme_with_legacy_keys_rejected():
        """pool_scheme=2027Q1 卻含舊鍵（版本與鍵矛盾）→ 明確拒絕。"""
        try:
            rows(report({K.LEGACY_KEY_JIEFU: [_card("4004")]}, scheme=K.POOL_SCHEME))
        except (ValueError, KeyError):
            return
        raise AssertionError("版本與鍵矛盾應拒絕，但被靜默接受")


def main():
    print("2027Q1 P0 預期結果（X-01）測試")
    t01()
    t02()
    t05()
    t13()
    p004()
    n = {s: sum(1 for r in RESULTS if r[0] == s) for s in ("PASS", "XFAIL", "XPASS", "FAIL")}
    print("\n" + "=" * 64)
    print(f"PASS {n['PASS']}｜XFAIL（預期失敗，未實作）{n['XFAIL']}｜XPASS（須移除標記）{n['XPASS']}｜FAIL {n['FAIL']}")
    print("XFAIL 項依 P0 編號：" + "、".join(sorted({r[1].split('[')[1].rstrip(']') for r in RESULTS if r[0] == 'XFAIL'})))
    bad = n["FAIL"] + n["XPASS"]
    print("結果：" + ("全部符合預期（無非預期失敗）" if bad == 0 else f"有 {bad} 項非預期結果"))
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
