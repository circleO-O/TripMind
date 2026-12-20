"""Tool: get_weather(city, date) — 中央氣象署開放資料 API；無 key 或失敗時用可重現的模擬資料。"""
from __future__ import annotations

import urllib.parse
import zlib
from datetime import date as _date

from .. import config
from ..util import http_json

# 氣象署「未來一週」鄉鎮預報：城市 -> (資料集代碼, 代表行政區)。LocationName 篩的是「鄉鎮區」，所以每個城市取市中心一區；
# 若該行政區名稱查不到，會退回取該縣市第一個鄉鎮。
CWA = {"宜蘭": ("003", "宜蘭市"), "桃園": ("007", "桃園區"), "苗栗": ("015", "苗栗市"), "彰化": ("019", "彰化市"),
       "南投": ("023", "南投市"), "雲林": ("027", "斗六市"), "屏東": ("035", "屏東市"), "台東": ("039", "臺東市"),
       "花蓮": ("043", "花蓮市"), "澎湖": ("047", "馬公市"), "基隆": ("051", "仁愛區"), "新竹": ("055", "東區"),
       "嘉義": ("059", "東區"), "台北": ("063", "中正區"), "高雄": ("067", "苓雅區"), "新北": ("071", "板橋區"),
       "台中": ("075", "西區"), "台南": ("079", "中西區"), "金門": ("087", "金城鎮")}
CWA_URL = "https://opendata.cwa.gov.tw/api/v1/rest/datastore/{ds}"


def _mock(date: str, reason: str) -> dict:
    h = zlib.crc32(date.encode())
    pop = [10, 20, 30, 40, 70, 80, 20][h % 7]
    cond = "陰雨" if pop >= 60 else ("多雲" if pop >= 30 else "晴時多雲")
    tmin = 16 + (h >> 3) % 4
    return {"date": date, "condition": cond, "pop": pop, "tmin": tmin, "tmax": tmin + 7,
            "source": f"模擬資料（{reason}）"}


def _num(v) -> int | None:
    try:
        return int(float(str(v).strip()))
    except ValueError:  # 氣象署偶爾回 "-" 或空白
        return None


def _fetch(dataset: str, town: str | None) -> list:
    q = {"Authorization": config.key("CWA_API_KEY"), "format": "JSON"}
    if town:
        q["LocationName"] = town
    data = http_json(CWA_URL.format(ds=dataset) + "?" + urllib.parse.urlencode(q), timeout=40)
    return data["records"]["Locations"][0]["Location"]


def _live(dataset: str, town: str, date: str) -> dict | None:
    """解析氣象署「未來一週」預報（best effort，格式不符就回 None 走 fallback）。"""
    locs = _fetch(dataset, town) or _fetch(dataset, None)[:1]
    if not locs:
        return None
    pops, conds, hi, lo = [], [], [], []
    for el in locs[0]["WeatherElement"]:
        for t in el["Time"]:
            start = str(t.get("StartTime", t.get("DataTime", "")))
            if not start.startswith(date):
                continue
            v, nm = t["ElementValue"][0], el["ElementName"]
            if nm == "12小時降雨機率" and (n := _num(v.get("ProbabilityOfPrecipitation"))) is not None:
                pops.append(n)
            elif nm == "天氣現象":
                conds.append((start[11:13] != "06", v.get("Weather", "")))  # 白天(06:00)時段排前面
            elif nm == "最高溫度" and (n := _num(v.get("MaxTemperature"))) is not None:
                hi.append(n)
            elif nm == "最低溫度" and (n := _num(v.get("MinTemperature"))) is not None:
                lo.append(n)
    if not pops and not conds:
        return None  # 該日期不在預報範圍內
    return {"date": date, "condition": sorted(conds)[0][1] if conds else "—", "pop": max(pops) if pops else 0,
            "tmin": min(lo) if lo else None, "tmax": max(hi) if hi else None, "source": f"中央氣象署（{locs[0]['LocationName']}）"}


def get_weather(city: str, date: str) -> dict:
    """回傳 {date, condition, pop, tmin, tmax, source}。"""
    info = CWA.get(city.replace("臺", "台").rstrip("市縣"))
    if not config.key("CWA_API_KEY"):
        return _mock(date, "未設定 CWA_API_KEY")
    if not info:
        return _mock(date, "無對應氣象資料集")
    try:
        return _live(f"F-D0047-{info[0]}", info[1], date) or _mock(date, "超出預報範圍")
    except Exception as e:  # 網路 / 格式錯誤
        return _mock(date, f"API 失敗：{type(e).__name__}")


def weekday(date: str) -> int:
    return _date.fromisoformat(date).weekday()
