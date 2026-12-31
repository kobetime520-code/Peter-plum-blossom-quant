"""factory/shipping/dryrun_summary.py — 乾跑摘要 dryrun_summary.json（2027Q1 L2，right_tech_spec.md §7.3）

純函式、零 I/O：由 radar.main() 在乾跑結束時傳入戰報 output 與計數，回傳摘要 dict；
寫檔由呼叫端負責（out_path("dryrun_summary.json")）。供 tools/go_check.py（L11）自動判定 G2–G6、G9。
"""


def _iter_cards(output):
    for pool_key, cards in (output.get("pools") or {}).items():
        for c in cards or []:
            if isinstance(c, dict):
                yield pool_key, c
    for theme in (output.get("theme_watch") or {}).values():
        for c in (theme or {}).get("stocks", []) or []:
            if isinstance(c, dict):
                yield "theme_watch", c


def build_dryrun_summary(output, *, started_at, finished_at, exit_code, status,
                         api_calls, cache_hits, latest_trade_date,
                         pool_layers, legacy_membership,
                         ocean_sha256_before, ocean_sha256_after,
                         run_stats_keys=(), report_sha256=""):
    """output 可為 None（中止於產出戰報之前，例如空跑保護）→ 只填計數與狀態。
    run_stats_keys：{池鍵: run_stats 欄位名}；給序列時兩者同名。
    report_sha256：同一次執行寫出的戰報檔雜湊，供 go_check 確認摘要與戰報成對；沒有戰報時為空字串。"""
    summary = {
        "dry_run": True,
        "started_at": started_at,
        "finished_at": finished_at,
        "exit": exit_code,
        "status": status,
        "api_calls": api_calls,
        "cache_hits": cache_hits,
        "latest_trade_date": latest_trade_date or "",
        "report_sha256": report_sha256 if isinstance(output, dict) else "",
        "pool_scheme": None,
        "pool_counts": {},
        "run_stats_present": {},
        "primary_unique": None,
        "unknown_pool_keys": [],
        "legacy_coverage": {"missing": []},
        "ocean_sha256_before": ocean_sha256_before,
        "ocean_sha256_after": ocean_sha256_after,
        "ocean_unchanged": ocean_sha256_before == ocean_sha256_after,
        "watchlist": None,
    }
    if not isinstance(output, dict):
        return summary

    summary["pool_scheme"] = output.get("pool_scheme")
    pools = output.get("pools") or {}
    counts = {k: len(v or []) for k, v in pools.items()}
    tw_sids = {c.get("stock_id") for k, c in _iter_cards(output) if k == "theme_watch" and c.get("stock_id")}
    counts["theme_watch"] = len(tw_sids)
    summary["pool_counts"] = counts

    run_stats = output.get("run_stats") or {}
    names = run_stats_keys if isinstance(run_stats_keys, dict) else {k: k for k in run_stats_keys}
    summary["run_stats_present"] = {pool: name in run_stats for pool, name in names.items()}

    summary["unknown_pool_keys"] = sorted(k for k in pools if k not in pool_layers)

    seen = {}
    unique = True
    present = set()
    for _, c in _iter_cards(output):
        sid = c.get("stock_id")
        if not sid:
            continue
        present.add(str(sid))
        if "primary_pool" not in c:
            unique = False
            continue
        if sid in seen and seen[sid] != c["primary_pool"]:
            unique = False
        seen.setdefault(sid, c["primary_pool"])
    summary["primary_unique"] = unique

    missing = sorted({s for sids in legacy_membership.values() for s in sids} - present)
    summary["legacy_coverage"] = {"missing": missing}

    wm = output.get("watchlist_meta")
    if isinstance(wm, dict):
        summary["watchlist"] = {"status": wm.get("status"), "fallback": wm.get("fallback")}
        if wm.get("blocking"):
            summary["watchlist"]["blocking"] = list(wm["blocking"])
    return summary
