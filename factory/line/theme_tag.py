"""factory/line/theme_tag.py — 題材標籤（關鍵字表 _THEME_MAP＋對應函式）

代碼→子類標籤 _THEME_TAG_BY_SID 由 radar.py 依 THEME_WATCH／_THEME_GROUP_TAGS 展開後以 tag_by_sid 傳入（唯一改動：全域名稱 → 參數）

V9.8 factory/ 零行為重構（2026-12-11，V10 藍圖 02_Right §2.4）：函式本體自 radar.py（1dc2044）逐字搬入，
判斷條件一字未改；radar.py 以同名再匯出，既有 `radar.xxx` 呼叫與排程指令不變。
"""


# =====================================================================
# 🆕 V8.7 Grace：擴充版題材對應表（含英文關鍵字，yfinance 相容）
# =====================================================================
_THEME_MAP = [
    (["CoWoS", "HBM", "Chiplet", "Advanced Package", "先進封裝", "異質整合",
      "AI", "人工智慧", "伺服器", "Server", "雲端", "Cloud",
      "資料中心", "Data Center", "網路通訊", "GB200", "Blackwell"], "🤖 AI/雲端"),
    (["半導體", "積體電路", "晶圓", "Wafer", "IC", "封測", "OSAT",
      "Foundry", "晶圓代工", "製程"], "🔬 半導體"),
    (["DRAM", "NAND", "Flash", "記憶體", "Memory", "SSD", "儲存"], "💾 記憶體"),
    (["石英", "Quartz", "晶振", "Oscillator", "諧振", "TCXO", "OCXO",
      "被動元件", "電容", "Capacitor", "電阻", "Resistor",
      "電感", "Inductor", "MLCC"], "🔩 石英/被動元件"),
    (["電動車", "EV", "Electric Vehicle", "電池", "Battery",
      "儲能", "Energy Storage", "新能源", "BMS", "充電"], "🚗 電動車/儲能"),
    (["衛星", "Satellite", "LEO", "Low Earth Orbit", "Starlink",
      "航太", "Aerospace", "天線", "Antenna"], "🛰️ 低軌衛星"),
    (["風電", "Wind", "太陽能", "Solar", "離岸風電", "Offshore",
      "光伏", "綠能", "再生能源", "Renewable"], "🌱 綠能"),
    (["面板", "Panel", "顯示器", "Display", "OLED", "光電",
      "Optoelectronics", "背光", "Backlight"], "📺 面板/光電"),
    (["生技", "Biotech", "醫療", "Medical", "製藥", "Pharma",
      "醫材", "Healthcare", "新藥", "臨床"], "💊 生技醫療"),
    (["金融", "Finance", "銀行", "Bank", "保險", "Insurance",
      "證券", "Securities", "投信", "資產管理"], "🏦 金融"),
    (["航運", "Shipping", "海運", "Marine", "空運", "Airline",
      "貨運", "Freight", "貨櫃", "Container"], "🚢 航運"),
    (["鋼鐵", "Steel", "金屬", "Metal", "原物料", "Commodity",
      "銅", "Copper", "鋁", "Aluminum"], "🏗️ 原物料"),
    (["軟體", "Software", "資訊服務", "IT Service", "遊戲", "Game",
      "SaaS", "雲端服務", "數位", "Digital"], "💻 軟體/遊戲"),
    (["網通", "Networking", "連接器", "Connector", "路由器", "Router",
      "交換器", "Switch", "光纖", "Fiber", "5G", "Wi-Fi"], "📡 網通/連接器"),
    (["ETF", "指數", "Index Fund", "基金"], "📊 ETF"),
]


def _get_theme_tag(industry: str, yf_industry: str, yf_sector: str, sid: str, tag_by_sid: dict) -> str:
    """V8.7 Grace：題材標籤對應（代碼指定優先，其次 yfinance industry/sector，備援 FinMind industry_category）"""
    if sid in tag_by_sid:
        return tag_by_sid[sid]
    combined = " ".join(filter(None, [industry, yf_industry, yf_sector]))
    if not combined.strip():
        return "📌 其他"
    for keywords, tag in _THEME_MAP:
        for kw in keywords:
            if kw.lower() in combined.lower():
                return tag
    return "📌 其他"
