"""factory/line/price_only.py — 候補／遷移觀察的純股價卡、動能池上限（2027Q1 L7，right_tech_spec.md §3.8）

純函式。製卡函式由呼叫端傳入（radar.calculate_stock_data），本檔不碰 FinMind。
"""
import pandas as pd

CHIP_FIELDS = ("inst_buy", "foreign_buy", "trust_buy", "chip_signal", "inst_grade")


def price_only_card(make_card, stock_id, name, industry, df_price, yf_info=None) -> dict:
    """以空法人資料製卡；籌碼欄位設 None（不以 0 冒充），恆為靜候觀察。
    strength_score 仍是「技術＋量能」部分分數，不可與有籌碼的卡片比較。"""
    card = make_card(stock_id, name, industry, df_price, pd.DataFrame(), force_show=True, yf_info=yf_info)
    if card is None:
        return None
    card.update({k: None for k in CHIP_FIELDS}, action="靜候觀察", signal_basis="price_only", signal_mode="none")
    return card


def cap_momentum(market_pool: list, cap: int) -> tuple:
    """已依強勢評分排序的動能結果取前 cap 檔；回傳 (kept, dropped)。記憶海須在呼叫本函式前以完整清單寫入。"""
    return market_pool[:cap], market_pool[cap:]
