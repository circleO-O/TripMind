"""住宿 Agent：從 Google 查到的真實飯店中，請 LLM 依預算挑一間並估每晚房價；同時備妥較便宜的備選供超支時降級。

LLM 只能從工具回傳的飯店編號中挑、只能估價，不能編造飯店。查不到真實飯店或沒有 LLM 時，保留依等級估價的通用住宿。"""
from __future__ import annotations

import math

from ..llm import LLM
from ..state import TripState
from ..tools.places import search_hotels

_TIERS = ["comfort", "standard", "budget"]


def _share(req) -> int:
    """每晚每間房的預算上限：住宿約佔每人總預算的 35%。"""
    nights, rooms = max(req.days - 1, 1), math.ceil(req.people / 2)
    return int(req.budget_pp * 0.35 * req.people / nights / rooms)


def run(state: TripState, llm: LLM | None = None) -> None:
    req, cd = state.req, state.city_data
    if req.days < 2 or req.transport == "local":
        return
    hotels = search_hotels(req.city, cd)
    state.log("住宿 Agent", f"🔧 search_hotels(\"{req.city}\") → {len(hotels)} 間")
    if not hotels or not (llm and llm.available):
        if hotels:
            state.log("住宿 Agent", "沒有 LLM 可估房價，維持依等級估價的住宿")
        return
    listing = "\n".join(f"{i}. {h['name']}｜評分 {h['rating']}（{h['reviews']} 則）｜{h['desc'][:30]}" for i, h in enumerate(hotels, 1))
    out = llm.json(
        "你是台灣旅遊住宿助手。下列是目的地真實存在的飯店（編號）。請替每間估『一間雙人房每晚價格（新台幣整數，平日）』，"
        "沒把握的請回 null，不要猜。接著依使用者預算與人數，挑一間最適合的（評價好、價格不超過預算上限），回它的編號。"
        '輸出格式：{"estimates":[{"n":編號,"room_twd":整數或null}],"pick":編號}',
        f"城市：{req.city}\n人數：{req.people}（每 2 人一間）\n住 {req.days - 1} 晚\n每人總預算：{req.budget_pp} 元\n"
        f"每間每晚價格上限約：{_share(req)} 元\n偏好：{'、'.join(req.interests) or '無'}\n飯店：\n{listing}")
    if not isinstance(out, dict):
        state.log("住宿 Agent", "LLM 沒有回傳可用結果，維持依等級估價的住宿")
        return
    for e in out.get("estimates") or []:
        try:
            n, v = int(str(e.get("n")).split(".")[0]), e.get("room_twd")
        except (ValueError, TypeError, AttributeError):
            continue
        if 1 <= n <= len(hotels) and isinstance(v, (int, float)) and not isinstance(v, bool) and 500 <= v <= 50000:
            hotels[n - 1]["price_room"] = int(v)
    priced = [h for h in hotels if h.get("price_room")]
    try:
        pick = hotels[int(str(out.get("pick")).split(".")[0]) - 1]
    except (ValueError, TypeError, IndexError):
        pick = None
    if pick and not pick.get("price_room"):       # 挑的那間沒有價格：不換掉它，請 LLM 針對這間一定給出估價
        r = llm.json("請依飯店名稱、評分與所在地，估這間飯店『一間雙人房每晚價格（新台幣整數，平日）』。"
                     '沒有確切資料也要給出合理估計，不可回 null。輸出格式：{"room_twd":整數}',
                     f"城市：{req.city}\n飯店：{pick['name']}｜評分 {pick['rating']}（{pick['reviews']} 則）｜{pick['desc'][:30]}")
        v = (r or {}).get("room_twd") if isinstance(r, dict) else None
        if isinstance(v, (int, float)) and not isinstance(v, bool) and 500 <= v <= 50000:
            pick["price_room"] = int(v)
            state.log("住宿 Agent", f"「{pick['name']}」查不到房價，改請 LLM 單獨估價 → {pick['price_room']} 元")
    if not pick or not pick.get("price_room"):    # LLM 沒挑、或連單獨估價都失敗：改挑有價格、不超過上限且評價最好的
        ok = [h for h in priced if h["price_room"] <= _share(req)] or priced
        pick = max(ok, key=lambda h: h["rating"], default=None)
    if not pick:
        state.log("住宿 Agent", "LLM 沒有給出任何房價，維持依等級估價的住宿")
        return

    cheaper = sorted((h for h in priced if h["price_room"] < pick["price_room"]), key=lambda h: -h["rating"])
    std = max(cheaper, key=lambda h: h["rating"] * h["price_room"] ** 0.3, default=None)         # 備選一：略便宜且評價好
    low = min((h for h in cheaper if h is not std), key=lambda h: h["price_room"], default=None)  # 備選二：最便宜
    tiers = {"comfort": pick, "standard": std or pick, "budget": low or std or pick}
    if tiers["budget"]["price_room"] > tiers["standard"]["price_room"]:
        tiers["budget"] = tiers["standard"]
    cd["hotels"] = {k: {k2: h[k2] for k2 in ("id", "name", "price_room", "lat", "lon", "rating")} for k, h in tiers.items()}
    cd["hotels_real"] = True
    state.constraints["lodging_tier"] = "comfort"
    state.log("住宿 Agent", f"LLM 從 {len(hotels)} 間中選定「{pick['name']}」每間每晚約 {pick['price_room']} 元；"
                          f"超支時備選：{tiers['standard']['name']}、{tiers['budget']['name']}")
