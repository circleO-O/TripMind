"""天氣 Agent：LLM 透過 Tool Calling 呼叫 get_weather；沒有 LLM（或失敗）時直接呼叫工具。"""
from __future__ import annotations

from datetime import date, timedelta

from .. import config
from ..llm import LLM
from ..state import TripState
from ..tools.weather import get_weather

TOOL = {
    "name": "get_weather",
    "description": "查詢某城市某一天的天氣預報，回傳天氣現象、降雨機率(%)、溫度範圍。",
    "parameters": {"type": "object", "properties": {
        "city": {"type": "string", "description": "城市，例如 台南"},
        "date": {"type": "string", "description": "日期 YYYY-MM-DD"}}, "required": ["city", "date"]},
}


def run(state: TripState, llm: LLM | None = None) -> None:
    req = state.req
    start = date.fromisoformat(req.start_date)
    dates = [(start + timedelta(days=i)).isoformat() for i in range(req.days)]
    got: dict[str, dict] = {}
    mode = "直接呼叫工具"

    def handler(name: str, args: dict) -> dict:
        if name != "get_weather" or args.get("date") not in dates:
            return {"error": f"只能查詢 get_weather，且日期必須是 {dates} 其中之一"}
        w = get_weather(req.city, args["date"])  # 城市固定用使用者的目的地，模型改不了
        got[args["date"]] = w
        state.log("天氣 Agent", f"🔧 get_weather({req.city}, {args['date']}) → {w['condition']} 降雨{w['pop']}%")
        return {k: w[k] for k in ("date", "condition", "pop", "tmin", "tmax")}

    if llm and llm.available:
        try:
            n = llm.run_tools(
                "你是旅遊規劃系統中的天氣 Agent。你只能透過 get_weather 工具取得天氣，不可憑空猜測。"
                "請對每個指定日期各呼叫一次工具。",
                f"目的地：{req.city}\n需要查詢的日期：{', '.join(dates)}", [TOOL], handler)
            mode = f"LLM Tool Calling（{n} 次）"
        except Exception as e:  # noqa: BLE001
            state.log("天氣 Agent", f"Tool Calling 失敗（{type(e).__name__}: {e}），改直接呼叫工具")
    for d in dates:  # 模型漏查的日期補查，確保每天都有資料
        if d not in got:
            got[d] = get_weather(req.city, d)

    out = []
    for d in dates:
        w = got[d]
        w["rainy"] = w["pop"] >= config.RAIN_POP
        out.append(w)
    state.weather = out
    state.log("天氣 Agent", f"[{mode}] " + "；".join(
        f"{w['date']} {w['condition']} 降雨{w['pop']}%{'（雨天→優先室內）' if w['rainy'] else ''}" for w in out)
        + " ｜資料來源：" + "、".join(dict.fromkeys(w["source"] for w in out)))
