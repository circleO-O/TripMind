"""TripMind 前端（Streamlit）。啟動：streamlit run app.py
設計系統在 tripmind/ui.py（「旅行手帳」風格）；主題色在 .streamlit/config.toml。
網址加 ?demo=1 會自動載入範例行程，方便展示。"""
from datetime import date, timedelta

import streamlit as st

from tripmind import config, ui
from tripmind.agents.planner import interpret_preferences
from tripmind.state import Requirements
from tripmind.transport import LABEL, NEEDS_ORIGIN
from tripmind.pdf import all_pdfs
from tripmind.export import to_html, to_markdown
from tripmind.llm import LLM
from tripmind.pipeline import plan_trip, revise_trip

try:
    import folium
    from streamlit_folium import st_folium
except ImportError:  # 沒裝地圖套件時退回 st.map
    folium = None

st.set_page_config(page_title="TripMind・多代理人旅遊規劃", page_icon="🧭", layout="wide", initial_sidebar_state="auto")
st.markdown(ui.css_tag(), unsafe_allow_html=True)
llm = LLM()

ss = st.session_state
ss.setdefault("state", None)
ss.setdefault("chat", [])


MAX_DAYS = 10


def trip_form(prefix: str) -> Requirements | None:
    """條件表單。回傳通過檢查的 Requirements（按下「開始規劃」那一次），其餘時候回 None。"""
    d, today = ss.get("form", {}), date.today()
    st.markdown('<div class="formtitle">規劃你的旅行</div><div class="formsub">填好條件，六位 Agent 直接開始排</div>', unsafe_allow_html=True)
    city = st.text_input("目的地", d.get("city", "台南"), key=f"{prefix}city", placeholder="例如：台南、花蓮、台中")
    rng = st.date_input("旅遊日期（起訖）", d.get("range", (today + timedelta(days=7), today + timedelta(days=8))),
                        min_value=today, max_value=today + timedelta(days=365), format="YYYY/MM/DD", key=f"{prefix}range")
    people = st.number_input("人數", 1, 20, d.get("people", 2), key=f"{prefix}people")
    budget = st.slider("每人預算（元）", 1000, 30000, min(max(d.get("budget", 5000), 1000), 30000), step=500, key=f"{prefix}budget")
    st.caption(f"{people} 人合計約 {budget * people:,} 元（含交通、住宿、餐飲、門票）")
    keys = list(LABEL)
    t = st.selectbox("怎麼去", keys, index=keys.index(d.get("transport", "hsr")), format_func=LABEL.get, key=f"{prefix}transport")
    origin = ""
    if t in NEEDS_ORIGIN:
        origin = st.text_input("出發城市", d.get("origin", ""), key=f"{prefix}origin", placeholder="例如：台北")
    if isinstance(rng, (tuple, list)) and len(rng) == 2 and (rng[1] - rng[0]).days + 1 > 3 and not config.key("GOOGLE_MAPS_API_KEY"):
        st.caption("⚠ 目前是離線示範資料（只有台南約 20 個地點），超過 3 天會排不滿；設定 Google key 可排更長。")
    prefs = st.text_area("偏好", d.get("prefs", ""), key=f"{prefix}prefs", height=80,
                         placeholder="直接說就好，例如：喜歡海鮮和老街，想看夕陽，不吃辣")
    if not st.button("開始規劃", type="primary", use_container_width=True, key=f"{prefix}go"):
        return None

    errors = []
    if not city.strip():
        errors.append("請填目的地")
    if not (isinstance(rng, (tuple, list)) and len(rng) == 2):
        errors.append("日期請選起訖兩天（單日行程就選同一天兩次）")
    elif (rng[1] - rng[0]).days + 1 > MAX_DAYS:
        errors.append(f"最多支援 {MAX_DAYS} 天")
    if t in NEEDS_ORIGIN and not origin.strip():
        errors.append(f"搭{LABEL[t]}請填出發城市")
    if errors:
        for e in errors:
            st.error(e)
        return None
    ss.form = {"city": city.strip(), "range": tuple(rng), "people": int(people), "budget": int(budget), "transport": t,
               "origin": origin.strip(), "prefs": prefs.strip()}
    interests, avoid = interpret_preferences(prefs, llm)
    return Requirements(city=city.strip().replace("臺", "台"), origin=origin.strip().replace("臺", "台"), transport=t,
                        start_date=rng[0].isoformat(), days=(rng[1] - rng[0]).days + 1, people=int(people),
                        budget_pp=int(budget), interests=interests, avoid=avoid, pace="normal")


@st.cache_data(show_spinner=False, max_entries=4)
def _pdfs_cached(sig: str, _state) -> dict:
    return all_pdfs(_state)


def make_pdfs(state) -> dict:
    """行程內容沒變就不重畫 PDF（Streamlit 每次互動都會重跑整個頁面）。"""
    return _pdfs_cached(repr((state.itinerary, state.budget)), state)


def submit_form(req: Requirements) -> None:
    summary = (f"{req.city}｜{req.start_date}起 {req.days} 天｜{req.people} 人｜每人 {req.budget_pp} 元｜{LABEL[req.transport]}"
               + (f"（{req.origin}出發）" if req.origin else "") + (f"｜偏好：{'、'.join(req.interests)}" if req.interests else "") + (f"｜避開：{'、'.join(req.avoid)}" if req.avoid else ""))
    ss.chat = [("user", summary)]
    with st.spinner("六位 Agent 正在分工查資料、排行程、審核…"):
        ss.state = plan_trip(summary, llm, req=req)
    state = ss.state
    ss.chat.append(("assistant", "；".join(state.questions) if state.questions
                    else "排好了！可以直接說「第二天下午想換成咖啡廳」來調整，或在左側調整條件重排。"))


def submit(text: str) -> None:
    ss.chat.append(("user", text))
    state = ss.state
    with st.spinner("六位 Agent 正在分工查資料、排行程、審核…"):
        if state is None or state.questions:
            state = plan_trip(text if state is None else f"{state.raw}，{text}", llm)
            ss.state = state
            reply = "；".join(state.questions) if state.questions else "排好了！可以直接說「第二天下午想換成咖啡廳」來調整。"
        else:
            reply = revise_trip(state, text, llm, history=ss.chat[:-1])
    ss.chat.append(("assistant", reply))


# ---------------------------------------------------------------- 側欄
with st.sidebar:
    st.markdown('<div class="brand"><span class="mark">T</span><span class="name">TripMind</span></div>'
                '<p class="tagline">多代理人旅遊規劃助手</p>', unsafe_allow_html=True)
    st.markdown('<div class="hint">資料來源</div>' + ui.sources_html(llm.provider, llm.model, bool(config.key("GOOGLE_MAPS_API_KEY")),
                                                                       bool(config.key("CWA_API_KEY"))), unsafe_allow_html=True)
    st.markdown('<div class="hint" style="margin-top:1.2rem">快速開始</div>', unsafe_allow_html=True)
    for i, (label, text) in enumerate(ui.EXAMPLES):
        if st.button(label, key=f"ex{i}", use_container_width=True):
            ss.state, ss.chat = None, []
            ss.pending = text
    if st.button("↺ 重新開始", key="reset", use_container_width=True):
        ss.state, ss.chat = None, []
        st.rerun()
    if ss.state is not None:
        with st.expander("✏️ 調整行程條件", expanded=False):
            side_req = trip_form("side_")
        if side_req:
            submit_form(side_req)
            st.rerun()

# ---------------------------------------------------------------- 輸入處理
prompt = st.chat_input("描述你的旅行；排好後可說「第二天下午想換成咖啡廳」") or ss.pop("pending", None)
if prompt is None and ss.state is None and st.query_params.get("demo") and not ss.get("demo_done"):
    ss.demo_done = True
    prompt = ui.EXAMPLES[0][1]
if prompt:
    submit(prompt)

state = ss.state

# ---------------------------------------------------------------- 主畫面
if state is None:
    left, right = st.columns([5, 4], gap="large")
    with left:
        st.markdown(ui.hero(), unsafe_allow_html=True)
        st.markdown('<div class="hint">或直接用一句話描述（也可在下方輸入框打字）</div>', unsafe_allow_html=True)
        for i, (label, text) in enumerate(ui.EXAMPLES):
            if st.button(f"**{label}**　{text[:30]}…", key=f"hero{i}", use_container_width=True):
                ss.pending = text
                st.rerun()
    with right:
        with st.container(border=True):
            main_req = trip_form("main_")
    if main_req:
        submit_form(main_req)
        st.rerun()
    st.stop()

for role, msg in ss.chat[-4:]:
    st.markdown(ui.bubble(role, msg), unsafe_allow_html=True)

if state.questions:
    # 追問已經在上面的對話泡泡顯示過了（submit() 把它當成助理回覆），這裡不要再畫第二次；
    # 只有在對話紀錄沒有這則訊息時（例如重新整理後）才補畫一次。
    if not ss.chat or ss.chat[-1] != ("assistant", "；".join(state.questions)):
        st.markdown(ui.bubble("assistant", "；".join(state.questions)), unsafe_allow_html=True)
    st.stop()

st.markdown(ui.pipeline_strip(state), unsafe_allow_html=True)
st.markdown(ui.ticket(state) + ui.warning_panel(state), unsafe_allow_html=True)

left, right = st.columns([3, 2], gap="large")
days = state.itinerary["days"]

with left:
    tabs = st.tabs([f"Day {d['day']}" for d in days] + ["Agent 紀錄"])
    for i, (tab, d) in enumerate(zip(tabs, days)):
        with tab:
            st.markdown(ui.day_header(d, i) + ui.timeline(d), unsafe_allow_html=True)
    with tabs[-1]:
        st.markdown(ui.trace_html(state), unsafe_allow_html=True)

with right:
    pts = [(s["lat"], s["lon"], s["name"], d["day"], n + 1)
           for d in days for n, s in enumerate([x for x in d["stops"] if x["kind"] in ("place", "food")])]
    if folium and pts:
        m = folium.Map(location=[sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)], zoom_start=13,
                       tiles="OpenStreetMap", control_scale=True)
        for i, d in enumerate(days):
            color = ui.DAY_COLORS[i % 4]
            seq = [s for s in d["stops"] if s["kind"] in ("place", "food")]
            if len(seq) > 1:
                folium.PolyLine([(s["lat"], s["lon"]) for s in seq], color=color, weight=3, opacity=.75, dash_array="6 6").add_to(m)
            for n, s in enumerate(seq, 1):
                html = (f'<div style="background:{color};color:#fff;width:26px;height:26px;border-radius:50% 50% 50% 0;transform:rotate(-45deg);'
                        f'display:grid;place-items:center;box-shadow:1px 2px 0 #23211D;border:2px solid #fff">'
                        f'<span style="transform:rotate(45deg);font:700 12px sans-serif">{n}</span></div>')
                folium.Marker([s["lat"], s["lon"]], tooltip=f"Day {d['day']}・{n}. {s['name']}",
                              icon=folium.DivIcon(html=html, icon_size=(26, 26), icon_anchor=(13, 26))).add_to(m)
        m.fit_bounds([(p[0], p[1]) for p in pts], padding=(30, 30))
        st_folium(m, height=400, use_container_width=True, returned_objects=[])
    elif pts:
        st.map([{"lat": a, "lon": b} for a, b, *_ in pts])
    st.markdown(ui.budget_card(state) + ui.rain_card(state), unsafe_allow_html=True)
    c1, c2 = st.columns(2)
    c1.download_button("⬇ 分享用 HTML", to_html(state), file_name="tripmind_itinerary.html", mime="text/html", use_container_width=True)
    c2.download_button("⬇ Markdown", to_markdown(state), file_name="tripmind_itinerary.md", use_container_width=True)
    pdfs = make_pdfs(state)
    names = list(pdfs)
    st.download_button("⬇ 完整行程 PDF", pdfs[names[0]], file_name=names[0], mime="application/pdf", use_container_width=True, key="pdf_full")
    with st.expander("📄 每天各一份 PDF"):
        for i, n in enumerate(names[1:]):
            st.download_button(f"⬇ Day {i + 1}", pdfs[n], file_name=n, mime="application/pdf", use_container_width=True, key=f"pdf_day{i}")
