"""Tool: calc_budget(items) — 純 Python 計算，不經 LLM，避免算術幻覺。"""
from __future__ import annotations

from collections import defaultdict


def calc_budget(items: list[dict], budget_pp: int | None = None, people: int = 1) -> dict:
    """items: [{category, label, amount_pp}]  ->  分類小計、每人總額、是否超支"""
    by_cat: dict[str, float] = defaultdict(float)
    for it in items:
        by_cat[it["category"]] += it["amount_pp"]
    total_pp = round(sum(by_cat.values()))
    over = (total_pp - budget_pp) if budget_pp else 0
    return {
        "items": items,
        "by_category": {k: round(v) for k, v in by_cat.items()},
        "total_pp": total_pp,
        "total_all": total_pp * people,
        "budget_pp": budget_pp,
        "over_by": max(over, 0),
        "within_budget": over <= 0,
    }


def taxi_fare(km: float) -> int:
    """市區計程車粗估（起跳 85 + 每公里約 26）。"""
    return round(85 + 26 * km)
