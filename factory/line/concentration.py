"""factory/line/concentration.py — B4 集中度上限（2027Q1 L3，right_tech_spec.md §3.5）

純函式、零 I/O。上限（total／theme／subcat）由呼叫端注入（config：精選 20/5/2、題材輪動 8/3/2）。
卡片為 dict，至少含 stock_id；theme／subcat 的欄位名可注入。

規則摘要
  - 依輸入順序逐檔挑選（輸入須已依優先序排好；本模組不重排，順序穩定）。
  - 檢查順序：未分類 → total → theme → subcat；overflow 的 line_status 為
      '未分類暫排' ｜ '上限排除:total' ｜ '上限排除:theme' ｜ '上限排除:subcat'
  - 【v2·P0-03】未分類（theme／subcat 缺值或「📌 其他」）只能暫排：不進 selected，也不進可遞補名單
    （eligible_reserves 與 swap_candidates 都會濾掉）。不以「其他＋代碼」讓每股獨占子類。
  - 【v2】上限按最終名單重算；候補逐一模擬替換（去掉一個成員、加入候補後重算），通過才列 swap_ok_for。
  - validate_frozen 以獨立計數重算，不依賴 apply_caps 的內部狀態。
"""
from collections import Counter

UNCLASSIFIED_TAGS = frozenset({"📌 其他", "其他"})
STATUS_UNCLASSIFIED = "未分類暫排"
STATUS_CAP_PREFIX = "上限排除:"


def is_unclassified(value) -> bool:
    if not isinstance(value, str):
        return True
    s = value.strip()
    return s == "" or s in UNCLASSIFIED_TAGS


def _card_unclassified(card, theme_key, subcat_key) -> bool:
    return is_unclassified(card.get(theme_key)) or is_unclassified(card.get(subcat_key))


def apply_caps(ranked: list, *, total_cap: int, theme_cap: int, subcat_cap: int,
               theme_key: str = "theme", subcat_key: str = "subcat") -> tuple:
    """回傳 (selected, overflow)；overflow 為帶 line_status 的卡片副本，輸入不被修改。"""
    selected, overflow = [], []
    theme_n, subcat_n = Counter(), Counter()
    for card in ranked:
        if _card_unclassified(card, theme_key, subcat_key):
            reason = STATUS_UNCLASSIFIED
        elif len(selected) >= total_cap:
            reason = STATUS_CAP_PREFIX + "total"
        elif theme_n[card[theme_key]] >= theme_cap:
            reason = STATUS_CAP_PREFIX + "theme"
        elif subcat_n[card[subcat_key]] >= subcat_cap:
            reason = STATUS_CAP_PREFIX + "subcat"
        else:
            selected.append(card)
            theme_n[card[theme_key]] += 1
            subcat_n[card[subcat_key]] += 1
            continue
        c = dict(card)
        c["line_status"] = reason
        overflow.append(c)
    return selected, overflow


def eligible_reserves(overflow: list, *, theme_key="theme", subcat_key="subcat") -> list:
    """可遞補候補＝因上限被擠出者；未分類暫排者不在其中。"""
    return [c for c in overflow if str(c.get("line_status", "")).startswith(STATUS_CAP_PREFIX)
            and not _card_unclassified(c, theme_key, subcat_key)]


def concentration_flags(cards: list, subcat_cap: int = 2, subcat_key: str = "subcat") -> dict:
    """自選池用：{stock_id: ['concentration_subcat>2']}，只警示不截斷。未分類子類不計（無從歸群）。"""
    cnt = Counter(c.get(subcat_key) for c in cards if not is_unclassified(c.get(subcat_key)))
    flag = f"concentration_subcat>{subcat_cap}"
    return {c["stock_id"]: [flag] for c in cards
            if not is_unclassified(c.get(subcat_key)) and cnt[c.get(subcat_key)] > subcat_cap}


def merge_beta_theme(cards: list, exempt_themes, *, theme_key: str = "theme",
                     label: str = "β 同群") -> list:
    """β 模式：非豁免題材合併為單一 theme（預設「β 同群」）再套 theme_cap；回傳副本，原卡不動。"""
    exempt = set(exempt_themes or ())
    out = []
    for c in cards:
        c2 = dict(c)
        if not is_unclassified(c2.get(theme_key)) and c2[theme_key] not in exempt:
            c2[theme_key] = label
        out.append(c2)
    return out


def _cap_violations(cards, *, total_cap, theme_cap, subcat_cap, theme_key, subcat_key) -> list:
    """獨立計數：回傳違規碼清單（'total'／'theme:<名>'／'subcat:<名>'）。"""
    v = []
    if len(cards) > total_cap:
        v.append("total")
    for k, n in Counter(c.get(theme_key) for c in cards if not is_unclassified(c.get(theme_key))).items():
        if n > theme_cap:
            v.append(f"theme:{k}")
    for k, n in Counter(c.get(subcat_key) for c in cards if not is_unclassified(c.get(subcat_key))).items():
        if n > subcat_cap:
            v.append(f"subcat:{k}")
    return v


def swap_candidates(selected: list, reserves: list, *, total_cap: int, theme_cap: int,
                    subcat_cap: int, theme_key: str = "theme", subcat_key: str = "subcat") -> list:
    """對每個可遞補候補逐一模擬：去掉某成員、加入候補後重算三項上限，通過者記入 swap_ok_for（成員 stock_id）。
    未分類候補不列入。回傳候補副本（保留輸入順序），swap_ok_for 可為空 list（＝無人可替換）。"""
    kw = dict(total_cap=total_cap, theme_cap=theme_cap, subcat_cap=subcat_cap,
              theme_key=theme_key, subcat_key=subcat_key)
    # 成員標籤有誤時，不能依不完整的分類產生替換建議。
    if any(_card_unclassified(c, theme_key, subcat_key) for c in selected):
        return []
    out = []
    for r in reserves:
        if _card_unclassified(r, theme_key, subcat_key):
            continue
        ok_for = []
        for m in selected:
            trial = [c for c in selected if c is not m] + [r]
            if not _cap_violations(trial, **kw):
                ok_for.append(m["stock_id"])
        r2 = dict(r)
        r2["swap_ok_for"] = ok_for
        out.append(r2)
    return out


def _int_cap(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and v >= 1


def normalize_cap_params(params) -> tuple:
    """B4 邊界：把凍結檔正式 params（top_n／theme_cap／subcat_cap）對應到內部 total_cap。
    回傳 (caps, errors)：caps＝dict(total_cap, theme_cap, subcat_cap)（有錯誤時為 None），
    errors＝可辨識原因字串清單。不修改傳入的 params（外部 JSON 與其雜湊不受影響）。
      - top_n 與舊鍵 total_cap 皆給且相同 → 接受；皆給但不同 → 'total_cap_conflict'
      - 兩者皆缺 → 'total_cap_missing'；theme_cap／subcat_cap 缺 → '<key>_missing'
      - 非正整數（含 bool、None、字串）→ '<key>_invalid'
    不預設 20：缺值一律拒絕。本函式只驗上限參數，首日最低檔數（G3）另判，不由此取代。"""
    if not isinstance(params, dict):
        return None, ["params_not_dict"]
    errs = []
    top = params.get("top_n")
    legacy = params.get("total_cap")
    has_top, has_legacy = "top_n" in params, "total_cap" in params
    for name, present, val in (("top_n", has_top, top), ("total_cap", has_legacy, legacy)):
        if present and not _int_cap(val):
            errs.append(f"{name}_invalid")
    if not has_top and not has_legacy:
        errs.append("total_cap_missing")
    elif has_top and has_legacy and _int_cap(top) and _int_cap(legacy) and top != legacy:
        errs.append(f"total_cap_conflict(top_n={top},total_cap={legacy})")
    for name in ("theme_cap", "subcat_cap"):
        if name not in params:
            errs.append(f"{name}_missing")
        elif not _int_cap(params[name]):
            errs.append(f"{name}_invalid")
    if errs:
        return None, errs
    return dict(total_cap=top if has_top else legacy, theme_cap=params["theme_cap"],
                subcat_cap=params["subcat_cap"]), []


def validate_frozen(members: list, reserves: list, params: dict) -> list:
    """凍結名單獨立驗證；回傳 violation dict 清單（空＝通過）。建表完成前必呼叫，有違規結束碼非 0。
    params：正式鍵 top_n、theme_cap、subcat_cap（舊鍵 total_cap 仍接受，與 top_n 並存時須相同），
    選填 theme_key／subcat_key。params 不合法（缺、矛盾、非法值）→ 回傳單一
    {"code": "params_invalid", ...} 違規而非丟 KeyError，不做任何檔數／上限檢查。
    檢查：成員三項上限、重複代碼、成員／候補含未分類、候補缺 swap_ok_for 或與重算不符。
    注意：本函式只驗「不超過」上限，不判首日最低檔數（G3 的職責）。"""
    caps, perrs = normalize_cap_params(params)
    if perrs:
        return [{"code": "params_invalid", "detail": ";".join(perrs), "stock_ids": []}]
    tk = params.get("theme_key", "theme")
    sk = params.get("subcat_key", "subcat")
    kw = dict(**caps, theme_key=tk, subcat_key=sk)
    viol = []

    for code in _cap_violations(members, **kw):
        viol.append({"code": "cap", "detail": code, "stock_ids": []})

    ids = [c.get("stock_id") for c in members] + [c.get("stock_id") for c in reserves]
    for sid, n in Counter(ids).items():
        if n > 1:
            viol.append({"code": "duplicate", "detail": f"{sid} 出現 {n} 次", "stock_ids": [sid]})

    def label_detail(card, role):
        bad = [k for k in (tk, sk) if k in card and not isinstance(card[k], str)]
        return role + "含未分類" + ("：" + "、".join(bad) + " 非字串" if bad else "")

    invalid_members = False
    for c in members:
        if _card_unclassified(c, tk, sk):
            invalid_members = True
            viol.append({"code": "unclassified_member", "detail": label_detail(c, "成員"),
                         "stock_ids": [c.get("stock_id")]})
    for r in reserves:
        sid = r.get("stock_id")
        if _card_unclassified(r, tk, sk):
            viol.append({"code": "unclassified_reserve", "detail": label_detail(r, "候補"), "stock_ids": [sid]})
            continue
        if "swap_ok_for" not in r:
            viol.append({"code": "swap_missing", "detail": "候補缺 swap_ok_for", "stock_ids": [sid]})
            continue
        if invalid_members:
            continue
        expect = [m["stock_id"] for m in members
                  if not _cap_violations([c for c in members if c is not m] + [r], **kw)]
        if sorted(r["swap_ok_for"]) != sorted(expect):
            viol.append({"code": "swap_mismatch",
                         "detail": f"swap_ok_for={sorted(r['swap_ok_for'])}，重算={sorted(expect)}",
                         "stock_ids": [sid]})
    return viol
