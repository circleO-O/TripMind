"""LangGraph 流程：

    START ─(plan)─> parse ─┬─> weather ─┐
       │                   └─> places ──┴─> validate ─> schedule ─> budget ─> critic ─(通過)────────> finalize ─> END
       └─(revise)──────────────────────────────────────────┘ ▲                      │
                                                              └── feedback <──(退回)──┘  最多 MAX_REVIEW_ROUNDS 輪

- parse 後以「條件邊」同時扇出到 weather 與 places（平行執行）；兩者都完成才進 validate（join）。
- critic 後以條件邊決定：通過 / 超過重試上限 → finalize；否則 → feedback（Planner 吸收退回原因）→ 回 schedule。
- 多輪修改（revise）直接從 schedule 進入，只重排受影響的那幾天。
"""
from __future__ import annotations

from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from . import config
from .agents import budget_agent, critic_agent, hotel_agent, places_agent, planner, revision_agent, scheduler_agent, weather_agent
from .llm import LLM
from .state import TripState
from .tools.places import build_city, load_city, search_places
from .transport import LABEL


class GraphState(TypedDict, total=False):
    trip: Any              # TripState（節點就地修改；平行節點不寫同一個欄位，所以不需要 reducer）
    llm: Any
    mode: str              # "plan" | "revise"
    only_days: list | None
    round: int
    stalled: bool


# ----------------------------------------------------------------------------- 節點
def n_parse(g: GraphState) -> dict:
    trip: TripState = g["trip"]
    if trip.req is None:
        planner.parse_requirements(trip, trip.raw, g["llm"])
    else:  # 需求來自表單：已是結構化資料，不需要（也不該）再解析一次文字
        r = trip.req
        trip.log("Planner", f"需求來自表單：{r.city} {r.days} 天 {r.people} 人 預算 {r.budget_pp}/人 交通 {LABEL.get(r.transport, '未說明')}"
                            f"{'（' + r.origin + '出發）' if r.origin else ''} 偏好 {r.interests}")
        planner.check_requirements(trip)
    if trip.questions:
        return {}
    trip.city_data = load_city(trip.req.city) or build_city(trip.req.city, trip.req.origin)
    if not trip.city_data:
        trip.questions.append(f"查不到「{trip.req.city}」的車站等基本資料（請確認城市名稱與 Google API 設定），要換個城市嗎？")
        trip.log("Planner", trip.questions[-1])
    return {}


def n_weather(g: GraphState) -> dict:
    weather_agent.run(g["trip"], g["llm"])
    return {}


def n_places(g: GraphState) -> dict:
    places_agent.run(g["trip"], g["llm"])
    hotel_agent.run(g["trip"], g["llm"])
    return {}


def n_validate(g: GraphState) -> dict:
    trip: TripState = g["trip"]
    cands = trip.candidates
    if not any(p["category"] == "attraction" for p in cands) or not any(p["category"] == "food" for p in cands):
        trip.questions.append(f"在「{trip.req.city}」查不到足夠的景點或餐廳，請換個說法或城市。")
        trip.log("Planner", trip.questions[-1])
    return {}


def n_schedule(g: GraphState) -> dict:
    scheduler_agent.run(g["trip"], g.get("only_days"))
    return {}


def n_budget(g: GraphState) -> dict:
    budget_agent.run(g["trip"], g["llm"])
    return {}


def n_critic(g: GraphState) -> dict:
    critic_agent.run(g["trip"])
    return {}


def n_feedback(g: GraphState) -> dict:
    trip: TripState = g["trip"]
    rnd, only_days = g.get("round", 1), g.get("only_days")
    tier_before = trip.constraints["lodging_tier"]
    changes = planner.apply_feedback(trip, trip.review["issues"])
    trip.log("Planner", f"收到退回（第 {rnd} 輪），調整：{'、'.join(changes) or '無可調整項目'}")
    if only_days and trip.constraints["lodging_tier"] != tier_before:
        only_days = None  # 飯店名稱變了，所有天的住宿站點都要更新；否則維持只重排受影響的那幾天
    return {"round": rnd + 1, "only_days": only_days, "stalled": not changes}


def n_finalize(g: GraphState) -> dict:
    trip: TripState = g["trip"]
    if not trip.review.get("passed"):
        trip.log("Planner", f"已達重試上限或無可調整項目，輸出目前最佳版本並附上警告（共審核 {len(trip.history)} 輪）")
    planner.finalize(trip, g["llm"])
    return {}


# ----------------------------------------------------------------------------- 條件邊
def r_start(g: GraphState) -> str:
    return "schedule" if g.get("mode") == "revise" else "parse"


def r_parse(g: GraphState):
    return END if g["trip"].questions else ["weather", "places"]   # 回傳 list = 平行扇出


def r_validate(g: GraphState) -> str:
    return END if g["trip"].questions else "schedule"


def r_critic(g: GraphState) -> str:
    if g["trip"].review["passed"] or g.get("round", 1) > config.MAX_REVIEW_ROUNDS:
        return "finalize"
    return "feedback"


def r_feedback(g: GraphState) -> str:
    return "finalize" if g.get("stalled") else "schedule"


def build_graph():
    b = StateGraph(GraphState)
    for name, fn in [("parse", n_parse), ("weather", n_weather), ("places", n_places), ("validate", n_validate),
                     ("schedule", n_schedule), ("budget", n_budget), ("critic", n_critic),
                     ("feedback", n_feedback), ("finalize", n_finalize)]:
        b.add_node(name, fn)
    b.add_conditional_edges(START, r_start, ["parse", "schedule"])
    b.add_conditional_edges("parse", r_parse, ["weather", "places", END])
    b.add_edge(["weather", "places"], "validate")           # join：兩個平行分支都完成才繼續
    b.add_conditional_edges("validate", r_validate, ["schedule", END])
    b.add_edge("schedule", "budget")
    b.add_edge("budget", "critic")
    b.add_conditional_edges("critic", r_critic, ["finalize", "feedback"])
    b.add_conditional_edges("feedback", r_feedback, ["schedule", "finalize"])
    b.add_edge("finalize", END)
    return b.compile()


GRAPH = build_graph()


def mermaid() -> str:
    """由實際編譯出的圖產生 Mermaid（文件與程式不會脫節）。"""
    return GRAPH.get_graph().draw_mermaid()


# ----------------------------------------------------------------------------- 對外 API
def plan_trip(text: str, llm: LLM | None = None, req=None) -> TripState:
    """text：一句話需求（走解析）；req：表單產生的 Requirements（跳過解析）。"""
    trip = TripState(raw=text, req=req)
    GRAPH.invoke({"trip": trip, "llm": llm or LLM(), "mode": "plan", "only_days": None, "round": 1})
    return trip


def revise_trip(state: TripState, text: str, llm: LLM | None = None, history: list[tuple[str, str]] | None = None) -> str:
    """多輪對話：有 LLM 時把「目前行程＋使用者的話」交給它理解（能回答問題、能聽懂任何說法）；
    要修改時只重排受影響的那幾天。沒有 LLM 時退回規則式解析。回傳給使用者的訊息。"""
    llm = llm or LLM()
    res = revision_agent.interpret(state, text, llm, history) if llm.available else None
    if res is not None:
        if not res["edits"]:
            state.log("Planner", "LLM 依目前行程回答問題（行程未更動）")
            return res["reply"] or "我不確定你想改什麼，可以再說明一下嗎？"
        state.log("Planner", f"LLM 解讀為 {len(res['edits'])} 項修改：" + "；".join(
            f"第{e['day'] + 1}天{e['meal'] or e['period']}→{e['want']}" for e in res["edits"]))
        edits = res["edits"]
    else:
        rev = planner.parse_revision(text, state, llm)
        if "error" in rev:
            return rev["error"]
        edits = [rev]
    return _apply_edits(state, edits, llm)


def _apply_edits(state: TripState, edits: list[dict], llm: LLM) -> str:
    """每項修改：搜尋真實地點 → 設定覆寫 → 只重排受影響的天 → 重新審核；沒生效的修改會還原並明說。"""
    msgs, applied = [], []   # applied: (edit, key, old_value, before_ids)
    for e in edits:
        day, want = e["day"], e["want"]
        if e["kind"] in ("food", "attr") and want != "__indoor__":
            found = search_places(want, state.req.city, "food" if e["kind"] == "food" else "attraction", state.city_data)
            if not config.key("GOOGLE_MAPS_API_KEY"):   # 離線資料沒有該關鍵字時 search_places 會回整個類別，必須自己過濾
                found = [p for p in found if want in p["name"] + p["desc"] + "".join(p["tags"])]
            state.log("Planner", f"🔧 search_places(\"{want}\", {e['kind']}) → {len(found)} 筆")
            if not found:
                msgs.append(f"在{state.req.city}找不到「{want}」相關的地點，第 {day + 1} 天維持原樣。")
                continue
            known = {p["id"]: p for p in state.candidates}
            for p in found:
                q = known.setdefault(p["id"], p)      # 已在候選就沿用原本那筆，否則加入新地點
                q["tags"] = sorted(set(q["tags"]) | {want})
            state.candidates = list(known.values())
        key = f"{day}|{e['meal'] or e['period']}"
        val = {"tag": want, "food": f"food:{want}", "attr": f"attr:{want}"}[e["kind"]]
        applied.append((e, key, state.constraints["overrides"].get(key), {s["id"] for s in state.itinerary["days"][day]["stops"]}))
        state.constraints["overrides"][key] = val
    if not applied:
        return "\n".join(msgs)

    days = sorted({e["day"] for e, *_ in applied})
    state.history = []
    GRAPH.invoke({"trip": state, "llm": llm, "mode": "revise", "only_days": days, "round": 1})
    reverted = False
    for e, key, old, before in applied:
        now = {s["id"] for s in state.itinerary["days"][e["day"]]["stops"]}
        if now - before:
            new_stops = [s for s in state.itinerary["days"][e["day"]]["stops"] if s["id"] in now - before]
            cand = {p["id"]: p for p in state.candidates}
            mine = [s for s in new_stops if e["want"] in cand.get(s["id"], {}).get("tags", [])]   # 使用者要的那一項
            others = [s["name"] for s in new_stops if s not in mine]
            slot = {"breakfast": "早餐", "lunch": "午餐", "dinner": "晚餐"}.get(e["meal"]) or {"am": "上午", "pm": "下午", "eve": "晚上"}[e["period"]]
            head = f"第 {e['day'] + 1} 天{slot}已換成「{'、'.join(s['name'] for s in mine)}」" if mine else f"第 {e['day'] + 1} 天已調整為：{'、'.join(s['name'] for s in new_stops)}"
            msgs.append(head + (f"；為了讓路線順暢，另外連動調整了：{'、'.join(others)}。" if mine and others else "。"))
        else:   # 該時段本來就符合，或找不到其他符合營業時間的地點：還原這項指令
            reverted = True
            if old is None:
                state.constraints["overrides"].pop(key, None)
            else:
                state.constraints["overrides"][key] = old
            msgs.append(f"第 {e['day'] + 1} 天該時段已經符合「{e['want']}」，或找不到其他營業中的地點，維持原樣。")
    if reverted:
        GRAPH.invoke({"trip": state, "llm": llm, "mode": "revise", "only_days": days, "round": 1})
    b = state.budget
    if b and not b["within_budget"]:
        msgs.append(f"提醒：目前每人預估 {b['total_pp']} 元，超出預算 {b['over_by']} 元。")
    return "\n".join(msgs) + "（其他天未更動）"
