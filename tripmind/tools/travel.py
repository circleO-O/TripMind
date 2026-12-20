"""Tool: get_travel_time(a, b, mode) — Google Routes API；無 key 時用直線距離 × 道路係數估算。"""
from __future__ import annotations

import time

from .. import config
from ..util import haversine_km, http_json

WALK_KMH = 4.5
DRIVE_KMH = 25.0  # 市區平均


def _estimate(a: dict, b: dict, mode: str) -> dict:
    km = round(haversine_km(a, b) * 1.3, 2)
    if mode == "auto":
        mode = "walk" if km <= 1.0 else "drive"
    if mode == "walk":
        minutes = round(km / WALK_KMH * 60)
    else:
        minutes = round(km / DRIVE_KMH * 60) + 5  # 等車 / 停車
    return {"minutes": max(minutes, 1), "km": km, "mode": mode}


_cache: dict = {}
STATS = {"api": 0, "est": 0, "error": ""}     # 路線時間實際來源統計（給 Agent 紀錄與畫面用）
_disabled_until = 0.0                          # 斷路器：Routes API 額度用完/連續失敗時暫停呼叫，改用估算
BREAKER_SECONDS = 600


def get_travel_time(a: dict, b: dict, mode: str = "auto", precise: bool = True) -> dict:
    """a, b 需含 lat/lon。回傳 {minutes, km, mode}；mode: walk | drive | auto
    precise=False 只用估算（排序候選時用，避免對每個候選都打 API）；precise=True 且有 key 時才呼叫 Routes API。"""
    est = _estimate(a, b, mode)
    ck = (round(a["lat"], 5), round(a["lon"], 5), round(b["lat"], 5), round(b["lon"], 5), est["mode"])
    if precise and ck in _cache:
        STATS["api"] += 1
        return dict(_cache[ck])
    if precise and config.key("GOOGLE_MAPS_API_KEY") and est["km"] > 0.05 and time.time() >= _disabled_until:
        try:
            r = http_json(
                "https://routes.googleapis.com/directions/v2:computeRoutes",
                {
                    "origin": {"location": {"latLng": {"latitude": a["lat"], "longitude": a["lon"]}}},
                    "destination": {"location": {"latLng": {"latitude": b["lat"], "longitude": b["lon"]}}},
                    "travelMode": "WALK" if est["mode"] == "walk" else "DRIVE",
                },
                {"X-Goog-Api-Key": config.key("GOOGLE_MAPS_API_KEY"),
                 "X-Goog-FieldMask": "routes.duration,routes.distanceMeters"},
            )
            route = r["routes"][0]
            out = {"minutes": max(1, round(int(route["duration"].rstrip("s")) / 60)),
                   "km": round(route["distanceMeters"] / 1000, 2), "mode": est["mode"]}
            _cache[ck] = out
            STATS["api"] += 1
            return dict(out)
        except Exception as e:  # noqa: BLE001
            code = getattr(e, "code", None)
            STATS["error"] = f"Routes API {code or type(e).__name__}" + ("（每日配額用完）" if code == 429 else "")
            if code in (429, 403) or code is None:
                globals()["_disabled_until"] = time.time() + BREAKER_SECONDS
    if precise:
        STATS["est"] += 1
    return est
