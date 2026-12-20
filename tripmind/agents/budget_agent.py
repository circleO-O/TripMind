"""預算 Agent：把行程轉成費用項目，交給 calc_budget 計算；超支時提出替代方案。

- 城際交通依「交通方式」計算：高鐵/火車/客運有票價（估算）；自駕/騎車不計票價、人在當地沒有這項。
- 景點門票：離線資料有概略票價；Google 查不到票價時，請 LLM（Gemini 等）估算成人票價，免費回 0、不確定回 null（不猜）。
  估出來的價格會標示來源，畫面與預算備註都看得到。
"""
from __future__ import annotations

import math

from ..llm import LLM
from ..state import TripState
from ..tools.budget import calc_budget, taxi_fare
from ..transport import LABEL, RAIL_FACTOR, SELF_DRIVE

TICKET_SRC = "Gemini 估"


def _estimate_tickets(state: TripState, llm: LLM | None) -> None:
    """替行程中『票價未知』的景點向 LLM 要成人票價（新台幣）。每個景點只問一次。"""
    cand = {p["id"]: p for p in state.candidates}
    todo = {}
    for day in state.itinerary["days"]:
        for s in day["stops"]:
            p = cand.get(s["id"])
            if s["kind"] == "place" and p and p.get("cost") is None and not p.get("cost_tried"):
                todo[p["id"]] = p
    if todo and llm and llm.available:
        items = list(todo.values())   # 用 1..n 流水號當 id：模型常把整行文字當 id 回傳，Google 的長 id 很容易被改寫
        listing = "\n".join(f'{i}. {p["name"]}（{p.get("desc", "")[:40]}）' for i, p in enumerate(items, 1))
        out = llm.json(
            "你是台灣旅遊資訊助手。針對下列編號景點，回報『全票（成人）入場費或門票，新台幣整數』。"
            "免費參觀請回 0；你沒有把握、或不確定是否收費，請回 null，不要猜。"
            '輸出格式：{"estimates":[{"n":編號整數,"ticket_twd":整數或null}]}',
            f"城市：{state.req.city}\n景點：\n{listing}")
        for e in (out or {}).get("estimates", []):
            try:
                n, v = int(str(e.get("n")).strip().split(".")[0]), e.get("ticket_twd")
            except (ValueError, TypeError):
                continue
            if 1 <= n <= len(items) and isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 5000:
                items[n - 1]["cost"], items[n - 1]["cost_src"] = int(v), TICKET_SRC
        state.log("預算 Agent", f"票價未知的景點 {len(todo)} 個 → {TICKET_SRC}：" + "、".join(
            f'{p["name"]} {p["cost"]}' if p.get("cost") is not None else f'{p["name"]} 未知' for p in items))
    for p in todo.values():
        p["cost_tried"] = True
    for day in state.itinerary["days"]:  # 把估價同步回行程站點
        for s in day["stops"]:
            p = cand.get(s["id"])
            if s["kind"] == "place" and p:
                s["cost"], s["cost_src"] = p.get("cost"), p.get("cost_src", "")


def run(state: TripState, llm: LLM | None = None) -> None:
    req, cd, c = state.req, state.city_data, state.constraints
    _estimate_tickets(state, llm)
    notes: list[str] = []
    items: list[dict] = []
    t = req.transport or "hsr"

    if t in RAIL_FACTOR:
        fares = cd["intercity_fare"]
        base = fares.get(req.origin, fares["default"])
        fare = round(base * RAIL_FACTOR[t] / 10) * 10
        how = {"hsr": "高鐵來回（估）", "train": "火車來回（約高鐵票價 55%，估）", "bus": "客運來回（約高鐵票價 35%，估）"}[t]
        items.append({"category": "城際交通", "label": f"{req.origin or '出發地'}⇄{req.city} {how}", "amount_pp": fare * 2})
        notes.append("城際票價為估算值，未計折扣；" + ("也未計高鐵站往返市區的接駁費。" if t == "hsr" else "實際請以購票為準。"))
    elif t in SELF_DRIVE:
        notes.append(f"{LABEL[t]}：油資、過路費、停車費未計入預算。")

    nights = req.days - 1
    if nights > 0 and t != "local":
        h = cd["hotels"][c["lodging_tier"]]
        rooms = math.ceil(req.people / 2)
        items.append({"category": "住宿", "label": f"{h['name']} {rooms} 間 × {nights} 晚（每間每晚 {h['price_room']:,}）",
                      "amount_pp": h["price_room"] * rooms * nights / req.people})
        notes.append("房價為估算（平日雙人房），實際請以訂房網站為準。" if cd.get("hotels_real") else "住宿為依等級的估價，非實際房價。")

    local, unknown = 0.0, []
    for day in state.itinerary["days"]:
        for s in day["stops"]:
            if s["kind"] == "food":
                items.append({"category": "餐飲", "label": s["name"], "amount_pp": s["cost"] or 0})
            elif s["kind"] == "place":
                if s.get("cost") is None:
                    unknown.append(s["name"])
                elif s["cost"]:
                    items.append({"category": "門票", "label": s["name"], "amount_pp": s["cost"]})
            if t not in SELF_DRIVE and s.get("travel", {}).get("mode") == "drive":
                local += taxi_fare(s["travel"]["km"]) / min(req.people, 4)
    if t in SELF_DRIVE:
        notes.append("市區移動以自行駕駛計，未另計計程車費。")
    else:
        items.append({"category": "市區交通", "label": "計程車/共乘估算（步行免費）", "amount_pp": round(local)})
    if any(s.get("cost_src") for d in state.itinerary["days"] for s in d["stops"] if s["kind"] in ("place", "food")):
        notes.append("部分門票與餐費為估算價格，請以官方公告為準。")
    if unknown:
        notes.append(f"以下景點查不到票價，未計入門票：{'、'.join(unknown)}。")

    state.budget = calc_budget(items, req.budget_pp, req.people)
    b = state.budget
    b["notes"], b["unknown_tickets"], b["suggestions"] = notes, unknown, []
    if not b["within_budget"]:
        tiers = cd["hotels"]
        cur = tiers[c["lodging_tier"]]["price_room"]
        for name, tier in tiers.items():
            if tier["price_room"] < cur and nights > 0 and t != "local":
                save = round((cur - tier["price_room"]) * math.ceil(req.people / 2) * nights / req.people)
                b["suggestions"].append(f"住宿改選「{tier['name']}」每人可省約 {save} 元")
        tickets = sum(i["amount_pp"] for i in items if i["category"] == "門票")
        if tickets:
            b["suggestions"].append(f"改排免費景點可再省約 {round(tickets)} 元門票")
        b["suggestions"].append("或增加預算／減少一晚住宿")
    state.log("預算 Agent",
              f"calc_budget：每人 {b['total_pp']} 元（預算 {req.budget_pp}）→ " + ("符合" if b["within_budget"] else f"超支 {b['over_by']}")
              + "；" + "、".join(f"{k} {v}" for k, v in b["by_category"].items()))
