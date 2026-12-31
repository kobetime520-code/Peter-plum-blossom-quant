"""factory/warehouse/api_budget.py — B8 FinMind API 預算純判定（2027Q1 L3，right_tech_spec.md §3.9）

只做「該不該放行」的判定；尚未接到 radar.py 的 fetch_finmind（L7 才串接），不宣稱已有 API 保護。
門檻由建構子注入；config 預設值只在 radar_budget()／build_budget() 兩個便利建構子讀取。
"""
PROTECTED_PRIORITY = 3   # 避險 1／自選 2／精選 3（pool_keys.POOL_PRIORITY）軟上限後仍放行


class ApiBudget:
    def __init__(self, soft: int, hard: int, protected_priority: int = PROTECTED_PRIORITY):
        if soft < 0 or hard < 0 or soft > hard:
            raise ValueError(f"需 0 ≤ soft ≤ hard，收到 soft={soft}, hard={hard}")
        self.soft = soft
        self.hard = hard
        self.protected_priority = protected_priority

    def allow(self, used: int, priority) -> bool:
        """used < soft：全放行；soft ≤ used < hard：只放行 priority ≤ protected_priority；used ≥ hard：全擋。
        priority 缺值或非數字視為最低優先（軟上限後擋下）。"""
        if used >= self.hard:
            return False
        if used < self.soft:
            return True
        return isinstance(priority, (int, float)) and not isinstance(priority, bool) \
            and priority <= self.protected_priority

    def zone(self, used: int) -> str:
        """'open'｜'soft'｜'hard'，供 run_stats.api_budget 記錄。"""
        if used >= self.hard:
            return "hard"
        return "soft" if used >= self.soft else "open"

    @classmethod
    def radar_budget(cls):
        """radar 每日：API_SOFT／API_HARD（config 預設 170／195）。"""
        from factory.config import API_SOFT, API_HARD
        return cls(API_SOFT, API_HARD)

    @classmethod
    def build_budget(cls):
        """建表腳本：每次執行硬上限 BUILD_API_BUDGET（預設 190），無軟上限（soft == hard）。"""
        from factory.config import BUILD_API_BUDGET
        return cls(BUILD_API_BUDGET, BUILD_API_BUDGET)
