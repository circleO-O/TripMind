"""前端設計系統「旅行手帳」：色彩、CSS、HTML 元件。Streamlit 介面與可分享的 HTML 行程單共用。

視覺語言：暖紙色底、墨色文字、赤陶紅（主色）+ 深青綠（輔色）；標題襯線、內文黑體；
每一天有固定代表色；行程做成時間軸；Agent 做成流程列；審核退回過程用標籤逐輪呈現。
所有來自外部（Google / LLM）的文字一律 html.escape。
"""
from __future__ import annotations

import urllib.parse
from datetime import date
from html import escape as esc

from .state import TripState
from .transport import LABEL
from .util import hm

PAPER, INK, MUTED, LINE = "#F7F2E9", "#23211D", "#8A8173", "#E4DAC8"
TERRA, TEAL, MUSTARD, PLUM = "#C2512F", "#1F5C5A", "#C9972B", "#7B4B7F"
DAY_COLORS = [TERRA, TEAL, MUSTARD, PLUM]
KIND = {"place": ("景點", TEAL), "food": ("餐飲", TERRA), "hotel": ("住宿", PLUM), "station": ("交通", "#5B6B7A")}
AGENTS = [("Planner", "協調者", "#3B3A36"), ("天氣 Agent", "天氣", "#2F7F9E"), ("景點美食 Agent", "景點美食", TERRA),
          ("交通排程 Agent", "交通排程", TEAL), ("預算 Agent", "預算", "#B8860B"), ("審核 Agent", "審核", PLUM)]
CAT_COLORS = {"城際交通": "#5B6B7A", "住宿": PLUM, "餐飲": TERRA, "門票": TEAL, "市區交通": MUSTARD}
WD = "一二三四五六日"

EXAMPLES = [
    ("台南・小吃古蹟", "12 月中想跟朋友去台南兩天一夜，從台北搭高鐵，預算一人 5000，喜歡小吃跟古蹟，不想太趕。"),
    ("花蓮・火車輕旅行", "下個月想跟朋友去花蓮兩天一夜，從台北搭火車，預算一人 6000，喜歡古蹟跟小吃，不想太趕"),
    ("台南・自駕文青", "想跟女朋友開車去台南玩三天兩夜，預算一人 8000，喜歡咖啡跟文青，想輕鬆一點"),
]

CSS = f"""
@import url('https://fonts.googleapis.com/css2?family=Noto+Serif+TC:wght@500;700;900&family=Noto+Sans+TC:wght@400;500;700&display=swap');
:root {{ --paper:{PAPER}; --ink:{INK}; --muted:{MUTED}; --line:{LINE}; --terra:{TERRA}; --teal:{TEAL}; --card:#FFFDF8; }}
html, body, .stApp, [data-testid="stAppViewContainer"] {{ background: var(--paper) !important; color: var(--ink); }}
body, .stApp, button, input, textarea {{ font-family: 'Noto Sans TC', 'PingFang TC', 'Microsoft JhengHei', system-ui, sans-serif; }}
.serif, h1, h2, h3 {{ font-family: 'Noto Serif TC', 'Songti TC', 'PMingLiU', serif !important; letter-spacing: .01em; }}
header[data-testid="stHeader"], footer, #MainMenu, [data-testid="stToolbar"], [data-testid="stDecoration"] {{ display: none !important; }}
.block-container {{ padding-top: 1.4rem !important; max-width: 1280px; }}
[data-testid="stSidebar"] {{ background: #EFE7D8 !important; border-right: 1px solid var(--line); }}
[data-testid="stSidebar"] .block-container {{ padding-top: 1.2rem !important; }}

/* 品牌 */
.brand {{ display:flex; align-items:center; gap:.6rem; margin-bottom:.2rem; }}
.brand .mark {{ width:34px; height:34px; border-radius:10px; background:var(--terra); color:#fff; display:grid; place-items:center;
  font-family:'Noto Serif TC',serif; font-weight:900; font-size:1.15rem; transform:rotate(-4deg); box-shadow:2px 3px 0 var(--ink); }}
.brand .name {{ font-family:'Noto Serif TC',serif; font-weight:900; font-size:1.5rem; }}
.tagline {{ color:var(--muted); font-size:.9rem; margin:0 0 1rem; }}

/* Hero */
.hero {{ padding:2.2rem 0 1rem; }}
.hero h1 {{ font-size:2.6rem; line-height:1.25; margin:0 0 .6rem; font-weight:900; }}
.hero h1 em {{ font-style:normal; color:var(--terra); background:linear-gradient(transparent 62%, rgba(194,81,47,.18) 62%); }}
.hero p {{ color:#5d574c; font-size:1.05rem; max-width:40rem; margin:0 0 1.2rem; }}
.agents-row {{ display:flex; flex-wrap:wrap; gap:.5rem; margin:.4rem 0 1.4rem; }}
.hint {{ color:var(--muted); font-size:.85rem; margin:.2rem 0 .6rem; letter-spacing:.08em; }}

/* Agent 流程列 */
.flow {{ display:flex; align-items:center; flex-wrap:wrap; gap:.35rem; margin:.2rem 0 .6rem; }}
.chip {{ display:inline-flex; align-items:center; gap:.4rem; padding:.28rem .7rem; border-radius:999px; font-size:.82rem; font-weight:500;
  background:var(--card); border:1px solid var(--line); color:var(--ink); }}
.chip .d {{ width:8px; height:8px; border-radius:50%; background:var(--c, var(--muted)); }}
.chip.off {{ opacity:.45; }}
.chip b {{ font-weight:700; color:var(--c, var(--ink)); }}
.arrow {{ color:var(--muted); font-size:.8rem; }}
.rounds {{ display:flex; flex-wrap:wrap; align-items:center; gap:.4rem; margin:.1rem 0 1rem; font-size:.82rem; }}
.rounds .lab {{ color:var(--muted); margin-right:.2rem; }}
.rd {{ padding:.22rem .65rem; border-radius:8px; border:1px solid; font-weight:500; }}
.rd.no {{ background:#FBEBE5; border-color:#EBC3B5; color:#9B3A1F; }}
.rd.ok {{ background:#E4F0EC; border-color:#B5D5CB; color:#1F5C5A; }}

/* 摘要票卡 */
.ticket {{ background:var(--card); border:1px solid var(--line); border-radius:18px; padding:1.1rem 1.3rem; margin-bottom:1rem;
  display:grid; grid-template-columns: 1fr auto; gap:1rem; position:relative; box-shadow:0 2px 0 rgba(35,33,29,.05); }}
.ticket::after {{ content:""; position:absolute; right:150px; top:12px; bottom:12px; border-left:2px dashed var(--line); }}
.ticket h2 {{ margin:0 0 .25rem; font-size:1.55rem; font-weight:900; }}
.ticket .meta {{ color:var(--muted); font-size:.88rem; display:flex; flex-wrap:wrap; gap:.3rem 0; margin-bottom:.6rem; }}
.ticket .meta span + span::before {{ content:'・'; margin:0 .5rem; color:var(--line); }}
.ticket .sum {{ font-size:.95rem; line-height:1.7; color:#3d3a33; }}
.ticket .price {{ text-align:right; min-width:130px; padding-left:1rem; align-self:center; }}
.price .n {{ font-family:'Noto Serif TC',serif; font-size:2rem; font-weight:900; line-height:1.15; }}
.price .u {{ font-size:.8rem; color:var(--muted); }}
.badge {{ display:inline-block; margin-top:.4rem; padding:.15rem .6rem; border-radius:999px; font-size:.78rem; font-weight:700; }}
.badge.ok {{ background:#E4F0EC; color:var(--teal); }}
.badge.warn {{ background:#FBEBE5; color:#9B3A1F; }}
.assume {{ font-size:.82rem; color:var(--muted); margin:-.4rem 0 1rem; padding-left:.2rem; }}

/* 每日標題 */
.dayhead {{ display:flex; align-items:center; gap:.8rem; margin:1.4rem 0 .5rem; }}
.dayhead .no {{ font-family:'Noto Serif TC',serif; font-weight:900; font-size:1.05rem; color:#fff; background:var(--c); padding:.2rem .8rem;
  border-radius:8px 8px 8px 0; }}
.dayhead .dt {{ font-weight:700; }}
.wx {{ margin-left:auto; font-size:.82rem; padding:.2rem .7rem; border-radius:999px; background:var(--card); border:1px solid var(--line); }}
.wx.rain {{ background:#E7EFF5; border-color:#C2D5E2; color:#2A5A7C; }}

/* 時間軸 */
.stop {{ display:grid; grid-template-columns:86px 20px 1fr; column-gap:10px; }}
.stop .t {{ text-align:right; font-family:ui-monospace,'SF Mono',Menlo,monospace; font-size:.82rem; color:var(--muted); padding-top:.95rem; line-height:1.25; }}
.stop .t b {{ color:var(--ink); font-weight:600; display:block; }}
.stop .rail {{ position:relative; }}
.stop .rail::before {{ content:""; position:absolute; left:8px; top:0; bottom:0; border-left:2px solid var(--line); }}
.stop .dot {{ position:absolute; left:2px; top:1.05rem; width:14px; height:14px; border-radius:50%; background:var(--c); border:3px solid var(--paper); box-shadow:0 0 0 2px var(--c); }}
.stop .card {{ background:var(--card); border:1px solid var(--line); border-radius:14px; padding:.65rem .9rem; margin:.4rem 0; box-shadow:0 1px 0 rgba(35,33,29,.04); }}
.stop .card .top {{ display:flex; align-items:center; gap:.5rem; flex-wrap:wrap; }}
.stop .card .nm {{ font-weight:700; font-size:1rem; }}
.pill {{ font-size:.72rem; font-weight:700; padding:.1rem .5rem; border-radius:6px; color:#fff; background:var(--c); }}
.tag {{ font-size:.74rem; padding:.08rem .5rem; border-radius:6px; background:#F1EADD; color:#6a6355; }}
.tag.cost {{ background:#FFF1D6; color:#8a5a00; font-weight:600; }}
.tag.cost.free {{ background:#E4F0EC; color:#1F5C5A; }}
.warnbox {{ background:#FBEBE5; border:1px solid #EBC3B5; color:#7d2f17; border-radius:14px; padding:.7rem 1rem; margin:0 0 1rem; font-size:.88rem; line-height:1.7; }}
.warnbox b {{ display:block; margin-bottom:.15rem; }}
.tag.unk {{ background:#F4E4E4; color:#9B3A1F; font-weight:600; }}
.note {{ margin:.7rem 0 0; font-size:.8rem; color:var(--muted); line-height:1.6; }}
.stop .card .nt {{ color:#6a6355; font-size:.85rem; margin-top:.25rem; line-height:1.55; }}
.stop details.card > summary {{ list-style:none; cursor:pointer; position:relative; padding-right:1.4rem; }}
.stop details.card > summary::-webkit-details-marker {{ display:none; }}
.stop details.card > summary::after {{ content:"›"; position:absolute; right:0; top:50%; transform:translateY(-50%) rotate(90deg); color:var(--muted); font-size:1.2rem; transition:transform .15s; }}
.stop details.card[open] > summary::after {{ transform:translateY(-50%) rotate(-90deg); }}
.stop details.card:hover {{ border-color:var(--c); }}
.stop .more {{ margin-top:.55rem; padding-top:.55rem; border-top:1px dashed var(--line); font-size:.86rem; line-height:1.7; color:#4a4538; }}
.stop .more .row {{ display:grid; grid-template-columns:4.2rem 1fr; gap:.5rem; }}
.stop .more .row span:first-child {{ color:var(--muted); }}
.stop .more a {{ color:var(--c); font-weight:600; text-decoration:none; }}
.stop.mv .rail::before {{ border-left-style:dashed; }}
.stop.mv .mvtxt {{ font-size:.78rem; color:var(--muted); padding:.15rem 0; }}
.stop.end .rail::before {{ bottom:auto; height:1.2rem; }}

/* 預算 */
.panel {{ background:var(--card); border:1px solid var(--line); border-radius:16px; padding:1rem 1.1rem; margin-bottom:1rem; }}
.panel h3 {{ margin:0 0 .7rem; font-size:1.05rem; font-weight:700; }}
.bar {{ position:relative; display:flex; height:16px; border-radius:8px; overflow:hidden; background:#EFE7D8; }}
.bar i {{ display:block; height:100%; }}
.bmark {{ position:relative; height:0; }}
.bmark span {{ position:absolute; top:-26px; width:2px; height:36px; background:var(--ink); }}
.bmark em {{ position:absolute; top:12px; transform:translateX(-50%); font-style:normal; font-size:.72rem; color:var(--ink); white-space:nowrap; font-weight:600; }}
.legend {{ display:grid; grid-template-columns:1fr auto; gap:.25rem .8rem; margin-top:1.8rem; font-size:.88rem; }}
.legend .k {{ display:flex; align-items:center; gap:.5rem; }}
.legend .k i {{ width:10px; height:10px; border-radius:3px; display:inline-block; background:var(--c); }}
.legend .v {{ font-variant-numeric:tabular-nums; text-align:right; }}
.tip {{ margin:.5rem 0 0; padding:.5rem .7rem; border-radius:10px; background:#FFF1D6; color:#6b4600; font-size:.84rem; }}
.rainitem {{ padding:.45rem 0; border-top:1px dashed var(--line); font-size:.9rem; }}
.rainitem:first-of-type {{ border-top:none; }}
.rainitem small {{ display:block; color:var(--muted); }}

/* 紀錄 */
.log {{ font-size:.84rem; padding:.32rem 0; border-top:1px dashed var(--line); display:grid; grid-template-columns:48px 112px 1fr; gap:.5rem; align-items:baseline; }}
.log:first-child {{ border-top:none; }}
.log .ts {{ color:var(--muted); font-family:ui-monospace,Menlo,monospace; font-size:.75rem; }}
.log .ag {{ font-weight:700; color:var(--c); }}
.log .ms.tool {{ font-family:ui-monospace,Menlo,monospace; font-size:.78rem; background:#F1EADD; border-radius:6px; padding:.05rem .4rem; display:inline-block; }}
.src {{ font-size:.78rem; display:flex; flex-direction:column; gap:.35rem; }}
.src .r {{ display:flex; justify-content:space-between; align-items:center; }}
.src .live {{ color:var(--teal); font-weight:700; }}
.src .mock {{ color:#9B3A1F; font-weight:700; }}

/* 對話 */
.bubble {{ max-width:46rem; padding:.55rem .9rem; border-radius:14px; margin:.25rem 0; font-size:.93rem; line-height:1.6; }}
.bubble.u {{ background:var(--ink); color:#fff; margin-left:auto; border-bottom-right-radius:4px; }}
.bubble.a {{ background:var(--card); border:1px solid var(--line); border-bottom-left-radius:4px; }}

/* 表單面板 */
[data-testid="stVerticalBlockBorderWrapper"] {{ background:var(--card); border:1px solid var(--line) !important; border-radius:18px !important; }}
.formtitle {{ font-family:'Noto Serif TC',serif; font-weight:900; font-size:1.2rem; margin:.1rem 0 .2rem; }}
.formsub {{ color:var(--muted); font-size:.84rem; margin-bottom:.4rem; }}
.stDateInput, .stSelectbox, .stNumberInput, .stTextInput, .stMultiSelect {{ margin-bottom:-.35rem; }}
.stButton > button[kind="primary"], .stFormSubmitButton > button {{ background:var(--terra); border-color:var(--terra); color:#fff; font-weight:700; text-align:center; }}
.stButton > button[kind="primary"]:hover {{ background:#a8432a; border-color:#a8432a; color:#fff; }}

/* Streamlit 元件覆寫 */
.stButton > button {{ border-radius:12px; border:1px solid var(--line); background:var(--card); color:var(--ink); font-weight:500; text-align:left;
  padding:.6rem .9rem; transition: transform .12s ease, box-shadow .12s ease, border-color .12s; }}
.stButton > button:hover {{ border-color:var(--terra); color:var(--terra); transform:translateY(-1px); box-shadow:0 3px 0 rgba(194,81,47,.18); }}
[data-testid="stChatInput"] {{ border-radius:16px; border:1px solid var(--line); background:var(--card); }}
[data-testid="stBottom"] > div {{ background: var(--paper) !important; }}
[data-testid="stTabs"] button[role="tab"] {{ font-weight:700; font-size:.98rem; }}
[data-testid="stTabs"] button[aria-selected="true"] {{ color:var(--terra); }}
div[data-testid="stTabs"] [data-baseweb="tab-highlight"] {{ background-color:var(--terra) !important; }}
iframe[title="streamlit_folium.st_folium"] {{ border-radius:16px; border:1px solid var(--line); }}
@media (max-width: 760px) {{
  .hero h1 {{ font-size:1.9rem; }} .ticket {{ grid-template-columns:1fr; }} .ticket::after {{ display:none; }} .ticket .price {{ text-align:left; padding:0; }}
  .stop {{ grid-template-columns:62px 18px 1fr; }} .log {{ grid-template-columns:40px 1fr; }} .log .ag {{ grid-column:2; }}
}}
"""


def css_tag() -> str:
    return f"<style>{CSS}</style>"


# ----------------------------------------------------------------------------- 元件
def chip(label: str, color: str, extra: str = "", off: bool = False) -> str:
    return f'<span class="chip{" off" if off else ""}" style="--c:{color}"><span class="d"></span><b>{esc(label)}</b>{esc(extra)}</span>'


def agent_row() -> str:
    return '<div class="agents-row">' + "".join(chip(label, c) for _, label, c in AGENTS) + "</div>"


def hero() -> str:
    return ('<div class="hero"><h1>一句話，<em>六位 Agent</em><br>幫你排好這趟旅行</h1>'
            '<p>天氣、景點、路線、預算各有專職 Agent，透過工具取得真實資料；最後由審核 Agent 把關，不合理就退回重排。</p></div>'
            + agent_row())


def pipeline_strip(state: TripState) -> str:
    counts: dict[str, int] = {}
    for e in state.trace:
        counts[e["agent"]] = counts.get(e["agent"], 0) + 1
    parts = []
    for i, (key, label, color) in enumerate(AGENTS):
        n = counts.get(key, 0)
        extra = f" ×{len(state.history)}" if key == "審核 Agent" and state.history else ""
        parts.append(chip(label, color, extra, off=n == 0))
        if i < len(AGENTS) - 1:
            parts.append('<span class="arrow">›</span>')
    html = '<div class="flow">' + "".join(parts) + "</div>"
    if state.history:
        rd = []
        for h in state.history:
            reason = ""
            if not h["passed"]:
                reason = "：" + esc(h["issues"][0][:22] + ("…" if len(h["issues"][0]) > 22 else ""))
                if len(h["issues"]) > 1:
                    reason += f" 等 {len(h['issues'])} 項"
            rd.append(f'<span class="rd {"ok" if h["passed"] else "no"}">第 {h["round"]} 輪 {"通過 ✓" if h["passed"] else "退回 ✗"}{reason}</span>')
        html += '<div class="rounds"><span class="lab">審核迴圈</span>' + '<span class="arrow">→</span>'.join(rd) + "</div>"
    return html


def _fmt_date(d: str) -> str:
    dt = date.fromisoformat(d)
    return f"{dt.month}/{dt.day}（週{WD[dt.weekday()]}）"


def ticket(state: TripState) -> str:
    req, b = state.req, state.budget
    dates = f"{_fmt_date(state.itinerary['days'][0]['date'])}" + (f" – {_fmt_date(state.itinerary['days'][-1]['date'])}" if req.days > 1 else "")
    ok = b["within_budget"]
    badge = f'<span class="badge ok">符合預算・剩 {b["budget_pp"] - b["total_pp"]}</span>' if ok else f'<span class="badge warn">超支 {b["over_by"]}</span>'
    meta = "".join(f"<span>{esc(x)}</span>" for x in [dates, f"{req.days} 天", f"{req.people} 人", f"預算 每人 {req.budget_pp:,}" if req.budget_pp else ""] + (["交通：" + LABEL[req.transport] + (f"（{req.origin}出發）" if req.origin else "")] if req.transport else [])
                   + ([ "偏好：" + "、".join(req.interests)] if req.interests else []) + ([ "避開：" + "、".join(req.avoid)] if req.avoid else []) if x)
    html = (f'<div class="ticket"><div><h2>{esc(req.city)}・{req.days} 天</h2><div class="meta">{meta}</div>'
            f'<div class="sum">{esc(state.summary)}</div></div>'
            f'<div class="price"><div class="n">{b["total_pp"]:,}</div><div class="u">每人預估（元）</div>{badge}</div></div>')
    if req.assumptions:
        html += '<div class="assume">假設：' + "；".join(esc(a) for a in req.assumptions) + "</div>"
    return html


def warning_panel(state: TripState) -> str:
    """審核最終沒通過時，把還沒解決的問題直接列在行程上方，不要只藏在審核紀錄裡。"""
    if state.review.get("passed"):
        return ""
    items = "".join(f"<div>・{esc(i['msg'])}</div>" for i in state.review.get("issues", []))
    return f'<div class="warnbox"><b>這份行程還有未解決的問題</b>{items}</div>'


def day_header(day: dict, idx: int) -> str:
    w = day["weather"]
    rain = w["rainy"]
    icon = "雨" if rain else ("多雲" if w["pop"] >= 30 else "晴")
    tr = f'{w["tmin"]}–{w["tmax"]}°C ・ ' if w.get("tmin") is not None else ""
    return (f'<div class="dayhead" style="--c:{DAY_COLORS[idx % 4]}"><span class="no">DAY {day["day"]}</span>'
            f'<span class="dt serif">{_fmt_date(day["date"])}</span>'
            f'<span class="wx{" rain" if rain else ""}">{esc(w["condition"])}・{tr}降雨 {w["pop"]}%{"・雨天優先室內" if rain else ""}</span></div>')


def _cost_tag(s: dict) -> str:
    """價格標籤：只顯示價格；查不到票價的景點明說「票價未知」，不假裝是 0。（來源仍記在資料的 cost_src 欄位）"""
    src = s.get("cost_src") or ""
    if s["kind"] == "place" and s.get("cost") is None:
        return '<span class="tag unk">票價未知</span>'
    if not s.get("cost"):
        return '<span class="tag cost free">免費</span>' if s["kind"] == "place" and src else ""
    return f'<span class="tag cost">${s["cost"]}/人</span>'


def _details(s: dict, prev: dict | bool, day: dict) -> str:
    """點開行程卡片後的細節：簡介、營業時間、停留、費用、評分、與上一站的移動、地圖連結。沒有資料的欄位不顯示。"""
    rows: list[tuple[str, str]] = []
    if s.get("note"):
        rows.append(("簡介", esc(s["note"])))
    if s["kind"] in ("place", "food"):
        if s.get("hours"):
            o, c = s["hours"]
            rows.append(("今日營業", f"{hm(o)}–{hm(c)}（{day['date']}）"))
        elif "hours" in s:
            rows.append(("今日營業", "今天公休（以官方公告為準）"))
        if s.get("stay"):
            rows.append(("停留", f"約 {s['stay']} 分鐘（{hm(s['start'])}–{hm(s['end'])}）"))
        if s["kind"] == "food":
            rows.append(("餐費", f"約 {s['cost']:,} 元/人" if s.get("cost") else "未提供"))
        elif s.get("cost") is None:
            rows.append(("門票", "查不到票價，未計入預算"))
        else:
            rows.append(("門票", f"{s['cost']:,} 元/人" if s["cost"] else "免費"))
        rows.append(("環境", "室內" if s.get("indoor") else "戶外（下雨天不建議）"))
    if s["kind"] == "hotel" and s.get("price_room"):
        rows.append(("房價", f"約 {s['price_room']:,} 元/間・晚（雙人房，估算）"))
    if s.get("rating"):
        rows.append(("評分", f"★ {s['rating']}"))
    if s.get("tags"):
        rows.append(("標籤", esc("、".join(s["tags"]))))
    tr = s.get("travel") or {}
    if prev and tr.get("minutes"):
        rows.append(("從上一站", f"{esc(prev['name'])} → {'步行' if tr.get('mode') == 'walk' else '車程'} {tr['minutes']} 分" + (f"・{tr['km']} km" if tr.get("km") else "")))
    if s.get("deadline"):
        rows.append(("最晚時間", f"{hm(s['deadline'])} 前需到達"))
    if not rows:
        return ""
    if s.get("lat") and s["kind"] in ("place", "food", "hotel"):
        name = s["name"].removeprefix("入住 ").split("（約")[0]
        q = urllib.parse.quote(f"{name} {day.get('city', '')}".strip(), safe="")
        rows.append(("地圖", f'<a href="https://www.google.com/maps/search/?api=1&amp;query={q}" target="_blank" rel="noopener">在 Google 地圖開啟 ↗</a>'))
    return "".join(f'<div class="row"><span>{k}</span><span>{v}</span></div>' for k, v in rows)


def timeline(day: dict) -> str:
    out = []
    stops = day["stops"]
    for i, s in enumerate(stops):
        label, color = KIND[s["kind"]]
        t = f'<b>{hm(s["start"])}</b>' + (f'{hm(s["end"])}' if s["kind"] in ("place", "food") else "")
        tr = s.get("travel", {})
        if i > 0 and tr.get("minutes"):
            walk = tr.get("mode") == "walk"
            txt = f'{"步行" if walk else "車程"}{"＋轉乘" if s["kind"] == "station" else ""} {tr["minutes"]} 分・{tr["km"]} km' if tr.get("km") else f'{tr["minutes"]} 分'
            out.append(f'<div class="stop mv"><div class="t"></div><div class="rail"></div><div class="mvtxt">{"🚶" if walk else "🚗"} {esc(txt)}</div></div>')
        tags = ""
        if s["kind"] in ("place", "food"):
            if s.get("meal"):
                tags += f'<span class="tag">{esc(s["meal"])}</span>'
            tags += f'<span class="tag">{"室內" if s.get("indoor") else "戶外"}</span>'
            tags += _cost_tag(s)
        end = " end" if i == len(stops) - 1 else ""
        top = f'<div class="top"><span class="pill">{label}</span><span class="nm">{esc(s["name"])}</span>{tags}</div>'
        more = _details(s, i > 0 and stops[i - 1], day)
        card = (f'<details class="card"><summary>{top}</summary><div class="more">{more}</div></details>' if more
                else f'<div class="card">{top}</div>')
        out.append(f'<div class="stop{end}" style="--c:{color}"><div class="t">{t}</div><div class="rail"><span class="dot"></span></div>{card}</div>')
    return "".join(out)


def budget_card(state: TripState) -> str:
    b = state.budget
    total, budget = b["total_pp"], b["budget_pp"] or b["total_pp"]
    scale = max(total, budget) * 1.08
    segs = "".join(f'<i style="width:{v / scale * 100:.2f}%;background:{CAT_COLORS.get(k, MUTED)}" title="{esc(k)}"></i>' for k, v in b["by_category"].items())
    mark = f'<div class="bmark"><span style="left:{budget / scale * 100:.2f}%"></span><em style="left:{budget / scale * 100:.2f}%">預算 {budget:,}</em></div>'
    legend = "".join(f'<span class="k" style="--c:{CAT_COLORS.get(k, MUTED)}"><i></i>{esc(k)}</span><span class="v">{v:,}</span>' for k, v in b["by_category"].items())
    legend += f'<span class="k"><b>合計（每人）</b></span><span class="v"><b>{total:,}</b></span>'
    tips = "".join(f'<div class="tip">💡 {esc(s)}</div>' for s in b.get("suggestions", []))
    notes = "".join(f"<div>・{esc(n)}</div>" for n in b.get("notes", []))
    notes = f'<div class="note">{notes}</div>' if notes else ""
    return f'<div class="panel"><h3 class="serif">預算</h3><div class="bar">{segs}</div>{mark}<div class="legend">{legend}</div>{notes}{tips}</div>'


def rain_card(state: TripState) -> str:
    if not state.rain_plan:
        return ""
    items = "".join(f'<div class="rainitem"><b>{esc(p["name"])}</b><small>{esc(p["desc"])}</small></div>' for p in state.rain_plan)
    return f'<div class="panel"><h3 class="serif">雨天備案</h3>{items}</div>'


def trace_html(state: TripState) -> str:
    colors = {k: c for k, _, c in AGENTS}
    rows = []
    for e in state.trace:
        tool = e["msg"].startswith("🔧")
        rows.append(f'<div class="log" style="--c:{colors.get(e["agent"], MUTED)}"><span class="ts">{e["t"]:.1f}s</span>'
                    f'<span class="ag">{esc(e["agent"])}</span><span class="ms{" tool" if tool else ""}">{esc(e["msg"])}</span></div>')
    return '<div class="panel">' + "".join(rows) + "</div>"


def sources_html(llm_provider: str | None, llm_model: str, google: bool, cwa: bool) -> str:
    def row(k: str, live: bool, text: str) -> str:
        return f'<div class="r"><span>{k}</span><span class="{"live" if live else "mock"}">{esc(text)}</span></div>'
    return ('<div class="src">' + row("LLM", bool(llm_provider), f"{llm_provider}・{llm_model}" if llm_provider else "規則式（離線）")
            + row("地點 / 路線", google, "Google Maps" if google else "內建示範（台南）")
            + row("天氣", cwa, "中央氣象署" if cwa else "模擬資料") + "</div>")


def bubble(role: str, text: str) -> str:
    return f'<div class="bubble {"u" if role == "user" else "a"}">{esc(text)}</div>'


# ----------------------------------------------------------------------------- 完整頁面（可分享 HTML）
def share_page(state: TripState) -> str:
    days = "".join(day_header(d, i) + timeline(d) for i, d in enumerate(state.itinerary["days"]))
    return (f'<!doctype html><html lang="zh-Hant"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>TripMind・{esc(state.req.city)} {state.req.days} 天</title>{css_tag()}'
            f'<style>body{{max-width:860px;margin:0 auto;padding:1.5rem 1rem 3rem}}</style></head><body>'
            f'<div class="brand"><span class="mark">T</span><span class="name">TripMind</span></div>'
            f'<p class="tagline">多代理人旅遊規劃助手產生的行程單</p>'
            f'{ticket(state)}{days}{budget_card(state)}{rain_card(state)}</body></html>')
