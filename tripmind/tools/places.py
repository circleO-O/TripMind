"""Tool: search_places(query, area) — Google Places API（Text Search New）；無 key 時搜尋離線資料（僅台南）。

另提供 build_city()：有 Google key 時，用搜尋即時建立任意城市的錨點（車站、高鐵站、住宿、票價估算）。"""
from __future__ import annotations

import json
import re
from pathlib import Path

from .. import config
from ..util import haversine_km, http_json, to_min

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
SUPPORTED = {"台南": "tainan.json"}  # 離線資料
SEARCH_RADIUS_DEG = 0.22   # 約 ±22–24 公里的矩形範圍
MAX_KM_FROM_CENTER = 30
TAG_VOCAB = {"小吃", "古蹟", "老街", "咖啡", "甜點", "文青", "博物館", "拍照"}

_PRICE = {"PRICE_LEVEL_FREE": 0, "PRICE_LEVEL_INEXPENSIVE": 150, "PRICE_LEVEL_MODERATE": 300,
          "PRICE_LEVEL_EXPENSIVE": 700, "PRICE_LEVEL_VERY_EXPENSIVE": 1200}
_FOOD = {"restaurant", "cafe", "coffee_shop", "bakery", "ice_cream_shop", "dessert_shop", "tea_house",
         "breakfast_restaurant", "brunch_restaurant", "meal_takeaway", "food"}
_SNACK = {"cafe", "coffee_shop", "bakery", "ice_cream_shop", "dessert_shop", "tea_house"}
_INDOOR = {"museum", "art_gallery", "shopping_mall", "department_store", "library", "aquarium", "movie_theater"} | _SNACK | {"restaurant"}
_TYPE_TAGS = {"cafe": "咖啡", "coffee_shop": "咖啡", "bakery": "甜點", "dessert_shop": "甜點", "ice_cream_shop": "甜點",
              "museum": "博物館", "art_gallery": "博物館", "historical_landmark": "古蹟", "historical_place": "古蹟",
              "cultural_landmark": "古蹟", "night_market": "小吃"}
_HOTELS = {"comfort": ("舒適型", 3200), "standard": ("標準型", 2000), "budget": ("平價型", 1200)}


def supported(city: str) -> bool:
    return city.replace("臺", "台") in SUPPORTED or bool(config.key("GOOGLE_MAPS_API_KEY"))


def load_city(city: str) -> dict | None:
    """離線內建城市；沒有就回 None（呼叫端再試 build_city）。"""
    fn = SUPPORTED.get(city.replace("臺", "台"))
    if not fn:
        return None
    data = json.loads((DATA_DIR / fn).read_text(encoding="utf-8"))
    for p in data["places"]:
        o, c = to_min(p["open"]), to_min(p["close"])
        p["hours"] = {wd: (None if wd in p.get("closed", []) else (o, c)) for wd in range(7)}
        p.setdefault("meals", [])
        p["cost_src"] = "內建資料（概略）"
    return data


def _local(query: str, category: str | None, city_data: dict) -> list[dict]:
    pool = [p for p in city_data.get("places", []) if category in (None, p["category"])]
    words = [w for w in query.replace("　", " ").split() if w]
    scored = [(sum(w in p["tags"] or w in p["name"] or w in p["desc"] for w in words), p) for p in pool]
    hit = [p for s, p in scored if s > 0]
    return hit or pool  # 沒有任何關鍵字命中就回傳該類別全部


def _clean_addr(a: str) -> str:
    """'700台灣臺南市中西區…' -> '臺南市中西區…'（去掉郵遞區號與「台灣」前綴）"""
    return re.sub(r"^\d{3,6}\s*(台灣|臺灣)?", "", a).strip()


def _google(query: str, area: str, category: str | None = None, n: int = 20, center: dict | None = None) -> list[dict]:
    """打 Places API (New) Text Search，轉成內部格式。會濾掉歇業、住宿、評論數過少、類別不符的結果。"""
    body = {"textQuery": f"{area} {query}", "languageCode": "zh-TW", "maxResultCount": n}
    if center:  # 文字搜尋只是「偏好」城市，不會限制範圍（曾在台南的雨天備案搜到台北的美術館），所以明確限制在城市周邊
        d = SEARCH_RADIUS_DEG
        body["locationRestriction"] = {"rectangle": {"low": {"latitude": center["lat"] - d, "longitude": center["lon"] - d},
                                                     "high": {"latitude": center["lat"] + d, "longitude": center["lon"] + d}}}
    r = http_json(
        "https://places.googleapis.com/v1/places:searchText", body,
        {"X-Goog-Api-Key": config.key("GOOGLE_MAPS_API_KEY"),
         "X-Goog-FieldMask": "places.id,places.displayName,places.location,places.rating,places.userRatingCount,"
                             "places.priceLevel,places.types,places.regularOpeningHours,places.editorialSummary,"
                             "places.formattedAddress,places.businessStatus"},
    )
    qwords = {w for w in query.split() if w in TAG_VOCAB}
    out = []
    for g in r.get("places", []):
        types = set(g.get("types", []))
        want_hotel = category == "hotel"
        if g.get("businessStatus", "OPERATIONAL") != "OPERATIONAL" or ("lodging" in types) != want_hotel:
            continue
        if g.get("userRatingCount", 999) < 20:
            continue
        if center and haversine_km(center, {"lat": g["location"]["latitude"], "lon": g["location"]["longitude"]}) > MAX_KM_FROM_CENTER:
            continue  # 保險：矩形角落可能超過 30 公里
        nm = g["displayName"]["text"]
        if nm.startswith("_") or "營業時間" in nm:  # 店名被塞備註的雜訊資料（例：「_拖延(營業時間請看IG)」）
            continue
        if want_hotel:
            out.append({"id": "g_" + g["id"], "name": nm, "lat": g["location"]["latitude"], "lon": g["location"]["longitude"],
                        "rating": g.get("rating", 0), "reviews": g.get("userRatingCount", 0),
                        "desc": _clean_addr(g.get("formattedAddress", ""))})
            continue
        is_food = bool(types & _FOOD)
        if (category == "food" and not is_food) or (category == "attraction" and is_food):
            continue
        cat = category or ("food" if is_food else "attraction")

        hours = {wd: None for wd in range(7)}
        periods = g.get("regularOpeningHours", {}).get("periods")
        if periods:
            for per in periods:
                o, c = per.get("open", {}), per.get("close")
                wd = (o.get("day", 0) - 1) % 7  # Google: 0=週日
                end = c["hour"] * 60 + c.get("minute", 0) if c and c.get("day") == o.get("day") else 23 * 60 + 59
                hours[wd] = (o.get("hour", 0) * 60 + o.get("minute", 0), end)
        else:  # 沒有營業時間資料：用常見時段並在備註標明
            hours = {wd: ((11 * 60, 21 * 60) if cat == "food" else (9 * 60, 18 * 60)) for wd in range(7)}

        if cat == "food":
            if types & _SNACK:
                meals = ["snack"]
            elif types & {"breakfast_restaurant", "brunch_restaurant"}:
                meals = ["breakfast", "lunch"]
            else:
                meals = ["lunch", "dinner"]
        else:
            meals = []
        if g.get("priceLevel") in _PRICE:
            cost, src = _PRICE[g["priceLevel"]], "Google 價位"
        elif cat == "food":
            cost, src = (160 if types & _SNACK else 200), "粗估"
        else:
            cost, src = None, ""   # 景點票價 Google 通常沒有：留空，由預算 Agent 請 LLM 估算（不在這裡編 0）
        tags = sorted(qwords | {t for k, t in _TYPE_TAGS.items() if k in types})
        out.append({
            "id": "g_" + g["id"], "name": g["displayName"]["text"], "category": cat, "tags": tags, "meals": meals,
            "lat": g["location"]["latitude"], "lon": g["location"]["longitude"], "hours": hours,
            "duration": 90 if types & {"museum", "aquarium"} else (60 if cat == "attraction" or types & _SNACK else 60),
            "cost": cost, "cost_src": src,
            "indoor": bool(types & _INDOOR), "rating": g.get("rating", 4.0),
            "desc": g.get("editorialSummary", {}).get("text") or _clean_addr(g.get("formattedAddress", "")),
        })
    return out


def search_places(query: str, area: str, category: str | None = None, city_data: dict | None = None) -> list[dict]:
    """回傳符合條件的真實地點清單。category: 'attraction' | 'food' | None"""
    if config.key("GOOGLE_MAPS_API_KEY"):
        try:
            res = _google(query, area, category, center=(city_data or {}).get("station"))
            if res:
                return res
        except Exception:
            pass
    return _local(query, category, city_data if city_data is not None else (load_city(area) or {}))


def search_hotels(city: str, city_data: dict) -> list[dict]:
    """搜尋目的地的真實飯店（需 Google key）。沒有 key 或失敗回空清單。依評分排序，只留評論夠多的。"""
    if not config.key("GOOGLE_MAPS_API_KEY"):
        return []
    seen: dict[str, dict] = {}
    for q in ("飯店", "旅館 住宿"):
        try:
            for h in _google(q, city, "hotel", n=20, center=city_data.get("station")):
                if h["reviews"] >= 50 and h["rating"] >= 3.8:
                    seen.setdefault(h["id"], h)
        except Exception:
            continue
    return sorted(seen.values(), key=lambda h: -h["rating"] * min(h["reviews"], 500) ** 0.25)[:10]


def _anchor(query: str, area: str, must_contain: str) -> dict | None:
    for p in _google(query, area, None, 5):
        if must_contain in p["name"]:
            return {"name": p["name"], "lat": p["lat"], "lon": p["lon"]}
    return None


def build_city(city: str, origin: str = "") -> dict | None:
    """有 Google key 時即時建立城市資料：車站、高鐵站、住宿錨點、票價估算。失敗回 None。"""
    if not config.key("GOOGLE_MAPS_API_KEY"):
        return None
    try:
        st = _anchor("火車站", city, "站")
        hsr = _anchor("高鐵站", city, "高鐵")
        if not st:
            return None
        if hsr and haversine_km(hsr, st) > 35:  # 文字搜尋不保證限於該城市（例：花蓮會搜到南港站），太遠視為沒有高鐵
            hsr = None
        station = {"id": "station", **st}
        fare_default = 1350
        fares = {}
        if origin:
            o = _anchor("火車站", origin, "站")
            if o:  # 以直線距離 × 道路係數 × 每公里票價粗估高鐵票價，標示為估算
                fare_default = max(100, round(haversine_km(o, st) * 1.1 * 4.4 / 10) * 10)
                fares[origin] = fare_default
        fares["default"] = fare_default
        return {
            "city": city, "live": True, "station": station,
            "hsr": {"id": "hsr", **hsr} if hsr else {**station, "id": "hsr"},
            "return_transfer_min": config.HSR_TRANSFER_MIN if hsr else 15,
            "intercity_fare": fares,
            "hotels": {k: {"name": f"{city}車站周邊{label}住宿（估價）", "price_room": price, "lat": st["lat"], "lon": st["lon"]}
                       for k, (label, price) in _HOTELS.items()},
            "places": [],
        }
    except Exception:
        return None
