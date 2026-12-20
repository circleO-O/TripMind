"""協調者 Planner：解析需求、追問缺漏、吸收審核回饋、解析多輪修改、整合最終行程。
沒有工具；有 LLM 時用 LLM 解析，沒有時退回規則式解析。"""
from __future__ import annotations

import re
from datetime import date, timedelta

from ..llm import LLM
from ..state import Requirements, TripState
from ..tools.places import SUPPORTED, supported
from ..tools.weather import CWA
from ..transport import LABEL, NEEDS_ORIGIN

CN = {"一": 1, "二": 2, "兩": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7}
TAGS = {"小吃": "小吃", "美食": "小吃", "古蹟": "古蹟", "歷史": "古蹟", "老街": "老街", "咖啡": "咖啡",
        "甜點": "甜點", "文青": "文青", "博物館": "博物館", "美術館": "博物館", "拍照": "拍照"}
TIERS = ["comfort", "standard", "budget"]
PERIODS = {"上午": "am", "早上": "am", "早餐": "am", "中午": "pm", "午餐": "pm", "下午": "pm", "晚上": "eve", "晚餐": "eve"}


_NEG = re.compile(r"^(不吃|不要|不想|不去|不能吃|不喜歡|討厭|避開|避免|別|沒有)")


def parse_preferences(text: str) -> tuple[list[str], list[str]]:
    """自由輸入的偏好 → (想要的關鍵字, 要避開的關鍵字)。
    以逗號/頓號/空白/「和、跟、及」切開；「不吃辣」「避開人多」這類否定開頭的詞放進避開清單；同義詞（美食→小吃）合併。"""
    likes, avoids = [], []
    for tok in re.split(r"[，,、；;/\s]+|和|跟|及|與|還有", text or ""):
        tok = re.sub(r"^(喜歡|愛|想要|想|要)", "", tok.strip()).strip("。.!！?？")
        if not tok or len(tok) > 12:
            continue
        if m := _NEG.match(tok):
            kw = tok[m.end():].strip()
            if kw and kw not in avoids:
                avoids.append(kw)
        else:
            kw = TAGS.get(tok, tok)
            if kw not in likes:
                likes.append(kw)
    return likes, avoids


def interpret_preferences(text: str, llm: LLM) -> tuple[list[str], list[str]]:
    """使用者整句話交給 LLM 抽出（想要的關鍵字, 要避開的關鍵字）；沒有 LLM 或回傳格式不對時退回規則式切詞。"""
    text = (text or "").strip()
    if not text:
        return [], []
    if llm.available:
        out = llm.json("從使用者的旅遊偏好描述抽出關鍵字。回 {likes:[想要的關鍵字], avoid:[要避開的關鍵字]}。"
                       "關鍵字用 1~6 字的名詞（例：海鮮、老街、夕陽、咖啡、辣、人多），最多各 6 個，不要整句；沒有就給空陣列。", text)
        if isinstance(out, dict) and isinstance(out.get("likes"), list) and isinstance(out.get("avoid"), list):
            clean = lambda xs: [k.strip() for k in xs if isinstance(k, str) and 0 < len(k.strip()) <= 12][:6]
            return [TAGS.get(k, k) for k in clean(out["likes"])], clean(out["avoid"])
    return parse_preferences(text)


def _num(s: str) -> int | None:
    return int(s) if s.isdigit() else CN.get(s)


def _parse_date(text: str, today: date) -> tuple[str, str | None]:
    m = re.search(r"(\d{1,2})\s*月\s*(上旬|初|中旬|中|下旬|底)?\s*(?:(\d{1,2})\s*[日號号])?", text)
    if not m:
        d = today + timedelta(days=(5 - today.weekday()) % 7 or 7)
        return d.isoformat(), "未指定日期，預設下一個週六出發"
    month, part, day = int(m.group(1)), m.group(2), m.group(3)
    if day:
        target = date(today.year, month, int(day))
        note = None
    else:
        rep = {"上旬": 5, "初": 5, "中旬": 15, "中": 15, "下旬": 25, "底": 25, None: 15}[part]
        base = date(today.year, month, rep)
        target = base + timedelta(days=(5 - base.weekday()) % 7)  # 該段時間的第一個週六
        note = f"只說「{month} 月{part or ''}」，預設為 {target.isoformat()}（週六）出發"
    if target < today:
        target = target.replace(year=target.year + 1)
        note = (note or "") + "；該日期今年已過，改排明年"
    return target.isoformat(), note


def _detect_transport(text: str, city: str) -> str:
    if re.search(r"高鐵", text):
        return "hsr"
    if re.search(r"火車|台鐵|臺鐵|自強|區間車|太魯閣號|普悠瑪", text):
        return "train"
    if re.search(r"開車|自駕|駕車|自己的車|租車|汽車|開去", text):
        return "car"
    if re.search(r"騎車|機車|摩托|騎去", text):
        return "scooter"
    if re.search(r"客運|巴士|國光|統聯|搭公車|大巴", text):
        return "bus"
    if re.search(r"當地人|本地人|不用交通|不需要交通", text) or (city and re.search(rf"(人在|住在|住){re.escape(city)}", text)):
        return "local"
    return ""


def _heuristic(text: str, today: date) -> Requirements:
    r = Requirements()
    if m := re.search(r"去\s*([^\s,，。、兩三四五一二\d玩旅]{2,3})", text):
        r.city = m.group(1).replace("臺", "台")
    if m := re.search(r"從\s*([^\s,，。搭坐開]{2,3})", text):
        r.origin = m.group(1).replace("臺", "台")
    if not r.city:  # 沒有「去 X」句型（例：「我住台南，想排兩天…」）：比對已知城市名，排除出發地
        t = text.replace("臺", "台")
        r.city = next((c for c in CWA if c in t and c != r.origin), "")
    r.transport = _detect_transport(text, r.city)
    if m := re.search(r"([0-9一二兩三四五六七])\s*天", text):
        r.days = _num(m.group(1)) or 2
    elif m := re.search(r"([0-9一二兩三四五六七])\s*夜", text):
        r.days = (_num(m.group(1)) or 1) + 1
    else:
        r.assumptions.append("未說明天數，預設 2 天")
    if re.search(r"一日遊|當天來回", text):
        r.days = 1
    if m := re.search(r"(\d+)\s*(?:個)?人(?!\s*\d)", text):
        r.people = int(m.group(1))
    elif re.search(r"情侶|夫妻|老婆|老公|男友|女友|兩個人", text):
        r.people = 2
    elif re.search(r"朋友|同學|同事", text):
        r.people = 2
        r.assumptions.append("只說「跟朋友」，人數預設 2 人")
    elif re.search(r"家人|全家", text):
        r.people = 4
        r.assumptions.append("只說「家人」，人數預設 4 人")
    if m := re.search(r"預算[^0-9]{0,8}([0-9][0-9,]*)", text):
        amt = int(m.group(1).replace(",", ""))
        total = bool(re.search(r"總預算|總共|全部|共\s*" + m.group(1), text)) and not re.search(r"每人|一人|人均", text)
        r.budget_pp = round(amt / r.people) if total else amt
    else:
        r.assumptions.append("未提供預算，預設每人 6000 元")
        r.budget_pp = 6000
    r.interests = sorted({v for k, v in TAGS.items() if k in text})
    r.pace = "relaxed" if re.search(r"不想太趕|輕鬆|悠閒|慢慢", text) else "normal"
    r.start_date, note = _parse_date(text, today)
    if note:
        r.assumptions.append(note)
    return r


def parse_requirements(state: TripState, text: str, llm: LLM, today: date | None = None) -> None:
    today = today or date.today()
    state.raw = text
    r = _heuristic(text, today)
    via = "規則式解析"
    if llm.available:
        out = llm.json(
            "你是旅遊需求解析器。從使用者一句話抽出欄位：city(目的地城市,繁中如'台南'), origin(出發地), transport('hsr'高鐵|'train'火車|'bus'客運|'car'自駕|'scooter'騎車|'local'人已在當地; 沒提到就省略), days(int), people(int), "
            "budget_pp(每人預算 int), interests(字串陣列,從[小吃,古蹟,老街,咖啡,甜點,文青,博物館,拍照]挑), "
            "pace('relaxed'或'normal'), start_date(YYYY-MM-DD, 今天是 " + today.isoformat() + ")。無法判斷的欄位省略。",
            text,
        )
        if out:
            via = "LLM 解析 + 規則補強"
            for k in ("city", "origin"):
                if isinstance(out.get(k), str) and out[k]:
                    setattr(r, k, out[k].replace("臺", "台"))
            for k in ("days", "people", "budget_pp"):
                if isinstance(out.get(k), int) and out[k] > 0:
                    setattr(r, k, out[k])
            if isinstance(out.get("interests"), list) and out["interests"]:
                r.interests = [t for t in out["interests"] if t in TAGS.values()] or r.interests
            if out.get("transport") in LABEL:
                r.transport = out["transport"]
            if out.get("pace") in ("relaxed", "normal"):
                r.pace = out["pace"]
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(out.get("start_date", ""))):
                r.start_date = out["start_date"]
    state.req = r
    state.log("Planner", f"需求解析（{via}）：{r.city or '?'} {r.days} 天 {r.people} 人 預算 {r.budget_pp}/人 交通 {LABEL.get(r.transport, '未說明')} 偏好 {r.interests} 節奏 {r.pace}")

    check_requirements(state)


def check_requirements(state: TripState) -> None:
    """需求不完整或不支援時，把要追問的問題放進 state.questions（文字解析與表單共用）。"""
    r = state.req
    state.questions = []
    if not r.city:
        state.questions.append("想去哪個城市呢？")
    elif not supported(r.city):
        state.questions.append(f"目前未設定 GOOGLE_MAPS_API_KEY，離線模式只內建「{'、'.join(SUPPORTED)}」的地點資料，「{r.city}」尚未支援，要改去哪裡？")
    elif not r.transport:
        state.questions.append(f"想怎麼去{r.city}呢？（高鐵／火車／客運／自駕／騎車／人已在當地）這會影響交通預算與返程時間；搭乘大眾運輸的話也請告訴我從哪個城市出發。")
    elif r.transport in NEEDS_ORIGIN and not r.origin:
        state.questions.append(f"搭{LABEL[r.transport]}的話，是從哪個城市出發呢？")
    if state.questions:
        state.log("Planner", "資訊不足，向使用者追問：" + " / ".join(state.questions))


def apply_feedback(state: TripState, issues: list[dict]) -> list[str]:
    """吸收審核 Agent 的退回原因，調整限制條件；回傳做了哪些調整（給 trace 用）。"""
    c, req, changes = state.constraints, state.req, []
    for it in issues:
        code = it["code"]
        if code == "OVER_BUDGET":
            hs = state.city_data["hotels"]
            cur = hs[c["lodging_tier"]]
            nxt = next((t for t in TIERS[TIERS.index(c["lodging_tier"]) + 1:] if hs[t]["price_room"] < cur["price_room"]), None)
            if nxt:
                c["lodging_tier"] = nxt
                changes.append(f"住宿改選「{hs[nxt]['name']}」（每晚約 {hs[nxt]['price_room']} 元）")
            else:
                paid = [p["id"] for p in state.candidates if p["category"] == "attraction" and (p["cost"] or 0) > 0]
                if set(paid) - set(c["avoid"]):
                    c["avoid"] = sorted(set(c["avoid"]) | set(paid))
                    changes.append("避開收費景點")
                elif c["meal_cap"] is None or c["meal_cap"] > 200:
                    c["meal_cap"] = 250 if c["meal_cap"] is None else 200
                    changes.append(f"每餐費用上限降為 {c['meal_cap']} 元")
        elif code == "CLOSED":
            if it.get("id") and it["id"] not in c["avoid"]:
                c["avoid"].append(it["id"])
                changes.append(f"避開 {it['id']}")
        elif code == "RAIN_OUTDOOR":
            if it["day"] - 1 not in c["indoor_days"]:
                c["indoor_days"].append(it["day"] - 1)
                changes.append(f"第 {it['day']} 天改以室內景點為主")
        elif code == "TOO_PACKED":
            cur = c["max_attractions"] or (2 if req.pace == "relaxed" else 3)
            c["max_attractions"] = max(cur - 1, 1)
            changes.append(f"每天景點上限降為 {c['max_attractions']}")
        elif code == "LATE_RETURN":
            cur = c["max_attractions"] or (2 if req.pace == "relaxed" else 3)
            c["max_attractions"] = max(cur - 1, 1)
            changes.append("縮減景點以便準時返程")
    return list(dict.fromkeys(changes))


MEALS = {"早午餐": "breakfast", "早餐": "breakfast", "午餐": "lunch", "中餐": "lunch", "晚餐": "dinner", "宵夜": "dinner"}
_FOODISH = r"吃|餐|飯|麵|鍋|排|湯|粥|飲|茶|冰|燒烤|烤肉|壽司|拉麵|火鍋|甜點|咖啡"
_ASK = ("你可以這樣說：「第一天晚餐想吃牛排」、「第二天下午想換成咖啡廳」、「第三天上午想去博物館」。")


def parse_revision(text: str, state: TripState, llm: LLM) -> dict:
    """解析修改指令。成功回 {day(0-based), period, meal, kind('tag'|'food'|'attr'), want}；
    失敗回 {"error": 說明缺了什麼}。想要的東西可以是任何關鍵字（牛排、火鍋…），不限預設標籤。"""
    day = period = meal = want = kind = None
    if m := re.search(r"第\s*([0-9一二兩三四五六七八九十])\s*天", text):
        n = _num(m.group(1))
        day = n - 1 if n else None
    for k, v in MEALS.items():
        if k in text:
            meal = v
            period = {"breakfast": "am", "lunch": "pm", "dinner": "eve"}[v]
            break
    if period is None:
        for k, v in PERIODS.items():
            if k in text:
                period = v
                break

    # 「想要的東西」：取第一個動詞（想吃／想去／換成…）之後的文字
    tail = re.split(r"想換成|想吃|想去|想要|想看|換成|改成|改為|換吃|改吃|改去|吃|去|換", text, maxsplit=1)[-1] if re.search(
        r"想換成|想吃|想去|想要|想看|換成|改成|改為|換吃|改吃|改去|吃|去|換", text) else ""
    tail = re.sub(r"[，。！!？?\s]|吧|啦|喔|哦|一下|看看|一些|一點|的店|的餐廳|店家", "", tail)
    if "室內" in tail:
        want, kind = "__indoor__", "attr"
    elif "咖啡廳" in tail or "咖啡店" in tail:
        want, kind = "咖啡", "tag"
    else:
        hit = next((v for k, v in TAGS.items() if k in tail), None)
        if hit:
            want, kind = hit, "tag"
        elif 0 < len(tail) <= 12:
            want = tail
            kind = "food" if (meal or re.search(_FOODISH, text)) else "attr"

    if (day is None or want is None) and llm.available:
        out = llm.json(
            "解析旅遊行程的修改指令，回 {day:第幾天(int,從1起), period:'am'|'pm'|'eve', meal:'breakfast'|'lunch'|'dinner'|null, "
            "kind:'food'(想吃某種東西/餐廳)|'attr'(想去某種景點)|'tag'(只是想要咖啡/甜點/小吃/古蹟等類型), want:想要的關鍵字(如 牛排、火鍋、博物館)}。",
            text)
        if out:
            day = (out["day"] - 1) if isinstance(out.get("day"), int) else day
            period = out.get("period") if out.get("period") in ("am", "pm", "eve") else period
            meal = out.get("meal") if out.get("meal") in ("breakfast", "lunch", "dinner") else meal
            if isinstance(out.get("want"), str) and 0 < len(out["want"]) <= 12 and out.get("kind") in ("food", "attr", "tag"):
                want, kind = out["want"], out["kind"]
    if day is None:
        return {"error": "我不確定要改哪一天。" + _ASK}
    if not (0 <= day < state.req.days):
        return {"error": f"行程只有 {state.req.days} 天，沒有第 {day + 1} 天。"}
    if want is None:
        return {"error": f"第 {day + 1} 天想換成什麼呢？" + _ASK}
    return {"day": day, "period": period or "pm", "meal": meal, "kind": kind, "want": want}


def rain_backup(state: TripState) -> list[dict]:
    used = {s["id"] for d in state.itinerary["days"] for s in d["stops"]}
    pool = [p for p in state.candidates if p["category"] == "attraction" and p["indoor"] and p["id"] not in used]
    return sorted(pool, key=lambda p: -p["rating"])[:3]


def finalize(state: TripState, llm: LLM) -> None:
    """整合最終行程：產生摘要與雨天備案。"""
    state.rain_plan = rain_backup(state)
    b, req = state.budget, state.req
    status = "符合預算" if b["within_budget"] else f"超出預算 {b['over_by']} 元（見建議）"
    stops = [s["name"] for d in state.itinerary["days"] for s in d["stops"] if s["kind"] in ("place", "food")]
    base = f"{req.city} {req.days} 天，預估每人 {b['total_pp']} 元（{status}）。"
    text = base
    if llm.available:
        try:
            text = llm.complete("你是旅遊規劃助手，用 2-3 句繁體中文總結這份行程的亮點與提醒，不要編造清單以外的地點。",
                                f"需求：{state.raw}\n地點：{'、'.join(stops)}\n{base}\n審核紀錄：{state.history}", 400)
        except Exception:
            pass
    state.summary = text
    state.log("Planner", "整合最終行程完成")
