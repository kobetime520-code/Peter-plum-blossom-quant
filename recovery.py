"""recovery.py — 中斷後能不能恢復交付的判讀規則 P2-lab43（純函式，不送出、不清鎖、不改任何狀態）

輸入是已查到的事實；查不到就填 None。任何一項不明或順序不對，一律「維持停用」。
沒有「自動重送」這個答案：最多只會說「可送新核准」，而且逐筆列出提交。
43 號：名單與來源固定，空對空不算通過；場次必須真的前進；每一筆未結都要有答案；帳與歷史矛盾就停。
"""
HOLD, RECONCILE, NEW_APPROVAL = "維持停用", "只對帳", "可送新核准"

NEEDED = ("tree_identified", "tree_active", "open_ops", "foreign_locks", "previous_epoch", "fenced_epoch", "asked", "requests", "conflicts", "tip_known", "advanced_by_others", "pending")

# 受控入口（六入口＋Moly 帶起 Daily 的啟動鏈）。少一個都不能說盤點完成；其他副本要另外申報
CONTROLLED = ("Daily", "Grace", "Weekly", "PreMarket", "Mengong", "CLI", "Moly→Daily")
SOURCES = ("入口清單", "排程與啟動鏈", "其他副本", "人工傳輸通道")


def assess(f):
    """f 的欄位
    tree_identified     自建程序樹身分（控制代碼、建立時間、路徑、案件）是否核實
    tree_active         整棵樹還活著的程序數
    open_ops            未結操作日誌清單
    foreign_locks       不屬於本次的鎖檔清單
    previous_epoch      作廢之前最後看到的場次編號
    fenced_epoch        交付端已作廢舊場次後的場次編號；必須大於 previous_epoch
    asked               本機登記簿上全部未結的請求編號；requests 必須逐筆回答，不多不少
    conflicts           本機登記簿、交付端收據與目的端歷史互相矛盾之處
    requests            {請求編號: accepted｜refused｜absent｜decided}，必須在作廢舊場次之後才查
    tip_known           交付端位置查得到
    advanced_by_others  交付端位置不在本機歷史上
    pending             交付端之後、本機尚未送達的提交（舊到新）
    order               (程序樹核對, 作廢舊場次, 查詢) 三個時刻；必須依序
    """
    why = [k + " 不明" for k in NEEDED if f.get(k) is None]
    if f.get("tree_identified") is False: why.append("程序身分無法核實")
    if f.get("tree_active"): why.append("程序樹還有 %d 個程序在執行" % f["tree_active"])
    if f.get("open_ops"): why.append("有未結操作日誌")
    if f.get("foreign_locks"): why.append("有外來鎖")
    if f.get("tip_known") is False: why.append("交付端查不到")
    if f.get("advanced_by_others"): why.append("交付端已被他人推進")
    a, b = f.get("previous_epoch"), f.get("fenced_epoch")
    if type(a) is not int or type(b) is not int or not 0 <= a < b: why.append("場次沒有前進，舊請求可能仍有效")
    asked, got = f.get("asked"), f.get("requests")
    if not isinstance(got, dict) or not isinstance(asked, (list, tuple, set)) or set(got) != set(asked): why.append("未結請求沒有逐筆查到")
    elif any(s not in ("accepted", "refused", "absent") for s in got.values()): why.append("有請求結果不明")
    if f.get("conflicts"): why.append("登記簿、收據與目的端歷史矛盾")
    t = f.get("order")
    if not t or any(x is None for x in t) or not t[0] <= t[1] <= t[2]: why.append("查核順序不成立：須先確認程序樹結束，再作廢舊場次，最後查詢")
    if why:
        return dict(verdict=HOLD, reasons=why, alert=True, resend=[])
    if not f["pending"]:
        return dict(verdict=RECONCILE, reasons=[], alert=False, resend=[])
    return dict(verdict=NEW_APPROVAL, reasons=[], alert=True, resend=[], needs_approval=list(f["pending"]))


def entries_ready(found, sources, copies=()):
    """重啟前的入口盤點。found＝{實際找到的入口或副本: 已停用｜執行中｜None}；sources＝{盤點來源: 是否完整}；copies＝另外申報的副本名稱。
    預期名單寫死在 CONTROLLED，不由呼叫端提供。名單不符、來源不完整或任何一個不是「已停用」，都維持停用。"""
    why, expected = [], set(CONTROLLED) | set(copies)
    bad = [k for k in SOURCES if (sources or {}).get(k) is not True]
    if bad: why.append("盤點來源不完整：" + "、".join(bad))
    if expected - set(found): why.append("缺少預期入口：" + "、".join(sorted(expected - set(found))))
    if set(found) - expected: why.append("多出未列入口：" + "、".join(sorted(set(found) - expected)))
    why += [f"{k} 狀態{'不明' if v is None else '＝' + str(v)}" for k, v in sorted(found.items()) if v != "已停用"]
    return dict(verdict=HOLD if why else "可交 JW 逐項核准", reasons=why, automatic=False)
