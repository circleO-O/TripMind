"""共用的行程狀態（State）：所有 Agent 只透過它交換資料。"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field


@dataclass
class Requirements:
    city: str = ""
    origin: str = ""
    transport: str = ""           # hsr | train | bus | car | scooter | local（空字串＝尚未說明，需追問）
    start_date: str = ""          # ISO yyyy-mm-dd
    days: int = 2
    people: int = 1
    budget_pp: int | None = None  # 每人預算（新台幣）
    interests: list = field(default_factory=list)   # 偏好關鍵字（可為任何字詞）
    avoid: list = field(default_factory=list)       # 要避開的關鍵字（例：辣、牛），比對地點名稱與簡介
    pace: str = "normal"          # relaxed | normal
    assumptions: list = field(default_factory=list)


@dataclass
class TripState:
    raw: str = ""
    req: Requirements | None = None
    questions: list = field(default_factory=list)   # 需要追問使用者的問題
    city_data: dict = field(default_factory=dict)
    weather: list = field(default_factory=list)
    candidates: list = field(default_factory=list)
    constraints: dict = field(default_factory=lambda: {
        "lodging_tier": "comfort",
        "max_attractions": None,
        "meal_cap": None,          # 單餐費用上限（超支時由 Planner 收緊）
        "avoid": [],
        "indoor_days": [],
        "overrides": {},
    })
    itinerary: dict = field(default_factory=dict)
    budget: dict = field(default_factory=dict)
    review: dict = field(default_factory=dict)
    history: list = field(default_factory=list)     # 每輪審核的結果
    summary: str = ""
    rain_plan: list = field(default_factory=list)
    trace: list = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    _t0: float = field(default_factory=time.time, repr=False)

    def log(self, agent: str, msg: str) -> None:
        with self._lock:
            self.trace.append({"t": round(time.time() - self._t0, 2), "agent": agent, "msg": msg})
