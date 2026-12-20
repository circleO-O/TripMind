"""修改／問答 Agent：把「目前的行程」連同使用者的話交給 LLM，讓它理解意圖。

- 使用者在問問題（幾點到、花多少、有什麼室內景點…）→ LLM 依行程內容回答，edits 為空，不動行程。
- 使用者想改行程（任何說法）→ LLM 只回「要改哪一天哪一餐/時段、想要什麼關鍵字」的結構化指令；
  真正的搜尋、營業時間檢查、重排、審核仍由程式做，LLM 不能直接寫行程（避免編造店家或不在營業的時段）。
"""
from __future__ import annotations

from ..llm import LLM
from ..state import TripState
from ..util import hm

WD = "一二三四五六日"
SYSTEM = """你是旅遊行程助理。使用者會對「目前的行程」說話：可能是問問題，也可能想修改。
規則：
1. 只能依據下面提供的行程、天氣、預算與候選地點回答；沒有的資訊就說不知道，不可編造店家、營業時間、價格。
2. 使用者只是詢問 → edits 設為空陣列，用 reply 直接回答（繁體中文，簡短）。
3. 使用者想修改 → 在 edits 列出每一項要換的東西，不要自己寫新行程。每項包含：
   day（第幾天，整數，從 1 起）、
   meal（若指定某一餐：'breakfast'|'lunch'|'dinner'，否則 null）、
   period（沒有指定餐別時的時段：'am'|'pm'|'eve'，否則 null）、
   kind（'food' 想吃某種東西或餐廳／'attr' 想去某種景點／'tag' 只是想要咖啡、甜點、小吃、古蹟等類型）、
   want（想要的關鍵字，例如 牛排、火鍋、博物館、咖啡，12 字內）。
   reply 簡短說明你打算怎麼改（實際結果會由系統另外回報）。
4. 使用者的話可能很口語、省略或指代前文（例如「那改成火鍋好了」），請結合對話與行程判斷；真的無法判斷時，edits 留空並在 reply 反問。
只輸出 JSON：{"reply": "...", "edits": [ ... ]}"""


def _itinerary_text(state: TripState) -> str:
    out = []
    for d in state.itinerary["days"]:
        w = d["weather"]
        out.append(f"第{d['day']}天 {d['date']}（週{WD[__import__('datetime').date.fromisoformat(d['date']).weekday()]}）{w['condition']} 降雨{w['pop']}%")
        for s in d["stops"]:
            t = hm(s["start"]) if s["kind"] in ("station", "hotel") else f"{hm(s['start'])}-{hm(s['end'])}"
            tag = {"place": "景點", "food": s.get("meal") or "餐飲", "hotel": "住宿", "station": "交通"}[s["kind"]]
            price = "" if s["kind"] not in ("place", "food") else (" 票價未知" if s["cost"] is None else (f" ${s['cost']}" if s["cost"] else " 免費"))
            out.append(f"  {t} [{tag}] {s['name']}{price}")
    return "\n".join(out)


def _candidates_text(state: TripState, limit: int = 24) -> str:
    used = {s["id"] for d in state.itinerary["days"] for s in d["stops"]}
    pool = sorted((p for p in state.candidates if p["id"] not in used), key=lambda p: -p["rating"])[:limit]
    return "\n".join(f"  {p['name']}｜{'餐飲' if p['category'] == 'food' else '景點'}｜{'室內' if p['indoor'] else '戶外'}｜評分{p['rating']}" for p in pool)


def interpret(state: TripState, text: str, llm: LLM, history: list[tuple[str, str]] | None = None) -> dict | None:
    """回傳 {reply, edits}；LLM 不可用或回傳格式不對時回 None（呼叫端退回規則式解析）。"""
    if not llm.available:
        return None
    b, req = state.budget, state.req
    ctx = (f"【需求】{req.city} {req.days} 天 {req.people} 人 預算每人 {req.budget_pp} 元\n"
           f"【目前行程】\n{_itinerary_text(state)}\n"
           f"【預算】每人預估 {b['total_pp']} 元：{b['by_category']}\n"
           f"【尚未使用的候選地點（可作為建議）】\n{_candidates_text(state)}")
    chat = "\n".join(f"{'使用者' if r == 'user' else '助理'}：{m}" for r, m in (history or [])[-6:])
    out = llm.json(SYSTEM, f"{ctx}\n\n【最近對話】\n{chat or '（無）'}\n\n【使用者這次說的】\n{text}")
    if not isinstance(out, dict) or not isinstance(out.get("reply"), str):
        return None
    edits = []
    for e in out.get("edits") or []:
        try:
            day, want, kind = int(e["day"]) - 1, str(e["want"]).strip(), e.get("kind")
        except (KeyError, TypeError, ValueError):
            continue
        if not (0 <= day < req.days) or not (0 < len(want) <= 12) or kind not in ("food", "attr", "tag"):
            continue
        meal = e.get("meal") if e.get("meal") in ("breakfast", "lunch", "dinner") else None
        period = e.get("period") if e.get("period") in ("am", "pm", "eve") else None
        period = {"breakfast": "am", "lunch": "pm", "dinner": "eve"}.get(meal) or period or "pm"
        edits.append({"day": day, "meal": meal, "period": period, "kind": kind, "want": want})
    return {"reply": out["reply"].strip(), "edits": edits}
