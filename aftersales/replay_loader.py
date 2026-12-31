"""
aftersales/replay_loader.py — V9.9 歷史訊號回測：git 歷史戰報 → 訊號日 × 卡片表

規格正本：docs/05_Team_stock/V10_藍圖/05_V9.9_回測規劃.md（第二～四節）
架構來源：docs/05_Team_stock/V10_藍圖/02_Right_架構藍圖.md §3.1

性質：純讀取。只執行 `git log`／`git show`，不寫任何檔案、不呼叫 FinMind、不連網。

流程：
  1. `git log --format=%H %ad -- plum_blossom_data.json`（由新到舊）逐 commit `git show <hash>:plum_blossom_data.json`
  2. 解析失敗、非 dict、`pools` 非 dict → 略過並計數
  3. 訊號日＝該份戰報所有卡片（pools＋theme_watch）`price_date` 的眾數（排除空值與 `0000` 開頭）；
     眾數平手取較新的日期（決定性規則）；無任何有效日期 → 略過並計數
  4. 同一訊號日多個 commit 取最新一筆（git log 由新到舊，先見者保留）
  5. 每張卡片一列；`theme_watch`（戰報頂層，2026-10-19 起）另行展開，pool_key＝"theme_watch"

primary_pool：戰報卡片已有該鍵（V9.8 起）即沿用；否則依戰報 pool_scheme 選常數重算
（與 radar._assign_primary_pool 同規則：優先序小者勝，同序依 POOL_LAYERS 宣告順序，猛虎 tag 層不競逐）：
  - 無 pool_scheme（V9.8 以前舊戰報，含 12-30 以前）→ factory.pool_keys.LEGACY_POOL_LAYERS／LEGACY_POOL_PRIORITY
  - pool_scheme == "2027Q1"（12-31 起新戰報）→ factory.pool_keys.POOL_LAYERS／POOL_PRIORITY
  （2027Q1 L1／RT6：若只換成新常數，舊卡主身分會全變 None，V9.9 回測無聲失真。）
舊戰報的池鍵別名（自選觀察水域、汪洋大魚帶括號後綴）先正規化再套優先序；未知池鍵不參與競逐。

用法：
  python aftersales/replay_loader.py --since 2026-07-07 --summary
"""
import argparse
import json
import os
import subprocess
import sys
from collections import Counter, OrderedDict

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

# 2027Q1 L1：常數改取自 factory.pool_keys（不再 import radar，免連帶載入 yfinance／requests）
from factory.pool_keys import (  # noqa: E402
    LEGACY_KEY_JIEFU, LEGACY_KEY_MAPLE, LEGACY_KEY_PESHEN, LEGACY_KEY_TESTER,
    LEGACY_KEY_TIGER, LEGACY_KEY_OCEAN, LEGACY_KEY_KAWA, LEGACY_KEY_THEME_WATCH,
    KEY_HEDGE, KEY_QUARTER, KEY_MOMENTUM, KEY_RESERVE, KEY_MIGRATION, KEY_UNIVERSE,
    scheme_constants, validate_pool_scheme, POOL_SCHEME,
)
from factory.pool_keys import LEGACY_POOL_PRIORITY as POOL_PRIORITY  # noqa: E402  signal_backtest 的主結論池仍是舊池鍵
THEME_WATCH_POOL_KEY = LEGACY_KEY_THEME_WATCH     # 新舊同鍵（"theme_watch"）
PASSIVE_KAWA_POOL_NAME = LEGACY_KEY_KAWA

REPORT_FILE = "plum_blossom_data.json"
BUY = "買入加碼"
OCEAN = LEGACY_KEY_OCEAN
TIGER = LEGACY_KEY_TIGER
# 舊四池在前（順序不變）；2027Q1 新增季度精選（KEY_QUARTER）、避險（KEY_HEDGE）；自選與彼神同鍵，已含
LEGACY_FIXED_POOLS = (LEGACY_KEY_JIEFU, LEGACY_KEY_MAPLE, LEGACY_KEY_PESHEN, LEGACY_KEY_TESTER)
FIXED_POOLS = (*LEGACY_FIXED_POOLS, KEY_QUARTER, KEY_HEDGE)
DISPLAY_ONLY_POOLS = {PASSIVE_KAWA_POOL_NAME, THEME_WATCH_POOL_KEY, KEY_UNIVERSE, KEY_RESERVE, KEY_MIGRATION}
MOMENTUM_KEYS = {OCEAN, KEY_MOMENTUM}   # 舊汪洋＋新動能（不互相別名，見 _POOL_ALIASES 說明）

# 舊戰報池鍵別名 → 現行池鍵（只影響 pool_norm 與 primary_pool 重算；pool_key 保留原文）
# 注意：不得把 V9.8 舊鍵別名到 2027Q1 新鍵（語意不同，例如楓大≠精選）。
_POOL_ALIASES = {
    "🔭 自選觀察水域": "🔭 測試員觀察水域",   # 07-07 前舊名
}

COLUMNS = [
    "signal_date", "commit", "pool_key", "pool_norm", "stock_id", "stock_name", "action",
    "signal_paused", "price_date", "primary_pool", "primary_pool_source", "theme",
    "strength_score", "chip_signal", "inst_grade", "trend_quality", "vol_ratio", "volume",
    "rsi14", "close", "ma5", "stop_loss", "target_price",
    "regime", "score_factor", "rsi_ceiling", "is_display_only",
    "pool_scheme", "legacy_pool", "signal_mode", "line_action", "is_shadow",
]
_CARD_FIELDS = ["stock_name", "action", "signal_paused", "price_date", "strength_score",
                "chip_signal", "inst_grade", "trend_quality", "vol_ratio", "volume",
                "rsi14", "close", "ma5", "stop_loss", "target_price"]


def normalize_pool_key(key):
    if key in _POOL_ALIASES:
        return _POOL_ALIASES[key]
    if isinstance(key, str) and key.startswith(OCEAN):
        return OCEAN
    return key


def _git(repo, *args):
    r = subprocess.run(["git", *args], cwd=repo, capture_output=True)
    return r.returncode, r.stdout


def list_report_commits(repo, path=REPORT_FILE):
    """回傳 [(hash, author_date_str)]，由新到舊。"""
    code, out = _git(repo, "log", "--format=%H %ad", "--date=iso-strict", "--", path)
    if code != 0:
        raise RuntimeError(f"git log 失敗（repo={repo}）")
    rows = []
    for line in out.decode("utf-8", "replace").splitlines():
        parts = line.strip().split(" ", 1)
        if len(parts) == 2 and parts[0]:
            rows.append((parts[0], parts[1]))
    return rows


def load_report_at(repo, commit, path=REPORT_FILE):
    """讀取某 commit 的戰報；任何失敗回 None。"""
    code, out = _git(repo, "show", f"{commit}:{path}")
    if code != 0:
        return None
    try:
        return json.loads(out.decode("utf-8-sig"))
    except Exception:
        return None


def iter_cards(report):
    """逐卡產出 (pool_key, theme, card)；pools 內非 list 的池與非 dict 卡片略過。"""
    for pool_key, cards in (report.get("pools") or {}).items():
        if not isinstance(cards, list):
            continue
        for card in cards:
            if isinstance(card, dict):
                yield pool_key, None, card
    tw = report.get("theme_watch")
    if isinstance(tw, dict):
        for theme, body in tw.items():
            stocks = (body or {}).get("stocks") if isinstance(body, dict) else None
            for card in stocks or []:
                if isinstance(card, dict):
                    yield THEME_WATCH_POOL_KEY, theme, card


def signal_date_of(report):
    """卡片 price_date 眾數（排除空值與 0000 開頭）；平手取較新日期；無有效日期回 None。"""
    cnt = Counter()
    for _, _, card in iter_cards(report):
        pd_ = card.get("price_date")
        if isinstance(pd_, str) and pd_ and not pd_.startswith("0000"):
            cnt[pd_] += 1
    if not cnt:
        return None
    top = max(cnt.values())
    return max(d for d, n in cnt.items() if n == top)


def recompute_primary_pools(entries, scheme=None):
    """entries: [(pool_key, card)] → {stock_id: 主身分池鍵或 None}。同 radar._assign_primary_pool 規則。
    scheme：戰報 pool_scheme；None（舊戰報）→ LEGACY 常數，"2027Q1" → 新常數。"""
    pool_layers, pool_priority = scheme_constants(scheme)
    order = list(pool_layers)
    best = OrderedDict()
    for pool_key, card in entries:
        sid = card.get("stock_id")
        if not sid:
            continue
        best.setdefault(sid, None)
        norm = normalize_pool_key(pool_key)
        pri = pool_priority.get(norm)
        if pri is None:          # 猛虎 tag 層或未知池鍵：不競逐
            continue
        rank = (pri, order.index(norm))
        if best[sid] is None or rank < best[sid][:2]:
            best[sid] = (pri, order.index(norm), norm)
    return {sid: (v[2] if v else None) for sid, v in best.items()}


def rows_from_report(report, signal_date, commit):
    # 只在驗證副本正規化早期別名，原始 pool_key 仍保留於歷史列。
    validation_input = report
    if "pool_scheme" not in report and isinstance(report.get("pools"), dict):
        validation_input = dict(report, pools={normalize_pool_key(k): [] for k in report["pools"]})
    scheme = validate_pool_scheme(validation_input)
    regime = report.get("market_regime") if isinstance(report.get("market_regime"), dict) else {}
    cards = list(iter_cards(report))
    primary = recompute_primary_pools([(pk, c) for pk, _, c in cards], scheme)
    rows = []
    for pool_key, theme, card in cards:
        sid = card.get("stock_id")
        if "primary_pool" in card:
            pp, src = card.get("primary_pool"), "report"
        else:
            pp, src = primary.get(sid), "recomputed"
        row = {
            "signal_date": signal_date, "commit": commit,
            "pool_key": pool_key, "pool_norm": normalize_pool_key(pool_key),
            "stock_id": None if sid is None else str(sid),
            "primary_pool": pp, "primary_pool_source": src, "theme": theme,
            "regime": regime.get("regime"), "score_factor": regime.get("score_factor"),
            "rsi_ceiling": regime.get("rsi_ceiling"),
            "is_display_only": normalize_pool_key(pool_key) in DISPLAY_ONLY_POOLS,
            "pool_scheme": scheme, "legacy_pool": card.get("legacy_pool"),
            "signal_mode": card.get("signal_mode"), "line_action": card.get("line_action"),
            "is_shadow": (card.get("signal_mode") == "shadow"
                          or (scheme == POOL_SCHEME and pool_key == KEY_UNIVERSE and bool(card.get("line_action")))),
        }
        for f in _CARD_FIELDS:
            row[f] = card.get(f)
        rows.append({c: row.get(c) for c in COLUMNS})
    return rows


def load_replay(repo=_ROOT, since=None, until=None, path=REPORT_FILE):
    """
    回傳 (rows, stats)。rows：list of dict（欄位見 COLUMNS），依 signal_date 升冪。
    stats：commits／parse_failed／bad_schema／no_valid_date／dup_day_dropped／days／out_of_range。
    """
    stats = Counter()
    seen = {}            # signal_date -> (commit, report)
    for commit, _ad in list_report_commits(repo, path):
        stats["commits"] += 1
        rep = load_report_at(repo, commit, path)
        if rep is None:
            stats["parse_failed"] += 1
            continue
        if not isinstance(rep, dict) or not isinstance(rep.get("pools"), dict):
            stats["bad_schema"] += 1
            continue
        sd = signal_date_of(rep)
        if sd is None:
            stats["no_valid_date"] += 1
            continue
        if sd in seen:                       # 由新到舊：先見者為最新，保留
            stats["dup_day_dropped"] += 1
            continue
        seen[sd] = (commit, rep)
    rows = []
    for sd in sorted(seen):
        if (since and sd < since) or (until and sd > until):
            stats["out_of_range"] += 1
            continue
        commit, rep = seen[sd]
        stats["days"] += 1
        rows.extend(rows_from_report(rep, sd, commit))
    return rows, dict(stats)


def to_dataframe(rows):
    import pandas as pd
    return pd.DataFrame(rows, columns=COLUMNS)


def _is_buy(r):
    if r.get("pool_scheme") == POOL_SCHEME:
        return (r.get("signal_mode") == "live" and not r.get("signal_paused")
                and not r.get("is_display_only") and r["action"] == BUY)
    return r["action"] == BUY


def summarize(rows):
    """驗收數字（定義同 05_V9.9_回測規劃.md 第二節）。"""
    days = sorted({r["signal_date"] for r in rows})
    day_regime = {}
    for r in rows:
        day_regime.setdefault(r["signal_date"], r["regime"])
    ocean_buy = [r for r in rows if r["pool_norm"] == OCEAN and _is_buy(r)]
    fixed_buy = [r for r in rows if r["pool_norm"] in FIXED_POOLS and _is_buy(r) and not r["signal_paused"]]
    tiger = [r for r in rows if r["pool_norm"] == TIGER]
    buy_ids = {r["stock_id"] for r in ocean_buy + fixed_buy + [t for t in tiger if _is_buy(t)]}
    buy_ids.update(r["stock_id"] for r in rows if r["pool_norm"] == KEY_MOMENTUM and _is_buy(r) and r["stock_id"])
    return {
        "days": len(days),
        "first_day": days[0] if days else None,
        "last_day": days[-1] if days else None,
        "regime_days": dict(Counter(day_regime.values())),
        "ocean_buy_cards": len(ocean_buy),
        "ocean_cards": sum(1 for r in rows if r["pool_norm"] == OCEAN),
        # 2027Q1：舊汪洋＋新動能合併計數（舊戰報與 ocean_* 相同）
        "momentum_buy_cards": sum(1 for r in rows if r["pool_norm"] in MOMENTUM_KEYS and _is_buy(r)),
        "fixed_buy_cards": len(fixed_buy),
        "tiger_days": len({r["signal_date"] for r in tiger}),
        "tiger_cards": len(tiger),
        "buy_stock_ids": len(buy_ids),
        # 規劃文件第二節的 725 檔＝pools 內全部買入卡（含被動卡娃、不含 theme_watch），口徑較寬
        "buy_stock_ids_incl_kawa": len({r["stock_id"] for r in rows
                                        if _is_buy(r) and r["pool_norm"] != THEME_WATCH_POOL_KEY}),
        "buy_stock_ids_all": len(set(all_buy_stock_ids(rows))),
        "theme_watch_days": len({r["signal_date"] for r in rows if r["pool_norm"] == THEME_WATCH_POOL_KEY}),
        "primary_pool_recomputed_cards": sum(1 for r in rows if r["primary_pool_source"] == "recomputed"),
    }


def buy_stock_ids(rows):
    """價格快取用：汪洋／固定池／猛虎的買入卡涉及代碼（排除 signal_paused）。"""
    return sorted({r["stock_id"] for r in rows
                   if _is_buy(r) and not r["signal_paused"]
                   and r["pool_norm"] in (*sorted(MOMENTUM_KEYS), TIGER, *FIXED_POOLS) and r["stock_id"]})


def shadow_buy_stock_ids(rows):
    """題材影子研究清單，不併入正式訊號。"""
    return sorted({r["stock_id"] for r in rows
                   if r.get("pool_scheme") == POOL_SCHEME and r.get("is_shadow")
                   and r.get("line_action") == BUY and not r.get("signal_paused") and r.get("stock_id")})


def all_buy_stock_ids(rows):
    """價格快取下載清單：任何池（含被動卡娃、theme_watch）出現過買入卡的代碼，供 H6–H8 題材對照使用。"""
    return sorted({r["stock_id"] for r in rows if _is_buy(r) and r["stock_id"]})


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="V9.9 歷史訊號回測：git 歷史戰報讀取器（零 API）")
    ap.add_argument("--repo", default=_ROOT)
    ap.add_argument("--since", default=None, help="主樣本起日，如 2026-07-07")
    ap.add_argument("--until", default=None)
    ap.add_argument("--summary", action="store_true", help="列印驗收數字")
    a = ap.parse_args(argv)
    rows, stats = load_replay(a.repo, a.since, a.until)
    print(f"讀取統計：{stats}")
    print(f"卡片列數：{len(rows)}")
    if a.summary:
        for k, v in summarize(rows).items():
            print(f"  {k}: {v}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
