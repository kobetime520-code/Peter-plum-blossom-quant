"""
tests/test_mengong_logs.py — 孟恭歷史航跡典藏庫週更（mengong_auto.py V2.2）離線測試

全程離線：只用手造 RSS 影片 dict，不連 YouTube、不寫檔、不推送。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import mengong_auto as m

_n = 0


def check(cond, msg):
    global _n
    assert cond, msg
    _n += 1


def _v(title, pub, desc):
    return {"title": title, "pubDate": pub, "description": desc,
            "link": "https://www.youtube.com/watch?v=x"}


def main():
    global _n
    _n = 0
    ad = "輸到怕了\n\n本集節目由贊助\n投資要做好風險控管，網路安全也一樣！"

    # ① 業配不觸發主題：只比對標題＋金句
    e = m.build_log_entry(_v("EP722 | 🦦", "2026-12-12T07:51:24+00:00", ad))
    check(e["id"] == "EP722", "集數標籤")
    check(e["title"] == "🦦 輸到怕了", f"顯示標題：{e['title']}")
    check(e["quote"] == "輸到怕了", "金句取描述第一行")
    check(e["tags"] == [] and e["type"] == "", "業配的『風險控管』不得命中主題")
    check(e["auto"] is True and e["emotion"] is None and e["sentiment"] == "", "自動條目不猜情緒與多空")
    check(e["date"] == "2026.12.12", "UTC → 台灣日期")

    # ② 台灣日期跨日：UTC 16:30 → 隔日
    e = m.build_log_entry(_v("EP1 | 🐟", "2026-12-12T16:30:00+00:00", "x"))
    check(e["date"] == "2026.12.13", "UTC 晚間跨台灣隔日")

    # ③ 金句命中主題 → 類型與標籤
    e = m.build_log_entry(_v("EP700 | 🍐", "2026-11-01T08:00:00+00:00", "信仰測試\n\n業配"))
    check(e["type"] == "心態" and e["tags"] == ["市場情緒 / 心態"], f"主題命中：{e['type']} {e['tags']}")

    # ④ 長標題不當前綴
    e = m.build_log_entry(_v("EP719 | garmin run 21k 02:08:28", "2026-12-02T08:02:39+00:00", "this is the way"))
    check(e["title"] == "this is the way", f"長標題不作前綴：{e['title']}")

    # ⑤ 非 EP 影片略過
    check(m.build_log_entry(_v("股癌直播精華", "2026-12-01T00:00:00+00:00", "x")) is None, "非集數影片略過")

    # ⑥ 合併：既有（人工）條目不覆寫、只補新集、日期降序、冪等
    manual = {"id": "EP722", "title": "人工版", "date": "2026.12.12", "tags": ["人工"], "tldr": "t", "action": "a"}
    old = {"id": "EP664", "title": "舊", "date": "2026.05.23", "tags": [], "tldr": "t", "action": "a"}
    month = {"id": "EP655", "title": "月", "date": "2026.04", "tags": [], "tldr": "t", "action": "a"}
    vids = [_v("EP722 | 🦦", "2026-12-12T07:51:24+00:00", ad),
            _v("EP721 | 🌵", "2026-12-09T08:15:02+00:00", "爸，我看看就好"),
            _v("EP720 | 🌰", "2026-12-05T09:18:37+00:00", "我認得這些渣男")]
    merged, n = m.merge_logs([manual, old, month], vids)
    check(n == 2, f"新增 2 集（EP722 已存在）：{n}")
    check(merged[0] is manual and merged[0]["title"] == "人工版", "人工條目原樣保留")
    check([x["id"] for x in merged] == ["EP722", "EP721", "EP720", "EP664", "EP655"], "日期降序")
    merged2, n2 = m.merge_logs(merged, vids)
    check(n2 == 0 and merged2 == merged, "重跑冪等")

    # ⑦ RSS 空 → update_logs 不動檔
    check(m.update_logs([]) is False, "無 RSS 不更新")

    print(f"✅ 孟恭典藏庫週更：{_n} 項全過")


if __name__ == "__main__":
    main()
