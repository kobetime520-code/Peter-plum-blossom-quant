"""tools/build_quarter_watchlist.py — 季度精選建表（2027Q1 L8，right_tech_spec.md §5）

  python tools/build_quarter_watchlist.py --quarter 2027Q1 --base-date 2026-12-31 --build             正式凍結
  python tools/build_quarter_watchlist.py --quarter 2027Q1 --base-date 2026-12-30 --build --preview   預覽
  python tools/build_quarter_watchlist.py --quarter 2027Q1 --base-date 2026-12-29 --build --dry-run   乾跑
  python tools/build_quarter_watchlist.py --resume                                                    預算用盡後續跑
  （加 --retry-odd：重新查詢快取中日期異常的資料）

結束碼：0 完成｜2 現在不能跑（19:39–21:39，或上一批用盡預算未滿 60 分鐘）｜3 行情不足或基準日不符
       ｜5 拒絕凍結（原因逐條印出，不留凍結檔）｜10 FinMind 預算用盡或時段將至，進度已存，之後 --resume
本程式不推送。所有外部資料經 Sources 取得，測試注入替身。

人工檔（watchlist/，缺檔時程式不代填）：
  approval_2027Q1.json           {rules_by: "JW", rules_at, evidence, scope: {quarter, rule_version, scorer_version},
                                  preview: {base_date, content_hash, file_sha256}}   抄自預覽完成時印出的那一行
  vetoes_2027Q1.json             {status: {Tim, Grace, Joe, Eric}, vetoes: [{by, stock_id, reason, at}]}
  manual_exclusions_2027Q1.json  {checked_by, checked_at, checked_ids: [], excluded: [{stock_id, reason, official_ref}],
                                  source_backup: [{source, by, at, url}]}   來源回空或失敗時的人工補位
  theme_override_2027Q1.json     {overrides: [{stock_id, theme, subcat, by, at, reason}]}（可缺；同一檔只能一筆）
時間一律含時區（例 2026-12-31T15:30:00+08:00），換算台北日期後比對，不得晚於執行時間。代碼一律為字串。
"""
import argparse
import hashlib
import json
import os
import re
import sys
import unicodedata
from collections import Counter
from datetime import date, datetime, timedelta, timezone

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from factory import config as C                                            # noqa: E402
from factory import pool_keys as K                                         # noqa: E402
from factory.line import concentration as CN                               # noqa: E402
from factory.line import quarter_pool as QP                                # noqa: E402
from factory.line import quarter_score as QS                               # noqa: E402
from factory.line.pool_identity import legacy_pool_of                      # noqa: E402
from factory.qc.exclusion import classify_exclusion, is_etf_like           # noqa: E402
from factory.qc.liquidity import liquidity_stats, passes_liquidity         # noqa: E402
from factory.qc.market_guard import _latest_trade_date, is_market_data_sufficient  # noqa: E402
from factory.warehouse import calendar as CAL                              # noqa: E402
from factory.warehouse.api_budget import ApiBudget                         # noqa: E402
from factory.warehouse import price_snapshot as PS                         # noqa: E402

TW = timezone(timedelta(hours=8))
EXIT_OK, EXIT_NOT_NOW, EXIT_NO_DATA, EXIT_REFUSED, EXIT_BUDGET = 0, 2, 3, 5, 10
BLACKOUT = ("19:39", "21:39")
RESUME_WAIT_MIN = 60
RULE_VERSION = "Q-1.1"      # 12-27：軟體題材合併計算上限；舊規則的預覽與核准檔一律不收
RULE_APPROVERS = ("JW",)
PREVIEW_AFTER = "T13:30:00+08:00"      # 預覽須在基準日收盤後產生
BENCH_TOLERANCE = 0.001
OFFICIAL_CLOSE = {   # 指數與 0050 缺收盤時的備援：證交所當月資料（免金鑰、不用 FinMind）
    "^TWII": ("https://www.twse.com.tw/rwd/zh/TAIEX/MI_5MINS_HIST", {}, "收盤指數"),
    "0050": ("https://www.twse.com.tw/rwd/zh/afterTrading/STOCK_DAY", {"stockNo": "0050"}, "收盤價"),
}
FETCH_ORDER = (   # (資料集, 回看天數, 快取小時, 是否必須抓到同一基準日)
    ("TaiwanStockMonthRevenue", 460, 7 * 24, False),
    ("TaiwanStockFinancialStatements", 760, 30 * 24, False),
    ("TaiwanStockMarginPurchaseShortSale", 60, 30, True),
    ("TaiwanStockInstitutionalInvestorsBuySell", 45, 30, True),
)
REVENUE, FINANCIAL, MARGIN, INST = (d[0] for d in FETCH_ORDER)
DATED = {REVENUE: "營收", FINANCIAL: "財報", MARGIN: "融資券", INST: "法人"}      # 逐列檢查日期的資料集


class Stop(Exception):
    def __init__(self, code, *reasons):
        super().__init__("；".join(reasons))
        self.code, self.reasons = code, list(reasons)


# ------------------------------------------------------------------ 純函式
def vetoes_complete(status) -> bool:
    """四位研究員都明示 vetoed 或 declined 才算完成；缺人、pending、其他值都不算。"""
    return isinstance(status, dict) and set(status) == set(QP.VETO_RESEARCHERS) \
        and all(v in ("vetoed", "declined") for v in status.values())


def in_blackout(now) -> bool:
    return BLACKOUT[0] <= now.strftime("%H:%M") <= BLACKOUT[1]


def is_code(v) -> bool:
    """股票代碼須為 4～6 碼半形數字字串：不收數字型別、空白、全形；前導零照原樣。"""
    return isinstance(v, str) and re.fullmatch(r"[0-9]{4,6}", v) is not None


def filled(v) -> bool:
    return isinstance(v, str) and v.strip() != ""


def tw_time(text):
    """含時區的 ISO 時間 → 台北時間；缺時區或格式不對 → None。"""
    try:
        t = datetime.fromisoformat(text) if isinstance(text, str) else None
        return t.astimezone(TW) if t and t.tzinfo else None
    except (ValueError, OverflowError):
        return None


def noted_by_now(text, now) -> bool:
    """否決與補標的登記時間：可只寫日期；不得晚於執行時間。"""
    if QP._is_date(text):
        return text <= now.astimezone(TW).date().isoformat()
    t = tw_time(text)
    return t is not None and t <= now


def dated_rows(rows, start, end):
    """逐列檢查資料日期 → (可用列, {異常種類: 筆數})。只留日期為 YYYY-MM-DD 且在查詢區間（含兩端）內的列。"""
    good, bad = [], Counter()
    for r in rows if isinstance(rows, list) else [None]:
        d = r.get("date") if isinstance(r, dict) else None
        if not isinstance(r, dict):
            bad["格式不對"] += 1
        elif d is None or d == "":
            bad["缺日期"] += 1
        elif not QP._is_date(d):
            bad["日期無效"] += 1
        elif d > end:
            bad["晚於截止日"] += 1
        elif d < start:
            bad["早於起始日"] += 1
        else:
            good.append(r)
    return good, dict(bad)


def approval_problems(doc, now, quarter) -> list:
    """核准紀錄缺什麼（空＝可用）。只驗內容，無法證明檔案是本人所寫；真偽靠人工與正式簽核流程。"""
    if not doc:
        return ["沒有檔案"]
    bad = []
    if doc.get("rules_by") not in RULE_APPROVERS:
        bad.append("rules_by 須為 " + "／".join(RULE_APPROVERS))
    at = tw_time(doc.get("rules_at"))
    if at is None or at > now:
        bad.append("rules_at 須為含時區的時間，且不晚於現在")
    if not filled(doc.get("evidence")):
        bad.append("evidence 須寫明核准依據")
    if doc.get("scope") != {"quarter": quarter, "rule_version": RULE_VERSION, "scorer_version": QS.SCORER_VERSION}:
        bad.append(f"scope 須為本季 {quarter}、規則 {RULE_VERSION}、公式 {QS.SCORER_VERSION}")
    p = doc.get("preview")
    if not isinstance(p, dict) or not QP._is_date(p.get("base_date")) \
            or not all(QP._is_hash(p.get(k)) for k in ("content_hash", "file_sha256")):
        bad.append("preview 須有審核時的 base_date、content_hash 與 file_sha256（預覽完成時會印出）")
    return bad


def _card_ok(m, base_date) -> bool:
    """預覽名單的一張卡是否完整：代碼、名稱、標籤、分數、名次、凍結價與日期。"""
    return isinstance(m, dict) and all(filled(m.get(k)) for k in ("stock_name", "theme_final", "subcat_final")) \
        and isinstance(m.get("q_score"), dict) and QS.num(m["q_score"].get("total")) is not None \
        and (QS.num(m.get("freeze_price")) or 0) > 0 and type(m.get("rank")) is int and m.get("freeze_date") == base_date


def reserve_problems(prev) -> list:
    """預覽候補要跟精選一樣完整：欄位、價格、日期、名次接續、不重複、不與精選或自選重疊。
    可替換對象依最終標籤、程式的上限與預覽成員重算，須是完整集合（不看順序）。
    檔數不足只由建表列警告；能不能凍結由 JW 決定。"""
    rows, members = prev.get("reserves"), prev.get("members") or []
    if not isinstance(rows, list):
        return ["預覽檔的候補不是清單"]
    ids = [r.get("stock_id") if isinstance(r, dict) else None for r in rows]
    chosen = [m.get("stock_id") for m in members if isinstance(m, dict)]
    if not all(map(is_code, ids)) or len(set(ids)) != len(ids):
        return ["預覽檔的候補空白、重複或代碼不合格式"]
    bad = []
    if set(ids) & (set(chosen) | set(prev.get("self_snapshot") or [])):
        bad.append("預覽檔的候補與精選或自選重疊")
    if not all(_card_ok(r, prev.get("base_date")) for r in rows) \
            or [r["rank"] for r in rows] != list(range(len(members) + 1, len(members) + len(rows) + 1)):
        bad.append("預覽檔的候補內容不完整：每檔須有名稱、標籤、分數、名次、凍結價與日期")
    params, caps = prev.get("params"), {"top_n": C.Q_TOP_N, "theme_cap": C.Q_THEME_CAP, "subcat_cap": C.Q_SUBCAT_CAP}
    if not isinstance(params, dict) or any(params.get(k) != v for k, v in caps.items()):
        bad.append("預覽檔的上限參數與程式不同：須為 " + "、".join(f"{k}={v}" for k, v in caps.items()))
    odd = [r["stock_id"] for r in rows if not isinstance(r.get("swap_ok_for"), list) or not r["swap_ok_for"]
           or not all(map(is_code, r["swap_ok_for"])) or len(set(r["swap_ok_for"])) != len(r["swap_ok_for"])]
    if odd:
        bad.append("預覽檔的候補沒有寫明可替換哪一檔精選，或代碼不是字串、重複：" + "、".join(odd))
    if odd or not isinstance(members, list) or not all(map(is_code, chosen)) or len(set(chosen)) != len(members):
        return bad                                                 # 成員不完整，無從重算；原因已列在別項
    cards = members + rows
    if not all(filled(c.get(k)) for c in cards for k in ("theme_final", "subcat_final")):
        return bad
    bad += ["預覽檔" + b for b in label_problems(cards)]
    for v in CN.validate_frozen(members, rows, dict(caps, theme_key="theme_final", subcat_key="subcat_final")):
        bad.append("預覽檔的" + ("候補可替換對象不正確：" + "、".join(v["stock_ids"]) + " " if v["code"] == "swap_mismatch" else f"集中度檢查 {v['code']}：")
                   + v["detail"])
    return bad


def preview_problems(prev, raw, approval, quarter, want_date, now) -> list:
    """預覽檔能不能當比對基準（空＝可以）。raw＝預覽檔原始位元組；want_date＝基準日的前一交易日。"""
    if prev is None:
        return ["缺預覽檔，無法比對差異"]
    bad = []
    if (prev.get("schema"), prev.get("status"), prev.get("quarter")) != (QP.SCHEMA, QP.STATUS_PREVIEW, quarter):
        bad.append(f"預覽檔不是 {quarter} 的預覽")
    if prev.get("mode") != "preview" or prev.get("synthetic"):
        bad.append("預覽檔用途不符：須由 --preview 產生，乾跑或合成測試名單不可用")
    if prev.get("rule_version") != RULE_VERSION:
        bad.append(f"預覽檔的規則版本為 {prev.get('rule_version')}，須為 {RULE_VERSION}")
    lack = [k for k in QP.REQUIRED_FIELDS if k not in prev]
    if lack:
        bad.append("預覽檔缺必要欄位：" + "、".join(lack))
    if prev.get("scorer_version") != QS.SCORER_VERSION:
        bad.append("預覽檔的評分公式版本與現在不同")
    if prev.get("base_date") != want_date:
        bad.append(f"預覽檔基準日為 {prev.get('base_date')}，須為 {want_date}")
    ids = [m.get("stock_id") if isinstance(m, dict) else None for m in prev.get("members") or [None]]
    if not all(map(is_code, ids)) or len(set(ids)) != len(ids):
        bad.append("預覽檔的名單空白、重複或代碼不合格式")
    elif not all(_card_ok(m, prev.get("base_date")) for m in prev["members"]) \
            or [m["rank"] for m in prev["members"]] != list(range(1, len(ids) + 1)):
        bad.append("預覽檔的名單內容不完整：每檔須有名稱、標籤、分數、名次、凍結價與日期")
    bad += reserve_problems(prev)
    if prev.get("content_hash") != QP.canonical_content_hash(prev):
        bad.append("預覽檔內容與自己的雜湊不符")
    seen = (approval or {}).get("preview") or {}
    if (seen.get("base_date"), seen.get("content_hash")) != (prev.get("base_date"), prev.get("content_hash")):
        bad.append("預覽檔不是核准時看的那一份（日期或雜湊不同）")
    if not raw or seen.get("file_sha256") != sha(raw):
        bad.append("預覽檔與審閱時封存的原檔不同（整檔 SHA-256 不符）")
    at = tw_time((approval or {}).get("rules_at"))
    made = tw_time(prev.get("frozen_at"))
    if made is None or at is None or made > at:
        bad.append("核准時間早於預覽產生時間，或時間無法判讀")
    if made is None or made > now or made < tw_time(want_date + PREVIEW_AFTER):
        bad.append(f"預覽檔的產生時間為 {prev.get('frozen_at')}，須在台北 {want_date} 13:30 收盤之後、且不晚於現在")
    return bad


def manual_problems(doc) -> list:
    """人工核對檔的格式（空＝可用）；日期另外比。"""
    if not doc:
        return ["沒有檔案"]
    ids, out = doc.get("checked_ids"), doc.get("excluded")
    bad = [] if filled(doc.get("checked_by")) else ["checked_by 空白"]
    if not isinstance(ids, list) or not all(map(is_code, ids)):
        bad.append("checked_ids 須為代碼字串清單")
    if not isinstance(out, list) or not all(isinstance(e, dict) and is_code(e.get("stock_id")) and filled(e.get("reason"))
                                            and filled(e.get("official_ref")) for e in out):
        bad.append("excluded 每筆須有代碼字串、reason、official_ref")
    return bad


# 題材上限用的合併（JW 2026-12-27 核准，規則 Q-1.1）：兩個軟體題材算一個、兩個軟體子類算一個，資安子類獨立。
# 只影響 theme_final／subcat_final（名單上限與顯示）；題材宇宙、熱度與評分仍用原名稱。
IT_INDUSTRY = "資訊服務業"
IT_THEME, IT_SUBCAT = "資訊服務/資安", "💻 資訊服務/軟體"
MERGED_THEMES = ("資安/軟體", IT_INDUSTRY)
MERGED_SUBCATS = ("💻 軟體服務", "💻 軟體/遊戲")


def cap_labels(theme, subcat, industries=()) -> tuple:
    """原標籤 → 計算上限用的 (題材, 子類)。

    industries 只在自動標籤且不屬於題材宇宙時給：該股最新一日的官方產業別（見 latest_industries；上市股常在同一天有
    「資訊服務業」與「電子工業」兩列，任一列符合就算）。這類股票直接依產業別歸類，不看關鍵字標籤——英文產業名稱的
    Services、Application 含有 ic，會被關鍵字誤標成半導體。"""
    if IT_INDUSTRY in industries:
        return IT_THEME, IT_SUBCAT
    return (IT_THEME if theme in MERGED_THEMES else theme), (IT_SUBCAT if subcat in MERGED_SUBCATS else subcat)


UNDATED, FUTURE = "缺日期或日期無效", "晚於基準日"


def rows_by_date(rows, base_date) -> dict:
    """股票清單 → {代碼: {"now": 不晚於基準日的最新有效日那天的所有列, UNDATED: [...], FUTURE: [...]}}，各自照原順序。更早的有效日不留。"""
    out, day = {}, {}
    for r in rows:
        sid, d = str(r["stock_id"]), r.get("date")
        g = out.setdefault(sid, {"now": [], UNDATED: [], FUTURE: []})
        if not QP._is_date(d):
            g[UNDATED].append(r)
        elif d > base_date:
            g[FUTURE].append(r)
        elif d >= day.get(sid, ""):
            g["now"] = g["now"] + [r] if d == day.get(sid) else [r]
            day[sid] = d
    return out


def industry_names(rows) -> list:
    return [r.get("industry_category") for r in rows]


def latest_industries(rows, base_date) -> tuple:
    """股票清單 → ({代碼: [產業別]}, {代碼: 原因}, {代碼: 原因})。

    每檔取不晚於基準日的最新有效日期，合併那一天的所有列（照原順序）；舊分類不參與。
    第二項＝無法判斷：完全沒有可用日期；或某一列缺日期、日期無效，而它可能才是最新分類，會改變是不是資訊服務業。
    日期不明的列逐筆看，不當成同一天（否則混進一列資訊服務業就會掩蓋另一列）。
    第三項＝有可用日期，另有晚於基準日的不同分類；照基準日當時的分類，僅提醒。"""
    latest, unsure, later = {}, {}, {}
    for sid, g in rows_by_date(rows, base_date).items():
        now, undated, future = (industry_names(g[k]) for k in ("now", UNDATED, FUTURE))
        if now:
            latest[sid] = now
        if not now or any((n == IT_INDUSTRY) != (IT_INDUSTRY in now) for n in undated):
            unsure[sid] = "、".join(k for k in (FUTURE, UNDATED) if g[k])
        elif now and any(n not in now for n in future):
            later[sid] = FUTURE
    return latest, unsure, later


def listed_as(row, sid):
    """這一列說這檔是哪個市場的一般股票："twse"、"tpex"；興櫃、ETF 等不收的回 None。"""
    return row.get("type") if row.get("type") in ("twse", "tpex") and not is_etf_like(sid, row.get("industry_category")) else None


def stock_info(sid, g) -> tuple:
    """(市場別與產業別採用的列, 資格疑義)。只看最新有效日。

    完全沒有有效日時產業別留空；市場別與名稱改用任一列時不看列序，有一列說是上市櫃一般股就先留在候選，不悄悄移除。
    資格疑義＝日期不明的列（沒有有效日時含未來列）對市場別或 ETF 的說法和採用的不同，或只有它們說不該收；空字串＝沒有疑義。"""
    maybe = g[UNDATED] + ([] if g["now"] else g[FUTURE])
    kinds = {listed_as(r, sid) for r in maybe}
    if g["now"]:
        row = g["now"][-1]
        kinds.add(listed_as(row, sid))
        doubt = len(kinds) > 1
    else:
        row = min(maybe, key=lambda r: (listed_as(r, sid) is None, json.dumps(r, sort_keys=True, ensure_ascii=False, default=str)))
        row = dict(row, type=listed_as(row, sid), industry_category=None)      # 沒有任何一列說是上市櫃一般股，就不進候選
        doubt = len(kinds) > 1 or kinds == {None}
    name = {"twse": "上市", "tpex": "上櫃", None: "非上市櫃一般股"}
    return row, "、".join(sorted(name[k] for k in kinds)) if doubt and not is_etf_like(sid, None) else ""


# Unicode「預設可忽略」字元（DerivedCoreProperties 的 Default_Ignorable_Code_Point），另加畫面空白的 U+2800。
# 只列看不見的字元；看得見的組合音標（例如 é 的重音）不在內，有沒有音標仍算不同標籤。
HIDDEN = re.compile("[\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180b-\u180f\u200b-\u200f\u202a-\u202e\u2060-\u206f\u2800\u3164"
                    "\ufe00-\ufe0f\ufeff\uffa0\ufff0-\ufff8\U0001bca0-\U0001bca3\U0001d173-\U0001d17a\U000e0000-\U000e0fff]")


def label_key(text) -> str:
    """標籤的比對鍵：全半形、大小寫、空白與看不見的字元不同都視為同一個。只用來找近似重複，不改寫標籤。
    看不見的字元要先拿掉再正規化，否則夾在字母與音標之間會讓兩者合不起來。"""
    for _ in range(2):                                                   # 轉小寫後可能出現新的可合併字元，再做一次才穩定
        text = unicodedata.normalize("NFKC", "".join(
            c for c in HIDDEN.sub("", text) if not c.isspace() and unicodedata.category(c) not in ("Cf", "Cc"))).casefold()
    return unicodedata.normalize("NFKC", text)


def code_points(text) -> str:
    return " ".join(f"U+{ord(c):04X}" for c in text)


def label_problems(cards, theme_key="theme_final", subcat_key="subcat_final") -> list:
    """上限以標籤文字計數，看起來相同、文字不同的標籤會被拆開算。前後空白、控制字元與近似重複一律列出（空＝可用）。
    標籤內必要的空格保留，例如「💻 軟體/遊戲」。"""
    bad = []
    for key, known in ((theme_key, (IT_THEME,) + MERGED_THEMES), (subcat_key, (IT_SUBCAT,) + MERGED_SUBCATS)):
        first = {label_key(k): k for k in known}
        for c in cards:
            text = c.get(key)
            if not isinstance(text, str):
                continue
            if text != text.strip() or any(unicodedata.category(ch) in ("Cc", "Zl", "Zp") for ch in text):
                bad.append(f"{c.get('stock_id')} 的標籤 {text!r} 有前後空白或控制字元")
            elif first.setdefault(label_key(text), text) != text:
                same = first[label_key(text)]
                bad.append(f"{c.get('stock_id')} 的標籤 {text!r} 與 {same!r} 只差空白、全半形或不可見字元，會被分開計數，請人工判斷用哪一個"
                           f"（碼位 {code_points(text)}；對照 {code_points(same)}）")
    return bad


def override_problems(rows, now) -> list:
    bad = QP._validate_theme_override(rows)
    if bad:
        return bad
    for i, o in enumerate(rows):
        if not is_code(o["stock_id"]) or not all(filled(o[k]) for k in QP.THEME_OVERRIDE_KEYS) \
                or not noted_by_now(o["at"], now):
            bad.append(f"補標 #{i} 不合規則：代碼須為字串，標籤、核准人、理由不得空白，時間不得晚於現在")
    if not bad:
        bad = ["補標不合規則：" + b for b in label_problems(rows, "theme", "subcat")]
    twice = sorted(s for s, n in Counter(str(o["stock_id"]) for o in rows).items() if n > 1)
    return bad + (["同一檔有多筆補標，無法判斷用哪一筆：" + "、".join(twice)] if twice else [])


def roc_period(text) -> tuple:
    """『115/12/21～115/12/28』或『1151224~1151231』→ (西元起, 西元迄)；解析不了回 (None, None)。"""
    days = re.findall(r"(\d{3})/?(\d{2})/?(\d{2})", str(text or ""))
    try:
        out = [date(int(y) + 1911, int(m), int(d)).isoformat() for y, m, d in days]
    except ValueError:
        return None, None
    return (out[0], out[1]) if len(out) == 2 else (None, None)


def parse_status(raw: dict, fetched_at: str, backup=()) -> dict:
    """四個官方來源 → status.v1。raw：{來源: 原始列 list 或 None}。

    None 或任一列格式不符 → error；0 筆 → unverified（回空不推定清白）。兩者都要人工補位（backup）才視為 ok。
    只收 4 碼個股。櫃買 cmode 四種旗標任一為 Ｙ 即列入；證交所 TWT85U 在名單上即為變更交易。"""
    spec = {"twse_punish": ("Code", "DispositionPeriod", "ReasonsOfDisposition", "disposition"),
            "tpex_disposal": ("SecuritiesCompanyCode", "DispositionPeriod", "DispositionReasons", "disposition"),
            "twse_change_trading": ("Code", None, None, "altered_trading"),
            "tpex_cmode": ("SecuritiesCompanyCode", None, None, "altered_trading")}
    cmode_flags = ("AlteredTrading", "PeriodicTrading", "ManagedStock", "SuspensionOfTrading")
    snap = {"schema": "status.v1", "fetched_at": fetched_at, "sources": {}, "items": [],
            "manual_backup": [dict(b) for b in backup]}
    for src, (key, period, reason, code) in spec.items():
        rows, items = raw.get(src), []
        need = (key,) + ((period,) if period else ()) + (cmode_flags if src == "tpex_cmode" else ())
        if not isinstance(rows, list) or any(not isinstance(r, dict) or any(k not in r for k in need) for r in rows):
            snap["sources"][src] = "error"
        else:
            snap["sources"][src] = "ok" if rows else "unverified"
            for r in rows:
                sid = str(r[key]).strip()
                if len(sid) != 4 or not sid.isdigit():
                    continue
                if src == "tpex_cmode" and not any(str(r[f]).strip() in ("Ｙ", "Y") for f in cmode_flags):
                    continue
                p = str(r[period]) if period else ""
                start, end = roc_period(p)
                items.append({"stock_id": sid, "code": code, "period": p, "period_from": start, "period_to": end,
                              "source": src, "raw_reason": str(r.get(reason) or "") if reason else ""})
        snap["items"] += items
        if snap["sources"][src] != "ok" and any(b.get("source") == src for b in backup):
            snap["sources"][src] = "ok"
    return snap


def pick_reserves(selected, overflow, caps, n) -> list:
    """候補＝因上限被擠出者依名次取前 n 檔；只收至少能合法替換一名成員的。"""
    cand = CN.swap_candidates(selected, CN.eligible_reserves(overflow, theme_key="theme_final", subcat_key="subcat_final"),
                              theme_key="theme_final", subcat_key="subcat_final", **caps)
    return [c for c in cand if c["swap_ok_for"]][:n]


def select(ranked, vetoes, caps, reserve_n) -> dict:
    """ranked（已依分數排序、帶 theme_final／subcat_final）→ 名單、候補、否決紀錄、否決前名單。

    否決者逐一由候補遞補；遞補後重算上限與全部 swap_ok_for。無合法候補 → 名單留空缺，由呼叫端拒絕凍結。"""
    kw = dict(theme_key="theme_final", subcat_key="subcat_final", **caps)
    members, overflow = CN.apply_caps(ranked, **kw)
    before = {"members": [c["stock_id"] for c in members],
              "reserves": [c["stock_id"] for c in pick_reserves(members, overflow, caps, reserve_n)]}
    gone = {v["stock_id"] for v in vetoes}
    overflow = [c for c in overflow if c["stock_id"] not in gone]
    log, notes = [], []
    for v in vetoes:
        rec = dict(v, replaced_by=None)
        log.append(rec)
        hit = next((c for c in members if c["stock_id"] == v["stock_id"]), None)
        if hit is None:
            if v["stock_id"] not in before["reserves"]:
                notes.append(f"{v['by']} 否決的 {v['stock_id']} 不在本次名單或候補")
            continue
        new = next((r for r in pick_reserves(members, overflow, caps, reserve_n)
                    if hit["stock_id"] in r["swap_ok_for"]), None)
        members = [c for c in members if c is not hit]
        if new is None:
            notes.append(f"{v['stock_id']} 被否決後沒有合法候補可遞補")
            continue
        rec["replaced_by"] = new["stock_id"]
        overflow = [c for c in overflow if c["stock_id"] != new["stock_id"]]
        members.append({k: x for k, x in new.items() if k not in ("swap_ok_for", "line_status")})
    order = {c["stock_id"]: i for i, c in enumerate(ranked)}
    members.sort(key=lambda c: order[c["stock_id"]])
    return {"members": members, "reserves": pick_reserves(members, overflow, caps, reserve_n),
            "vetoes": log, "before": before, "notes": notes,
            "unclassified": [c["stock_id"] for c in overflow if c["line_status"] == CN.STATUS_UNCLASSIFIED]}


def official_rows(body, column) -> dict:
    """證交所月報 JSON → {西元日期: 收盤}。格式不符或沒有資料 → {}；非數字的列略過。"""
    out = {}
    if not isinstance(body, dict) or body.get("stat") != "OK" or column not in (body.get("fields") or []):
        return out
    at = body["fields"].index(column)
    for r in body.get("data") or []:
        try:
            y, m, d = str(r[0]).split("/")
            close = float(str(r[at]).replace(",", ""))
            if close > 0:
                out[date(int(y) + 1911, int(m), int(d)).isoformat()] = close
        except (IndexError, ValueError):
            continue
    return out


def extend_benchmark(df, official, base_date):
    """行情缺最後幾天時用官方收盤補到基準日。回傳 (補好的 df, 補的日期)；不能補回 (None, 原因)。

    行情最後一天的收盤須與官方相差 ≤0.1%，才算同一個序列（擋來源錯置與除息還原價）。只補收盤，不改既有資料。"""
    import pandas as pd
    if df is None or not len(df):
        return None, "行情完全沒有資料"
    last = str(df.index[-1])[:10]
    if base_date not in official:
        return None, f"官方來源也沒有 {base_date} 收盤"
    if last not in official or abs(float(df["Close"].iloc[-1]) / official[last] - 1) > BENCH_TOLERANCE:
        return None, f"{last} 的收盤與官方對不上"
    days = sorted(d for d in official if last < d <= base_date)
    add = pd.DataFrame({"Close": [official[d] for d in days]},
                       index=pd.DatetimeIndex(days, name=df.index.name).tz_localize(df.index.tz))
    return pd.concat([df, add]), days


def effective_range(quarter, base_date, holidays) -> tuple:
    """(首個交易日, 季末日)：基準日之後、且落在該季內的第一個交易日。"""
    start, end = QP._quarter_range(quarter)
    day_before = (date.fromisoformat(start) - timedelta(days=1)).isoformat()
    return CAL.next_trading_day(max(base_date, day_before), holidays), end


def sha(raw: bytes) -> str:
    return QP.HASH_PREFIX + hashlib.sha256(raw).hexdigest()


def dumps(doc) -> bytes:
    return (json.dumps(doc, ensure_ascii=False, indent=1) + "\n").encode("utf-8")


def write_atomic(path, raw: bytes):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    try:
        with open(tmp, "wb") as f:
            f.write(raw)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def read_json(path):
    """回傳 (內容或 None, 原始位元組或 None)。檔案存在但不是有效 JSON 物件 → Stop。"""
    if not os.path.isfile(path):
        return None, None
    with open(path, "rb") as f:
        raw = f.read()
    try:
        doc = json.loads(raw.decode("utf-8-sig"))
    except ValueError:
        doc = None
    if not isinstance(doc, dict):
        raise Stop(EXIT_REFUSED, f"檔案格式錯誤：{path}")
    return doc, raw


# ------------------------------------------------------------------ 外部資料（測試以替身取代）
class Sources:
    def now(self):
        return datetime.now(TW)

    def finmind(self, dataset, data_id, start, end):
        """單次呼叫、不重試（每次都占額度）。成功回 list；失敗回 None；額度用盡（402）→ Stop。"""
        import requests
        try:
            res = requests.get("https://api.finmindtrade.com/api/v4/data", timeout=15, params={
                "dataset": dataset, "data_id": data_id, "start_date": start, "end_date": end,
                "token": os.environ.get("FINMIND_TOKEN", "")})
            if res.status_code == 402:
                raise Stop(EXIT_BUDGET, "FinMind 回覆額度用盡（402）")
            body = res.json()
            return body.get("data", []) if res.ok and body.get("msg") == "success" else None
        except (requests.exceptions.RequestException, ValueError):
            return None

    price_limited = False

    def _price_alive(self) -> bool:
        """整批都抓不到時，用台積電分辨是被限流，還是那一批本來就沒有資料。"""
        import yfinance as yf
        try:
            return len(yf.download(["2330.TW"], period="5d", progress=False, threads=False)) > 0
        except Exception:
            return False

    def prices(self, tickers) -> dict:
        """1 年日線：{ticker: DataFrame}，抓不到的不列入。被限流就停止下載並設 price_limited。"""
        import time
        import pandas as pd
        import yfinance as yf
        out, self.price_limited = {}, False
        for i in range(0, len(tickers), 150):
            chunk, before = tickers[i:i + 150], len(out)
            try:
                data = yf.download(chunk, period="1y", progress=False, group_by="ticker", threads=False)
            except Exception as e:
                print(f"  ⚠️ 行情第 {i + 1} 檔起整批失敗：{type(e).__name__}")
                data = pd.DataFrame()
            for t in chunk:
                if isinstance(data.columns, pd.MultiIndex) and t in data.columns.get_level_values(0):
                    df = data[t].dropna(subset=["Close", "Volume"])
                    if len(df):
                        out[t] = df
            if len(out) == before and not self._price_alive():
                self.price_limited = True
                print(f"  ⛔ 第 {i + 1} 檔起抓不到，台積電也抓不到，研判被限流或斷線，停止下載")
                break
            time.sleep(1.0)
        return out

    def official_closes(self, name, base_date) -> dict:
        """證交所基準日當月收盤 {日期: 收盤}；失敗回 {}。"""
        import requests
        url, extra, column = OFFICIAL_CLOSE[name]
        try:
            res = requests.get(url, timeout=C.QC_STATUS_TIMEOUT_SEC,
                               params=dict(extra, response="json", date=base_date.replace("-", "")))
            res.raise_for_status()
            return official_rows(res.json(), column)
        except (requests.exceptions.RequestException, ValueError):
            return {}

    def status_raw(self) -> dict:
        import requests
        out = {}
        for src, url in C.QC_STATUS_SOURCES.items():
            try:
                res = requests.get(url, timeout=C.QC_STATUS_TIMEOUT_SEC)
                res.raise_for_status()
                out[src] = json.loads(res.content.decode("utf-8-sig"))
            except (requests.exceptions.RequestException, ValueError):
                out[src] = None
        return out


# ------------------------------------------------------------------ FinMind 快取與預算
class Fetcher:
    """逐次查快取 → 查預算 → 呼叫。進度就是快取檔本身，續跑時已抓過的不會重抓。
    計分資料不論來自快取或直接回應都逐列檢查日期，只回傳合格的列，異常記在 odd。原始回應照存，續跑不會一直重抓；
    要重新查詢異常的部分，用 retry_odd（指令 --retry-odd）。"""

    def __init__(self, src, path, radar_cache_path, base_date, limit, retry_odd=False):
        self.src, self.path, self.base_date = src, path, base_date
        self.budget = ApiBudget(limit, limit)
        self.calls = self.hits = 0
        self.failed, self.odd, self.retry_odd = [], {}, retry_odd
        self.store = (read_json(path)[0] or {}) if path else {}
        try:
            self.radar = read_json(radar_cache_path)[0] or {}
        except Stop:
            self.radar = {}

    def _fresh(self, entry, ttl_hours, same_day):
        if not isinstance(entry, dict) or not QP._is_date(entry.get("end")) \
                or (same_day and entry["end"] != self.base_date):
            return False
        return self.src.now() - datetime.fromisoformat(entry["ts"]) < timedelta(hours=ttl_hours)

    def save(self):
        write_atomic(self.path, json.dumps(self.store, ensure_ascii=False).encode("utf-8"))

    def _checked(self, dataset, rows, days, end):
        """end＝當初查詢的截止日；上限另受本次基準日限制（較晚基準日留下的快取不能混入）。"""
        if dataset not in DATED:
            return rows, {}
        start = (date.fromisoformat(end) - timedelta(days=days)).isoformat()
        return dated_rows(rows, start, min(end, self.base_date))

    def get(self, dataset, sid, days, ttl_hours, same_day):
        key = f"{dataset}_{sid}"
        entry = self.store.get(key)
        if self._fresh(entry, ttl_hours, same_day):
            good, bad = self._checked(dataset, entry["data"], days, entry["end"])
            if not (bad and self.retry_odd):
                self.hits += 1
                if bad:
                    self.odd[key] = bad
                return good
        start = (date.fromisoformat(self.base_date) - timedelta(days=days)).isoformat()
        entry = self.radar.get(f"{dataset}_{sid}_{start}_{self.base_date}")
        if isinstance(entry, dict) and entry.get("data"):
            good, bad = self._checked(dataset, entry["data"], days, self.base_date)
            if not bad:                                        # 雷達快取有異常列就整筆不用，改為自行查詢
                self.hits += 1
                return good
        if in_blackout(self.src.now()):
            raise Stop(EXIT_BUDGET, "進入 19:39–21:39 禁止時段")
        if not self.budget.allow(self.calls, 0):
            raise Stop(EXIT_BUDGET, f"本批 FinMind 預算 {self.budget.hard} 次用盡")
        self.calls += 1
        rows = self.src.finmind(dataset, sid, start, self.base_date)
        if rows is None:
            self.failed.append(key)
            return None
        self.store[key] = {"ts": self.src.now().isoformat(), "end": self.base_date, "data": rows}
        self.save()
        good, bad = self._checked(dataset, rows, days, self.base_date)
        if bad:
            self.odd[key] = bad
        return good


# ------------------------------------------------------------------ 建表
class Build:
    def __init__(self, src, quarter, base_date, mode, *, root=ROOT, input_dir=None, budget=C.BUILD_API_BUDGET,
                 holidays=None, retry_odd=False):
        import radar
        self.R, self.src, self.quarter, self.base_date, self.mode = radar, src, quarter, base_date, mode
        self.wdir = os.path.join(root, "watchlist")
        self.input = input_dir or root
        self.budget, self.retry_odd = budget, retry_odd
        self.formal = mode == "build"
        now = src.now()
        self.now = now
        if mode == "dry-run":
            self.out = os.path.join(self.wdir, "_dryrun", now.strftime("%Y%m%d_%H%M%S"))
        else:
            self.out = self.wdir
        stem = quarter + (".preview" if mode == "preview" else "")
        self.target = os.path.join(self.out, stem + ".json")
        self.universe_path = os.path.join(self.out, stem + ".universe.json")
        self.warnings, self.blockers, self.funnel = [], [], {}
        if holidays is None:
            holidays, warn = CAL.load_holidays_checked(
                os.environ.get("DREAMSTOCK_HOLIDAY_FILE", CAL.DEFAULT_HOLIDAY_FILE))
            self.warnings += warn
        self.holidays = holidays
        self.from_, self.to = effective_range(quarter, base_date, holidays)

    # ---- 人工檔
    def side(self, name):
        return read_json(os.path.join(self.wdir, f"{name}_{self.quarter}.json"))

    def load_side_files(self):
        if QS.SCORER_VERSION.startswith(("placeholder", "draft")):
            self.blockers.append(f"評分公式尚未經 JW 核准（{QS.SCORER_VERSION}），不得正式凍結")
        self.approval, self.approval_raw = self.side("approval")
        bad = approval_problems(self.approval, self.now, self.quarter)
        if bad:
            self.approval = None
            self.blockers.append("缺有效的 JW 核准紀錄 approval 檔：" + "；".join(bad))

        veto, _ = self.side("vetoes")
        self.veto_status = (veto or {}).get("status") or {r: "pending" for r in QP.VETO_RESEARCHERS}
        self.vetoes = (veto or {}).get("vetoes") or []
        if not isinstance(self.vetoes, list) or not all(isinstance(v, dict) and is_code(v.get("stock_id"))
                                                        for v in self.vetoes):
            raise Stop(EXIT_REFUSED, "否決檔不合規則：stock_id 須為 4～6 碼數字字串，例如 \"3090\"，不可省略引號或含空白")
        if not vetoes_complete(self.veto_status):
            self.blockers.append("研究員否決未完成：四位都須為 vetoed 或 declined")
        count = Counter(v.get("by") for v in self.vetoes)
        want = {r: 1 for r, s in self.veto_status.items() if s == "vetoed"}
        if dict(count) != want or any(not str(v.get(k) or "").strip() for v in self.vetoes
                                      for k in ("stock_id", "reason", "at")):
            raise Stop(EXIT_REFUSED, "否決檔不合規則：vetoed 者恰好 1 檔且附代碼、理由、時間，其他人不得有否決")
        if not all(filled(v["reason"]) and noted_by_now(v["at"], self.now) for v in self.vetoes):
            raise Stop(EXIT_REFUSED, "否決檔不合規則：理由須為文字，時間須可判讀且不晚於現在")
        if len({v["stock_id"] for v in self.vetoes}) != len(self.vetoes):
            raise Stop(EXIT_REFUSED, "否決檔不合規則：同一檔被重複否決")

        self.manual, self.manual_raw = self.side("manual_exclusions")
        bad = manual_problems(self.manual)
        at = tw_time((self.manual or {}).get("checked_at"))
        if self.manual and (at is None or at > self.now):
            bad.append("checked_at 須為含時區的時間，且不晚於現在")
        elif self.manual and self.formal and at.date().isoformat() != self.base_date:
            bad.append(f"人工核對日期（台北）為 {at.date()}，須為基準日 {self.base_date}")
        if bad:
            self.manual = None
            self.blockers.append("缺有效的人工核對檔 manual_exclusions：" + "；".join(bad))

        over, _ = self.side("theme_override")
        self.override = (over or {}).get("overrides") or []
        bad = override_problems(self.override, self.now)
        if bad:
            raise Stop(EXIT_REFUSED, *bad)
        drafts = [o["stock_id"] for o in self.override if "草案" in o["by"] or "待" in o["by"]]
        if drafts:
            self.blockers.append("補標還是草案、未經核准：" + "、".join(drafts))

    def load_heat(self):
        heat_doc, _ = read_json(os.path.join(self.input, "grace_theme_data.json"))
        self.heat = {t["name"]: QS.num(t.get("heat")) for t in (heat_doc or {}).get("themes", [])}
        heat_date = str((heat_doc or {}).get("source_price_date", ""))
        if heat_date and (not QP._is_date(heat_date) or heat_date > self.base_date):
            self.heat = {}                                     # 來源日無效或晚於基準日：不參與計分
            self.blockers.append(f"題材熱度來源日 {heat_date} 無效或晚於基準日 {self.base_date}，熱度不採用")
        elif heat_date < CAL.prev_trading_day(self.base_date, self.holidays):
            self.blockers.append(f"題材熱度資料過舊或缺檔（基準 {heat_date or '無'}）")
        self.heat_date = heat_date

    # ---- S0–S2
    def load_market(self):
        info, _ = read_json(os.path.join(self.input, "finmind_info_cache.json"))
        rows = None
        if info and (self.now.date() - date.fromisoformat(info.get("date", "2000-01-01"))).days < 7:
            rows = info.get("data")
        rows = rows or self.fetch.get("TaiwanStockInfo", "", 2500, 7 * 24, False)
        if not rows:
            raise Stop(EXIT_NO_DATA, "取不到股票清單")
        self.dated = rows_by_date(rows, self.base_date)
        found = {s: stock_info(s, g) for s, g in self.dated.items()}
        self.info = {s: r for s, (r, _) in found.items()}      # 市場別、名稱與產業別都取同一個有效日
        _, self.unsure, self.later = latest_industries(rows, self.base_date)
        skip = set(self.R.V10_SELF_POOL) | set(self.R.JIEFU_ETF_POOL)
        self.universe = sorted(s for s, r in self.info.items()
                               if not is_etf_like(s, r.get("industry_category")) and s not in skip
                               and r.get("type") in ("twse", "tpex"))
        ticker = {s: s + (".TWO" if self.info[s]["type"] == "tpex" else ".TW") for s in self.universe}
        extra = {"^TWII": "^TWII", "0050": "0050.TW"}
        got, how = PS.get_prices(self.src, list(ticker.values()) + list(extra.values()), self.base_date,
                                 os.path.join(self.wdir, f".build_px_{self.base_date}"), always=tuple(extra.values()))
        if not how["complete"]:
            raise Stop(EXIT_NO_DATA, f"行情下載中斷（研判被限流）：要 {how['wanted']} 檔，取得 {how['got']} 檔，"
                                     f"{len(how['interrupted'])} 檔沒問到結果。至少隔 20 分鐘再重跑同一指令，"
                                     "只會補抓缺的；不要連續重試")
        self.funnel.update({f"px_{k}": how[k] for k in ("wanted", "got", "valid")})
        if how["valid"] < how["wanted"]:
            self.warnings.append(f"行情 {how['wanted']} 檔中，{len(how['missing'])} 檔沒有資料、"
                                 f"{how['got'] - how['valid']} 檔沒有基準日收盤")
        self.px = {s: got[t] for s, t in ticker.items() if t in got}
        ok, why = is_market_data_sufficient(len(self.px), len(ticker))
        if not ok:
            raise Stop(EXIT_NO_DATA, why)
        self.eligibility_report({s: why for s, (_, why) in found.items() if why and s not in skip})
        latest = _latest_trade_date(self.px)
        self.bench = {k: got.get(t) for k, t in extra.items()}
        if latest != self.base_date:
            raise Stop(EXIT_NO_DATA, f"行情最新交易日 {latest} 與基準日 {self.base_date} 不符")
        for k, df in list(self.bench.items()):
            if df is not None and str(df.index[-1])[:10] == self.base_date:
                continue
            fixed, info = extend_benchmark(df, self.src.official_closes(k, self.base_date), self.base_date)
            if fixed is None:
                raise Stop(EXIT_NO_DATA, f"{k} 缺基準日 {self.base_date} 的收盤，官方備援也不能用：{info}")
            self.bench[k] = fixed
            self.warnings.append(f"{k} 行情缺收盤，改用證交所官方值補 " + "、".join(info))

    def eligibility_report(self, doubt):
        """日期不明的列不能決定收不收。資格有疑義、或沒有有效日又抓不到行情的股票，凍結前要有人確認。
        補標＝人工確認是一般股票（只對已留在候選範圍的有效）；人工排除＝確認不收。"""
        out = {str(e["stock_id"]) for e in self.manual["excluded"]} if self.manual else set()
        kept, named = set(self.universe), {o["stock_id"] for o in self.override}
        lost = {s: "沒有有效日期、也抓不到行情" for s in kept if not self.dated[s]["now"] and s not in self.px}
        open_ = {**{s: why for s, why in doubt.items() if not (s in kept and s in named)}, **lost}
        ask = [f"{s}（{open_[s]}）" for s in sorted(open_) if s not in out]
        if ask:
            self.blockers.append("股票清單日期不明，無法確認市場別或是否為 ETF，請更正來源或列入人工排除：" + "、".join(ask)
                                 + "。仍在候選範圍的也可以人工補標")

    # ---- S3–S8
    def load_status(self):
        def usable(b):
            at = tw_time(b.get("at")) if isinstance(b, dict) else None
            return at is not None and at <= self.now and at.date().isoformat() == self.base_date \
                and b.get("source") in C.QC_STATUS_SOURCES and filled(b.get("by")) \
                and re.match(r"https?://\S+$", str(b.get("url") or "")) is not None
        given = (self.manual or {}).get("source_backup") or []
        backup = [b for b in given if usable(b)]
        if len(backup) != len(given):
            self.warnings.append(f"官方來源人工補位有 {len(given) - len(backup)} 筆不採用"
                                 f"（須有來源、核對人、網址，時間為台北 {self.base_date} 且不晚於現在）")
        self.status = parse_status(self.src.status_raw(), self.now.isoformat(), backup)
        self.status_raw = dumps(self.status)
        for s, v in self.status["sources"].items():
            if v != "ok":
                self.warnings.append(f"官方來源 {s} 狀態 {v}：該市場查無命中的股票視為未查核")

    def gate(self, sid):
        excluded = {str(e["stock_id"]) for e in self.manual["excluded"]} if self.manual else None
        checked = {str(s) for s in self.manual["checked_ids"]} | excluded if self.manual else None
        r = self.info[sid]
        kw = dict(status_codes=QP.status_codes_for(self.status, sid, r["type"]),
                  manual_codes=QP.manual_codes_for(excluded, checked, sid), latest_trade_date=self.base_date)
        QP.assert_exclusion_inputs(**kw)
        return classify_exclusion(sid, self.px.get(sid), industry_category=r.get("industry_category"),
                                  min_listing_days=C.X3_MIN_LISTING_DAYS, x2_lookback=C.X2_LOOKBACK,
                                  x2_zero_streak=C.X2_ZERO_STREAK, **kw)

    def shortlist(self):
        f = self.funnel
        f.update({"universe": len(self.universe), "b1_x1": 0, "b1_x2": 0, "b1_x3": 0, "b1_x4": 0})
        self.gates, passed = {}, []
        for sid in self.universe:
            g = self.gate(sid)
            self.gates[sid] = g
            if g.excluded:
                f["b1_" + g.codes[0][:2].lower()] += 1
                continue
            passed.append(sid)
        self.liq = {s: liquidity_stats(self.px[s], C.LIQ_WINDOW) for s in passed}
        b2 = [s for s in passed
              if passes_liquidity(self.liq[s], C.LIQ_MIN_LOTS, C.LIQ_MIN_VALUE_NTD, C.LIQ_WINDOW)[0]]
        self.b2 = b2
        self.rs = {s: QS.relative_strength(self.px[s], self.bench["^TWII"]) for s in b2}
        by_rs = sorted((s for s in b2 if self.rs[s] is not None), key=lambda s: (-self.rs[s], s))
        top = by_rs[:C.Q_CANDIDATE_RS_TOP]
        etf = {"00923", "00910"}
        self.old = [s for k in (K.LEGACY_KEY_MAPLE, K.LEGACY_KEY_TESTER) for s in K.LEGACY_MEMBERSHIP[k] if s not in etf]
        self.theme_of = {s: name for name, cfg in self.R._v10_universe().items()
                         for sids in cfg["groups"].values() for s in sids}
        ok = set(b2)
        keep = list(dict.fromkeys(s for s in self.old if s in ok))
        pool = set(top) | {s for s in self.theme_of if s in ok}
        fill = [s for s in by_rs if s in pool and s not in keep]
        cand = keep + fill[:max(0, C.Q_CANDIDATE_MAX - len(keep))]
        rank = {s: i for i, s in enumerate(by_rs)}
        self.cand = sorted(cand, key=lambda s: rank.get(s, len(rank)))
        f.update({"b2": len(b2), "rs_top": len(top), "forced_old": len(keep),
                  "forced_theme": sum(s in ok for s in self.theme_of), "to_finmind": len(self.cand)})
        self.unverified = [s for s in self.cand if not self.gates[s].passed]
        if self.unverified:
            self.blockers.append(f"進評分的候選有 {len(self.unverified)} 檔未完成處置股查核："
                                 + "、".join(self.unverified))

    # ---- S9–S10
    def auto_label(self, sid, names) -> tuple:
        """某一天的產業別 → 自動標籤 (原題材, 原子類, 最終題材與子類)。題材宇宙的股票用題材名稱，不看產業別。"""
        ind = names[-1] or ""
        tag = self.R._v10_theme_tag(sid, self.R._get_theme_tag(
            ind, (self.yfi or {}).get("industry", {}).get(sid, ""), (self.yfi or {}).get("sector", {}).get(sid, ""), sid=sid))
        theme = self.theme_of.get(sid, ind)
        return theme, tag, cap_labels(theme, tag, () if sid in self.theme_of else names)

    def dated_label(self, sid, g) -> tuple:
        """(原題材, 原子類, 最終題材與子類, 需要補標的原因)。沒有有效日就留空、不回頭拿日期不明或未來的列。"""
        theme, tag, final = self.auto_label(sid, industry_names(g["now"]) or [None])
        maybe = g[UNDATED] + ([] if g["now"] else g[FUTURE])
        doubt = not g["now"] and sid not in self.theme_of or any(                          # 日期不明的任一列若才是最新，最終分類會不同
            self.auto_label(sid, [n])[2] != final for n in industry_names(maybe))
        return theme, tag, final, "、".join(k for k in (FUTURE, UNDATED) if g[k]) if doubt else ""

    def score(self):
        self.yfi, _ = read_json(os.path.join(self.input, "yf_info_cache.json"))
        over = {o["stock_id"]: o for o in self.override}      # 重複已在讀檔時擋下
        raws, self.cards, self.relabel = {}, {}, {}
        for sid in self.cand:
            data = {d: self.fetch.get(d, sid, days, ttl, same) for d, days, ttl, same in FETCH_ORDER}
            last = {d: max((str(r.get("date", ""))[:10] for r in rows or []), default="") for d, rows in data.items()}
            stale = last[INST] < self.base_date
            lots = self.liq[sid]["avg_vol_lots"]
            raws[sid] = {"fundamental": QS.raw_fundamental(data[REVENUE], self.base_date), "technical": self.rs[sid],
                         "chip": QS.raw_chip(data[INST], lots),
                         "theme": self.heat.get(self.theme_of[sid]) if sid in self.theme_of else 0}
            r = self.info[sid]
            theme, tag, final, doubt = self.dated_label(sid, self.dated[sid])
            if doubt:
                self.relabel[sid] = doubt
            o = over.get(sid)
            if o:
                final = cap_labels(o["theme"], o["subcat"])
            self.cards[sid] = {
                "stock_id": sid, "stock_name": r.get("stock_name", sid), "market": r["type"],
                "theme": theme, "subcat": tag, "in_theme_universe": sid in self.theme_of,
                "score_detail": {"raw": raws[sid], "last_date": last, "avg_vol_lots": round(lots, 1)},
                "freeze_price": round(QS.close_asof(self.px[sid], self.base_date), 2), "freeze_date": self.base_date,
                "legacy_pool": legacy_pool_of(sid, K.LEGACY_MEMBERSHIP, K.LEGACY_POOL_PRIORITY),
                "exposure": None, "x5_flag": QS.x5_flag(data[FINANCIAL]), "stale_chip": stale,
                "override_source": "override" if o else "auto",
                "theme_final": final[0], "subcat_final": final[1],
            }
        if self.fetch.failed:
            self.blockers.append(f"FinMind 有 {len(self.fetch.failed)} 筆抓取失敗，重跑同一指令只會補抓這些："
                                 + "、".join(self.fetch.failed[:10]))
        self.date_report()
        self.label_report(over)
        scores = QS.score_candidates(raws)
        for sid, c in self.cards.items():
            q = scores[sid]
            c["missing_dims"] = q.pop("missing_dims")
            c["q_score"] = q
        ranked = [c for c in self.cards.values() if c["q_score"]["total"] is not None]
        ranked.sort(key=lambda c: (-c["q_score"]["total"], -self.rs[c["stock_id"]], c["stock_id"]))
        for i, c in enumerate(ranked, 1):
            c["reason"] = self.reason(c)
            c["score_rank"] = i
        self.ranked = ranked
        self.funnel["scored"] = len(ranked)
        missing = [s for s, c in self.cards.items() if c["missing_dims"]]
        if missing:
            self.warnings.append(f"缺計分維度、不參與排名 {len(missing)} 檔：" + "、".join(missing))
        n_stale = sum(c["stale_chip"] for c in self.cards.values())
        if n_stale:
            self.warnings.append(f"籌碼資料未含基準日 {n_stale} 檔（stale_chip，不阻擋）")

    def date_report(self):
        """各類資料的截止日與異常筆數；計分或標示用到的資料有異常列 → 不得凍結（融資券目前沒有用到，只提醒）。"""
        self.data_dates = {"題材熱度": {"latest": self.heat_date}}
        for ds, name in DATED.items():
            last = {s: c["score_detail"]["last_date"][ds] for s, c in self.cards.items()}
            seen = [d for d in last.values() if d]
            odd = {k[len(ds) + 1:]: v for k, v in self.fetch.odd.items() if k.startswith(ds + "_")}
            kinds = Counter()
            for v in odd.values():
                kinds.update(v)
            self.data_dates[name] = {"latest": max(seen, default=""), "oldest": min(seen, default=""),
                                     "no_rows": len(last) - len(seen), "bad_rows": dict(kinds), "bad_stocks": sorted(odd)}
            for s, v in odd.items():
                if s in self.cards:
                    self.cards[s]["score_detail"].setdefault("bad_rows", {})[ds] = v
            if odd:
                text = f"{name}資料有 {sum(kinds.values())} 列日期異常（" + "、".join(f"{k} {n}" for k, n in kinds.items()) \
                       + "），已排除、不計分：" + "、".join(sorted(odd)[:10]) + ("…" if len(odd) > 10 else "")
                if ds == MARGIN:
                    self.warnings.append(text)
                else:
                    self.blockers.append(text + "。確認來源後加 --retry-odd 重跑，只會重新查詢這些")

    def label_report(self, over):
        """自動標籤靠得住嗎：產業別日期不明、標籤近似重複都不得凍結，補標即可解除。"""
        auto = [s for s in self.cards if s not in over and s not in self.theme_of]
        why = {**self.relabel, **{s: self.unsure[s] for s in auto if s in self.unsure}}
        doubt = [f"{s}（{why[s]}）" for s in self.cards if s in why and s not in over]
        if doubt:
            self.blockers.append("無法確定最新產業別、可能影響分類，請人工補標：" + "、".join(doubt))
        later = [s for s in auto if s in self.later]
        if later:
            self.warnings.append(f"股票清單有晚於基準日 {self.base_date} 的產業別，未採用：" + "、".join(later))
        self.blockers += label_problems(self.cards.values())

    @staticmethod
    def reason(c):
        raw = c["score_detail"]["raw"]
        parts = [f"近 3 月營收年增 {raw['fundamental']:+.1f}%", f"60 日相對大盤 {raw['technical']:+.1f} 個百分點",
                 f"外資投信淨買為日均量 {raw['chip']:+.1f} 倍"]
        if c["in_theme_universe"]:
            parts.append(f"題材熱度 {raw['theme']}")
        return "、".join(parts)

    # ---- S10–S13
    def assemble(self):
        caps = {"total_cap": C.Q_TOP_N, "theme_cap": C.Q_THEME_CAP, "subcat_cap": C.Q_SUBCAT_CAP}
        pick = select(self.ranked, self.vetoes, caps, C.Q_RESERVE_N)
        members, reserves = pick["members"], pick["reserves"]
        self.warnings += pick["notes"]
        if pick["unclassified"]:
            self.warnings.append("未分類暫排，待 Grace 補標：" + "、".join(pick["unclassified"]))
        self.funnel["after_caps"] = len(members)
        for i, c in enumerate(members + reserves, 1):
            c["rank"] = i
            c.pop("line_status", None)
        if len(members) != C.Q_TOP_N:
            self.blockers.append(f"精選只有 {len(members)} 檔，須為 {C.Q_TOP_N} 檔")
        if len(reserves) < C.Q_RESERVE_N:
            self.warnings.append(f"候補只有 {len(reserves)} 檔")
        chosen = {c["stock_id"] for c in members + reserves}
        left = sorted(chosen & {v["stock_id"] for v in self.vetoes})
        if left:
            raise Stop(EXIT_REFUSED, "被否決的股票仍在精選或候補：" + "、".join(left))

        diff = None
        if self.formal:
            prev, raw = read_json(os.path.join(self.wdir, f"{self.quarter}.preview.json"))
            bad = preview_problems(prev, raw, self.approval, self.quarter,
                                   CAL.prev_trading_day(self.base_date, self.holidays), self.now)
            self.blockers += bad
            if not bad:
                a, b = {m["stock_id"] for m in prev["members"]}, {m["stock_id"] for m in members}
                diff = {"added": sorted(b - a), "removed": sorted(a - b), "base": prev["base_date"],
                        "content_hash": prev["content_hash"], "file_sha256": sha(raw)}
        n_diff = len(diff["added"]) if diff else 0
        self.notify = n_diff > 3

        universe = {"schema": "watchlist_universe.v1", "quarter": self.quarter, "base_date": self.base_date,
                    "universe": self.universe, "b2_pass": self.b2,
                    "candidates": [dict(self.cards[s], rs60=self.rs[s], verified=self.gates[s].passed)
                                   for s in self.cand]}
        self.universe_raw = dumps(universe)
        self.doc = {
            "schema": QP.SCHEMA, "quarter": self.quarter,
            "status": QP.STATUS_FROZEN if self.formal else QP.STATUS_PREVIEW, "mode": self.mode,
            "rule_version": RULE_VERSION, "scorer_version": QS.SCORER_VERSION,
            "base_date": self.base_date, "effective_from": self.from_, "effective_to": self.to,
            "frozen_at": self.now.isoformat(timespec="seconds"), "built_by": "tools/build_quarter_watchlist.py",
            "approved": dict({k: self.approval[k] for k in QP.APPROVED_KEYS}, preview_diff_count=n_diff,
                             auto_effective=True, jw_notified=False) if self.approval else None,
            "params": {"weights": dict(QS.WEIGHTS), "liq_min_lots": C.LIQ_MIN_LOTS,
                       "liq_min_value_ntd": C.LIQ_MIN_VALUE_NTD, "theme_cap": C.Q_THEME_CAP,
                       "subcat_cap": C.Q_SUBCAT_CAP, "top_n": C.Q_TOP_N, "reserve_n": C.Q_RESERVE_N,
                       "candidate_rs_top": C.Q_CANDIDATE_RS_TOP, "candidate_max": C.Q_CANDIDATE_MAX,
                       "x3_min_listing_days": C.X3_MIN_LISTING_DAYS},
            "preregistration": {
                "benchmark_primary": "final_scored_candidates_equal_weight_class5",
                "benchmarks": ["b2_pass_class3_equal_weight", "not_selected_group", "pure_rs_top20", "^TWII", "0050",
                               "self_pool"],
                "entry": f"T+1 open ({self.from_})", "exit": f"{self.to} close",
                "judgement": "single quarter descriptive; J1 after 4 quarters",
                "spearman_dims": list(QS.DIMS) + ["total"], "signal_mode": C.QUARTER_SIGNAL_MODE},
            "funnel": self.funnel, "api": {"finmind_calls": self.fetch.calls, "cache_hits": self.fetch.hits},
            "theme_heat_date": self.heat_date, "data_dates": self.data_dates,
            "universe_ref": {"file": self.rel(self.universe_path), "sha256": sha(self.universe_raw)},
            "self_snapshot": list(self.R.V10_SELF_POOL), "theme_override": self.override,
            "veto_status": self.veto_status, "vetoes": pick["vetoes"], "pre_veto": pick["before"],
            "approval_ref": {"file": f"watchlist/approval_{self.quarter}.json",
                             "sha256": sha(self.approval_raw) if self.approval_raw else ""},
            "check_digest": {"status_snapshot_sha256": sha(self.status_raw),
                             "manual_exclusions_sha256": sha(self.manual_raw) if self.manual_raw else ""},
            "benchmark_freeze": {k: round(QS.close_asof(df, self.base_date), 2) for k, df in self.bench.items()},
            "members": members, "reserves": reserves, "nominations": [],
            "migration_watch": [{"stock_id": s, "legacy_pool": self.legacy(s), "until": self.to}
                                for s in dict.fromkeys(self.old) if s not in chosen],
            "changes": [], "preview_diff": diff, "warnings": self.warnings,
        }
        self.doc["content_hash"] = QP.canonical_content_hash(self.doc)

    def rel(self, path):
        return os.path.relpath(path, os.path.dirname(self.wdir)).replace(os.sep, "/")

    @staticmethod
    def legacy(sid):
        return legacy_pool_of(sid, K.LEGACY_MEMBERSHIP, K.LEGACY_POOL_PRIORITY)

    # ---- S14
    def check_and_write(self):
        if self.formal:
            self.blockers += QP.validate_doc(self.doc, self.now.date().isoformat())
        else:
            self.warnings += [f"預覽檢查：{b}" for b in self.blockers]
            bad = CN.validate_frozen(self.doc["members"], self.doc["reserves"],
                                     dict(self.doc["params"], theme_key="theme_final", subcat_key="subcat_final"))
            self.warnings += [f"預覽檢查：{v['code']}:{v['detail']}" for v in bad]
            self.blockers = []
        self.refuse_if_blocked()
        write_atomic(os.path.join(self.out, f"status_{self.quarter}.json"), self.status_raw)
        write_atomic(self.universe_path, self.universe_raw)
        write_atomic(self.target, dumps(self.doc))

    def refuse_if_blocked(self):
        if self.formal and self.blockers:
            raise Stop(EXIT_REFUSED, *self.blockers)

    # ---- 主流程
    def run(self):
        if self.now.date().isoformat() < self.base_date:
            raise Stop(EXIT_REFUSED, "建表日早於基準日")
        if self.formal and os.path.exists(self.target):
            raise Stop(EXIT_REFUSED, f"{self.rel(self.target)} 已凍結，不得覆寫")
        self.load_side_files()
        self.load_heat()
        self.refuse_if_blocked()                       # 缺人工檔或熱度過舊就先停，不花 FinMind 額度
        self.fetch = Fetcher(self.src, os.path.join(self.wdir, ".build_cache.json"),
                             os.path.join(self.input, "finmind_cache.json"), self.base_date, self.budget, self.retry_odd)
        self.load_market()
        self.load_status()
        self.shortlist()
        self.refuse_if_blocked()
        self.score()
        self.assemble()
        self.check_and_write()
        print(f"✅ 已寫出 {self.rel(self.target)}：精選 {len(self.doc['members'])}、候補 {len(self.doc['reserves'])}")
        print("   漏斗：" + "、".join(f"{k}={v}" for k, v in self.funnel.items()))
        print(f"   FinMind {self.fetch.calls} 次（快取 {self.fetch.hits}）")
        for name, d in self.data_dates.items():
            print(f"   資料日期｜{name}：最新 {d['latest'] or '無'}" + (
                f"、最舊的一檔 {d['oldest'] or '無'}、沒有資料 {d['no_rows']} 檔、異常 {sum(d['bad_rows'].values())} 列"
                if "oldest" in d else ""))
        if self.mode == "preview":
            print(f"   核准檔 preview 欄位請填：base_date {self.base_date}｜content_hash {self.doc['content_hash']}"
                  f"｜file_sha256 {sha(dumps(self.doc))}")
        for w in self.warnings:
            print(f"   ⚠️ {w}")
        if self.notify:
            print(f"   📣 須通知 JW：與預覽相差 {len(self.doc['preview_diff']['added'])} 檔")
        return EXIT_OK


# ------------------------------------------------------------------ 指令
def main(argv=None, src=None, **build_kw) -> int:
    ap = argparse.ArgumentParser(description="季度精選建表（不推送）")
    ap.add_argument("--quarter")
    ap.add_argument("--base-date")
    ap.add_argument("--build", action="store_true")
    ap.add_argument("--preview", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--retry-odd", action="store_true", help="重新查詢快取中日期異常的資料")
    ap.add_argument("--budget", type=int, default=C.BUILD_API_BUDGET)
    a = ap.parse_args(argv)
    if not 1 <= a.budget <= C.BUILD_API_BUDGET:
        ap.error(f"--budget 須為 1～{C.BUILD_API_BUDGET}")
    if a.preview and a.dry_run:
        ap.error("--preview 與 --dry-run 只能擇一")
    if not a.resume and not (a.build and a.quarter and a.base_date):
        ap.error("須指定 --quarter、--base-date、--build（或 --resume）")
    if not a.resume and (QP._quarter_key(a.quarter) is None or not QP._is_date(a.base_date)):
        ap.error("--quarter 須如 2027Q1，--base-date 須為 YYYY-MM-DD")

    src = src or Sources()
    progress_path = os.path.join(build_kw.get("root", ROOT), "watchlist", ".build_progress.json")
    job = {"quarter": a.quarter, "base_date": a.base_date,
           "mode": "preview" if a.preview else "dry-run" if a.dry_run else "build"}
    try:
        now = src.now()
        if in_blackout(now):
            raise Stop(EXIT_NOT_NOW, "19:39–21:39 不得執行（與 20:39 雷達共用 FinMind 額度）")
        last, _ = read_json(progress_path)
        if last:
            waited = now - datetime.fromisoformat(last["stopped_at"])
            if waited < timedelta(minutes=RESUME_WAIT_MIN):
                raise Stop(EXIT_NOT_NOW, f"上一批停止後須等 {RESUME_WAIT_MIN} 分鐘，已過 {int(waited.total_seconds() // 60)} 分鐘")
        if a.resume:
            if not last:
                raise Stop(EXIT_REFUSED, "沒有可續跑的進度")
            job = {k: last[k] for k in job}
        build = Build(src, budget=a.budget, retry_odd=a.retry_odd, **job, **build_kw)
        try:
            code = build.run()
        except Stop as e:
            used = getattr(build, "fetch", None)
            if used:
                print(f"   建表 FinMind 本批送出 {used.calls} 次（上限 {a.budget}；快取 {used.hits}、失敗 {len(used.failed)}）")
            if e.code == EXIT_BUDGET:
                write_atomic(progress_path, dumps(dict(job, stopped_at=src.now().isoformat())))
            raise
        if last:
            os.remove(progress_path)
        return code
    except Stop as e:
        print(f"⛔ 結束碼 {e.code}")
        for r in e.reasons:
            print(f"   - {r}")
        return e.code


if __name__ == "__main__":
    sys.exit(main())
