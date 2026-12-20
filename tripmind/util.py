"""共用小工具：時間轉換、距離計算、HTTP。"""
from __future__ import annotations

import json
import math
import time
import urllib.error
import urllib.request


def hm(minutes: int) -> str:
    """分鐘數 -> 'HH:MM'"""
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def to_min(s: str) -> int:
    """'HH:MM' -> 分鐘數"""
    h, m = s.split(":")
    return int(h) * 60 + int(m)


def haversine_km(a: dict, b: dict) -> float:
    r = 6371.0
    la1, lo1, la2, lo2 = map(math.radians, (a["lat"], a["lon"], b["lat"], b["lon"]))
    d = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * r * math.asin(math.sqrt(d))


RETRY_CODES = {429, 500, 502, 503, 504}


def http_json(url: str, data: dict | None = None, headers: dict | None = None, timeout: int = 15, retries: int = 2) -> dict:
    """呼叫 JSON API。遇到暫時性錯誤（429 / 5xx / 連線中斷）會退避重試，其他錯誤直接丟出。"""
    body = json.dumps(data).encode("utf-8") if data is not None else None
    for attempt in range(retries + 1):
        req = urllib.request.Request(
            url, data=body, headers={"Content-Type": "application/json", **(headers or {})},
            method="POST" if body is not None else "GET")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code not in RETRY_CODES or attempt == retries:
                raise
            if e.code == 429 and b"per day" in (e.read() or b"").lower():
                raise  # 每日配額用完：等幾秒不會恢復，重試只是浪費時間
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if attempt == retries:
                raise
        time.sleep(1.5 * (attempt + 1))
    raise RuntimeError("unreachable")
