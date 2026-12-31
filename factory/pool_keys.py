"""factory/pool_keys.py — 魚池池鍵、分層、主身分序的唯一正本（2027Q1 魚池重設計 L1）

規格：docs/2027Q1_impl/right_tech_spec.md §1–§2（Right 2026-12-14 v1）。

規則：
  - 任何程式不得手打池鍵字串，一律引用本檔常數（🛡️ 含 U+FE0F 變體選擇符，手打易錯）。
    tests/test_pool_keys.py K6 以 grep 斷言新池鍵字串只出現在本檔。
  - 本檔只放「鍵與分層」；現行名單（POOL_SETTINGS、THEME_WATCH、JIEFU_ETF_PARAMS）仍以 radar.py 為正本（F1／P11）。
  - LEGACY_* 為 V9.8（radar.py 1dc2044）現值的逐字快照，**凍結，不得再改**：
    歷史回放（aftersales/replay_loader.py）與 V9.8 黃金樣本靠它重算舊戰報的主身分。
  - 新鍵在 L7（radar 整合）前不會出現在戰報；radar.py 目前仍輸出 V9.8 舊鍵。

純常數、零 I/O；import 時斷言分層一致性。
"""
from factory.config import QUARTER_SIGNAL_MODE, THEME_LINE_LIVE

# =====================================================================
# 2027Q1 新池鍵（§1.1）
# =====================================================================
KEY_HEDGE = "\U0001F6E1️ 避險"          # 🛡️ 避險（含 U+FE0F）
KEY_SELF = "\U0001F31F 彼神黃金魚池"          # 🌟 自選（P1：沿用原鍵）
KEY_QUARTER = "\U0001F9ED 季度精選"           # 🧭
KEY_THEME_LINE = "\U0001F517 題材輪動"        # 🔗
KEY_MOMENTUM = "\U0001F30A 動能"              # 🌊
KEY_RESERVE = "\U0001F52D 候補"               # 🔭
KEY_MIGRATION = "\U0001F5C2️ 遷移觀察"   # 🗂️（含 U+FE0F；2027Q2 切換時移入 legacy）
KEY_UNIVERSE = "theme_watch"                  # 題材宇宙：戰報頂層，不在 pools 內

# 宣告順序＝同優先序時的勝出順序，也是前端分組順序
POOL_LAYERS = {
    KEY_HEDGE: "hedge",
    KEY_SELF: "core",
    KEY_QUARTER: "core",
    KEY_THEME_LINE: "tactical",
    KEY_MOMENTUM: "tactical",
    KEY_RESERVE: "watch",
    KEY_MIGRATION: "watch",
    KEY_UNIVERSE: "universe",
}
# 主身分序（§1.2）：避險 1 ＞ 自選 2 ＞ 精選 3 ＞ 題材輪動 4 ＞ 動能 5 ＞ 候補 6 ＞ 遷移觀察 7 ＞ 題材宇宙 8
POOL_PRIORITY = {
    KEY_HEDGE: 1,
    KEY_SELF: 2,
    KEY_QUARTER: 3,
    KEY_THEME_LINE: 4,
    KEY_MOMENTUM: 5,
    KEY_RESERVE: 6,
    KEY_MIGRATION: 7,
    KEY_UNIVERSE: 8,
}
POOL_DISPLAY_NAMES = {
    KEY_HEDGE: KEY_HEDGE,
    KEY_SELF: "\U0001F31F 彼神黃金（自選）",
    KEY_QUARTER: KEY_QUARTER,
    KEY_THEME_LINE: KEY_THEME_LINE,
    KEY_MOMENTUM: KEY_MOMENTUM,
    KEY_RESERVE: KEY_RESERVE,
    KEY_MIGRATION: "\U0001F5C2️ 遷移觀察（至 03-31）",
    KEY_UNIVERSE: "\U0001F9EC 題材宇宙",
}
# 上限：None＝不設；自選 12 只警示不截斷（SELF_POOL_MAX）
POOL_CAPS = {
    KEY_HEDGE: 4,
    KEY_SELF: 12,
    KEY_QUARTER: 20,
    KEY_THEME_LINE: 8,
    KEY_MOMENTUM: 12,
    KEY_RESERVE: 20,
    KEY_MIGRATION: None,
    KEY_UNIVERSE: 68,
}
# 訊號模式：live／shadow／none（精選依 QUARTER_SIGNAL_MODE、題材輪動依 THEME_LINE_LIVE）
POOL_SIGNAL_MODE = {
    KEY_HEDGE: "live",
    KEY_SELF: "live",
    KEY_QUARTER: QUARTER_SIGNAL_MODE,
    KEY_THEME_LINE: "live" if THEME_LINE_LIVE else "shadow",
    KEY_MOMENTUM: "live",
    KEY_RESERVE: "none",
    KEY_MIGRATION: "none",
    KEY_UNIVERSE: "none",
}
# 2027Q1 輸出於 pools 內的池鍵（空池一律輸出 []）
POOLS_IN_REPORT = tuple(k for k in POOL_LAYERS if k != KEY_UNIVERSE)

POOL_SCHEME = "2027Q1"            # 戰報頂層 pool_scheme（下游據此分流新舊格式；舊戰報無此欄位）
SCHEMA_VERSION = "10.0-pools"     # 戰報頂層 schema_version
UNIVERSE_PASSIVE_THEME = "被動元件"  # 題材宇宙第七題材（原 🃏 被動卡娃魚池）

LAYERS_VALID = {"hedge", "core", "tactical", "watch", "universe", "tag"}

# =====================================================================
# V9.8 舊池鍵（凍結，不得再改；radar.py 1dc2044 第 216–241 行逐字快照）
# =====================================================================
LEGACY_KEY_JIEFU = "\U0001F525 姊夫爆發小魚池"        # 🔥
LEGACY_KEY_MAPLE = "\U0001F341 楓大永動魚池"          # 🍁
LEGACY_KEY_PESHEN = "\U0001F31F 彼神黃金魚池"         # 🌟（與 KEY_SELF 同鍵）
LEGACY_KEY_TESTER = "\U0001F52D 測試員觀察水域"       # 🔭
LEGACY_KEY_TIGER = "\U0001F405 三日成猛虎水池"        # 🐅
LEGACY_KEY_OCEAN = "\U0001F30A 汪洋大魚"              # 🌊
LEGACY_KEY_KAWA = "\U0001F0CF 被動卡娃魚池"           # 🃏
LEGACY_KEY_THEME_WATCH = "theme_watch"

LEGACY_KEYS = (LEGACY_KEY_JIEFU, LEGACY_KEY_MAPLE, LEGACY_KEY_PESHEN, LEGACY_KEY_TESTER,
               LEGACY_KEY_TIGER, LEGACY_KEY_OCEAN, LEGACY_KEY_KAWA, LEGACY_KEY_THEME_WATCH)

LEGACY_POOL_LAYERS = {
    LEGACY_KEY_JIEFU: "hedge",
    LEGACY_KEY_MAPLE: "core",
    LEGACY_KEY_PESHEN: "core",
    LEGACY_KEY_THEME_WATCH: "tactical",
    LEGACY_KEY_KAWA: "tactical",
    LEGACY_KEY_OCEAN: "tactical",
    LEGACY_KEY_TESTER: "watch",
    LEGACY_KEY_TIGER: "tag",
}
LEGACY_POOL_PRIORITY = {
    LEGACY_KEY_JIEFU: 1,
    LEGACY_KEY_MAPLE: 2,
    LEGACY_KEY_PESHEN: 2,
    LEGACY_KEY_THEME_WATCH: 3,
    LEGACY_KEY_KAWA: 3,
    LEGACY_KEY_OCEAN: 4,
    LEGACY_KEY_TESTER: 5,
    LEGACY_KEY_TIGER: None,
}
LEGACY_DISPLAY_NAMES = {
    LEGACY_KEY_TESTER: "\U0001F52D 題材候補區",
    LEGACY_KEY_THEME_WATCH: "\U0001F517 題材觀察池",
}
# 卡片 legacy_source_label（前端「原：楓大」，保留一季）
LEGACY_DISPLAY_SHORT = {
    LEGACY_KEY_JIEFU: "原：姊夫",
    LEGACY_KEY_MAPLE: "原：楓大",
    LEGACY_KEY_PESHEN: "原：彼神",
    LEGACY_KEY_TESTER: "原：測試員",
    LEGACY_KEY_TIGER: "原：猛虎",
    LEGACY_KEY_OCEAN: "原：汪洋",
    LEGACY_KEY_KAWA: "原：卡娃",
    LEGACY_KEY_THEME_WATCH: "原：題材觀察",
}

# V9.8 固定名單快照（歷史快照，不是現行名單；供 legacy_pool 判定與 G5／G6 檢查）
LEGACY_MEMBERSHIP = {
    LEGACY_KEY_JIEFU: ["00635U", "00708L", "00674R", "00738U"],
    LEGACY_KEY_MAPLE: ["2308", "00923", "00910", "2327", "1785", "2344", "6155", "4532"],
    LEGACY_KEY_PESHEN: ["2484", "3221", "8182", "8289", "3042", "3675", "4716"],
    LEGACY_KEY_TESTER: ["5289", "5292", "4749", "6770", "8299", "3673", "5425", "6224",
                        "3707", "3016", "5274", "6270", "6667", "3706"],
    LEGACY_KEY_KAWA: ["6173", "3026", "2492", "6175", "2472", "2327", "2375", "6449",
                      "8042", "8163", "3090", "3537", "6432"],
    LEGACY_KEY_THEME_WATCH: [
        "2383", "6274", "6213", "2368", "3037", "8046", "3044", "1802", "1815", "5340", "5475",
        "4722", "4764",
        "2408", "2344", "2337", "8299", "3260", "3060", "2236", "4545", "1586",
        "3711", "6239", "6147", "8150", "3374", "2449", "3264", "6257",
        "3017", "3324", "3653", "6230", "2308", "2301", "6409", "3015",
        "6690", "2471", "7765", "3029", "6214", "5203", "2453", "4953", "6148",
        "1773", "4755", "4772", "4749", "1727", "5234", "1711", "4716",
    ],
}

# 舊鍵 → 新去處（§2.1；戰報 legacy_pool_map，一季）
LEGACY_TO_NEW = {
    LEGACY_KEY_JIEFU: [KEY_HEDGE],
    LEGACY_KEY_MAPLE: [KEY_SELF, KEY_QUARTER, KEY_RESERVE, KEY_MIGRATION],   # 00923／00910 → 自選；個股依建表
    LEGACY_KEY_PESHEN: [KEY_SELF],
    LEGACY_KEY_TESTER: [KEY_QUARTER, KEY_RESERVE, KEY_MIGRATION],
    LEGACY_KEY_TIGER: [KEY_MOMENTUM],                                        # 降為動能卡 persistence_badge
    LEGACY_KEY_OCEAN: [KEY_MOMENTUM],
    LEGACY_KEY_KAWA: [KEY_UNIVERSE],                                         # theme_watch["被動元件"]
    LEGACY_KEY_THEME_WATCH: [KEY_UNIVERSE],
}


def validate_pool_scheme(report):
    """依 §2.5 驗證版本與實際池鍵。共用鍵不作世代推斷。"""
    scheme = report.get("pool_scheme")
    if "pool_scheme" in report and scheme != POOL_SCHEME:
        raise ValueError(f"未知 pool_scheme: {scheme!r}")
    if "schema_version" in report and (
            scheme is None or report["schema_version"] != SCHEMA_VERSION):
        raise ValueError("pool_scheme 與 schema_version 不符")
    allowed = POOL_LAYERS if scheme == POOL_SCHEME else LEGACY_POOL_LAYERS
    pools = report.get("pools", {})
    if not isinstance(pools, dict):
        raise ValueError("pools must be a dict")
    unexpected = set(pools) - allowed.keys()
    if unexpected:
        raise ValueError(f"pool_scheme={scheme!r} 不相容池鍵: {sorted(unexpected)}")
    return scheme


def scheme_constants(scheme):
    """依戰報 pool_scheme 回傳 (pool_layers, pool_priority)。
    scheme == POOL_SCHEME → 新常數；其餘（None／缺欄位＝V9.8 舊戰報）→ LEGACY。"""
    if scheme == POOL_SCHEME:
        return POOL_LAYERS, POOL_PRIORITY
    return LEGACY_POOL_LAYERS, LEGACY_POOL_PRIORITY


# =====================================================================
# import 時斷言
# =====================================================================
def _check_layers(layers, priority, unique_priority):
    assert set(priority) == set(layers), "POOL_PRIORITY 須與 POOL_LAYERS 同鍵"
    assert set(layers.values()) <= LAYERS_VALID, f"含未知層：{set(layers.values()) - LAYERS_VALID}"
    assert all((priority[k] is None) == (v == "tag") for k, v in layers.items()), "只有 tag 層的優先序可為 None"
    if unique_priority:
        pri = [p for p in priority.values() if p is not None]
        assert len(pri) == len(set(pri)), "新架構每池優先序須唯一"


_check_layers(POOL_LAYERS, POOL_PRIORITY, unique_priority=True)
_check_layers(LEGACY_POOL_LAYERS, LEGACY_POOL_PRIORITY, unique_priority=False)
for _d in (POOL_DISPLAY_NAMES, POOL_CAPS, POOL_SIGNAL_MODE):
    assert set(_d) == set(POOL_LAYERS), "POOL_DISPLAY_NAMES／POOL_CAPS／POOL_SIGNAL_MODE 須與 POOL_LAYERS 同鍵"
assert set(POOL_SIGNAL_MODE.values()) <= {"live", "shadow", "none"}
assert set(LEGACY_TO_NEW) == set(LEGACY_KEYS) == set(LEGACY_POOL_LAYERS), "LEGACY_TO_NEW 須覆蓋全部舊鍵"
assert all(v in POOL_LAYERS for vs in LEGACY_TO_NEW.values() for v in vs), "LEGACY_TO_NEW 去處須為新池鍵"
assert set(LEGACY_MEMBERSHIP) <= set(LEGACY_POOL_LAYERS)
