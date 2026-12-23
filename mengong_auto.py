"""
孟恭的道路指引 — 全自動彙整腳本
版本：V2.3 | 2026-12-23

排程時間（台灣時間）：
    每天 21:00（晚上 9 點）；週日另補歷史航跡典藏庫 mengong_logs.json（V2.2）

V2.2：典藏庫週更 —— 週日把 RSS 中典藏庫沒有的集數補成自動條目（auto: true），
    既有條目永不覆寫；手動強制：python mengong_auto.py --logs

V2.3：典藏庫週更失敗時回報「部分完成」，不再印「全部完成」；典藏庫改為原子寫檔，
    寫到一半失敗不會毀掉原檔。
    退出碼：0＝全部完成；20＝已產出、交付未完成；21＝每日彙整已交付、典藏庫週更失敗。
    最後固定印一行 ENTRY_RESULT（JSON），分列彙整、典藏庫與交付的結果。

流程：
    1. 抓取 YouTube RSS（股癌頻道最新影片）— 公開來源，無需 API
    2. 本機規則式彙整投資要點 — 純關鍵字解析，零外部依賴、無需任何 API
    3. 寫入 mengong_summary.json
    4. 交由 git_sync.sync_to_github 推送至 GitHub

V2.1（稽核 D1／F-09）：移除自帶的 git add/commit/push 旁路，
    改呼叫共用的 git_sync，與 radar 共用同一套 stash/pull/pop/重試
    及 .git_sync.lock 互斥鎖。推送時機不變。

執行方式（手動測試）：
    python mengong_auto.py
"""

import os
import re
import sys
import json
import requests
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta

from git_sync import sync_to_github

# ==========================================
# 設定區
# ==========================================
CHANNEL_ID  = "UC23rnlQU_qE3cec9x709peA"   # 股癌 Gooaye YouTube Channel ID
FETCH_COUNT = 8                              # 抓取最新幾支影片
OUTPUT_JSON = "mengong_summary.json"
TW_TZ       = timezone(timedelta(hours=8))
REPO_DIR    = os.path.dirname(os.path.abspath(__file__))

# ==========================================
# 1. 抓取 YouTube RSS
# ==========================================
def fetch_youtube_videos(channel_id: str, count: int) -> list[dict]:
    url = f"https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}"
    print(f"[1/4] 📡 抓取 YouTube RSS...")
    try:
        res = requests.get(url, timeout=15)
        res.raise_for_status()
    except Exception as e:
        print(f"      ❌ 失敗：{e}")
        return []

    ns = {
        "atom":  "http://www.w3.org/2005/Atom",
        "media": "http://search.yahoo.com/mrss/",
        "yt":    "http://www.youtube.com/xml/schemas/2015",
    }
    root   = ET.fromstring(res.content)
    videos = []

    for entry in root.findall("atom:entry", ns)[:count]:
        el_vid   = entry.find("yt:videoId",            ns)
        el_title = entry.find("atom:title",            ns)
        el_link  = entry.find("atom:link",             ns)
        el_pub   = entry.find("atom:published",        ns)
        el_desc  = entry.find(".//media:description",  ns)
        vid   = el_vid.text   if el_vid   is not None else ""
        title = el_title.text if el_title is not None else "(無標題)"
        link  = el_link.get("href", "") if el_link is not None else ""
        pub   = el_pub.text   if el_pub   is not None else ""
        desc  = (el_desc.text or "") if el_desc is not None else ""
        videos.append({
            "video_id":    vid,
            "title":       title,
            "link":        link,
            "pubDate":     pub,
            "thumbnail":   f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg" if vid else "",
            "description": desc[:300],
        })
        print(f"      ✅ {title[:50]}")

    print(f"      共取得 {len(videos)} 支影片")
    return videos


# ==========================================
# 2. 本機規則式彙整（無需任何 API）
# ==========================================
# 主題規則：(顯示名稱, 關鍵字清單, 摘要句模板)
#   關鍵字比對範圍 = 影片標題 + 描述（全部轉小寫）
THEME_RULES = [
    ("台積電 / 權值股", ["台積電", "tsmc", "權值", "護國神山", "台股", "加權", "指數", "點"],
     "權值與大盤位階是本期觀察核心，留意指數高低點與台積電動向。"),
    ("AI 題材", ["ai", "agentic", "輝達", "nvidia", "算力", "晶片", "資料中心", "邊緣", "機器人"],
     "AI 相關族群仍是資金焦點，分辨基本面支撐強度，避免追逐純題材。"),
    ("風險控管", ["風險", "風控", "救命", "停損", "現金", "保本", "防禦", "減碼"],
     "孟恭反覆強調風險控管優先，高位階應提高現金水位、設好停損。"),
    ("高位 / 回調修正", ["回調", "修正", "壞掉", "高位", "過熱", "破", "跌", "捏破", "臨界"],
     "市場出現結構疑慮訊號，選股需避開弱勢股，等待回測再佈局。"),
    ("市場情緒 / 心態", ["信仰", "氣氛", "情緒", "心態", "測試", "躁動"],
     "短線方向受情緒主導，持股紀律受考驗，避免情緒性追高殺低。"),
    ("財報 / 基本面", ["財報", "季報", "財稅", "基本面", "獲利", "營收", "護城河", "節稅"],
     "財報與基本面是中長線護身符，留意具獲利與稅務優勢的標的。"),
    ("升降息 / 總經", ["升息", "降息", "聯準會", "fed", "通膨", "利率", "總經", "美元"],
     "總經與利率環境影響資金面，留意聯準會政策與匯率波動。"),
]


def _episode_label(title: str) -> str:
    """從標題擷取集數標籤，例：'EP666 | 🍐' -> 'EP666'。"""
    m = re.match(r"\s*(EP\s*\d+)", title, re.IGNORECASE)
    if m:
        return m.group(1).upper().replace(" ", "")
    return (title or "").split("|")[0].strip()[:8] or "本集"


def generate_summary_local(videos: list[dict]) -> str:
    """以本機關鍵字規則彙整投資要點，完全不呼叫任何 API。"""
    if not videos:
        return ""

    print(f"[2/4] 🧠 本機規則式彙整（無需 API）...")

    # 為每支影片建立可比對文字
    docs = []
    for v in videos:
        text = f"{v.get('title','')} {v.get('description','')}".lower()
        docs.append((_episode_label(v.get("title", "")), text))

    bullets = []

    # 最新動態（一定列出最新一集）
    latest = videos[0]
    latest_label = _episode_label(latest.get("title", ""))
    latest_desc = (latest.get("description", "") or "").strip().split("\n")[0][:40]
    if latest_desc:
        bullets.append(f"・**最新動態（{latest_label}）**：「{latest_desc}」— 為本期最新一集，優先掌握其當下市場定調。")
    else:
        bullets.append(f"・**最新動態**：最新一集為 {latest_label}，留意其當下市場定調。")

    # 主題比對：命中越多集的主題越優先
    theme_hits = []
    for name, keywords, sentence in THEME_RULES:
        eps = [label for label, text in docs if any(k in text for k in keywords)]
        if eps:
            theme_hits.append((len(eps), name, eps, sentence))

    theme_hits.sort(reverse=True, key=lambda x: x[0])

    # 取前 5 個主題，組成 4-6 點
    for _, name, eps, sentence in theme_hits[:5]:
        ep_str = "、".join(dict.fromkeys(eps))  # 去重保序
        bullets.append(f"・**{name}**：{sentence}（出現於 {ep_str}）")

    # 若主題命中過少，補一條通則提醒，確保至少 4 點
    if len(bullets) < 4:
        bullets.append("・**操作通則**：高位階以風險控管為先，嚴守停損紀律，不重倉單一題材。")

    bullets.append(f"📅 彙整基準：最新 {len(videos)} 支影片（本機自動產生，無需 API）")

    summary = "\n".join(bullets)
    print(f"      ✅ 彙整完成（{len(summary)} 字元，{len(bullets)-1} 個要點）")
    return summary


# ==========================================
# 2b. 歷史航跡典藏庫週更（V2.2，2026-12-13）
# ==========================================
# mengong_logs.json 原為手動維護（最後一筆 2026-05-23），V2.2 起每週日 21:00
# 由本排程把 RSS 中「典藏庫還沒有的集數」補成自動條目：
#   - 既有條目（含人工撰寫者）以 id 為鍵，永不覆寫；人工改寫自動條目後也不會被蓋回
#   - 比對文字只取標題＋描述第一段（節目金句），不含業配文——
#     業配常出現「投資要做好風險控管」等字眼，會誤觸主題規則
#   - 多空情境與情緒溫度無法從標題判讀，留空（不猜），前端隱藏溫度計
#   - RSS 只給最新 8 集（約 4 週），漏跑一兩次週日仍可補齊；更早的空窗補不回來
LOGS_JSON       = "mengong_logs.json"
LOGS_UPDATE_DAY = 6        # datetime.weekday()：6＝週日
# 主題（THEME_RULES 名稱）→ 典藏庫類型（前端篩選鈕：操作／心態／產業）
THEME_TO_TYPE = {
    "風險控管": "操作", "高位 / 回調修正": "操作",
    "市場情緒 / 心態": "心態",
    "台積電 / 權值股": "產業", "AI 題材": "產業", "財報 / 基本面": "產業", "升降息 / 總經": "產業",
}


def _episode_quote(description: str) -> str:
    """描述第一段第一行＝節目金句（其後多為業配）。"""
    return (description or "").strip().split("\n")[0].strip()[:40]


def _tw_date(pub: str) -> str:
    """RSS published（UTC ISO）→ 台灣日期 'YYYY.MM.DD'；解析失敗回空字串。"""
    try:
        return datetime.fromisoformat(pub).astimezone(TW_TZ).strftime("%Y.%m.%d")
    except (TypeError, ValueError):
        return ""


def build_log_entry(video: dict) -> dict | None:
    """把一支 RSS 影片轉成典藏庫自動條目；非 EP 集數（無集數標籤）回 None。"""
    title = video.get("title", "") or ""
    ep = _episode_label(title)
    if not re.fullmatch(r"EP\d+", ep):
        return None
    quote = _episode_quote(video.get("description", ""))
    after_pipe = title.split("|", 1)[1].strip() if "|" in title else ""
    # 集數標題多為單一 emoji；偶有整句（如 EP719 跑步紀錄），只有短的才當前綴
    prefix = after_pipe if after_pipe and len(after_pipe) <= 4 else ""
    disp_title = " ".join(x for x in (prefix, quote or after_pipe) if x) or ep

    text = f"{title} {quote}".lower()
    themes = [(name, sentence) for name, kws, sentence in THEME_RULES
              if any(k in text for k in kws)]
    if themes:
        tldr = themes[0][1]
        action = "自動摘要僅依標題與金句關鍵字比對，操作細節請收聽原集後人工補註。"
    else:
        tldr = (f"本集金句「{quote}」未命中主題規則，重點未經人工判讀，請收聽原集。"
                if quote else "本集重點未經人工判讀，請收聽原集。")
        action = "待人工補註戰術行動。"

    return {
        "id": ep,
        "title": disp_title,
        "date": _tw_date(video.get("pubDate", "")),
        "source": "youtube",
        "link": video.get("link", ""),
        "type": THEME_TO_TYPE.get(themes[0][0], "") if themes else "",
        "sentiment": "",
        "emotion": None,
        "tags": [name for name, _ in themes][:3],
        "quote": quote,
        "tldr": tldr,
        "action": action,
        "auto": True,
    }


def merge_logs(existing: list[dict], videos: list[dict]) -> tuple[list[dict], int]:
    """只新增典藏庫沒有的集數；既有條目原樣保留。回傳（合併後依日期降序, 新增數）。"""
    have = {str(x.get("id", "")).upper() for x in existing}
    added = []
    for v in videos:
        entry = build_log_entry(v)
        if entry and entry["id"] not in have:
            added.append(entry)
            have.add(entry["id"])
    merged = list(existing) + added
    # 日期格式 'YYYY.MM.DD' 或 'YYYY.MM'，字串排序即時間序；同日以集數大者在前
    merged.sort(key=lambda x: (str(x.get("date", "")),
                               int(re.sub(r"\D", "", str(x.get("id", ""))) or 0)),
                reverse=True)
    return merged, len(added)


def update_logs(videos: list[dict]) -> bool:
    """週更典藏庫；有新增才寫檔並回 True。RSS 失敗（videos 為空）時不動檔案。寫檔失敗時原檔保持完好。"""
    print(f"[週更] 📚 歷史航跡典藏庫 {LOGS_JSON}...")
    if not videos:
        print("      ⚠️ 無 RSS 資料，典藏庫不更新")
        return False
    path = os.path.join(REPO_DIR, LOGS_JSON)
    with open(path, encoding="utf-8") as f:
        existing = json.load(f)
    merged, n = merge_logs(existing, videos)
    if n == 0:
        print("      ✅ 無新集數，典藏庫不變")
        return False
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(merged, f, ensure_ascii=False, indent=2)
            f.write("\n")
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise
    print(f"      ✅ 新增 {n} 集（共 {len(merged)} 筆）")
    return True


def run_archive(videos: list[dict]) -> str:
    """跑一次週更，回 updated／no_new／failed。出錯不拖垮每日彙整，但要讓主程式知道失敗。"""
    try:
        if update_logs(videos):
            return "updated"
    except Exception as e:
        print(f"      ❌ 典藏庫週更失敗（每日彙整照常交付）：{e}")
        return "failed"
    return "no_new" if videos else "failed"      # 沒有 RSS 資料＝該更新卻沒更新


# ==========================================
# 3. 寫入 JSON
# ==========================================
def write_output(videos: list[dict], summary: str) -> None:
    print(f"[3/4] 💾 寫入 {OUTPUT_JSON}...")
    now_tw = datetime.now(TW_TZ)
    data = {
        "last_updated": now_tw.strftime("%Y-%m-%d %H:%M（自動排程）"),
        "channel_id":   CHANNEL_ID,
        "video_count":  len(videos),
        "summary":      summary,
        "videos":       videos,
    }
    out_path = os.path.join(REPO_DIR, OUTPUT_JSON)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"      ✅ 完成")


# ==========================================
# 4. Git commit + push（V2.1：改走共用的 git_sync）
# ==========================================
def git_push(extra_files: list[str] | None = None) -> bool:
    """
    改由 git_sync.sync_to_github 統一推送（稽核 D1／F-09）。

    原本此處自帶 git add/commit/push，是繞過白名單的第二條推送路徑，
    且 21:00 的執行時點落在 radar（20:39 起、實測約 45 分鐘）區間內，
    衝突全靠 git_sync 的 stash/pull/pop 碰運氣化解。改走共用模組後，
    兩條路徑共用同一套重試邏輯，並由 .git_sync.lock 互斥排隊。
    推送時機不變，孟恭資料仍於 21:00 當下上線。
    """
    print(f"[4/4] 🚀 交由 git_sync 推送...")
    today = datetime.now(TW_TZ).strftime("%Y-%m-%d %H:%M")
    files = [OUTPUT_JSON] + list(extra_files or [])
    ok = sync_to_github(
        files=files,
        commit_msg=f"🤖 自動彙整：孟恭道路指引 {today}"
                   + ("（含典藏庫週更）" if extra_files else ""),
        entry="Mengong",
    )
    if ok:
        print(f"      ✅ Push 完成")
    else:
        print("      ❌ 彙整已產出，交付未完成；保存結果見上方同步輸出，待獨立核准後接手")
    return ok


# ==========================================
# 主程式
# ==========================================
def main(argv: list[str]) -> int:
    print("=" * 55)
    print("🧭 孟恭的道路指引 — 全自動彙整排程")
    print(f"   執行時間：{datetime.now(TW_TZ).strftime('%Y-%m-%d %H:%M:%S %Z')}")
    print("=" * 55)

    videos  = fetch_youtube_videos(CHANNEL_ID, FETCH_COUNT)
    summary = generate_summary_local(videos)
    write_output(videos, summary)

    # 典藏庫每週日更新一次；--logs 可手動強制
    archive = "not_requested"
    if "--logs" in argv or datetime.now(TW_TZ).weekday() == LOGS_UPDATE_DAY:
        archive = run_archive(videos)
    delivered = git_push([LOGS_JSON] if archive == "updated" else [])

    code = 20 if not delivered else 21 if archive == "failed" else 0
    print("ENTRY_RESULT " + json.dumps(dict(entry="Mengong", daily="produced" if videos else "empty", archive=archive,
                                            delivery="done" if delivered else "incomplete", exit=code)))
    print("=" * 55)
    if code == 20:
        print("⚠️ 彙整已產出，交付未完成（退出碼 20）" + ("；典藏庫週更也失敗" if archive == "failed" else ""))
    elif code == 21:
        print("⚠️ 部分完成：每日彙整已交付，典藏庫週更失敗（退出碼 21）")
    else:
        print("✅ 全部完成")
    print("=" * 55)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
