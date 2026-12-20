"""交通排程 Agent：依距離與營業時間排順序，呼叫 get_travel_time 估算移動，產出逐日時間表。"""
from __future__ import annotations

from datetime import date, timedelta

from .. import config
from ..state import TripState
from ..tools.travel import get_travel_time
from ..tools.weather import weekday
from ..transport import plan as transport_plan

MEAL_ZH = {"breakfast": "早餐", "lunch": "午餐", "dinner": "晚餐"}
MEAL_TARGET = {"breakfast": 8 * 60 + 30, "lunch": 12 * 60, "dinner": 18 * 60}


def _period(nom: int) -> str:
    return "am" if nom < 12 * 60 else ("pm" if nom < 17 * 60 else "eve")


def _slots(i: int, days: int, n_attr: int) -> list[dict]:
    first, last = i == 0, i == days - 1
    A = lambda nom: {"type": "attraction", "nom": nom}
    M = lambda meal: {"type": "meal", "meal": meal, "nom": MEAL_TARGET[meal], "target": MEAL_TARGET[meal]}
    S = lambda nom: {"type": "snack", "nom": nom}
    if first:  # 第一天（含單日遊）：午餐 → 景點 → 下午點心 → 晚餐
        return [M("lunch")] + [A(13 * 60 + 30 + 120 * k) for k in range(n_attr)] + [S(16 * 60 + 30), M("dinner")]
    slots = [M("breakfast"), A(10 * 60), M("lunch")] + [A(13 * 60 + 30 + 120 * k) for k in range(max(n_attr - 1, 0))]
    slots.append(S(15 * 60 + 30) if last else M("dinner"))
    return slots


def _fits(p: dict, wd: int, start: int, end_limit: int) -> tuple[int, int] | None:
    h = p["hours"].get(wd)
    if h is None:
        return None
    o, c = h
    if start < o:
        if o - start > 60:
            return None
        start = o
    end = start + p["duration"]
    return (start, end) if end <= c and end <= end_limit else None


def _schedule_day(state: TripState, i: int, used: set) -> dict:
    req, cd, c = state.req, state.city_data, state.constraints
    d = (date.fromisoformat(req.start_date) + timedelta(days=i)).isoformat()
    wd, w = weekday(d), state.weather[i]
    last, first = i == req.days - 1, i == 0
    n_attr = c["max_attractions"] or (2 if req.pace == "relaxed" else 3)
    slots = _slots(i, req.days, n_attr)

    # 多輪修改：key = "天|餐別或時段"，value = 類型標籤，或 "food:關鍵字" / "attr:關鍵字"
    for key, val in c["overrides"].items():
        di, part = key.split("|")
        if int(di) != i:
            continue
        kind, want = val.split(":", 1) if val.startswith(("food:", "attr:")) else ("tag", val)
        if part in MEAL_TARGET:   # 指定某一餐（例：第一天晚餐想吃牛排）
            idx = next((k for k, s in enumerate(slots) if s["type"] == "meal" and s.get("meal") == part), None)
        else:                      # 指定時段：優先換掉非正餐的 slot
            idx = next((k for k, s in enumerate(slots) if s["type"] != "meal" and _period(s["nom"]) == part), None)
            if idx is None:
                idx = next((k for k, s in enumerate(slots) if _period(s["nom"]) == part), None)
        if idx is None:
            continue
        base = slots[idx]
        if kind == "food":
            slots[idx] = {**base, "want": want, "user": True} if base["type"] == "meal" else {"type": "snack", "nom": base["nom"], "want": want, "user": True}
        elif kind == "attr":
            slots[idx] = {"type": "attraction", "nom": base["nom"], "want": want, "user": True}
        else:
            slots[idx] = {"type": "snack" if want in ("咖啡", "甜點", "小吃") else "attraction", "nom": base["nom"], "want": want, "user": True}

    hotel = cd["hotels"][c["lodging_tier"]]
    stops: list[dict] = []
    tp = transport_plan(req, cd)
    day_trip = not tp["overnight"]       # 人在當地：每天從市中心出發、當天結束
    ends_trip = last or day_trip
    center = first or day_trip
    cur = cd["station"] if center else hotel
    now = tp["arrive_at"] if center else 8 * 60
    stops.append({"kind": "station" if center else "hotel", "id": "start", "name": tp["start_name"] if center else "飯店出發",
                  "start": now, "end": now, "lat": cur["lat"], "lon": cur["lon"], "cost": 0, "travel": {"minutes": 0, "km": 0, "mode": "-"}})
    rainy = w["rainy"] or i in c["indoor_days"]

    for s in slots:
        best = None
        for p in state.candidates:
            if p["id"] in used or (p["id"] in c["avoid"] and not s.get("user")):   # 使用者明確指定的不受自動省錢手段排擠
                continue
            t = s["type"]
            if req.avoid and not s.get("user") and any(a in p["name"] + p["desc"] for a in req.avoid):
                continue   # 使用者說要避開的（例：辣、牛）；只能比對名稱與簡介，無法保證菜色
            if t == "attraction" and p["category"] != "attraction":
                continue
            if t == "meal" and (p["category"] != "food" or s["meal"] not in p["meals"]):
                continue
            if t == "snack" and (p["category"] != "food" or (not s.get("want") and "snack" not in p["meals"])):
                continue
            want_kw = s.get("want")
            if want_kw == "__indoor__":
                if not p["indoor"]:
                    continue
            elif want_kw and want_kw not in p["tags"]:
                continue
            if c["meal_cap"] and p["category"] == "food" and p["cost"] > c["meal_cap"] and not s.get("user"):
                continue
            tr = get_travel_time(cur, p, precise=False)
            start = now + tr["minutes"]
            if t == "meal":
                start = max(start, s["target"])
            end_limit = config.DAY_END_LIMIT
            if ends_trip:
                back = 0
                if tp["anchor"] and last:
                    back = get_travel_time(p, tp["anchor"], "drive", precise=False)["minutes"] + tp["transfer"]
                end_limit = min(end_limit, tp["deadline"] - back) if last or day_trip else end_limit
            fit = _fits(p, wd, start, end_limit)
            if not fit:
                continue
            hit = sum(k in p["tags"] or k in p["name"] or k in p["desc"] for k in req.interests)   # 偏好可為任意關鍵字
            score = 2 * hit + p["rating"] / 2 - 0.8 * tr["km"]
            if t == "attraction":
                if rainy:
                    score += 4 if p["indoor"] else -4
                    if i in c["indoor_days"] and not p["indoor"]:
                        score -= 10
            if best is None or score > best[0]:
                best = (score, p, fit, tr, end_limit, t)
        if best is None:
            continue
        _, p, (st, en), tr, end_limit, t = best
        tr2 = get_travel_time(cur, p)  # 只對選中的地點取精確路線（有 key 時為 Routes API）
        if tr2 != tr:
            start2 = now + tr2["minutes"]
            if t == "meal":
                start2 = max(start2, s["target"])
            fit2 = _fits(p, wd, start2, end_limit)
            if fit2:  # 精確時間仍可行才採用，否則維持估算值
                tr, (st, en) = tr2, fit2
        used.add(p["id"])
        stops.append({"kind": "food" if p["category"] == "food" else "place", "id": p["id"], "name": p["name"], "start": st, "end": en,
                      "lat": p["lat"], "lon": p["lon"], "cost": p["cost"], "cost_src": p.get("cost_src", ""), "indoor": p["indoor"], "note": p["desc"], "travel": tr,
                      "rating": p.get("rating"), "tags": p.get("tags", []), "hours": p["hours"].get(wd), "stay": en - st,
                      "meal": MEAL_ZH.get(s.get("meal"), "點心/飲品" if s["type"] == "snack" else "")})
        cur, now = p, en

    if ends_trip and tp["anchor"]:
        tr = get_travel_time(cur, tp["anchor"], "drive")
        arrive = now + tr["minutes"] + tp["transfer"]
        stops.append({"kind": "station", "id": "hsr", "name": tp["end_name"], "start": arrive, "end": arrive, "deadline": tp["deadline"],
                      "lat": tp["anchor"]["lat"], "lon": tp["anchor"]["lon"], "cost": 0,
                      "travel": {**tr, "minutes": tr["minutes"] + tp["transfer"]}})
    elif ends_trip:
        stops.append({"kind": "station", "id": "end", "name": tp["end_name"], "start": now, "end": now, "deadline": tp["deadline"],
                      "lat": cur["lat"], "lon": cur["lon"], "cost": 0, "travel": {"minutes": 0, "km": 0, "mode": "-"}})
    else:
        tr = get_travel_time(cur, hotel)
        stops.append({"kind": "hotel", "id": "hotel", "name": f"入住 {hotel['name']}（約 {hotel['price_room']:,} 元/晚）", "start": now + tr["minutes"], "end": now + tr["minutes"],
                      "lat": hotel["lat"], "lon": hotel["lon"], "cost": 0, "travel": tr,
                      "rating": hotel.get("rating"), "price_room": hotel["price_room"]})
    return {"day": i + 1, "date": d, "weather": w, "stops": stops}


def run(state: TripState, only_days: list[int] | None = None) -> None:
    from ..tools.travel import STATS
    before = dict(STATS)
    n = state.req.days
    days = list(state.itinerary.get("days", [None] * n)) if only_days else [None] * n
    for i in (sorted(only_days) if only_days else range(n)):
        used = {s["id"] for j, d in enumerate(days) if d and j != i for s in d["stops"]}
        days[i] = _schedule_day(state, i, used)
    state.itinerary = {"days": days}
    api, est = STATS["api"] - before["api"], STATS["est"] - before["est"]
    if est:
        state.log("交通排程 Agent", f"⚠ 路線時間：Routes API {api} 次、距離估算 {est} 次" + (f"（{STATS['error']}，已改用估算）" if STATS["error"] else ""))
    n_stops = sum(len([s for s in d["stops"] if s["kind"] in ("place", "food")]) for d in days)
    scope = f"重排第 {', '.join(str(i + 1) for i in only_days)} 天" if only_days else "完成全部天數"
    state.log("交通排程 Agent", f"get_travel_time 排序：{scope}，共 {n_stops} 個停留點，住宿等級 {state.constraints['lodging_tier']}")
