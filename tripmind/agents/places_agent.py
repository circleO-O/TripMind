"""景點美食 Agent：LLM 透過 Tool Calling 決定怎麼搜尋（search_places）；只收錄工具查得到的真實地點。"""
from __future__ import annotations

from ..llm import LLM
from ..state import TripState
from ..tools.places import search_places

TOOL = {
    "name": "search_places",
    "description": "在目的地搜尋真實存在的景點或餐飲，回傳名稱、評分、費用、營業時間概況。",
    "parameters": {"type": "object", "properties": {
        "query": {"type": "string", "description": "搜尋關鍵字，空白分隔，例如「古蹟 景點」「小吃 美食」「咖啡 甜點」「早餐」"},
        "category": {"type": "string", "enum": ["attraction", "food"], "description": "attraction=景點, food=餐飲"}},
        "required": ["query", "category"]},
}


def _default_queries(interest: str) -> list[tuple[str, str]]:
    return [(f"{interest} 景點".strip(), "attraction"), ("雨天 室內 景點", "attraction"),
            (f"{interest} 美食".strip(), "food"), ("早餐", "food"), ("咖啡 甜點", "food")]


def _generic_queries() -> list[tuple[str, str]]:
    """不含偏好字的通用查詢：偏好很冷門時（例：「牛肉」），含偏好的搜尋只會回少數幾間，不能拿來當唯一的候選池。"""
    return [("景點", "attraction"), ("雨天 室內 景點", "attraction"), ("美食", "food"), ("早餐", "food"), ("咖啡 甜點", "food")]


def run(state: TripState, llm: LLM | None = None) -> None:
    req, cd = state.req, state.city_data
    seen: dict[str, dict] = {}
    n_calls, mode = 0, "直接呼叫工具"

    def do_search(q: str, cat: str) -> list[dict]:
        found = search_places(q, req.city, cat, cd)  # 區域固定為使用者目的地
        for p in found:
            seen.setdefault(p["id"], p)
        return found

    def handler(name: str, args: dict) -> dict:
        nonlocal n_calls
        if name != "search_places" or args.get("category") not in ("attraction", "food") or not args.get("query"):
            return {"error": "請呼叫 search_places(query, category)，category 為 attraction 或 food"}
        n_calls += 1
        found = do_search(str(args["query"]), args["category"])
        state.log("景點美食 Agent", f"🔧 search_places(\"{args['query']}\", {args['category']}) → {len(found)} 筆")
        return {"places": [{"name": p["name"], "rating": p["rating"], "cost": p["cost"], "indoor": p["indoor"],
                            "tags": p["tags"]} for p in found[:8]]}

    interest = " ".join(req.interests)
    if llm and llm.available:
        try:
            llm.run_tools(
                "你是旅遊規劃系統中的景點美食 Agent。你只能透過 search_places 工具找地點，不可自己編造店家或景點。"
                "請依使用者偏好呼叫工具，至少涵蓋：偏好景點、雨天室內景點、偏好美食、早餐、咖啡甜點。最多呼叫 8 次。",
                f"目的地：{req.city}\n天數：{req.days}\n偏好：{interest or '無特別偏好'}\n節奏：{req.pace}\n"
                f"預算：每人 {req.budget_pp} 元", [TOOL], handler)
            mode = f"LLM Tool Calling（{n_calls} 次）"
        except Exception as e:  # noqa: BLE001
            state.log("景點美食 Agent", f"Tool Calling 失敗（{type(e).__name__}: {e}），改直接呼叫工具")

    # 模型沒呼叫、或漏掉必要類別時，用預設查詢補齊（行程至少要有景點、正餐與早餐）
    def has(pred) -> bool:
        return any(pred(p) for p in seen.values())
    if not (has(lambda p: p["category"] == "attraction") and has(lambda p: "lunch" in p["meals"])
            and has(lambda p: "breakfast" in p["meals"]) and has(lambda p: "snack" in p["meals"])):
        for q, cat in _default_queries(interest) + _generic_queries():
            do_search(q, cat)
        if mode.startswith("LLM"):
            mode += " + 預設查詢補齊"

    state.candidates = list(seen.values())
    n_a = sum(p["category"] == "attraction" for p in state.candidates)
    state.log("景點美食 Agent", f"[{mode}] 景點 {n_a} 個、餐飲 {len(state.candidates) - n_a} 個候選（皆來自工具回傳，含座標與營業時間）")
