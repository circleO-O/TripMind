"""Tool: check_rules(itinerary, ...) — 審核 Agent 用的規則檢查函式。"""
from __future__ import annotations

from .. import config
from ..util import hm
from .weather import weekday

PACK_LIMIT = {"relaxed": 3, "normal": 4}
MAX_SPAN_MIN = 11 * 60
MIN_STOPS_PER_DAY = 3


def check_rules(itinerary: dict, req, weather: list, budget: dict, places: dict) -> list[dict]:
    """回傳 issues 清單，空清單代表通過。每個 issue: {code, day, msg}"""
    issues: list[dict] = []
    for day in itinerary["days"]:
        d = day["day"]
        w = day["weather"]
        stops = day["stops"]
        wd = weekday(day["date"])
        real = [s for s in stops if s["kind"] in ("place", "food")]

        # 1) 營業時間
        for s in real:
            p = places.get(s["id"])
            if not p:
                continue
            h = p["hours"].get(wd)
            if h is None:
                issues.append({"code": "CLOSED", "day": d, "id": s["id"], "msg": f"{s['name']} 當天公休"})
            elif s["start"] < h[0] or s["end"] > h[1]:
                issues.append({"code": "CLOSED", "day": d, "id": s["id"],
                               "msg": f"{s['name']} 營業 {hm(h[0])}-{hm(h[1])}，但排在 {hm(s['start'])}-{hm(s['end'])}"})

        # 2) 時間衝突（含移動時間）
        for prev, cur in zip(stops, stops[1:]):
            need = cur.get("travel", {}).get("minutes", 0)
            if cur["start"] < prev["end"] + need - 1:
                issues.append({"code": "OVERLAP", "day": d, "msg": f"{prev['name']} → {cur['name']} 時間不夠（需 {need} 分鐘移動）"})

        # 3) 天氣
        if w["pop"] >= config.RAIN_POP:
            outdoor = [s for s in real if s["kind"] == "place" and not s.get("indoor")]
            if len(outdoor) > 1:
                issues.append({"code": "RAIN_OUTDOOR", "day": d,
                               "msg": f"第 {d} 天降雨機率 {w['pop']}%，卻安排 {len(outdoor)} 個戶外景點"})

        # 3.5) 太空：候選地點不足時某天幾乎沒排東西（例如離線資料只有 10 個景點卻排 5 天）
        if len(real) < MIN_STOPS_PER_DAY:
            issues.append({"code": "SPARSE", "day": d, "msg": f"第 {d} 天只排得出 {len(real)} 個地點（候選地點不足，建議縮短天數、換城市，或設定 Google key 取得更多地點）"})

        # 4) 太趕
        n_attr = sum(1 for s in real if s["kind"] == "place")
        limit = PACK_LIMIT.get(req.pace, 4)
        if n_attr > limit:
            issues.append({"code": "TOO_PACKED", "day": d, "msg": f"第 {d} 天安排 {n_attr} 個景點，超過「{req.pace}」節奏上限 {limit}"})
        if real and real[-1]["end"] - real[0]["start"] > MAX_SPAN_MIN:
            issues.append({"code": "TOO_PACKED", "day": d, "msg": f"第 {d} 天行程跨度超過 11 小時"})

        # 5) 返程
        last_stop = stops[-1] if stops else None
        if last_stop and last_stop["kind"] == "station" and last_stop.get("deadline") and last_stop["start"] > last_stop["deadline"]:
            issues.append({"code": "LATE_RETURN", "day": d,
                           "msg": f"{hm(last_stop['start'])} 才結束/抵達返程點，晚於預定的 {hm(last_stop['deadline'])}"})

    # 6) 預算
    if budget and not budget["within_budget"]:
        issues.append({"code": "OVER_BUDGET", "day": 0,
                       "msg": f"每人預估 {budget['total_pp']} 元，超出預算 {budget['over_by']} 元"})
    return issues
