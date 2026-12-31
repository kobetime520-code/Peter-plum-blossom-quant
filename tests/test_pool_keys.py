"""
tests/test_pool_keys.py — 2027Q1 魚池重設計 L1 骨架＋RT5／RT6 新舊鍵相容（right_tech_spec.md §10.1）

性質：全離線、零 API、零網路。
  K1–K6   factory/pool_keys.py 常數（新分層、LEGACY 凍結、名單快照、舊→新對照、手打鍵 grep）
  P1–P3   factory/line/pool_identity.py（參數化主身分、pool_meta、legacy_pool_of）
  W1–W2   radar 包裝與 LEGACY 一致（L7 前 radar 仍輸出 V9.8 舊鍵）
  RT6     aftersales/replay_loader.py：舊戰報走 LEGACY、新戰報走新常數
  RT5     grace_theme_gen.py：新格式（卡娃移入 theme_watch「被動元件」）與舊格式產出一致
執行：python tests/run_all.py     （或 python tests/test_pool_keys.py）
"""
import copy
import json
import os
import re
import sys
import tempfile

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from factory import pool_keys as K  # noqa: E402
from factory.line import pool_identity as PI  # noqa: E402

_checks = 0


def ok(cond, msg):
    global _checks
    _checks += 1
    if not cond:
        raise AssertionError(msg)
    print(f"  ✅ {msg}")


def _section(t):
    print(f"\n── {t} " + "─" * max(4, 60 - len(t) * 2))


def _fixture_report():
    with open(os.path.join(ROOT, "tests", "fixtures", "golden_v98.json"), encoding="utf-8") as f:
        return json.load(f)["inputs"]["report"]


# ---------------------------------------------------------------- K
def test_keys():
    _section("K1 新分層")
    ok(set(K.POOL_LAYERS) == set(K.POOL_PRIORITY) == set(K.POOL_DISPLAY_NAMES)
       == set(K.POOL_CAPS) == set(K.POOL_SIGNAL_MODE), "新分層五表同鍵")
    ok(len(K.POOL_LAYERS) == 8, "新池鍵 8 個（含 theme_watch）")
    ok(sorted(K.POOL_PRIORITY.values()) == list(range(1, 9)), "優先序 1–8 不重複")
    ok(set(K.POOL_LAYERS.values()) <= K.LAYERS_VALID, "層皆合法（含 universe）")
    ok([K.POOL_PRIORITY[k] for k in K.POOL_LAYERS] == list(range(1, 9)), "宣告順序＝主身分序")
    ok(K.POOL_LAYERS[K.KEY_UNIVERSE] == "universe" and K.KEY_UNIVERSE == "theme_watch", "題材宇宙在頂層 theme_watch")
    ok(K.KEY_UNIVERSE not in K.POOLS_IN_REPORT and len(K.POOLS_IN_REPORT) == 7, "pools 內輸出 7 個新鍵")
    ok(K.POOL_SIGNAL_MODE[K.KEY_THEME_LINE] == "shadow", "題材輪動預設影子訊號（JW 12-14 D3）")
    ok(K.POOL_SIGNAL_MODE[K.KEY_QUARTER] == "live", "季度精選正式訊號（JW 12-14 D1）")
    ok(K.POOL_SIGNAL_MODE[K.KEY_RESERVE] == K.POOL_SIGNAL_MODE[K.KEY_MIGRATION] == "none", "候補／遷移觀察 price-only")
    ok(K.KEY_SELF == "🌟 彼神黃金魚池", "自選沿用原鍵（P1）")

    _section("K2 LEGACY 與 V9.8（1dc2044）逐字相同")
    v98_layers = {
        "🔥 姊夫爆發小魚池": "hedge", "🍁 楓大永動魚池": "core", "🌟 彼神黃金魚池": "core",
        "theme_watch": "tactical", "🃏 被動卡娃魚池": "tactical", "🌊 汪洋大魚": "tactical",
        "🔭 測試員觀察水域": "watch", "🐅 三日成猛虎水池": "tag",
    }
    v98_priority = {
        "🔥 姊夫爆發小魚池": 1, "🍁 楓大永動魚池": 2, "🌟 彼神黃金魚池": 2, "theme_watch": 3,
        "🃏 被動卡娃魚池": 3, "🌊 汪洋大魚": 4, "🔭 測試員觀察水域": 5, "🐅 三日成猛虎水池": None,
    }
    v98_display = {"🔭 測試員觀察水域": "🔭 題材候補區", "theme_watch": "🔗 題材觀察池"}
    ok(K.LEGACY_POOL_LAYERS == v98_layers and list(K.LEGACY_POOL_LAYERS) == list(v98_layers),
       "LEGACY_POOL_LAYERS 值與宣告順序同 V9.8")
    ok(K.LEGACY_POOL_PRIORITY == v98_priority, "LEGACY_POOL_PRIORITY 同 V9.8")
    ok(K.LEGACY_DISPLAY_NAMES == v98_display, "LEGACY_DISPLAY_NAMES 同 V9.8")

    _section("K3 LEGACY_MEMBERSHIP 名單快照")
    m = K.LEGACY_MEMBERSHIP
    ok([len(m[k]) for k in (K.LEGACY_KEY_MAPLE, K.LEGACY_KEY_PESHEN, K.LEGACY_KEY_TESTER,
                            K.LEGACY_KEY_JIEFU, K.LEGACY_KEY_KAWA, K.LEGACY_KEY_THEME_WATCH)]
       == [8, 7, 14, 4, 13, 55], "楓大 8／彼神 7／測試員 14／姊夫 4／卡娃 13／題材 55")
    ok(all(len(v) == len(set(v)) for v in m.values()), "各名單無重複代碼")
    import radar
    ok(m[K.LEGACY_KEY_MAPLE] == radar.POOL_SETTINGS["🍁 楓大永動魚池"], "楓大＝radar 現值")
    ok(m[K.LEGACY_KEY_PESHEN] == radar.POOL_SETTINGS["🌟 彼神黃金魚池"], "彼神＝radar 現值")
    ok(m[K.LEGACY_KEY_TESTER] == radar.POOL_SETTINGS["🔭 測試員觀察水域"], "測試員＝radar 現值")
    ok(m[K.LEGACY_KEY_JIEFU] == list(radar.JIEFU_ETF_POOL), "姊夫＝radar 現值")
    ok(m[K.LEGACY_KEY_KAWA] == [s for t in radar.PASSIVE_KAWA_TIERS.values() for s in t], "卡娃＝radar 現值")
    ok(m[K.LEGACY_KEY_THEME_WATCH] == radar._theme_watch_sids(), "題材 55＝radar THEME_WATCH 現值")

    _section("K4／K5 舊→新對照、新舊鍵集合")
    ok(set(K.LEGACY_TO_NEW) == set(K.LEGACY_KEYS) and len(K.LEGACY_KEYS) == 8, "LEGACY_TO_NEW 覆蓋 7 舊池鍵＋theme_watch")
    ok(K.LEGACY_TO_NEW[K.LEGACY_KEY_JIEFU] == [K.KEY_HEDGE], "姊夫 → 避險")
    ok(K.LEGACY_TO_NEW[K.LEGACY_KEY_KAWA] == [K.KEY_UNIVERSE], "卡娃 → 題材宇宙")
    ok(set(K.LEGACY_KEYS) & set(K.POOL_LAYERS) == {K.KEY_SELF, K.KEY_UNIVERSE},
       "新舊鍵只在彼神／theme_watch 重疊")
    ok(K.scheme_constants(None) == (K.LEGACY_POOL_LAYERS, K.LEGACY_POOL_PRIORITY), "無 pool_scheme → LEGACY")
    ok(K.scheme_constants("2027Q1") == (K.POOL_LAYERS, K.POOL_PRIORITY), "2027Q1 → 新常數")

    _section("K6 手打池鍵")
    ok("️" in K.KEY_HEDGE and "️" in K.KEY_MIGRATION, "🛡️／🗂️ 含 U+FE0F")
    new_only = [k for k in K.POOL_LAYERS if k not in K.LEGACY_KEYS]
    bare = [k.replace("️", "") for k in new_only]
    offenders = []
    for dp, dns, fns in os.walk(ROOT):
        dns[:] = [d for d in dns if d not in (".git", "_archive", "_dryrun", ".claude", "__pycache__")]
        for fn in fns:
            if not fn.endswith(".py"):
                continue
            p = os.path.join(dp, fn)
            if os.path.normpath(p) == os.path.normpath(os.path.join(ROOT, "factory", "pool_keys.py")):
                continue
            with open(p, encoding="utf-8", errors="replace") as f:
                txt = f.read()
            if any(k in txt for k in new_only + bare):
                offenders.append(os.path.relpath(p, ROOT))
    ok(not offenders, f"新池鍵字串只出現在 factory/pool_keys.py（違規：{offenders}）")


# ---------------------------------------------------------------- P
def _card(sid):
    return {"stock_id": sid}


def test_identity():
    _section("P1／P2 參數化主身分（新常數）")
    pools = {k: [] for k in K.POOLS_IN_REPORT}
    pools[K.KEY_HEDGE] = [_card("A")]
    pools[K.KEY_SELF] = [_card("A"), _card("B")]
    pools[K.KEY_QUARTER] = [_card("B"), _card("C")]
    pools[K.KEY_THEME_LINE] = [_card("C"), _card("D")]
    pools[K.KEY_MOMENTUM] = [_card("D"), _card("E")]
    pools[K.KEY_RESERVE] = [_card("F")]
    pools[K.KEY_MIGRATION] = [_card("F"), _card("G")]
    tw = {"封測": {"stocks": [_card("E"), _card("H")]}}
    pr = PI.assign_primary_pool(pools, tw, K.POOL_LAYERS, K.POOL_PRIORITY, K.KEY_UNIVERSE)
    ok(pr["A"] == K.KEY_HEDGE, "避險＋自選 → 避險")
    ok(pr["B"] == K.KEY_SELF, "自選＋精選 → 自選")
    ok(pr["C"] == K.KEY_QUARTER, "精選＋題材輪動 → 精選")
    ok(pr["D"] == K.KEY_THEME_LINE, "題材輪動＋動能 → 題材輪動")
    ok(pr["E"] == K.KEY_MOMENTUM, "動能＋題材宇宙 → 動能")
    ok(pr["F"] == K.KEY_RESERVE and pr["G"] == K.KEY_MIGRATION, "候補＞遷移觀察")
    ok(pr["H"] == K.KEY_UNIVERSE, "只在題材宇宙 → theme_watch")
    all_cards = [c for v in pools.values() for c in v] + tw["封測"]["stocks"]
    ok(all(c["primary_pool"] == pr[c["stock_id"]] for c in all_cards), "每張卡就地寫入同一主身分")
    ok(PI.assign_primary_pool(pools, tw, K.POOL_LAYERS, K.POOL_PRIORITY, K.KEY_UNIVERSE) == pr, "冪等")
    try:
        PI.assign_primary_pool({K.LEGACY_KEY_MAPLE: [_card("X")]}, None, K.POOL_LAYERS, K.POOL_PRIORITY)
        raised = False
    except ValueError:
        raised = True
    ok(raised, "新常數下出現舊鍵（楓大）→ ValueError")

    _section("P1b pool_meta")
    meta_old = PI.build_pool_meta(K.LEGACY_POOL_LAYERS, K.LEGACY_POOL_PRIORITY, K.LEGACY_DISPLAY_NAMES)
    ok(all(set(v) == {"layer", "display_name", "priority"} for v in meta_old.values()), "舊格式 pool_meta 三欄")
    meta_new = PI.build_pool_meta(K.POOL_LAYERS, K.POOL_PRIORITY, K.POOL_DISPLAY_NAMES,
                                  K.POOL_CAPS, K.POOL_SIGNAL_MODE, K.LEGACY_TO_NEW)
    ok(meta_new[K.KEY_HEDGE]["legacy_from"] == [K.LEGACY_KEY_JIEFU], "避險 legacy_from＝姊夫")
    ok(meta_new[K.KEY_MOMENTUM]["cap"] == 12 and meta_new[K.KEY_MIGRATION]["cap"] is None, "cap 帶入")
    ok(meta_new[K.KEY_THEME_LINE]["signal_mode"] == "shadow", "signal_mode 帶入")

    _section("P3 legacy_pool_of")
    lp = lambda sid, mom=False: PI.legacy_pool_of(sid, K.LEGACY_MEMBERSHIP, K.LEGACY_POOL_PRIORITY, mom)
    ok(lp("2308") == K.LEGACY_KEY_MAPLE, "2308（楓大＋題材）→ 楓大")
    ok(lp("4716") == K.LEGACY_KEY_PESHEN, "4716（彼神＋題材）→ 彼神")
    ok(lp("2327") == K.LEGACY_KEY_MAPLE, "2327（楓大＋卡娃）→ 楓大")
    ok(lp("00923") == K.LEGACY_KEY_MAPLE, "00923 → 楓大")
    ok(lp("00635U") == K.LEGACY_KEY_JIEFU, "00635U → 姊夫")
    ok(lp("4749") == K.LEGACY_KEY_THEME_WATCH, "4749（測試員＋題材）→ 題材（序 3 優於 5）")
    ok(lp("6173") == K.LEGACY_KEY_KAWA, "6173 → 卡娃")
    ok(lp("9999") == "", "新進代碼 → 空字串")
    ok(lp("9999", True) == K.LEGACY_KEY_OCEAN, "不在固定名單但在動能 → 汪洋")
    ok(lp("2308", True) == K.LEGACY_KEY_MAPLE, "固定名單優先於動能")
    ok(set(K.LEGACY_DISPLAY_SHORT) == set(K.LEGACY_KEYS), "LEGACY_DISPLAY_SHORT 覆蓋舊鍵")


# ---------------------------------------------------------------- W
def test_radar_wrapper():
    _section("W1／W2 radar 包裝（L7 前仍為 V9.8 語意）")
    import radar
    ok(radar.POOL_LAYERS == K.LEGACY_POOL_LAYERS and radar.POOL_PRIORITY == K.LEGACY_POOL_PRIORITY,
       "radar 現行分層＝LEGACY（L7 前不換鍵）")
    rep_a, rep_b = _fixture_report(), _fixture_report()
    pa = radar._assign_primary_pool(rep_a["pools"], rep_a["theme_watch"])
    pb = PI.assign_primary_pool(rep_b["pools"], rep_b["theme_watch"],
                                K.LEGACY_POOL_LAYERS, K.LEGACY_POOL_PRIORITY, K.LEGACY_KEY_THEME_WATCH)
    ok(pa == pb and rep_a == rep_b, "radar._assign_primary_pool ＝ 參數化函式＋LEGACY（12-10 戰報）")
    ok(radar._build_pool_meta() == PI.build_pool_meta(K.LEGACY_POOL_LAYERS, K.LEGACY_POOL_PRIORITY,
                                                      K.LEGACY_DISPLAY_NAMES), "radar._build_pool_meta 不變")


# ---------------------------------------------------------------- RT6
def _to_new_format(rep):
    """手造 2027Q1 戰報：卡娃移入 theme_watch["被動元件"]、楓大→精選、測試員→候補、汪洋→動能、姊夫→避險。"""
    new = copy.deepcopy(rep)
    pools = new["pools"]
    for c in pools.get(K.LEGACY_KEY_KAWA, []):
        c.pop("primary_pool", None)
    new["theme_watch"][K.UNIVERSE_PASSIVE_THEME] = {"icon": "🃏", "stocks": pools.pop(K.LEGACY_KEY_KAWA, [])}
    ren = {K.LEGACY_KEY_JIEFU: K.KEY_HEDGE, K.LEGACY_KEY_MAPLE: K.KEY_QUARTER,
           K.LEGACY_KEY_TESTER: K.KEY_RESERVE, K.LEGACY_KEY_OCEAN: K.KEY_MOMENTUM}
    new["pools"] = {ren.get(k, k): v for k, v in pools.items() if k != K.LEGACY_KEY_TIGER}
    for k in K.POOLS_IN_REPORT:
        new["pools"].setdefault(k, [])
    new["pool_scheme"] = K.POOL_SCHEME
    for _, cards in new["pools"].items():
        for c in cards:
            c.pop("primary_pool", None)
    for t in new["theme_watch"].values():
        for c in t["stocks"]:
            c.pop("primary_pool", None)
    return new


def test_replay_loader():
    _section("RT6 replay_loader 新舊鍵並存")
    from aftersales import replay_loader as L
    old = _fixture_report()
    for _, _, c in L.iter_cards(old):
        c.pop("primary_pool", None)
    rows_old = L.rows_from_report(old, "2026-12-10", "aaaa")
    ok(all(r["primary_pool_source"] == "recomputed" for r in rows_old), "舊戰報全數重算")
    ok(all(r["primary_pool"] is not None for r in rows_old if r["pool_norm"] != L.TIGER),
       "舊戰報（無 pool_scheme）走 LEGACY：非猛虎卡主身分皆非 None")
    pp = {r["stock_id"]: r["primary_pool"] for r in rows_old}
    if "2308" in pp:
        ok(pp["2308"] == K.LEGACY_KEY_MAPLE, "舊戰報 2308 主身分＝楓大")
    ok(all(r["pool_scheme"] is None for r in rows_old), "舊戰報 pool_scheme 欄為 None")

    # 若誤用新常數重算舊戰報，主身分會失真（RT6 反例，確認測試有鑑別力）
    wrong = L.recompute_primary_pools([(pk, c) for pk, _, c in L.iter_cards(old)], K.POOL_SCHEME)
    ok(any(v is None for v in wrong.values()), "反例：舊戰報誤用新常數 → 出現 None（守門有效）")

    new = _to_new_format(_fixture_report())
    rows_new = L.rows_from_report(new, "2026-12-31", "bbbb")
    ok(all(r["pool_scheme"] == K.POOL_SCHEME for r in rows_new), "新戰報 pool_scheme 欄＝2027Q1")
    ok(all(r["primary_pool"] in K.POOL_LAYERS for r in rows_new), "新戰報主身分皆為新池鍵")
    ppn = {r["stock_id"]: r["primary_pool"] for r in rows_new}
    if "2308" in ppn:
        ok(ppn["2308"] == K.KEY_QUARTER, "新戰報 2308（精選＋題材宇宙）→ 精選")
    if "6173" in ppn:
        ok(ppn["6173"] == K.KEY_UNIVERSE, "新戰報 6173（被動元件）→ theme_watch")
    ok(any(r["is_display_only"] for r in rows_new if r["pool_norm"] == K.KEY_RESERVE) or
       not new["pools"][K.KEY_RESERVE], "候補池列為 display-only")
    ok(K.KEY_MOMENTUM in L.MOMENTUM_KEYS and L.OCEAN in L.MOMENTUM_KEYS, "MOMENTUM_KEYS＝汪洋＋動能")
    ok(L.FIXED_POOLS[:4] == (K.LEGACY_KEY_JIEFU, K.LEGACY_KEY_MAPLE, K.LEGACY_KEY_PESHEN, K.LEGACY_KEY_TESTER),
       "FIXED_POOLS 舊四池順序不變")
    s = L.summarize(rows_old + rows_new)
    ok(s["momentum_buy_cards"] >= s["ocean_buy_cards"], "momentum_* 合併舊汪洋＋新動能")


# ---------------------------------------------------------------- RT5
def _run_grace(plum):
    import grace_theme_gen as gtg
    cwd = os.getcwd()
    with tempfile.TemporaryDirectory() as td:
        with open(os.path.join(td, gtg.PLUM_FILE), "w", encoding="utf-8") as f:
            json.dump(plum, f, ensure_ascii=False)
        os.chdir(td)
        try:
            gtg.main()
            p = os.path.join(td, gtg.OUTPUT_FILE)
            if not os.path.exists(p):
                return None
            with open(p, encoding="utf-8") as f:
                return json.load(f)
        finally:
            os.chdir(cwd)


def _strip_time(d):
    d = copy.deepcopy(d)
    for k in ("generated_at", "last_updated", "updated_at"):
        d.pop(k, None)
    return d


def test_grace():
    _section("RT5 grace_theme_gen 新舊格式")
    import grace_theme_gen as gtg
    old = _fixture_report()
    new = _to_new_format(_fixture_report())
    ok(gtg._passive_source(old)[1] is False and gtg._passive_source(old)[0], "舊格式由 pools 卡娃鍵取得")
    src, from_tw = gtg._passive_source(new)
    ok(from_tw and len(src) == len(old["pools"][K.LEGACY_KEY_KAWA]), "新格式改由 theme_watch「被動元件」取得")
    ok(gtg._passive_source({"pools": {}, "theme_watch": {}}) == ([], False), "兩者皆無 → 空（終止）")
    out_old = _run_grace(old)
    out_new = _run_grace(new)
    ok(out_old is not None and out_new is not None, "新舊格式皆產出 grace_theme_data（01-01 06:00 不會終止）")
    ok(out_old.get("tiers") == out_new.get("tiers"), "被動元件 tiers 新舊一致")
    names_old = [t.get("name") for t in out_old.get("themes", [])]
    names_new = [t.get("name") for t in out_new.get("themes", [])]
    ok(names_old == names_new and names_new.count(gtg.PASSIVE_THEME) <= 1, "題材區塊相同、被動元件不重複")


def main():
    test_keys()
    test_identity()
    test_radar_wrapper()
    test_replay_loader()
    test_grace()
    print(f"\n✅ 2027Q1 池鍵骨架／新舊鍵相容：{_checks} 項全過")
    return _checks


if __name__ == "__main__":
    main()
