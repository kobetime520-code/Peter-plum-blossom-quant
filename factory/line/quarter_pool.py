"""factory/line/quarter_pool.py — L4 季度精選凍結名單讀取與季中轉出（2027Q1 C07）

依據（W 內可讀者）：docs/2027Q1_impl/review_20261217/C05.2A_Right_C07啟動簽核.md §4–5、
C05.2_Right_介面複核.md §1.3、§1.4、§3；C07.3_Right_U2規格對齊.md §4（S 原文逐欄轉引）；
R-2_規格定案.md §1.2（J1A-1～5）、§3（六題決議）、§3.1（status.v1）、§4（欄位表）、§5（D-1～D-12）。
R-3（2026-12-19，Left）依 R-2 對齊；R-2 §7 標「不採納／待決」者（P-1～P-8）一律未實作成硬規則。

性質：純讀取。load_watchlist 只以 "rb" 開檔讀取，不寫檔、不落盤、不建立全域快取；模組層級只有不可變常數。
     凍結檔對本模組唯讀。transfer_to_self 的持久化由本模組以外的寫入者負責（B2，L11），本模組只回傳
     overlap／transfers／transfer_pending。

J1A（不得放寬）：
  - 凍結當下 members 與 self_snapshot 重疊＝硬錯誤；硬錯誤優先於軟錯誤；fallback 不得視為可放行。
  - 季中合法轉出 1 檔剩 19：不遞補、不雙計、不整池 fallback；取消自選不自動恢復
    （依據是已記錄的轉出狀態＝凍結檔 changes[] 或呼叫端 transfers，不是當日 self_ids）。
  - 本模組不驗 G3（首日最低檔數由 C08／L11 驗）；validate_frozen 只驗上限。
  - transfer_to_self 核准人僅 "Peter"／"JW"（完全相等）；此限制只套 transfer_to_self，不擴及
    remove／add／veto／note（R-2 J1A-1）。add 合法、不改本季成員、只加警告、不判錯（R-2 J1A-2）。
"""
import hashlib
import json
import os
import re
from datetime import date as _date

from factory import config as C
from factory.line import concentration as CN
from factory.qc import exclusion as EX
from factory.warehouse import calendar as CAL

# ------------------------------------------------------------------ 常數（全部不可變）
SCHEMA = "watchlist.v1"
STATUS_FROZEN = "frozen"
STATUS_PREVIEW = "preview"
HASH_PREFIX = "sha256:"

# B4（C05.2A §4.2；範圍依 C07.1 §3 拍板，共 16 鍵）：雜湊範圍。
#   C07.1 定案：approval_ref、universe_ref 取整個頂層值；鍵名寫入 RS §4.1 待 U2。
#   C07.1 B4-3：quarter、status、effective_from、effective_to 納入（防季別改標與 preview 翻 frozen）。
HASH_FIELDS = ("members", "params", "preregistration", "base_date", "reserves", "theme_override",
               "self_snapshot", "veto_status", "vetoes", "approval_ref", "universe_ref", "check_digest",
               "quarter", "status", "effective_from", "effective_to")
HASH_EXCLUDED = ("content_hash", "changes", "warnings")

# 必要欄位最低集合＝HASH_FIELDS（16 鍵）＋ schema、content_hash（C07.1 §4 拍板；R-2 §4.4／D-8 定案）。
# approved 不列入 18 鍵、不入雜湊（R-5 另案），但缺少依 D-4 判 approval_missing。
REQUIRED_FIELDS = HASH_FIELDS + ("schema", "content_hash")

# B1（C05.2A §4.2；R-2 §4.2）：changes[] 新增 transfer_to_self。
CHANGE_TRANSFER = "transfer_to_self"
CHANGE_TRIGGER_J1A = "J1A"
CHANGE_REMOVE = "remove"
CHANGE_ADD = "add"
CHANGE_TYPES = ("remove", "add", "veto", "note", CHANGE_TRANSFER)   # remove/add/veto/note 轉引 C05.2 §3.2 A3
TRANSFER_REQUIRED = ("type", "trigger", "stock_id", "date", "approved_by", "note")   # R-2 §4.2 六鍵
TRANSFER_APPROVERS = ("Peter", "JW")      # R-2 J1A-1：完全相等；只套 transfer_to_self（含呼叫端 transfers）

# R-2 §4.1／D-5：veto_status 鍵剛好四位研究員；值 vetoed／declined（pending＝veto_pending 硬錯誤）。
VETO_RESEARCHERS = ("Tim", "Grace", "Joe", "Eric")
VETO_STATUS_VALUES = ("vetoed", "declined", "pending")
# R-2 §4.5／D-4：approval_ref＝{file, sha256}；核准人／時間在頂層 approved.rules_by／rules_at。
# 舊鍵 approval_ref.approved_by／approved_at 不再接受。讀取器只驗格式，不開外部檔。
APPROVAL_REF_KEYS = ("file", "sha256")
APPROVED_KEYS = ("rules_by", "rules_at")
# 轉引 C05.2 §1.3：check_digest 必含兩項快照摘要。R-2.1 P-2：universe_ref 的 file（非空字串）、sha256（格式見 _HASH_RE）必填；
# 雜湊範圍取 universe_ref 整個頂層值（C07.1 B4-2），其他額外鍵不驗；外部檔原始位元組重算交 L8 建表與驗收端。
CHECK_DIGEST_KEYS = ("status_snapshot_sha256", "manual_exclusions_sha256")
UNIVERSE_REF_KEYS = ("file", "sha256")
# R-2 §4.1／D-6：theme_override 為 list，元素鍵。
THEME_OVERRIDE_KEYS = ("stock_id", "theme", "subcat", "by", "at", "reason")
# R-2 §3 Q-8／D-7：集中度一律以最終標籤驗；params 若帶 theme_key／subcat_key 只准這兩值。
FINAL_THEME_KEY = "theme_final"
FINAL_SUBCAT_KEY = "subcat_final"
REF_NOTE = "approval_ref／universe_ref／check_digest 的 ref 內容未於讀取器重算（只驗格式；重算交 L8 建表與 L11 go_check）"

# R-2 §3.1／D-12：status.v1 依市場取用來源；命中優先；全 ok 才算已查核。
STATUS_SOURCES_BY_MARKET = (("twse", ("twse_punish", "twse_change_trading")),
                            ("tpex", ("tpex_disposal", "tpex_cmode")))
STATUS_CODES = ("disposition", "altered_trading", "full_delivery", "attention")
STATUS_HIT_CODES = ("disposition", "altered_trading", "full_delivery")   # attention 不排除、不證明已查核
T4_CODES = ("X1", "X2a", "X2b", "X2c")

# events.v1（C07.3 Q-7 轉引 S:531–562）：effect 只允許 warn_only；scope.pools 的 "*"＝全部池。
EVENT_EFFECTS = ("warn_only",)
EVENT_ALL_POOLS = "*"

_SID_RE = re.compile(r"^\d{4,6}$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_QUARTER_RE = re.compile(r"^(\d{4})Q([1-4])$")
_HASH_RE = re.compile(r"^sha256:[0-9a-f]{64}$")


# ------------------------------------------------------------------ 雜湊（B4 單一函式）
def canonical_content_hash(doc) -> str:
    """凍結檔 content_hash 的唯一規範化函式（L8 建表、C08 fixture 一律匯入本函式，不得自行重寫）。

    規則（C05.2A §4.2 B4；範圍依 C07.1 拍板；approval_ref、universe_ref 取整個頂層值）：
      1. 只取 doc 中 HASH_FIELDS 所列的頂層鍵（不存在的鍵不納入；load_watchlist 另以必要欄位擋缺鍵）。
         HASH_FIELDS（16 鍵）= members, params, preregistration, base_date, reserves, theme_override,
                       self_snapshot, veto_status, vetoes, approval_ref, universe_ref, check_digest,
                       quarter, status, effective_from, effective_to
      2. content_hash、changes、warnings 不列入雜湊（追加 changes 不破壞雜湊）；其他未列鍵
         （schema、rule_version、frozen_at、synthetic、notice 等）也不列入。
      3. json.dumps(subset, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
      4. 以 UTF-8 編碼後計算 SHA-256。
      5. 輸出 "sha256:" + 64 位小寫 hex。比對時不接受純 hex，也不接受舊四欄範圍。
    範圍為 C07.1 定案；寫入 RS §4.1 原文待 U2。
    """
    if not isinstance(doc, dict):
        raise TypeError("canonical_content_hash 需要 dict")
    subset = {k: doc[k] for k in HASH_FIELDS if k in doc}
    body = json.dumps(subset, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return HASH_PREFIX + hashlib.sha256(body.encode("utf-8")).hexdigest()


# ------------------------------------------------------------------ 小工具
def _is_date(s) -> bool:
    if not isinstance(s, str) or not _DATE_RE.match(s):
        return False
    try:
        _date.fromisoformat(s)
    except ValueError:
        return False
    return True


def _is_sid(s) -> bool:
    return isinstance(s, str) and bool(_SID_RE.match(s))


def quarter_of(date_str: str) -> str:
    d = _date.fromisoformat(date_str)
    return f"{d.year}Q{(d.month - 1) // 3 + 1}"


def _quarter_key(q: str):
    m = _QUARTER_RE.match(q or "")
    return (int(m.group(1)), int(m.group(2))) if m else None


def _quarter_range(q: str):
    y, n = _quarter_key(q)
    start = _date(y, 3 * n - 2, 1)
    end = _date(y + (n == 4), 1 if n == 4 else 3 * n + 1, 1)
    return start.isoformat(), _date.fromordinal(end.toordinal() - 1).isoformat()


def _nonempty_str(v) -> bool:
    return isinstance(v, str) and v.strip() != ""


# ------------------------------------------------------------------ 讀檔與硬錯誤驗證
def _read_doc(path):
    """純讀取：回傳 (doc, errors)。不快取、不寫檔。"""
    if not path:
        return None, ["file_missing:未提供路徑"]
    try:
        # 當季、上季共用檔名檢查。先固定 PathLike，再檢查 Windows 尾點及空白別名。
        path = os.fspath(path)
        if os.fsdecode(path).rstrip(" .").casefold().endswith(".preview.json"):
            return None, ["preview_filename:預覽檔不得作為凍結名單"]
        with open(path, "rb") as f:
            raw = f.read()
    except FileNotFoundError:
        return None, [f"file_missing:{os.path.basename(os.fsdecode(path))}"]      # 會寫進公開戰報，不帶本機路徑
    except OSError as e:
        return None, [f"file_unreadable:{type(e).__name__}"]
    try:
        doc = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        return None, [f"json_invalid:{type(e).__name__}"]
    if not isinstance(doc, dict):
        return None, ["not_object"]
    return doc, []


def _is_approver(v) -> bool:
    """R-2 J1A-1：只接受與 "Peter"／"JW" 完全相等的字串（不去空白、不轉大小寫）。"""
    return isinstance(v, str) and v in TRANSFER_APPROVERS


def _validate_transfer(i, ch, member_ids, ef, et) -> list:
    """transfer_to_self 單筆（R-2 §4.2、D-2）。只驗本類型，不影響 remove／add／veto／note。"""
    miss = [k for k in TRANSFER_REQUIRED if k not in ch]
    if miss:                                        # evidence 不能代替 note：缺 note 仍判缺
        return [f"changes_invalid:#{i} transfer_to_self 缺 {','.join(miss)}"]
    errs = []
    if ch["trigger"] != CHANGE_TRIGGER_J1A:
        errs.append(f"changes_invalid:#{i} transfer_to_self trigger 須為 J1A")
    if not _is_approver(ch["approved_by"]):
        errs.append(f"changes_invalid:#{i} transfer_to_self approved_by 只能為 Peter 或 JW（完全相等），"
                    f"收到 {ch['approved_by']!r}")
    if not isinstance(ch["note"], str):
        errs.append(f"changes_invalid:#{i} transfer_to_self note 須為字串（可為空字串）")
    if "evidence" in ch and not isinstance(ch["evidence"], str):
        errs.append(f"changes_invalid:#{i} transfer_to_self evidence 若出現須為字串")
    if "replaced_by" in ch and ch["replaced_by"] is not None:
        errs.append(f"changes_invalid:#{i} transfer_to_self replaced_by 若出現必須為 null（J1A 不遞補）")
    if not _is_sid(ch["stock_id"]):                 # R-3.1 C-1：先驗型別／格式，再做集合成員比對（避免不可雜湊值 TypeError）
        errs.append(f"changes_invalid:#{i} transfer_to_self stock_id 須為 4～6 碼數字字串，"
                    f"收到 {type(ch['stock_id']).__name__}")
    elif ch["stock_id"] not in member_ids:
        errs.append(f"changes_invalid:#{i} transfer_to_self 代碼 {ch['stock_id']!r} 不是成員")
    d = ch["date"]
    if _is_date(d) and _is_date(ef) and _is_date(et) and not (ef <= d <= et):
        errs.append(f"changes_invalid:#{i} transfer_to_self date {d} 不在有效區間 {ef}～{et}（含兩端）")
    return errs


def _validate_changes(changes, member_ids, ef=None, et=None) -> list:
    """changes[] 硬錯誤。ef／et＝本檔 effective_from／effective_to（transfer_to_self 日期閉區間，R-2 B1-6）。
    不實作：add 配 J1A 判錯（P-6）、同股多筆 transfer_to_self 判錯（P-7）。"""
    errs = []
    if not isinstance(changes, list):
        return ["changes_invalid:非 list"]
    for i, ch in enumerate(changes):
        if not isinstance(ch, dict) or ch.get("type") not in CHANGE_TYPES:
            errs.append(f"changes_invalid:#{i} type 不在列舉")
            continue
        if not _is_date(ch.get("date")):
            errs.append(f"changes_invalid:#{i} date 非 YYYY-MM-DD")
        if ch["type"] == CHANGE_TRANSFER:
            errs += _validate_transfer(i, ch, member_ids, ef, et)
        elif ch["type"] == CHANGE_REMOVE:
            sid = ch.get("stock_id")
            if not _is_sid(sid):                    # R-3.1 C-1：先驗 stock_id，再比對成員集合
                errs.append(f"changes_invalid:#{i} remove stock_id 須為 4～6 碼數字字串，收到 {type(sid).__name__}")
            elif sid not in member_ids:
                errs.append(f"changes_invalid:#{i} remove 代碼不是成員")
    return errs


def _is_hash(v) -> bool:
    return isinstance(v, str) and bool(_HASH_RE.match(v))


def _validate_refs(doc) -> list:
    """R-2 D-4／R-2.1 P-2：approval_ref／approved／universe_ref（file、sha256 必填）／check_digest。只驗結構與格式，不開外部檔。"""
    errs = []
    ap = doc["approval_ref"]
    if not isinstance(ap, dict) or not _nonempty_str(ap.get("file")) or ap.get("sha256") in (None, ""):
        errs.append("approval_missing:approval_ref 須為 {file 非空字串, sha256}")
    elif not _is_hash(ap["sha256"]):
        errs.append("approval_ref_hash_format:approval_ref.sha256 須為 sha256:+64 位小寫 hex")
    apd = doc.get("approved")
    if not isinstance(apd, dict) or not all(_nonempty_str(apd.get(k)) for k in APPROVED_KEYS):
        errs.append("approval_missing:approved.rules_by／approved.rules_at 須為非空字串"
                    "（舊鍵 approval_ref.approved_by／approved_at 不再接受）")
    ur = doc["universe_ref"]
    if not isinstance(ur, dict) or not _nonempty_str(ur.get("file")) or not _is_hash(ur.get("sha256")):
        errs.append("universe_ref_invalid:universe_ref 須為 {file 非空字串, sha256 為 sha256:+64 位小寫 hex}")
    cd = doc["check_digest"]
    if not isinstance(cd, dict) or not all(_is_hash(cd.get(k)) for k in CHECK_DIGEST_KEYS):
        errs.append("check_digest_invalid:" + "／".join(CHECK_DIGEST_KEYS) + " 須為 sha256:+64 位小寫 hex")
    return errs


def _validate_veto_status(vs) -> list:
    """R-2 D-5：鍵剛好 Tim／Grace／Joe／Eric；值 vetoed／declined；pending→veto_pending。"""
    if not isinstance(vs, dict) or set(vs) != set(VETO_RESEARCHERS) or len(vs) != len(VETO_RESEARCHERS) \
            or any(not isinstance(v, str) or v not in VETO_STATUS_VALUES for v in vs.values()):
        return [f"veto_status_invalid:鍵須剛好為 {'／'.join(VETO_RESEARCHERS)}，值須屬 vetoed／declined"]
    pend = [k for k in VETO_RESEARCHERS if vs[k] == "pending"]
    return ["veto_pending:" + ",".join(pend)] if pend else []


def _validate_theme_override(to) -> list:
    """R-2 D-6：list（無覆寫為 []），元素為含六鍵的 dict。"""
    if not isinstance(to, list):
        return ["theme_override_invalid:須為 list（無覆寫為 []）"]
    for i, e in enumerate(to):
        if not isinstance(e, dict) or any(k not in e for k in THEME_OVERRIDE_KEYS):
            return [f"theme_override_invalid:#{i} 元素須含 {','.join(THEME_OVERRIDE_KEYS)}"]
    return []


def _final_label_params(params):
    """R-2 Q-8：回傳 (給 CN 的參數副本, 錯誤)。params 本體不改（雜湊不受影響）。"""
    errs = []
    for k, allowed in (("theme_key", FINAL_THEME_KEY), ("subcat_key", FINAL_SUBCAT_KEY)):
        if k in params and params[k] != allowed:
            errs.append(f"params_invalid:{k} 只准 {allowed}，收到 {params[k]!r}")
    return dict(params, theme_key=FINAL_THEME_KEY, subcat_key=FINAL_SUBCAT_KEY), errs


def validate_doc(doc, today: str, *, role: str = "current", expected_quarter_lt=None) -> list:
    """凍結檔硬錯誤清單（空＝通過）。role="current" 另驗未過期；"previous" 需 quarter < expected_quarter_lt。
    不判 G3（最低檔數）；validate_frozen 任何非空回傳都是硬錯誤。"""
    if not isinstance(doc, dict):
        return ["not_object"]
    if doc.get("synthetic"):
        return ["synthetic_stub:合成測試名單不得作為正式輸入"]
    errs = []
    if doc.get("schema") != SCHEMA:
        errs.append(f"schema_invalid:{doc.get('schema')!r}")
    missing = [k for k in REQUIRED_FIELDS if k not in doc]
    if missing:
        errs.append("missing_field:" + ",".join(missing))
        return errs          # 缺必要欄位時不再往下（避免連鎖 KeyError）

    st = doc["status"]
    if st == STATUS_PREVIEW:
        errs.append("status_preview:preview 不得作為凍結名單")
    elif st != STATUS_FROZEN:
        errs.append(f"status_invalid:{st!r}")

    q = doc["quarter"]
    if _quarter_key(q) is None:
        errs.append(f"quarter_invalid:{q!r}")
    else:
        qs, qe = _quarter_range(q)
        ef, et, bd = doc["effective_from"], doc["effective_to"], doc["base_date"]
        if not (_is_date(ef) and _is_date(et) and _is_date(bd)):
            errs.append("date_invalid:base_date／effective_from／effective_to 須為 YYYY-MM-DD")
        else:
            if not (qs <= ef <= et <= qe):
                errs.append(f"quarter_mismatch:{q} 有效區間 {ef}～{et} 不在 {qs}～{qe} 內")
            if bd > ef:
                errs.append("date_invalid:base_date 晚於 effective_from")
            if role == "current" and today > et:
                errs.append(f"expired:今日 {today} 已超過 effective_to {et}")
        if expected_quarter_lt and _quarter_key(expected_quarter_lt) and \
                not _quarter_key(q) < _quarter_key(expected_quarter_lt):
            errs.append(f"quarter_not_previous:{q} 不早於 {expected_quarter_lt}")

    members, reserves, params = doc["members"], doc["reserves"], doc["params"]
    member_ids = []
    if not isinstance(members, list) or not members:
        errs.append("members_invalid:須為非空 list")
        members = []
    for i, m in enumerate(members):
        if not isinstance(m, dict) or not _is_sid(m.get("stock_id")):
            errs.append(f"member_invalid:#{i} stock_id 須為 4～6 碼數字字串")
        else:
            member_ids.append(m["stock_id"])
    if not isinstance(reserves, list):
        errs.append("reserves_invalid:須為 list")
        reserves = []
    for i, r in enumerate(reserves):
        if not isinstance(r, dict) or not _is_sid(r.get("stock_id")):
            errs.append(f"reserve_invalid:#{i} stock_id 須為 4～6 碼數字字串")
        elif "swap_ok_for" in r and (not isinstance(r["swap_ok_for"], list)
                                     or not all(isinstance(s, str) for s in r["swap_ok_for"])):
            errs.append(f"reserve_invalid:#{i} swap_ok_for 須為代碼字串 list")
    if not isinstance(params, dict):
        errs.append("params_invalid:須為 dict")
    else:
        cn_params, perrs = _final_label_params(params)                 # Q-8：副本固定最終標籤鍵
        errs += perrs
        if not any(e.startswith(("member_invalid", "reserve_invalid", "members_invalid")) for e in errs):
            for v in CN.validate_frozen(members, reserves, cn_params):  # 非空即違規（含 params_invalid）
                errs.append(f"frozen_invalid:{v['code']}:{v['detail']}")

    snap = doc["self_snapshot"]
    if not isinstance(snap, list) or not all(_is_sid(s) for s in snap):
        errs.append("self_snapshot_invalid:須為 4～6 碼代碼 list")
    else:
        both = sorted(set(snap) & set(member_ids))
        if both:
            errs.append("self_overlap_at_freeze:" + ",".join(both))     # J1A 硬錯誤

    errs += _validate_refs(doc)
    errs += _validate_veto_status(doc["veto_status"])
    if not isinstance(doc["vetoes"], list):
        errs.append("vetoes_invalid:須為 list")
    errs += _validate_theme_override(doc["theme_override"])
    if not isinstance(doc["preregistration"], dict):
        errs.append("preregistration_invalid:須為 dict")

    errs += _validate_changes(doc.get("changes", []), set(member_ids),
                              doc["effective_from"], doc["effective_to"])

    ch = doc["content_hash"]
    if not isinstance(ch, str) or not _HASH_RE.match(ch):
        errs.append("content_hash_format:須為 sha256:+64 位小寫 hex（不接受純 hex）")
    elif ch != canonical_content_hash(doc):
        errs.append("content_hash_mismatch")
    return errs


# ------------------------------------------------------------------ 呼叫端輸入檢查
def _check_self_ids(self_ids):
    if self_ids is None:
        return None
    if isinstance(self_ids, (str, bytes)) or not isinstance(self_ids, (set, frozenset)):
        raise TypeError("self_ids 須為 set／frozenset 或 None（不接受字串）")
    if not all(isinstance(s, str) for s in self_ids):
        raise TypeError("self_ids 元素須為字串代碼")
    return frozenset(self_ids)


def _check_transfers(transfers):
    if transfers is None:
        return []
    if not isinstance(transfers, (list, tuple)):
        raise TypeError("transfers 須為 list／tuple 或 None")
    out = []
    for t in transfers:
        if not isinstance(t, dict) or not isinstance(t.get("stock_id"), str) or not _is_date(t.get("date")):
            raise ValueError("transfers 每筆須為 dict 且含 stock_id（字串）與 date（YYYY-MM-DD）")
        if t.get("type", CHANGE_TRANSFER) != CHANGE_TRANSFER:
            raise ValueError("transfers 的 type 只能是 transfer_to_self")
        if not _is_approver(t.get("approved_by")):                     # R-2 §3.2 b（J-2，Peter 知悉）
            raise ValueError("transfers 每筆須帶 approved_by，且只能為 Peter 或 JW（完全相等），"
                             f"收到 {t.get('approved_by')!r}")
        out.append(dict(t))
    return out


# ------------------------------------------------------------------ 主讀取器
def load_watchlist(path_current, path_previous, today, *, self_ids=None, transfers=None) -> dict:
    """讀凍結名單（三參數呼叫照舊可用）。純讀取：不改凍結檔、不落盤、不用全域快取。

    self_ids：呼叫端當日自選代碼 set／frozenset。None＝未提供 → 只做硬錯誤檢查（self_snapshot 取自凍結檔），
              略過軟錯誤，warnings 註記，overlap 回 None（不是「無重疊」）。
    transfers：呼叫端顯式傳入的已記錄轉出（欄位同 changes[] 的 transfer_to_self；至少 stock_id、date、
              approved_by∈{Peter, JW}，缺或不符 ValueError；非成員、日期在有效區間外 → 警告並忽略；
              date > today → 不套用並警告）。
    回退：當季缺檔／損壞／preview／任何硬錯誤 → 只能回退至有效上季；兩季皆無效 → 空池。
          凡回退一律 fallback=True、fallback_reasons 列原因，blocking 非空（fallback 不得視為可放行）。
    回傳鍵：fallback, source, quarter, members, params, changes, content_hash, errors, fallback_reasons,
           overlap, overlap_checked, transfers, transfer_pending, warnings, blocking, meta, benchmark_freeze。
    meta["ref_note"]：ref 內容未於讀取器重算（R-2 D-4）。benchmark_freeze 不入雜湊（R-5 另案），原樣複本。
    """
    if not _is_date(today):
        raise ValueError(f"today 須為 YYYY-MM-DD，收到 {today!r}")
    sids = _check_self_ids(self_ids)
    caller_transfers = _check_transfers(transfers)
    warnings, reasons, errors = [], [], {"current": [], "previous": []}

    cur, e = _read_doc(path_current)
    if cur is not None:
        e = validate_doc(cur, today, role="current")
    errors["current"] = e
    chosen, source = (cur, "current") if not e else (None, None)

    if chosen is None:
        reasons.append("當季無效：" + "；".join(e))
        cq = cur.get("quarter") if isinstance(cur, dict) and _quarter_key(cur.get("quarter")) else quarter_of(today)
        prev, pe = _read_doc(path_previous) if path_previous else (None, ["file_missing:未提供上季路徑"])
        if prev is not None:
            pe = validate_doc(prev, today, role="previous", expected_quarter_lt=cq)
        errors["previous"] = pe
        if not pe:
            chosen, source = prev, "previous"
            warnings.append(f"已回退至上季 {prev['quarter']}（fallback，不得視為可放行）")
        else:
            reasons.append("上季無效：" + "；".join(pe))

    out = {"fallback": source != "current", "source": source or "none", "errors": errors,
           "fallback_reasons": reasons, "warnings": warnings, "overlap": None,
           "overlap_checked": False, "transfers": [], "transfer_pending": [], "blocking": [],
           "quarter": None, "members": [], "params": {}, "changes": [], "content_hash": None, "meta": {},
           "benchmark_freeze": None}
    if chosen is None:
        out["warnings"].append("兩季皆無效：回空池")
        out["blocking"] = list(reasons)
        return out

    members = [dict(m) for m in chosen["members"]]
    member_ids = {m["stock_id"] for m in members}
    changes = [dict(c) for c in chosen.get("changes", [])]
    bf = chosen.get("benchmark_freeze")
    ef, et = chosen["effective_from"], chosen["effective_to"]
    meta = {k: chosen[k] for k in ("base_date", "effective_from", "effective_to")}
    meta.update({k: chosen.get(k) for k in ("rule_version", "frozen_at")}, ref_note=REF_NOTE)
    out.update(quarter=chosen["quarter"], members=members, params=dict(chosen["params"]),
               changes=changes, content_hash=chosen["content_hash"], meta=meta,
               benchmark_freeze=dict(bf) if isinstance(bf, dict) else None)
    if today < ef:
        warnings.append(f"尚未生效：今日 {today} 早於 effective_from {ef}")

    # 已記錄轉出：凍結檔 changes[]（date ≤ today）＋呼叫端 transfers（date ≤ today）；同股 changes 優先、不雙計
    recorded = {}
    for c in changes:
        if c["type"] == CHANGE_ADD:                                     # R-2 J1A-2：不判錯、不改成員、不靜默
            warnings.append(f"add 不改本季成員（J1A 不遞補）：{c.get('stock_id')!r} 於 {c.get('date')} 的 add 未套用")
        elif c["type"] == CHANGE_TRANSFER:
            if c["date"] <= today:
                recorded.setdefault(c["stock_id"], dict(c, source="changes", recorded=True))
            else:
                warnings.append(f"transfer_to_self {c['stock_id']} 日期 {c['date']} 晚於今日 {today}，尚未套用")
    for t in caller_transfers:
        if t["stock_id"] not in member_ids:
            warnings.append(f"transfers 代碼 {t['stock_id']} 不是本季成員，忽略")
            continue
        if not (ef <= t["date"] <= et):
            warnings.append(f"transfers 代碼 {t['stock_id']} 日期 {t['date']} 不在有效區間 {ef}～{et}，忽略")
            continue
        if t["date"] <= today:
            recorded.setdefault(t["stock_id"], dict(t, type=CHANGE_TRANSFER, source="caller", recorded=True))
        else:
            warnings.append(f"transfers 代碼 {t['stock_id']} 日期 {t['date']} 晚於今日 {today}，尚未套用")

    pending = []
    if sids is None:
        warnings.append("self_ids 未提供：只做硬錯誤檢查，未檢查季中重疊（不代表無重疊）")
    else:
        overlap = sorted(sids & member_ids)
        out["overlap"], out["overlap_checked"] = overlap, True
        for sid in overlap:
            if sid not in recorded:
                pending.append({"type": CHANGE_TRANSFER, "trigger": CHANGE_TRIGGER_J1A, "stock_id": sid,
                                "date": today, "approved_by": None, "note": "季中自選重疊，待寫入者記錄",
                                "source": "detected", "recorded": False})
        if pending:
            warnings.append("transfer_pending：" + ",".join(p["stock_id"] for p in pending)
                            + " 已偵測重疊但尚未記錄（須由寫入者當日寫入 changes[]）")
            out["blocking"].append("transfer_pending:" + ",".join(p["stock_id"] for p in pending))
    out["transfers"] = sorted(recorded.values(), key=lambda r: r["stock_id"]) + pending
    out["transfer_pending"] = [p["stock_id"] for p in pending]
    if out["fallback"]:
        out["blocking"] = list(reasons) + out["blocking"]
    return out


def active_members(wl: dict, today: str) -> list:
    """今日有效成員（依 rank 原序，複本）。排除：changes 中 date ≤ today 的 remove／transfer_to_self、
    wl["transfers"] 中 date ≤ today 者（含當日偵測待記錄者，避免同卡雙計）。不遞補候補。
    add 不改本季成員（R-2 J1A-2；警告由 load_watchlist 發出）。"""
    if not _is_date(today):
        raise ValueError(f"today 須為 YYYY-MM-DD，收到 {today!r}")
    gone = {c["stock_id"] for c in wl.get("changes", [])
            if c.get("type") in (CHANGE_REMOVE, CHANGE_TRANSFER) and c.get("date", "9999") <= today}
    gone |= {t["stock_id"] for t in wl.get("transfers", []) if t.get("date", "9999") <= today}
    return [dict(m) for m in wl.get("members", []) if m["stock_id"] not in gone]


# ------------------------------------------------------------------ 卡片欄位
def _ret_raw(base, now):
    """R-2.1 P-10：未捨入百分比報酬（完整精度）；輸入無效 → None。捨入只在輸出端做一次。"""
    if not isinstance(base, (int, float)) or not isinstance(now, (int, float)) or isinstance(base, bool) \
            or isinstance(now, bool) or base <= 0:
        return None
    return (now / base - 1.0) * 100.0


def twii_freeze_of(benchmark_freeze):
    """指數基期＝benchmark_freeze["^TWII"]（R-2 D-10；C07.3 Q-6 轉引 S:491）。缺、非正數、bool → None。"""
    v = benchmark_freeze.get("^TWII") if isinstance(benchmark_freeze, dict) else None
    if not isinstance(v, (int, float)) or isinstance(v, bool) or v <= 0:
        return None
    return v


def quarter_card_fields(member: dict, card: dict, twii_close_freeze, twii_close_now) -> dict:
    """季度精選卡附加欄位（純函式，不改傳入 member／card）。簽名依 S:356–357（C07.3 Q-6 轉引）。
    基期價讀 member["freeze_price"]（及 freeze_date）；現價讀 card["close"]；
    指數基期 twii_close_freeze 由呼叫端取 benchmark_freeze["^TWII"]（可用 twii_freeze_of）。
    輸出鍵對齊 S:183：freeze_price、q_return_since_freeze（%）＝close／freeze_price −1、
    q_excess_vs_twii（百分點）＝q_return_since_freeze −（twii_close_now／twii_close_freeze −1）。
    R-2.1 P-10：兩者皆以未捨入完整精度計算，各自最終 round(…, 2) 僅一次（超額不得由已捨入報酬相減）。
    任何輸入缺失、非數值、bool 或基期非正數 → 對應值 None，並列入 missing（不以 0 冒充）。"""
    fp = member.get("freeze_price")
    close = card.get("close") if isinstance(card, dict) else None
    qr_raw = _ret_raw(fp, close)
    ir_raw = _ret_raw(twii_close_freeze, twii_close_now)
    qr = None if qr_raw is None else round(qr_raw, 2)
    ex = None if qr_raw is None or ir_raw is None else round(qr_raw - ir_raw, 2)
    missing = [k for k, v in (("q_return_since_freeze", qr), ("q_excess_vs_twii", ex)) if v is None]
    return {"stock_id": member.get("stock_id"), "rank": member.get("rank"),
            "freeze_price": fp, "freeze_date": member.get("freeze_date"),
            "q_return_since_freeze": qr, "q_excess_vs_twii": ex, "missing": missing}


# ------------------------------------------------------------------ 事件窗口（只警示；events.v1）
def _str_list(v) -> bool:
    return isinstance(v, list) and all(isinstance(x, str) for x in v)


def _event_span(ev):
    """回傳 (d0, d1) 或 None。date 非 null 時為單日；date 為 null 時用 date_window{from,to}。"""
    d = ev.get("date")
    if d is not None:
        return (d, d) if _is_date(d) else None
    w = ev.get("date_window")
    if isinstance(w, dict) and _is_date(w.get("from")) and _is_date(w.get("to")) and w["from"] <= w["to"]:
        return w["from"], w["to"]
    return None


def _event_offsets(ev, pre, post):
    w = ev.get("window")
    if w is None:
        return pre, post
    if not isinstance(w, dict):
        return None
    p0, p1 = w.get("pre", pre), w.get("post", post)
    for v in (p0, p1):
        if not isinstance(v, int) or isinstance(v, bool) or v < 0:
            return None
    return p0, p1


def _event_hit(scope, card, pool_key):
    """scope{pools, themes, stock_ids}：任一命中即適用；pools 含 "*"＝全部池。結構錯回 None。"""
    if not isinstance(scope, dict):
        return None
    pools, themes, sids = scope.get("pools", []), scope.get("themes", []), scope.get("stock_ids", [])
    if not (_str_list(pools) and _str_list(themes) and _str_list(sids)):
        return None
    theme = card.get(FINAL_THEME_KEY) or card.get("theme")
    return (EVENT_ALL_POOLS in pools or (pool_key is not None and pool_key in pools)
            or (theme is not None and theme in themes) or card.get("stock_id") in sids)


def event_flags_report(card, pool_key, events, today, holidays,
                       pre: int = C.EVENT_PRE_DAYS, post: int = C.EVENT_POST_DAYS) -> dict:
    """event_flags_for 的完整版：回傳 {"flags": [...], "warnings": [...]}。
    events：events.v1 的事件 list，或 {"schema": "events.v1", "events": [...]}。
    窗口＝[d0 前 pre 個交易日, d1 後 post 個交易日]（含端點）；事件的 window{pre,post} 覆寫預設。
    phase：today < d0 → "pre"；d0 ≤ today ≤ d1 → "day"；today > d1 → "post"。
    confirmed：僅 confirmed is True 且 date 非 null 時為 True（只有 date_window 者一律 False）。
    日期／window／scope 結構錯而無法判定適用範圍 → 略過並警告。
    日期、window、scope 有效且命中者，即使 effect 缺漏或不是 "warn_only" 仍產生旗標（語意一律只警示、不升級為阻擋），
    並於 warnings 記原因（R-3.1 C-2；寧可多警示、不可少警示）。不命中者不產生旗標也不為 effect 警告。
    整份事件檔 schema 無效 → flags 為空，warnings 明示「事件檔無效，事件警示未查核」（不得當成「無事件」）。
    只警示，不改 action、不改傳入資料。
    holidays：假日集合；None＝假日檔缺失 → 只排除週六日並回 warnings。"""
    if not _is_date(today):
        raise ValueError(f"today 須為 YYYY-MM-DD，收到 {today!r}")
    warns = []
    if isinstance(events, dict):
        if events.get("schema") != "events.v1" or not isinstance(events.get("events"), list):
            return {"flags": [], "warnings": [f"事件檔無效，事件警示未查核：schema 須為 events.v1 且含 events list，"
                                              f"收到 {events.get('schema')!r}"]}
        events = events["events"]
    elif events is not None and not isinstance(events, list):
        return {"flags": [], "warnings": [f"事件檔無效，事件警示未查核：須為 events.v1 文件或事件 list，"
                                          f"收到 {type(events).__name__}"]}
    if holidays is None:
        warns.append("假日檔缺失：事件窗口僅排除週六日，國定假日未計入")
        hol = set()
    else:
        hol = set(holidays)
    flags, dates = [], []
    for i, ev in enumerate(events or []):
        if not isinstance(ev, dict):
            warns.append(f"事件 #{i} 非物件，略過")
            continue
        span = _event_span(ev)
        if span is None:
            warns.append(f"事件 #{i} 缺有效 date 或 date_window，略過")
            continue
        offs = _event_offsets(ev, pre, post)
        if offs is None:
            warns.append(f"事件 #{i} window 須為 {{pre, post}} 非負整數，略過")
            continue
        hit = _event_hit(ev.get("scope"), card, pool_key)
        if hit is None:
            warns.append(f"事件 #{i} scope 須為 {{pools, themes, stock_ids}} 字串清單，略過")
            continue
        if not hit:
            continue
        d0, d1 = span
        dates += [d0, d1]
        start = CAL.shift_trading_days(d0, -offs[0], hol)
        end = CAL.shift_trading_days(d1, offs[1], hol)
        if not start or not end:
            warns.append(f"事件 #{i} 窗口無法計算（日曆缺口）")
            continue
        if start <= today <= end:
            phase = "pre" if today < d0 else ("day" if today <= d1 else "post")
            flags.append({"id": ev.get("id"), "title": ev.get("title"), "phase": phase,
                          "confirmed": ev.get("confirmed") is True and ev.get("date") is not None})
            if ev.get("effect") not in EVENT_EFFECTS:   # R-3.1 C-2：仍警示、不升級為阻擋；留明確原因
                warns.append(f"事件 #{i} effect 缺漏或非 warn_only（收到 {ev.get('effect')!r}），已依只警示處理")
    if holidays is not None and dates:
        warns += CAL.year_coverage_warnings(hol, dates + [today])
    return {"flags": flags, "warnings": warns}


def event_flags_for(card, pool_key, events, today, holidays,
                    pre: int = C.EVENT_PRE_DAYS, post: int = C.EVENT_POST_DAYS) -> list:
    """S:362–365（C07.3 Q-7 轉引）簽名：回傳 [{id, title, phase, confirmed}]。只警示，不改 action。
    警告訊息請用 event_flags_report 取得。"""
    return event_flags_report(card, pool_key, events, today, holidays, pre, post)["flags"]


# ------------------------------------------------------------------ classify_exclusion 呼叫端斷言（§1.4）
def _check_code_set(name, v):
    if v is None:
        return
    if isinstance(v, (str, bytes)):
        raise TypeError(f"{name} 不可為字串（set(str) 會拆成單字元）；須為 set／frozenset 或 None")   # L1／L2
    if isinstance(v, dict):
        raise TypeError(f"{name} 不可傳整份快照 dict；須先依代碼取出單檔集合")                       # L3
    if not isinstance(v, (set, frozenset)):
        raise TypeError(f"{name} 須為 set／frozenset 或 None，收到 {type(v).__name__}")
    if not all(isinstance(x, str) for x in v):
        raise TypeError(f"{name} 元素須為字串")


def assert_exclusion_inputs(*, status_codes, manual_codes, latest_trade_date):
    """呼叫 classify_exclusion 前的斷言（不改 L3）。L6：缺證須傳 None，由 status_codes_for／manual_codes_for 產生。"""
    _check_code_set("status_codes", status_codes)
    _check_code_set("manual_codes", manual_codes)
    if latest_trade_date is None or latest_trade_date == "" or not _is_date(latest_trade_date):   # L7
        raise ValueError(f"latest_trade_date 須為非空 YYYY-MM-DD，收到 {latest_trade_date!r}")


def _status_structure_ok(snapshot) -> bool:
    if not isinstance(snapshot, dict) or snapshot.get("schema") != "status.v1":
        return False
    if not isinstance(snapshot.get("sources"), dict) or not isinstance(snapshot.get("items"), list):
        return False
    return all(isinstance(it, dict) and isinstance(it.get("stock_id"), str) and it.get("code") in STATUS_CODES
               for it in snapshot["items"])


def status_codes_for(snapshot, stock_id: str, market: str):
    """由 status.v1 快照取單檔狀態碼集合（X2b；沿用 L3 的 None／集合二元介面）。R-2 §3.1／D-12：
      1 結構錯（schema≠status.v1、sources 非物件、items 非清單、任一 item 非物件或缺 stock_id／code、
        code 不在 disposition|altered_trading|full_delivery|attention）→ 整份 None。
      2 市場：twse 看 twse_punish、twse_change_trading；tpex 看 tpex_disposal、tpex_cmode；其他市場 → None。
      3 命中優先：該股 items 有 disposition／altered_trading／full_delivery（不論來源狀態）→ 含命中碼 frozenset。
      4 無排除碼命中且該市場兩來源皆 "ok" → frozenset（空或僅 attention；已查核）。
      5 其餘（任一來源 error／unverified／缺鍵／不明值）→ None（未查核，不視為通過）。
    attention 不排除，也不能證明已查核。
    未接線（交 L8／radar）：fetched_at 落在建表日、雜湊與 check_digest 相符 —— 由呼叫端另驗，不符就傳 None。"""
    if not _status_structure_ok(snapshot):
        return None
    need = dict(STATUS_SOURCES_BY_MARKET).get(market) if isinstance(market, str) else None
    if need is None:
        return None
    codes = frozenset(it["code"] for it in snapshot["items"] if it["stock_id"] == stock_id)
    if codes & set(STATUS_HIT_CODES):
        return codes
    srcs = snapshot["sources"]
    if all(srcs.get(s) == "ok" for s in need):
        return codes
    return None


def manual_codes_for(manual_ids, checked_ids, stock_id: str):
    """人工排除代碼集合（L2／L6）。人工清單缺、核對範圍缺、或該股不在核對範圍 → None。"""
    if manual_ids is None or checked_ids is None or stock_id not in checked_ids:
        return None
    if isinstance(manual_ids, (str, bytes, dict)):
        raise TypeError("manual_ids 須為代碼集合")
    return frozenset(str(x) for x in manual_ids)


def t4_watch(stock_id: str, df_price, *, latest_trade_date, industry_category, status_codes,
             manual_codes) -> dict:
    """精選成員 T4 守門（flag 模式，只標示不剔除；剔除由 Peter 寫 changes[]）。
    status：risk（命中 X1／X2a／X2b／X2c）＞ unverified（有缺證項，另外標示，不得當無風險）＞ clear。
    回傳不含 action，也不改任何卡片。"""
    assert_exclusion_inputs(status_codes=status_codes, manual_codes=manual_codes,
                            latest_trade_date=latest_trade_date)
    r = EX.classify_exclusion(stock_id, df_price, latest_trade_date=latest_trade_date,
                              industry_category=industry_category, status_codes=status_codes,
                              manual_codes=manual_codes, mode="flag", allow_etf=True)
    flags = [c for c in r.codes if c in T4_CODES]
    status = "risk" if flags else ("unverified" if r.unverified else "clear")
    return {"stock_id": stock_id, "mode": "flag", "flags": flags,
            "other_codes": [c for c in r.codes if c not in T4_CODES],
            "unverified": list(r.unverified), "status": status, "notes": list(r.notes)}
