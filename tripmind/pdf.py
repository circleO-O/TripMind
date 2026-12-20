"""PDF 匯出（reportlab）：完整行程、每天各一份。

字型：內附 Noto Sans TC（SIL OFL 授權，assets/fonts/）並嵌入 PDF，所以在任何裝置上都能正確顯示繁體中文。
（曾試過 reportlab 內建、不嵌入的 CID 字型，在 macOS 預覽程式會變亂碼，因此不採用。）"""
from __future__ import annotations

from datetime import date
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .state import TripState
from .util import hm

pdfmetrics.registerFont(TTFont("NotoTC", str(Path(__file__).parent / "assets" / "fonts" / "NotoSansTC.ttf")))
F = "NotoTC"
WD = "一二三四五六日"
INK, TERRA, MUTED, LINE = colors.HexColor("#23211D"), colors.HexColor("#C2512F"), colors.HexColor("#7A7366"), colors.HexColor("#D9D0BF")
H1 = ParagraphStyle("h1", fontName=F, fontSize=20, leading=26, textColor=INK, spaceAfter=4)
H2 = ParagraphStyle("h2", fontName=F, fontSize=14, leading=20, textColor=TERRA, spaceBefore=10, spaceAfter=4)
P = ParagraphStyle("p", fontName=F, fontSize=10, leading=15, textColor=INK)
SM = ParagraphStyle("sm", fontName=F, fontSize=8.5, leading=12.5, textColor=MUTED)


def _p(text: str, style=P) -> Paragraph:
    return Paragraph(escape(str(text)), style)


def _day(d: dict) -> list:
    w = d["weather"]
    wd = WD[date.fromisoformat(d["date"]).weekday()]
    out = [_p(f"Day {d['day']}　{d['date']}（週{wd}）", H2),
           _p(f"{w['condition']}・{w['tmin']}–{w['tmax']}°C・降雨 {w['pop']}%", SM), Spacer(1, 3)]
    rows = []
    for s in d["stops"]:
        t = hm(s["start"]) if s["kind"] in ("station", "hotel") else f"{hm(s['start'])}\n{hm(s['end'])}"
        tags = [x for x in (s.get("meal"), "室內" if s.get("indoor") else ("戶外" if s["kind"] in ("place", "food") else "")) if x]
        if s["kind"] in ("place", "food"):
            tags.append("票價未知" if s["kind"] == "place" and s.get("cost") is None else (f"{s['cost']} 元/人" if s.get("cost") else "免費" if s["kind"] == "place" else ""))
        detail = []
        if s.get("note"):
            detail.append(s["note"])
        if s.get("hours"):
            detail.append(f"今日營業 {hm(s['hours'][0])}–{hm(s['hours'][1])}")
        tr = s.get("travel") or {}
        if tr.get("minutes"):
            detail.append(f"{'步行' if tr.get('mode') == 'walk' else '車程'} {tr['minutes']} 分" + (f"・{tr['km']} km" if tr.get("km") else ""))
        cell = [Paragraph(f"<b>{escape(s['name'])}</b>　<font color='#7A7366'>{escape('・'.join(t for t in tags if t))}</font>", P)]
        if detail:
            cell.append(_p("　".join(detail), SM))
        rows.append([_p(t, SM), cell])
    tbl = Table(rows, colWidths=[18 * mm, 152 * mm])
    tbl.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LINEBELOW", (0, 0), (-1, -1), 0.4, LINE),
                             ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
    return out + [tbl]


def _budget(state: TripState) -> list:
    b = state.budget
    rows = [[_p(k), _p(f"{v:,}")] for k, v in b["by_category"].items()]
    rows.append([_p("合計（每人）"), _p(f"{b['total_pp']:,}（預算 {b['budget_pp']:,}）")])
    tbl = Table(rows, colWidths=[60 * mm, 60 * mm], hAlign="LEFT")
    tbl.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), 0.4, LINE), ("ALIGN", (1, 0), (1, -1), "RIGHT")]))
    out = [_p("預算（每人，新台幣）", H2), tbl, Spacer(1, 4)]
    out += [_p("・" + n, SM) for n in b.get("notes", [])] + [_p("建議：" + s, SM) for s in b.get("suggestions", [])]
    return out


def _render(story: list, title: str) -> bytes:
    buf = BytesIO()
    SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=16 * mm,
                      title=title, author="TripMind").build(story)
    return buf.getvalue()


def _head(state: TripState) -> list:
    req = state.req
    return [_p(f"TripMind　{req.city} {req.days} 天", H1), _p(state.summary, SM), Spacer(1, 2)]


def full_pdf(state: TripState) -> bytes:
    story = _head(state)
    for d in state.itinerary["days"]:
        story += _day(d)
    story += _budget(state)
    if state.rain_plan:
        story += [_p("雨天備案（可替換任一戶外景點）", H2)] + [_p(f"・{p['name']}：{p['desc']}", SM) for p in state.rain_plan]
    return _render(story, f"TripMind {state.req.city}行程")


def day_pdf(state: TripState, index: int) -> bytes:
    d = state.itinerary["days"][index]
    return _render(_head(state) + _day(d), f"TripMind {state.req.city} Day {d['day']}")


def all_pdfs(state: TripState) -> dict[str, bytes]:
    """檔名 → PDF 內容：完整行程一份，加上每天各一份。"""
    out = {"tripmind_完整行程.pdf": full_pdf(state)}
    for i, d in enumerate(state.itinerary["days"]):
        out[f"tripmind_Day{d['day']}_{d['date']}.pdf"] = day_pdf(state, i)
    return out
