"""審核 Agent Critic：用 check_rules 檢查營業時間、衝突、預算、天氣、是否太趕。"""
from __future__ import annotations

from ..state import TripState
from ..tools.rules import check_rules


def run(state: TripState) -> dict:
    places = {p["id"]: p for p in state.candidates}
    issues = check_rules(state.itinerary, state.req, state.weather, state.budget, places)
    review = {"passed": not issues, "issues": issues}
    state.review = review
    state.history.append({"round": len(state.history) + 1, "passed": review["passed"], "issues": [i["msg"] for i in issues]})
    if review["passed"]:
        state.log("審核 Agent", "✅ 通過：營業時間、時間衝突、預算、天氣、行程密度皆合格")
    else:
        state.log("審核 Agent", "❌ 退回：" + "；".join(i["msg"] for i in issues))
    return review
