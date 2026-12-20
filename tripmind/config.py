"""設定：讀取 .env 與環境變數。沒有任何 key 時整個系統以「離線示範模式」運作。"""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_env() -> None:
    env = ROOT / ".env"
    if not env.exists():
        return
    for line in env.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_env()


def key(name: str) -> str:
    return os.environ.get(name, "").strip()


MAX_REVIEW_ROUNDS = 3          # 審核 Agent 最多退回幾輪
HSR_RETURN_DEADLINE = 17 * 60 + 15   # 最晚要抵達高鐵站的時間
HSR_TRANSFER_MIN = 35          # 市區 -> 高鐵站的轉乘緩衝
ARRIVE_CITY_AT = 10 * 60 + 45  # 第一天抵達市區時間
DAY_END_LIMIT = 21 * 60        # 當天最晚活動結束時間
RAIN_POP = 60                  # 降雨機率 >= 此值視為雨天
