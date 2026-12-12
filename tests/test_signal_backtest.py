"""
tests/test_signal_backtest.py — V9.9 歷史訊號回測 replay_loader 離線測試

性質：純離線。建暫存 git repo、手造戰報 commit，不碰專案 repo、不連網、FinMind 0 次。
執行：python tests/run_all.py     （或 python tests/test_signal_backtest.py）

手造歷史（由舊到新）：
  c1  V9.7 前舊格式：無 primary_pool、無 theme_watch、無猛虎鍵、舊池名「🔭 自選觀察水域」、
      含 0000-00-00 卡與無 market_regime → 訊號日 2026-07-07
  c2  訊號日 2026-07-08（第一版，應被 c3 取代）
  c3  同訊號日 2026-07-08 的重跑版：price_date 眾數（1 張落後卡）、signal_paused 卡、
      theme_watch 展開、V9.8 primary_pool
  c4  壞 JSON → 略過計數
  c5  pools 非 dict → 略過計數
  c6  全部卡片 0000-00-00（空跑事故）→ 無有效日期、略過計數
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from aftersales import replay_loader as L  # noqa: E402

_checks = 0


def ok(cond, msg):
    global _checks
    _checks += 1
    if not cond:
        raise AssertionError(msg)
    print(f"  ✅ {msg}")


def section(title):
    print(f"\n── {title} " + "─" * max(0, 56 - len(title)))


def _git(cwd, *args):
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)}: {r.stderr}")
    return r.stdout


def card(sid, action="靜候觀察", price_date="2026-07-08", **kw):
    c = {"stock_id": sid, "stock_name": f"股{sid}", "action": action, "price_date": price_date,
         "close": 100.0, "ma5": 99.0, "volume": 3000, "strength_score": 60}
    c.update(kw)
    return c


REG_BULL = {"regime": "多頭", "score_factor": 1.0, "rsi_ceiling": 80}
REG_BEAR = {"regime": "空頭", "score_factor": 0.85, "rsi_ceiling": 70}

C1 = {  # 舊格式
    "last_updated": "2026-07-07 21:00",
    "pools": {
        "🔥 姊夫爆發小魚池": [card("1111", "買入加碼", "2026-07-07")],
        "🍁 楓大永動魚池": [card("2308", "買入加碼", "2026-07-07")],
        "🔭 自選觀察水域": [card("2308", "買入加碼", "2026-07-07"), card("4749", "靜候觀察", "0000-00-00")],
        "🌊 汪洋大魚 (全市場打撈)": [card("3045", "買入加碼", "2026-07-07"), card("2330", "買入加碼", "2026-07-07")],
    },
}
C2 = {
    "pools": {"🌊 汪洋大魚": [card("9999", "買入加碼")]},
    "market_regime": REG_BULL,
}
C3 = {
    "pools": {
        "🔥 姊夫爆發小魚池": [card("1111", "買入加碼", primary_pool="🔥 姊夫爆發小魚池")],
        "🍁 楓大永動魚池": [card("2308", "買入加碼", signal_paused=True, primary_pool="🍁 楓大永動魚池")],
        "🔭 測試員觀察水域": [card("6173", "買入加碼", "2026-07-06", primary_pool="🔭 測試員觀察水域")],
        "🐅 三日成猛虎水池": [card("3045", "買入加碼", primary_pool="🌊 汪洋大魚")],
        "🃏 被動卡娃魚池": [card("2327", "買入加碼", primary_pool="🃏 被動卡娃魚池")],
        "🌊 汪洋大魚": [card("3045", "買入加碼", primary_pool="🌊 汪洋大魚"),
                       card("5555", "買入加碼", primary_pool="theme_watch")],
    },
    "theme_watch": {"記憶體/HDD": {"icon": "💾", "stocks": [
        card("5555", "買入加碼", primary_pool="theme_watch"),
        card("2408", "靜候觀察", primary_pool="theme_watch")]}},
    "market_regime": REG_BEAR,
}
C6 = {"pools": {"🍁 楓大永動魚池": [card("2308", "無資料", "0000-00-00")]}}


def _build_repo():
    root = tempfile.mkdtemp(prefix="replay_test_")
    _git(root, "init", "-b", "main")
    for k, v in (("user.name", "test"), ("user.email", "test@example.com"),
                 ("core.autocrlf", "false"), ("commit.gpgsign", "false")):
        _git(root, "config", k, v)
    path = os.path.join(root, L.REPORT_FILE)
    hashes = {}
    seq = [("c1", json.dumps(C1, ensure_ascii=False)), ("c2", json.dumps(C2, ensure_ascii=False)),
           ("c3", json.dumps(C3, ensure_ascii=False)), ("c4", "{not json"),
           ("c5", json.dumps({"pools": []})), ("c6", json.dumps(C6, ensure_ascii=False))]
    for i, (name, text) in enumerate(seq):
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        _git(root, "add", L.REPORT_FILE)
        env_date = f"2026-07-{10 + i:02d}T21:00:00+08:00"
        subprocess.run(["git", "commit", "-q", "-m", name, "--date", env_date], cwd=root, check=True,
                       env={**os.environ, "GIT_COMMITTER_DATE": env_date})
        hashes[name] = _git(root, "rev-parse", "HEAD").strip()
    # 非戰報檔的 commit 不應被列入
    with open(os.path.join(root, "other.txt"), "w") as f:
        f.write("x")
    _git(root, "add", "other.txt")
    _git(root, "commit", "-q", "-m", "other")
    return root, hashes


def main():
    root, h = _build_repo()
    try:
        section("① 純函式：訊號日眾數／池鍵正規化／主身分重算")
        ok(L.signal_date_of(C3) == "2026-07-08", "price_date 眾數＝2026-07-08（落後卡 07-06 不影響）")
        ok(L.signal_date_of(C1) == "2026-07-07", "0000-00-00 卡排除後眾數＝2026-07-07")
        ok(L.signal_date_of(C6) is None, "全部 0000-00-00 → 無訊號日")
        ok(L.signal_date_of({"pools": {"a": [card("1", price_date="2026-07-01"),
                                            card("2", price_date="2026-07-02")]}}) == "2026-07-02",
           "眾數平手取較新日期")
        ok(L.normalize_pool_key("🌊 汪洋大魚 (全市場打撈)") == L.OCEAN, "汪洋舊鍵（帶括號）正規化")
        ok(L.normalize_pool_key("🔭 自選觀察水域") == "🔭 測試員觀察水域", "自選觀察水域 → 測試員")

        section("② git 歷史讀取：略過計數與同日取最新")
        rows, st = L.load_replay(root)
        ok(st["commits"] == 6, f"只列入戰報檔的 6 個 commit（實得 {st['commits']}）")
        ok(st.get("parse_failed") == 1, "壞 JSON 略過 1")
        ok(st.get("bad_schema") == 1, "pools 非 dict 略過 1")
        ok(st.get("no_valid_date") == 1, "全 0000 戰報略過 1")
        ok(st.get("dup_day_dropped") == 1, "同訊號日重複 commit 丟棄 1")
        ok(st["days"] == 2, "訊號日 2 日")
        d8 = [r for r in rows if r["signal_date"] == "2026-07-08"]
        ok(d8 and all(r["commit"] == h["c3"] for r in d8), "07-08 取最新的 c3，不取 c2")
        ok(not any(r["stock_id"] == "9999" for r in rows), "c2 的卡片未出現")
        ok([r["signal_date"] for r in rows] == sorted(r["signal_date"] for r in rows), "列依訊號日升冪")

        section("③ 舊格式：缺鍵填 None、primary_pool 重算")
        d7 = [r for r in rows if r["signal_date"] == "2026-07-07"]
        ok(len(d7) == 6, f"07-07 共 6 張卡（含 0000 卡，實得 {len(d7)}）")
        ok(all(set(r) == set(L.COLUMNS) for r in rows), "每列欄位齊全")
        ok(all(r["regime"] is None and r["rsi_ceiling"] is None for r in d7), "無 market_regime → None")
        ok(all(r["primary_pool_source"] == "recomputed" for r in d7), "舊格式皆重算主身分")
        pp7 = {(r["pool_key"], r["stock_id"]): r["primary_pool"] for r in d7}
        ok(pp7[("🔭 自選觀察水域", "2308")] == "🍁 楓大永動魚池", "2308 楓大＞候補")
        ok(pp7[("🔥 姊夫爆發小魚池", "1111")] == "🔥 姊夫爆發小魚池", "姊夫為避險主身分")
        ok(pp7[("🌊 汪洋大魚 (全市場打撈)", "3045")] == L.OCEAN, "汪洋舊鍵卡主身分＝汪洋大魚")
        ok(all(r["signal_paused"] is None for r in d7), "缺 signal_paused → None")
        ok(not any(r["pool_norm"] == L.TIGER for r in d7), "缺猛虎鍵不報錯、無猛虎列")
        ok(next(r for r in d7 if r["stock_id"] == "4749")["price_date"] == "0000-00-00",
           "0000 卡保留於列表（只是不參與訊號日判定）")

        section("④ V9.8 格式：沿用 primary_pool、theme_watch 展開、display-only")
        ok(all(r["primary_pool_source"] == "report" for r in d8), "V9.8 卡片沿用戰報 primary_pool")
        tw = [r for r in d8 if r["pool_key"] == "theme_watch"]
        ok(len(tw) == 2 and {r["theme"] for r in tw} == {"記憶體/HDD"}, "theme_watch 展開 2 張、帶題材名")
        ok(all(r["is_display_only"] for r in tw), "theme_watch 標 display-only")
        ok(next(r for r in d8 if r["pool_key"] == "🃏 被動卡娃魚池")["is_display_only"], "被動卡娃標 display-only")
        ok(not any(r["is_display_only"] for r in d8 if r["pool_norm"] in (L.OCEAN, L.TIGER, *L.FIXED_POOLS)),
           "汪洋／猛虎／固定池非 display-only")
        ok(all(r["regime"] == "空頭" and r["score_factor"] == 0.85 for r in d8), "07-08 帶入空頭 regime")
        ok(next(r for r in d8 if r["stock_id"] == "2308")["signal_paused"] is True, "signal_paused 原樣保留")

        section("⑤ 驗收摘要口徑與 --since")
        s = L.summarize(rows)
        ok(s["days"] == 2 and s["regime_days"] == {None: 1, "空頭": 1}, "訊號日與 regime 分布")
        ok(s["ocean_buy_cards"] == 4, f"汪洋買入卡 4（07-07 兩張舊鍵＋07-08 兩張；實得 {s['ocean_buy_cards']}）")
        # 固定池買入（排除 paused）：07-07 姊夫1111、楓大2308、自選2308；07-08 姊夫1111、測試員6173（2308 paused 排除）
        ok(s["fixed_buy_cards"] == 5, f"固定池買入卡 5（排除 signal_paused；實得 {s['fixed_buy_cards']}）")
        ok(s["tiger_days"] == 1 and s["tiger_cards"] == 1, "猛虎 1 日 1 張")
        ok(s["theme_watch_days"] == 1, "theme_watch 存在 1 日")
        ok(s["buy_stock_ids"] == 6, f"買入代碼（汪洋／固定／猛虎，不含卡娃與 paused）6 檔（實得 {s['buy_stock_ids']}）")
        ok(s["buy_stock_ids_incl_kawa"] == 7, "含被動卡娃口徑 7 檔（多 2327）")
        ok(L.buy_stock_ids(rows) == sorted(["1111", "2308", "2330", "3045", "5555", "6173"]),
           "buy_stock_ids 清單正確（2308 於 07-07 未暫停仍列入）")
        rows_since, st2 = L.load_replay(root, since="2026-07-08")
        ok({r["signal_date"] for r in rows_since} == {"2026-07-08"} and st2["out_of_range"] == 1, "--since 篩除 07-07")
        ok(L.main(["--repo", root, "--since", "2026-07-07", "--summary"]) == 0, "CLI --summary 正常結束")
    finally:
        shutil.rmtree(root, ignore_errors=True)

    print(f"\n🎉 replay_loader 離線測試 {_checks} 項全過")


if __name__ == "__main__":
    main()
