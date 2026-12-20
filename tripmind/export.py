"""行程匯出：Markdown。"""
from __future__ import annotations

from .state import TripState
from .util import hm

WD = "一二三四五六日"


def to_markdown(state: TripState) -> str:
    req, b = state.req, state.budget
    L = [f"# TripMind 行程：{req.city} {req.days} 天", "", state.summary, ""]
    if req.assumptions:
        L += ["> 假設：" + "；".join(req.assumptions), ""]
    for d in state.itinerary["days"]:
        w = d["weather"]
        from datetime import date
        wd = WD[date.fromisoformat(d["date"]).weekday()]
        L += [f"## Day {d['day']}｜{d['date']}（週{wd}）· {w['condition']} 降雨 {w['pop']}% · {w['tmin']}–{w['tmax']}°C", "",
              "| 時間 | 行程 | 移動 | 費用/人 | 備註 |", "| --- | --- | --- | --- | --- |"]
        for s in d["stops"]:
            tr = s.get("travel", {})
            mv = (f"{'步行' if tr.get('mode') == 'walk' else '車程'}{'＋轉乘' if s['kind'] == 'station' else ''} {tr['minutes']} 分") if tr.get("minutes") else ""
            t = hm(s["start"]) if s["kind"] in ("station", "hotel") else f"{hm(s['start'])}–{hm(s['end'])}"
            label = (s.get("meal") + "｜" if s.get("meal") else "") + s["name"]
            L.append(f"| {t} | {label} | {mv} | {str(s['cost']) if s.get('cost') else ('票價未知' if s['kind'] == 'place' and s.get('cost') is None else '')} | {s.get('note', '')} |")
        L.append("")
    L += ["## 預算明細（每人）", "", "| 項目 | 金額 |", "| --- | --- |"]
    L += [f"| {k} | {v} |" for k, v in b["by_category"].items()]
    L += [f"| **合計** | **{b['total_pp']}**（預算 {b['budget_pp']}） |", ""]
    L += [f"> {n}" for n in b.get("notes", [])] + [""]
    if b["suggestions"]:
        L += ["**超支替代方案：**"] + [f"- {s}" for s in b["suggestions"]] + [""]
    if state.rain_plan:
        L += ["## 雨天備案（可替換任一戶外景點）", ""] + [f"- {p['name']}：{p['desc']}" for p in state.rain_plan] + [""]
    L += ["## 審核紀錄", ""]
    for h in state.history:
        L.append(f"- 第 {h['round']} 輪：{'通過' if h['passed'] else '退回 — ' + '；'.join(h['issues'])}")
    return "\n".join(L) + "\n"


def to_html(state: TripState) -> str:
    """可分享的單檔 HTML 行程單（含樣式，離線可開）。"""
    from .ui import share_page
    return share_page(state)
