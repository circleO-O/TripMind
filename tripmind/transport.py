"""交通方式：決定抵達／返程怎麼排、預算要不要算城際交通。

- hsr / train / bus：需要出發地；有城際票價，最後一天要趕回車站（高鐵多一段站到市區的轉乘）。
- car / scooter：不算城際票價與市區計程車（油資、過路費、停車費未計入，會在預算備註說明）；最後一天不需趕車站。
- local：人已在當地；沒有城際交通、不住宿，每天從市中心出發、當天結束。
"""
from __future__ import annotations

from . import config

LABEL = {"hsr": "高鐵", "train": "火車", "bus": "客運", "car": "自駕", "scooter": "騎車", "local": "人在當地"}
RAIL_FACTOR = {"hsr": 1.0, "train": 0.55, "bus": 0.35}   # 以高鐵票價為基準的粗估比例（估算值）
NEEDS_ORIGIN = set(RAIL_FACTOR)
SELF_DRIVE = {"car", "scooter"}


def plan(req, cd: dict) -> dict:
    """回傳 {arrive_at, start_name, anchor(返程錨點或 None), transfer, deadline, end_name, overnight}"""
    t = req.transport or "hsr"   # 舊資料沒有交通方式時沿用高鐵
    if t == "hsr":
        a = cd["hsr"]
        return {"arrive_at": config.ARRIVE_CITY_AT, "start_name": f"抵達 {cd['station']['name']}", "anchor": a,
                "transfer": cd.get("return_transfer_min", config.HSR_TRANSFER_MIN), "deadline": config.HSR_RETURN_DEADLINE,
                "end_name": f"前往{a['name']}返程", "overnight": True}
    if t in ("train", "bus"):
        a = cd["station"]
        return {"arrive_at": config.ARRIVE_CITY_AT, "start_name": f"抵達 {a['name']}", "anchor": a, "transfer": 15,
                "deadline": config.HSR_RETURN_DEADLINE, "end_name": f"前往{a['name']}返程", "overnight": True}
    if t in SELF_DRIVE:
        return {"arrive_at": config.ARRIVE_CITY_AT, "start_name": f"抵達 {req.city}市區", "anchor": None, "transfer": 0,
                "deadline": 18 * 60, "end_name": "結束行程・自行返程", "overnight": True}
    return {"arrive_at": 9 * 60 + 30, "start_name": "從住處出發", "anchor": None, "transfer": 0,
            "deadline": config.DAY_END_LIMIT, "end_name": "結束行程", "overnight": False}
