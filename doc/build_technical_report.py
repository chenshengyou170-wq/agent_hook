#!/usr/bin/env python3
"""Build the A4 Chinese CodexScope technical report.

The report is generated from the current repository. Code listings are read
from src/codexscope by exact line range, and the historical provenance-demo
numbers are recomputed from tests/fixtures/demo_run before the PDF is written. Current
token-observability claims are deliberately separated from that July fixture.
"""

from __future__ import annotations

import json
import hashlib
import math
import os
import textwrap
from collections import Counter
from pathlib import Path
from typing import Any, Callable, Iterable
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.colors import HexColor
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    BaseDocTemplate,
    Flowable,
    Frame,
    Image as RLImage,
    KeepTogether,
    ListFlowable,
    ListItem,
    PageBreak,
    PageTemplate,
    Paragraph,
    Preformatted,
    Spacer,
    Table,
    TableStyle,
)
from reportlab.platypus.tableofcontents import TableOfContents


HERE = Path(__file__).resolve().parent
REPO = HERE.parent
DEMO = REPO / "tests" / "fixtures" / "demo_run"
OUTPUT = HERE / "report.pdf"

PAGE_W, PAGE_H = A4
LEFT = RIGHT = 18 * mm
TOP = 19 * mm
BOTTOM = 17 * mm
CONTENT_W = PAGE_W - LEFT - RIGHT
CONTENT_H = PAGE_H - TOP - BOTTOM

INK = HexColor("#000000")
MUTED = HexColor("#000000")
BLUE = HexColor("#000000")
TEAL = HexColor("#000000")
ORANGE = HexColor("#000000")
RED = HexColor("#000000")
GREEN = HexColor("#000000")
PURPLE = HexColor("#000000")
LINE = HexColor("#999999")
CANVAS = colors.white
LIGHT_BLUE = colors.white
LIGHT_TEAL = colors.white
LIGHT_ORANGE = colors.white
LIGHT_RED = colors.white
LIGHT_GREEN = colors.white
LIGHT_PURPLE = colors.white


def first_existing(*candidates: str) -> str:
    for candidate in candidates:
        if Path(candidate).exists():
            return candidate
    raise FileNotFoundError("Chinese font not found; install fonts-noto-cjk or Droid Sans Fallback")


CJK_FONT = first_existing(
    str(HERE / "assets" / "CodexScopeSans.ttf"),
    "/usr/share/fonts/truetype/arphic/uming.ttc",
    "/usr/share/fonts/truetype/arphic/ukai.ttc",
    "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf",
)
MONO_FONT = first_existing(
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    "/usr/share/fonts/truetype/liberation2/LiberationMono-Regular.ttf",
)
MONO_BOLD_FONT = first_existing(
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
    MONO_FONT,
)

pdfmetrics.registerFont(TTFont("CJK", CJK_FONT, subfontIndex=0))
pdfmetrics.registerFont(TTFont("CJK-Bold", CJK_FONT, subfontIndex=0))
pdfmetrics.registerFontFamily("CJK", normal="CJK", bold="CJK-Bold", italic="CJK", boldItalic="CJK-Bold")
pdfmetrics.registerFont(TTFont("Mono", MONO_FONT))
pdfmetrics.registerFont(TTFont("Mono-Bold", MONO_BOLD_FONT))
pdfmetrics.registerFontFamily("Mono", normal="Mono", bold="Mono-Bold", italic="Mono", boldItalic="Mono-Bold")


BODY = ParagraphStyle(
    "Body",
    fontName="CJK",
    fontSize=9.5,
    leading=15.8,
    textColor=INK,
    alignment=TA_LEFT,
    wordWrap="CJK",
    spaceAfter=6,
)
BODY_SMALL = ParagraphStyle(
    "BodySmall",
    parent=BODY,
    fontSize=8.4,
    leading=13.2,
    textColor=MUTED,
)
LEAD = ParagraphStyle(
    "Lead",
    parent=BODY,
    fontSize=11.2,
    leading=18.5,
    textColor=INK,
)
H1 = ParagraphStyle(
    "Heading1",
    parent=BODY,
    fontName="CJK-Bold",
    fontSize=18,
    leading=24,
    textColor=INK,
    spaceBefore=0,
    spaceAfter=12,
    pageBreakBefore=True,
    keepWithNext=True,
)
H2 = ParagraphStyle(
    "Heading2",
    parent=BODY,
    fontName="CJK-Bold",
    fontSize=13.2,
    leading=19,
    textColor=BLUE,
    spaceBefore=10,
    spaceAfter=7,
    keepWithNext=True,
)
H3 = ParagraphStyle(
    "Heading3",
    parent=BODY,
    fontName="CJK-Bold",
    fontSize=10.8,
    leading=16,
    textColor=TEAL,
    spaceBefore=7,
    spaceAfter=5,
    keepWithNext=True,
)
CAPTION = ParagraphStyle(
    "Caption",
    parent=BODY_SMALL,
    fontSize=7.5,
    leading=10.5,
    alignment=TA_CENTER,
    spaceBefore=3,
    spaceAfter=8,
)
CODE = ParagraphStyle(
    "Code",
    fontName="Mono",
    fontSize=6.25,
    leading=8.1,
    textColor=INK,
    leftIndent=0,
    rightIndent=0,
    spaceAfter=0,
)
TOC_LEVEL_0 = ParagraphStyle(
    "TOC0", parent=BODY, fontName="CJK-Bold", fontSize=10.0, leading=15,
    leftIndent=0, firstLineIndent=0, spaceBefore=0, spaceAfter=1
)
TOC_LEVEL_1 = ParagraphStyle(
    "TOC1", parent=BODY, fontSize=8.5, leading=12.6, leftIndent=14,
    firstLineIndent=0, textColor=MUTED, spaceBefore=0, spaceAfter=0
)


def mono(value: str) -> str:
    return f'<font name="Mono">{escape(value)}</font>'


def para(value: str, style: ParagraphStyle = BODY) -> Paragraph:
    return Paragraph(value, style)


def heading(value: str, level: int = 1) -> Paragraph:
    return Paragraph(value, {1: H1, 2: H2, 3: H3}[level])


def bullet_list(items: Iterable[str], *, level: int = 0) -> ListFlowable:
    return ListFlowable(
        [ListItem(Paragraph(item, BODY), leftIndent=12) for item in items],
        bulletType="bullet",
        start="circle",
        leftIndent=17 + level * 12,
        bulletFontName="CJK",
        bulletFontSize=7,
        bulletColor=BLUE,
        spaceAfter=6,
    )


def callout(title: str, body: str, *, color=BLUE, background=LIGHT_BLUE) -> Table:
    data = [[Paragraph(title, ParagraphStyle("CalloutTitle", parent=BODY, fontName="CJK-Bold", textColor=color, spaceAfter=2)),
             Paragraph(body, ParagraphStyle("CalloutBody", parent=BODY, fontSize=8.8, leading=14.2, spaceAfter=0))]]
    table = Table(data, colWidths=[30 * mm, CONTENT_W - 30 * mm])
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), background),
        ("BOX", (0, 0), (-1, -1), 0.7, color),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 9),
        ("RIGHTPADDING", (0, 0), (-1, -1), 9),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
    ]))
    return table


def data_table(rows: list[list[Any]], widths: list[float], *, header: bool = True, font_size: float = 8.0) -> Table:
    converted: list[list[Any]] = []
    for row_index, row in enumerate(rows):
        converted.append([
            value if isinstance(value, Flowable) else Paragraph(str(value), ParagraphStyle(
                f"Cell-{row_index}", parent=BODY, fontSize=font_size,
                leading=font_size * 1.45,
                fontName="CJK-Bold" if header and row_index == 0 else "CJK",
                textColor=INK,
                spaceAfter=0,
            ))
            for value in row
        ])
    table = Table(converted, colWidths=widths, repeatRows=1 if header else 0, hAlign="LEFT")
    commands = [
        ("GRID", (0, 0), (-1, -1), 0.45, LINE),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]
    if header:
        commands.extend([
            ("BACKGROUND", (0, 0), (-1, 0), colors.white),
            ("LINEBELOW", (0, 0), (-1, 0), 1.0, INK),
        ])
    for row_index in range(1 if header else 0, len(rows)):
        if row_index % 2 == 0:
            commands.append(("BACKGROUND", (0, row_index), (-1, row_index), CANVAS))
    table.setStyle(TableStyle(commands))
    return table


def read_source(relative: str, start: int, end: int) -> str:
    path = REPO / relative
    lines = path.read_text(encoding="utf-8").splitlines()
    if start < 1 or end > len(lines) or start > end:
        raise ValueError(f"invalid source range {relative}:{start}-{end}")
    return "\n".join(lines[start - 1 : end])


def visual_code(code: str, start_line: int, *, max_chars: int = 103) -> str:
    output: list[str] = []
    for offset, raw in enumerate(code.splitlines()):
        line_no = start_line + offset
        if len(raw) <= max_chars:
            output.append(f"{line_no:4d}  {raw}")
            continue
        remaining = raw
        first = True
        base_indent = len(raw) - len(raw.lstrip(" "))
        while remaining:
            limit = max_chars if first else max_chars - base_indent - 4
            if len(remaining) <= limit:
                part = remaining
                remaining = ""
            else:
                cut = remaining.rfind(" ", 0, limit)
                if cut < max(12, base_indent + 4):
                    cut = limit
                part = remaining[:cut]
                remaining = remaining[cut:].lstrip()
            if first:
                output.append(f"{line_no:4d}  {part}")
                first = False
            else:
                output.append(f"      {' ' * base_indent}↳ {part}")
    return "\n".join(output)


def code_block(relative: str, start: int, end: int, title: str) -> list[Flowable]:
    code = visual_code(read_source(relative, start, end), start)
    label = Paragraph(
        f'<b>{escape(title)}</b>　<font name="Mono">{escape(relative)}:{start}–{end}</font>',
        ParagraphStyle("CodeCaption", parent=BODY_SMALL, fontSize=7.8, leading=11, spaceAfter=3),
    )
    pre = Preformatted(code, CODE)
    table = Table([[pre]], colWidths=[CONTENT_W])
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.white),
        ("BOX", (0, 0), (-1, -1), 0.6, LINE),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
    ]))
    return [KeepTogether([label, table]), Spacer(1, 7)]


def literal_code_block(code: str, title: str) -> list[Flowable]:
    label = Paragraph(
        f'<b>{escape(title)}</b>',
        ParagraphStyle("LiteralCodeCaption", parent=BODY_SMALL, fontSize=7.8, leading=11, spaceAfter=3),
    )
    pre = Preformatted(code.strip("\n"), CODE)
    table = Table([[pre]], colWidths=[CONTENT_W])
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.white),
        ("BOX", (0, 0), (-1, -1), 0.6, LINE),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
    ]))
    return [KeepTogether([label, table]), Spacer(1, 7)]


class Diagram(Flowable):
    def __init__(self, height: float, drawer: Callable[[Any, float, float], None]):
        super().__init__()
        self.height = height
        self.drawer = drawer
        self.available_width = CONTENT_W

    def wrap(self, availWidth, availHeight):
        self.available_width = availWidth
        return availWidth, self.height

    def draw(self):
        self.drawer(self.canv, self.available_width, self.height)


def canvas_text(c, x, y, value, *, size=8, color=INK, font="CJK", align="left"):
    c.setFillColor(color)
    c.setFont(font, size)
    if align == "center":
        c.drawCentredString(x, y, value)
    elif align == "right":
        c.drawRightString(x, y, value)
    else:
        c.drawString(x, y, value)


def canvas_box(c, x, y, w, h, *, fill=colors.white, stroke=LINE, radius=6, line_width=0.7):
    c.setFillColor(fill)
    c.setStrokeColor(stroke)
    c.setLineWidth(line_width)
    c.roundRect(x, y, w, h, radius, fill=1, stroke=1)


def canvas_arrow(c, x1, y1, x2, y2, *, color=BLUE, width=1.2):
    c.setStrokeColor(color)
    c.setFillColor(color)
    c.setLineWidth(width)
    c.line(x1, y1, x2, y2)
    angle = math.atan2(y2 - y1, x2 - x1)
    size = 5
    points = []
    for delta in (math.pi * 0.84, -math.pi * 0.84):
        points.append((x2 + size * math.cos(angle + delta), y2 + size * math.sin(angle + delta)))
    path = c.beginPath()
    path.moveTo(x2, y2)
    path.lineTo(*points[0])
    path.lineTo(*points[1])
    path.close()
    c.drawPath(path, fill=1, stroke=0)


def caption(value: str) -> Paragraph:
    return Paragraph(value, CAPTION)


def pipeline_diagram(c, w, h):
    sources = [("app-server", BLUE), ("lifecycle hooks", TEAL), ("workspace bytes", ORANGE)]
    sy = [h - 35, h - 72, h - 109]
    for (label, color), y in zip(sources, sy):
        canvas_box(c, 8, y, 92, 26, fill=colors.white, stroke=color)
        canvas_text(c, 54, y + 9, label, size=7.5, color=color, font="Mono-Bold", align="center")
        canvas_arrow(c, 100, y + 13, 135, h / 2, color=color, width=0.9)
    stages = [
        ("归一化", "lifecycle reducer", PURPLE, LIGHT_PURPLE),
        ("版本化", "Git + hash scan", ORANGE, LIGHT_ORANGE),
        ("函数映射", "diff + AST", TEAL, LIGHT_TEAL),
        ("输出", "graph + report", GREEN, LIGHT_GREEN),
    ]
    start = 140
    gap = 8
    bw = (w - start - 12 - gap * 3) / 4
    for index, (label, detail, color, fill) in enumerate(stages):
        x = start + index * (bw + gap)
        canvas_box(c, x, h / 2 - 25, bw, 50, fill=fill, stroke=color)
        canvas_text(c, x + bw / 2, h / 2 + 5, label, size=8.5, color=color, font="CJK-Bold", align="center")
        canvas_text(c, x + bw / 2, h / 2 - 11, detail, size=6.6, color=MUTED, font="Mono", align="center")
        if index < len(stages) - 1:
            canvas_arrow(c, x + bw, h / 2, x + bw + gap - 1, h / 2, color=BLUE, width=0.9)
    canvas_text(c, w / 2, 7, "时间顺序提供关联线索；关系是否为因果由证据类型单独标注。", size=7.2, color=MUTED, align="center")


def concurrency_diagram(c, w, h):
    y_top = h - 35
    y_bottom = 34
    canvas_text(c, 10, y_top + 12, "协议快路径", size=8, color=BLUE, font="CJK-Bold")
    canvas_text(c, 10, y_bottom + 12, "语义慢路径", size=8, color=TEAL, font="CJK-Bold")
    top = [(90, "stdout reader"), (205, "route response"), (325, "pending future")]
    bottom = [(90, "bounded FIFO"), (220, "callback worker"), (360, "hash snapshot")]
    for x, label in top:
        canvas_box(c, x, y_top, 92, 30, fill=LIGHT_BLUE, stroke=BLUE)
        canvas_text(c, x + 46, y_top + 11, label, size=6.8, color=BLUE, font="Mono-Bold", align="center")
    for x, label in bottom:
        canvas_box(c, x, y_bottom, 102, 30, fill=LIGHT_TEAL, stroke=TEAL)
        canvas_text(c, x + 51, y_bottom + 11, label, size=6.8, color=TEAL, font="Mono-Bold", align="center")
    for a, b in zip(top, top[1:]):
        canvas_arrow(c, a[0] + 92, y_top + 15, b[0] - 2, y_top + 15, color=BLUE)
    for a, b in zip(bottom, bottom[1:]):
        canvas_arrow(c, a[0] + (92 if a == bottom[0] else 102), y_bottom + 15, b[0] - 2, y_bottom + 15, color=TEAL)
    canvas_arrow(c, 136, y_top - 1, 136, y_bottom + 31, color=MUTED, width=0.8)
    canvas_text(c, w - 10, 7, "reader 先完成响应路由，再把 envelope 送入回调队列。", size=7, color=MUTED, align="right")


def normalization_diagram(c, w, h):
    y = h / 2 + 10
    nodes = [(20, "item/started", BLUE, LIGHT_BLUE), (150, "delta × N", PURPLE, LIGHT_PURPLE), (275, "item/completed", TEAL, LIGHT_TEAL)]
    for x, label, color, fill in nodes:
        canvas_box(c, x, y, 98, 34, fill=fill, stroke=color)
        canvas_text(c, x + 49, y + 13, label, size=7.2, color=color, font="Mono-Bold", align="center")
    canvas_arrow(c, 118, y + 17, 148, y + 17)
    canvas_arrow(c, 248, y + 17, 273, y + 17)
    canvas_box(c, 405, y - 8, w - 415, 50, fill=LIGHT_GREEN, stroke=GREEN)
    canvas_text(c, (405 + w - 10) / 2, y + 20, "CanonicalEvent", size=9, color=GREEN, font="Mono-Bold", align="center")
    canvas_text(c, (405 + w - 10) / 2, y + 5, "start / end / output / status", size=6.2, color=MUTED, font="Mono", align="center")
    canvas_arrow(c, 373, y + 17, 403, y + 17, color=GREEN)
    canvas_box(c, 150, 12, 223, 32, fill=LIGHT_RED, stroke=RED)
    canvas_text(c, 261.5, 25, "只有 started → INCOMPLETE + anomaly", size=7.5, color=RED, font="CJK-Bold", align="center")
    canvas_arrow(c, 199, y, 199, 45, color=RED, width=0.8)


def snapshot_mapping_diagram(c, w, h):
    stages = [
        ("Git blob baseline", BLUE, LIGHT_BLUE),
        ("item/completed", ORANGE, LIGHT_ORANGE),
        ("lstat / cache / hash", PURPLE, LIGHT_PURPLE),
        ("changed line ranges", TEAL, LIGHT_TEAL),
        ("AST function range", GREEN, LIGHT_GREEN),
    ]
    gap = 7
    bw = (w - 16 - gap * 4) / 5
    y = h / 2 - 17
    for i, (label, color, fill) in enumerate(stages):
        x = 8 + i * (bw + gap)
        canvas_box(c, x, y, bw, 42, fill=fill, stroke=color)
        canvas_text(c, x + bw / 2, y + 23, label, size=6.3, color=color, font="Mono-Bold", align="center")
        if i < 4:
            canvas_arrow(c, x + bw, y + 21, x + bw + gap - 1, y + 21, color=BLUE, width=0.8)
    canvas_text(c, w / 2, h - 13, "写入：点状改动行选择最小包围函数；读取：区间返回所有相交函数。", size=7.5, color=INK, align="center")
    canvas_text(c, w / 2, 8, "路径、版本、行号和证据来源共同决定函数映射；live AST 仅作降级路径。", size=7, color=MUTED, align="center")


def provenance_diagram(c, w, h):
    nodes = [
        (20, h / 2 - 16, 70, 34, "agent", BLUE, LIGHT_BLUE),
        (145, h / 2 + 25, 100, 36, "cat main.py", ORANGE, LIGHT_ORANGE),
        (145, h / 2 - 60, 100, 36, "sed -i ...", ORANGE, LIGHT_ORANGE),
        (350, h / 2 + 25, 115, 36, "function: hello", TEAL, LIGHT_TEAL),
        (350, h / 2 - 60, 115, 36, "file: main.py", GREEN, LIGHT_GREEN),
    ]
    for x, y, bw, bh, label, color, fill in nodes:
        canvas_box(c, x, y, bw, bh, fill=fill, stroke=color)
        canvas_text(c, x + bw / 2, y + 14, label, size=7, color=color, font="Mono-Bold", align="center")
    canvas_arrow(c, 90, h / 2, 143, h / 2 + 42, color=BLUE)
    canvas_arrow(c, 90, h / 2 - 3, 143, h / 2 - 42, color=BLUE)
    canvas_arrow(c, 245, h / 2 + 43, 348, h / 2 + 43, color=TEAL)
    canvas_arrow(c, 245, h / 2 - 37, 348, h / 2 + 33, color=ORANGE)
    canvas_arrow(c, 245, h / 2 - 42, 348, h / 2 - 42, color=ORANGE)
    canvas_text(c, 297, h / 2 + 49, "READS 0.98", size=6.5, color=TEAL, font="Mono", align="center")
    canvas_text(c, 294, h / 2 + 3, "MODIFIES 0.93", size=6.5, color=ORANGE, font="Mono", align="center")
    canvas_text(c, 294, h / 2 - 55, "WRITES 0.93", size=6.5, color=ORANGE, font="Mono", align="center")
    canvas_text(c, w / 2, 5, "PRECEDES 表示顺序；只有显式候选边才使用 FIXES / CAUSES_FAILURE。", size=7, color=MUTED, align="center")


def timeline_diagram(c, w, h):
    events = [
        ("find", "exit 0", GREEN),
        ("cat", "exit 0", GREEN),
        ("sed", "exit 0", GREEN),
        ("python", "exit 127", RED),
        ("python3", "exit 0", GREEN),
    ]
    margin = 30
    step = (w - 2 * margin) / (len(events) - 1)
    y = h / 2
    c.setStrokeColor(LINE)
    c.setLineWidth(2)
    c.line(margin, y, w - margin, y)
    for i, (name, status, color) in enumerate(events):
        x = margin + i * step
        c.setFillColor(color)
        c.circle(x, y, 5, fill=1, stroke=0)
        canvas_text(c, x, y + 21, name, size=7.3, color=color, font="Mono-Bold", align="center")
        canvas_text(c, x, y - 25, status, size=6.6, color=color, font="Mono", align="center")
    canvas_text(c, w / 2, 5, "第 4 步失败来自解释器命令缺失，不是代码修改失败。", size=7.2, color=RED, align="center")


def result_chart(c, w, h, edge_counts: Counter[str]):
    ordered = ["PERFORMS", "PRECEDES", "TRIGGERS", "READS", "WRITES", "MODIFIES"]
    palette = [BLUE, PURPLE, MUTED, TEAL, ORANGE, GREEN]
    left = 76
    max_width = w - left - 45
    maximum = max(edge_counts[name] for name in ordered)
    for i, (name, color) in enumerate(zip(ordered, palette)):
        y = h - 25 - i * 21
        canvas_text(c, left - 7, y + 2, name, size=6.5, color=INK, font="Mono", align="right")
        width = max_width * edge_counts[name] / maximum
        c.setFillColor(color)
        c.rect(left, y, width, 8, fill=1, stroke=0)
        canvas_text(c, left + width + 5, y + 1, str(edge_counts[name]), size=6.8, color=color, font="Mono-Bold")


def hook_lifecycle_diagram(c, w, h):
    y = h / 2 - 18
    nodes = [
        (12, 112, "PreToolUse", "tool_name / tool_input"),
        (w / 2 - 58, 116, "Tool execution", "Shell / MCP / file tool"),
        (w - 124, 112, "PostToolUse", "tool_response"),
    ]
    for x, bw, title, detail in nodes:
        canvas_box(c, x, y, bw, 48, fill=colors.white, stroke=INK, radius=3, line_width=0.8)
        canvas_text(c, x + bw / 2, y + 29, title, size=8.2, font="Mono-Bold", align="center")
        canvas_text(c, x + bw / 2, y + 12, detail, size=6.4, font="Mono", align="center")
    canvas_arrow(c, 124, y + 24, w / 2 - 60, y + 24, color=INK, width=0.9)
    canvas_arrow(c, w / 2 + 58, y + 24, w - 126, y + 24, color=INK, width=0.9)
    canvas_text(c, w / 2, 12, "Pre 和 Post 的 tool_use_id 相同；当前原始数据已具备配对条件。", size=7.6, align="center")


def hook_pipeline_diagram(c, w, h):
    y = h - 52
    labels = ["Codex Hook", "collector", "hooks.jsonl", "normalize", "timeline.html"]
    widths = [78, 78, 88, 74, 84]
    gap = 8
    start_x = (w - sum(widths) - gap * (len(widths) - 1)) / 2
    main = []
    x = start_x
    for label, bw in zip(labels, widths):
        main.append((x, bw, label))
        x += bw + gap
    for x, bw, label in main:
        canvas_box(c, x, y, bw, 36, fill=colors.white, stroke=INK, radius=3, line_width=0.8)
        canvas_text(c, x + bw / 2, y + 14, label, size=7.4, font="Mono-Bold", align="center")
    for left, right in zip(main, main[1:]):
        canvas_arrow(c, left[0] + left[1], y + 18, right[0] - 2, y + 18, color=INK, width=0.8)
    app_x = start_x + widths[0] + gap
    canvas_box(c, app_x, 15, 82, 32, fill=colors.white, stroke=INK, radius=3, line_width=0.8)
    canvas_text(c, app_x + 41, 27, "app-server", size=7.2, font="Mono-Bold", align="center")
    normalize_x = main[3][0]
    canvas_arrow(c, app_x + 82, 31, normalize_x - 2, y + 4, color=INK, width=0.8)
    canvas_text(c, (app_x + 82 + normalize_x) / 2, 18, "command/item 主线与状态", size=6.2, align="center")
    canvas_text(c, w - 10, 18, "函数定位在 normalize 后处理", size=6.5, align="right")


def function_mapping_diagram(c, w, h):
    tracks = [
        (h - 48, "读取", ["commandActions", "文件 + 行区间", "函数范围索引", "READS hello"]),
        (34, "写入", ["item/completed", "hash + before/after", "diff 改动行", "MODIFIES hello"]),
    ]
    label_w = 42
    gap = 8
    box_w = (w - label_w - 3 * gap - 10) / 4
    for y, label, items in tracks:
        canvas_text(c, 2, y + 12, label, size=8.4, font="CJK-Bold")
        for i, item in enumerate(items):
            x = label_w + i * (box_w + gap)
            canvas_box(c, x, y, box_w, 34, fill=colors.white, stroke=INK, radius=3, line_width=0.7)
            canvas_text(c, x + box_w / 2, y + 13, item, size=6.6, font="CJK", align="center")
            if i < len(items) - 1:
                canvas_arrow(c, x + box_w, y + 17, x + box_w + gap - 1, y + 17, color=INK, width=0.7)
    canvas_text(c, w / 2, 5, "Hook 不直接给出源码函数；函数名是后处理得到的。", size=7.3, align="center")


def sed_sequence_diagram(c, w, h):
    events = [
        ("#22", "app-server", "preToolUse"),
        ("#23", "hook spool", "PreToolUse"),
        ("#24", "command", "sed -i ..."),
        ("#25", "app-server", "postToolUse"),
        ("#26", "hook spool", "PostToolUse"),
    ]
    gap = 7
    bw = (w - gap * 4) / 5
    y = h / 2 - 24
    for i, (seq, source, label) in enumerate(events):
        x = i * (bw + gap)
        canvas_box(c, x, y, bw, 50, fill=colors.white, stroke=INK, radius=3, line_width=0.8)
        canvas_text(c, x + 8, y + 32, seq, size=7.2, font="Mono-Bold")
        canvas_text(c, x + bw / 2, y + 19, label, size=6.6, font="Mono", align="center")
        canvas_text(c, x + bw / 2, y + 6, source, size=5.9, align="center")
        if i < len(events) - 1:
            canvas_arrow(c, x + bw, y + 25, x + bw + gap - 1, y + 25, color=INK, width=0.7)
    canvas_text(c, w / 2, 8, "五条观测记录可由同一个工具 ID 对上 Pre、command、Post。", size=7.1, align="center")


def html_report_diagram(c, w, h):
    y = h - 48
    stages = [
        (8, 96, "enriched.json"),
        (132, 106, "display DTO"),
        (266, 118, "HTML + CSS + JS"),
        (412, w - 420, "timeline.html"),
    ]
    for x, bw, label in stages:
        canvas_box(c, x, y, bw, 36, fill=colors.white, stroke=INK, radius=3, line_width=0.8)
        canvas_text(c, x + bw / 2, y + 14, label, size=7.2, font="Mono-Bold", align="center")
    for left, right in zip(stages, stages[1:]):
        canvas_arrow(c, left[0] + left[1], y + 18, right[0] - 2, y + 18, color=INK, width=0.8)
    outputs = ["run 信息", "事件时间线 + 筛选", "函数读写表", "关系边表"]
    bw = (w - 24) / 4
    for i, label in enumerate(outputs):
        x = i * (bw + 8)
        canvas_box(c, x, 14, bw, 30, fill=colors.white, stroke=LINE, radius=2, line_width=0.6)
        canvas_text(c, x + bw / 2, 25, label, size=6.8, align="center")


def runtime_trace_diagram(c, w, h):
    labels = ["Python profile / C callback", "Unix datagram", "functions.jsonl", "pair + symbolize", "events / graph"]
    gap = 7
    bw = (w - 16 - gap * 4) / 5
    stages = [(8 + index * (bw + gap), bw, label) for index, label in enumerate(labels)]
    y = h - 48
    for x, bw, label in stages:
        canvas_box(c, x, y, bw, 38, fill=colors.white, stroke=INK, radius=3, line_width=0.8)
        canvas_text(c, x + bw / 2, y + 15, label, size=6.2, font="Mono-Bold", align="center")
    for left, right in zip(stages, stages[1:]):
        canvas_arrow(c, left[0] + left[1], y + 19, right[0] - 2, y + 19, color=INK, width=0.8)
    canvas_text(c, w / 2, 13, "目标进程只发送 telemetry；runner/collector 负责唯一落盘和派生处理。", size=7.1, color=MUTED, align="center")


class CoverFlowable(Flowable):
    def __init__(self, width: float, height: float, data: dict[str, Any]):
        super().__init__()
        self.width = width
        self.height = height
        self.data = data

    def wrap(self, availWidth, availHeight):
        return availWidth, availHeight

    def draw(self):
        c = self.canv
        h = self.height
        c.setFillColor(INK)
        c.setFont("CJK-Bold", 25)
        c.drawString(0, h - 110, "CodexScope：Codex 运行溯源、Token 可观测与函数级诊断")
        c.setFont("CJK-Bold", 14)
        c.drawString(0, h - 145, "请求观测、多模态 Token 预检、事件对齐与运行溯源")
        c.setFillColor(INK)
        c.setFont("CJK", 10)
        c.drawString(0, h - 171, "项目汇总")
        c.setStrokeColor(BLUE)
        c.setLineWidth(3)
        c.line(0, h - 190, 82, h - 190)
        c.setFillColor(INK)
        c.setFont("CJK", 10.5)
        intro = "CodexScope v0.5.0 已将运行溯源与实时 Token 可观测放入同一 monitor：\n请求前估算/预检输入，生成中展示累计区间，完成后用供应商 Usage 对账。"
        text_obj = c.beginText(0, h - 235)
        text_obj.setFont("CJK", 10.5)
        text_obj.setLeading(18)
        for line in intro.splitlines():
            text_obj.textLine(line)
        c.drawText(text_obj)

        cards = [
            ("request", "完整请求边界", BLUE),
            ("p50/p90", "实时累计区间", TEAL),
            ("PDF/I/A", "多模态标识", ORANGE),
            ("final", "Usage 对账", PURPLE),
        ]
        gap = 10
        bw = (self.width - gap * 3) / 4
        y = 180
        c.setLineWidth(0.8)
        for i, (value, label, color) in enumerate(cards):
            x = i * (bw + gap)
            c.setFillColor(colors.white)
            c.setStrokeColor(INK)
            c.roundRect(x, y, bw, 80, 8, fill=1, stroke=1)
            c.setFillColor(INK)
            c.setFont("CJK-Bold", 20)
            c.drawString(x + 12, y + 44, value)
            c.setFillColor(INK)
            c.setFont("CJK", 7.5)
            c.drawString(x + 12, y + 20, label)
        c.setFillColor(INK)
        c.setFont("CJK", 8.5)
        c.drawString(0, 50, "项目汇总 · 2026 年 8 月 11 日")


class ReportDocTemplate(BaseDocTemplate):
    def __init__(self, filename: str):
        super().__init__(
            filename,
            pagesize=A4,
            leftMargin=LEFT,
            rightMargin=RIGHT,
            topMargin=TOP,
            bottomMargin=BOTTOM,
            title="CodexScope：Codex 运行溯源、Token 可观测与函数级诊断",
            author="CodexScope",
            subject="Codex 动作采集、实时 Token 观测、多模态输入预检、溯源图与函数定位",
        )
        frame = Frame(LEFT, BOTTOM, CONTENT_W, CONTENT_H, leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0, id="body")
        self.addPageTemplates(PageTemplate(id="main", frames=[frame], onPage=self._draw_page))

    def _draw_page(self, canvas, doc):
        canvas.saveState()
        canvas.setTitle("CodexScope：Codex 运行溯源、Token 可观测与函数级诊断")
        canvas.setAuthor("CodexScope")
        if doc.page == 1:
            canvas.setFillColor(colors.white)
            canvas.rect(0, 0, PAGE_W, PAGE_H, fill=1, stroke=0)
        else:
            canvas.setStrokeColor(LINE)
            canvas.setLineWidth(0.6)
            canvas.line(LEFT, PAGE_H - 11 * mm, PAGE_W - RIGHT, PAGE_H - 11 * mm)
            canvas.setFillColor(MUTED)
            canvas.setFont("CJK", 7.2)
            canvas.drawString(LEFT, PAGE_H - 8.5 * mm, "CodexScope：运行溯源、Token 可观测与函数级诊断")
            canvas.drawRightString(PAGE_W - RIGHT, 8.5 * mm, str(doc.page))
        canvas.restoreState()

    def afterFlowable(self, flowable):
        if not isinstance(flowable, Paragraph):
            return
        style_name = flowable.style.name
        if style_name not in {"Heading1", "Heading2"}:
            return
        level = 0 if style_name == "Heading1" else 1
        title = flowable.getPlainText()
        # ``multiBuild`` lays out the document more than once so the TOC can
        # learn its final page numbers.  Bookmark names therefore have to be
        # stable across passes; a mutable counter would make every pass look
        # different and the TOC would never converge.
        digest = hashlib.sha1(f"{level}:{title}".encode("utf-8")).hexdigest()[:16]
        key = f"section-{digest}"
        self.canv.bookmarkPage(key)
        self.canv.addOutlineEntry(title, key, level=level, closed=False)
        # Keep the printed contents page compact; subsection navigation is
        # still available through the PDF outline/bookmarks.
        if level == 0:
            self.notify("TOCEntry", (level, title, self.page, key))


def load_demo_data() -> dict[str, Any]:
    manifest = json.loads((DEMO / "manifest.json").read_text(encoding="utf-8"))
    normalization = json.loads((DEMO / "normalization_summary.json").read_text(encoding="utf-8"))
    summary = json.loads((DEMO / "summary.json").read_text(encoding="utf-8"))
    graph = json.loads((DEMO / "provenance_graph.json").read_text(encoding="utf-8"))
    reconciliation = json.loads((DEMO / "snapshots" / "reconciliation_summary.json").read_text(encoding="utf-8"))
    enriched = json.loads((DEMO / "enriched.json").read_text(encoding="utf-8"))
    raw_appserver = sum(1 for _ in (DEMO / "raw" / "appserver.jsonl").open(encoding="utf-8"))
    hook_records = [
        json.loads(line)
        for line in (DEMO / "raw" / "hooks.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    raw_hooks = len(hook_records)
    hook_counts = Counter(
        str((record.get("payload") or {}).get("hook_event_name") or "unknown")
        for record in hook_records
    )
    pre_tool_ids = {
        str((record.get("payload") or {}).get("tool_use_id"))
        for record in hook_records
        if (record.get("payload") or {}).get("hook_event_name") == "PreToolUse"
    }
    post_tool_ids = {
        str((record.get("payload") or {}).get("tool_use_id"))
        for record in hook_records
        if (record.get("payload") or {}).get("hook_event_name") == "PostToolUse"
    }
    commands = [event for event in enriched if event.get("action_type") == "command_execution"]
    edge_counts = Counter(edge["type"] for edge in graph["edges"])
    node_counts = Counter(node["type"] for node in graph["nodes"])
    low_edges = [edge for edge in graph["edges"] if float(edge.get("confidence", 1)) < 1]
    return {
        "manifest": manifest,
        "normalization": normalization,
        "summary": summary,
        "graph": graph,
        "reconciliation": reconciliation,
        "commands": commands,
        "hook_records": hook_records,
        "hook_counts": hook_counts,
        "pre_tool_ids": pre_tool_ids,
        "post_tool_ids": post_tool_ids,
        "raw_appserver": raw_appserver,
        "raw_hooks": raw_hooks,
        "edge_counts": edge_counts,
        "node_counts": node_counts,
        "low_edges": low_edges,
        "normalized_events": normalization["event_count"],
        "hash_scan_writes": summary["hash_scan_writes"],
        "function_modifications": summary["function_modifications"],
        "graph_nodes": len(graph["nodes"]),
        "graph_edges": len(graph["edges"]),
    }


def verify_demo(data: dict[str, Any]) -> None:
    expected = {
        "raw_appserver": 331,
        "raw_hooks": 13,
        "normalized_events": 45,
        "hash_scan_writes": 1,
        "function_modifications": 1,
        "graph_nodes": 49,
        "graph_edges": 139,
    }
    for key, value in expected.items():
        if data[key] != value:
            raise RuntimeError(f"demo evidence changed: {key}={data[key]!r}, expected {value!r}")
    if len(data["commands"]) != 5 or len(data["low_edges"]) != 4:
        raise RuntimeError("demo command/edge evidence changed")
    expected_hooks = {
        "SessionStart": 1,
        "UserPromptSubmit": 1,
        "PreToolUse": 5,
        "PostToolUse": 5,
        "Stop": 1,
    }
    command_ids = {str(command.get("item_id")) for command in data["commands"]}
    if dict(data["hook_counts"]) != expected_hooks:
        raise RuntimeError(f"demo hook distribution changed: {dict(data['hook_counts'])!r}")
    if data["pre_tool_ids"] != data["post_tool_ids"] or data["pre_tool_ids"] != command_ids:
        raise RuntimeError("demo Pre/Post/command tool_use_id sets no longer match")


def add_code(story: list[Flowable], relative: str, start: int, end: int, title: str):
    story.extend(code_block(relative, start, end, title))


def _build_story_legacy(data: dict[str, Any]) -> list[Flowable]:
    """Previous provenance-oriented draft kept only as a layout reference."""
    manifest = data["manifest"]
    norm = data["normalization"]
    summary = data["summary"]
    recon = data["reconciliation"]
    story: list[Flowable] = []
    story.append(CoverFlowable(CONTENT_W, CONTENT_H, data))

    story.append(heading("摘要", 1))
    story.append(para(
        "问题很具体：Git diff 能说明最终改了什么，协议日志能说明发生过哪些动作，但二者都不能单独回答“哪一次动作在什么时刻影响了哪个函数”。CodexScope 将 app-server 双向协议、lifecycle hook 旁路记录和 Git 工作区版本放入同一时间轴，再把读取区间或差异行投影到动作发生时的函数版本。"
    , LEAD))
    metrics = [
        ["原始证据", "统一观测", "工作区写入", "图规模"],
        [f'{data["raw_appserver"]} 协议包 + {data["raw_hooks"]} hook', f'{data["normalized_events"]} 条', f'{summary["file_change_events"]} 次 fileChange / {summary["hash_scan_writes"]} 次扫描补漏', f'{data["graph_nodes"]} 节点 / {data["graph_edges"]} 边'],
    ]
    story.append(data_table(metrics, [CONTENT_W * 0.27, CONTENT_W * 0.18, CONTENT_W * 0.31, CONTENT_W * 0.24], font_size=8.4))
    story.append(Spacer(1, 8))
    story.append(callout(
        "主要观察结果",
        f'app-server 没有产生 fileChange 事件，但工作区哈希扫描发现了 {summary["hash_scan_writes"]} 次真实写入；before/after 的第 2 行差异被映射到 main.py::hello，证据分数为 0.93。',
        color=TEAL,
        background=LIGHT_TEAL,
    ))
    story.append(Spacer(1, 8))
    story.append(para("报告只陈述现有证据能够支持的范围：", H3))
    story.append(bullet_list([
        "本例中，采集、归一化、快照、函数映射和报告五个阶段均产出了可核对的中间结果；它不是模型能力评测。",
        "45 是统一观察记录数，不是 45 个互不重复的行为；其中同一批 hook 被 app-server 与 hook spool 双重观察。",
        "证据分数是实现中手工设定的证据等级，没有校准为概率。",
        "本例 test_transitions=0，不能据此声称已经验证 FIXES 或 CAUSES_FAILURE。",
    ]))

    story.append(PageBreak())
    story.append(Paragraph("内容", ParagraphStyle("ContentsTitle", parent=H1, pageBreakBefore=False)))
    toc = TableOfContents()
    toc.levelStyles = [TOC_LEVEL_0, TOC_LEVEL_1]
    story.append(toc)
    story.append(Spacer(1, 10))
    story.append(para("纸面目录仅列主章节；二级小节已写入 PDF 书签，阅读时可直接跳转。", BODY_SMALL))

    story.append(heading("1　问题定义与范围", 1))
    story.append(heading("1.1　要回答的诊断问题", 2))
    story.append(para(
        "一次 Codex run 同时留下协议消息、hook 调用、命令输出、文件最终状态和 Git 元数据。关键困难不是缺少日志，而是这些证据的粒度不同：协议以 thread/turn/item 为单位，hook 以策略边界为单位，Git diff 只保留版本差异，函数定义又依赖具体源码版本。"
    ))
    story.append(data_table([
        ["问题", "仅靠单一证据的缺口", "CodexScope 的处理"],
        ["动作顺序", "Git 只保留最终状态", "app-server 双向 seq + 单调时钟"],
        ["shell 写文件", "可能没有 fileChange", "工具完成后扫描工作区哈希"],
        ["函数影响", "文件差异没有函数语义", "diff 行与版本化 AST 区间相交"],
        ["失败归因", "中间失败可被最终 run completed 掩盖", "保留每条命令状态、退出码和证据边"],
        ["两次 run 差异", "ID、时间和绝对路径会漂移", "语义指纹去掉易变字段后顺序对齐"],
    ], [35 * mm, 62 * mm, CONTENT_W - 97 * mm]))
    story.append(heading("1.2　非目标与术语", 2))
    story.append(bullet_list([
        "不恢复或展示隐藏思维链；graph 只描述外显动作、实体与证据关系。",
        "PRECEDES 只表示顺序，TRIGGERS 只在有结构父子或显式候选证据时使用；时间邻近本身不等于因果。",
        "workspace hash scan 是工作区层面的补充证据，不是内核级系统调用真值。",
        "strace 进程树审计已经是可选后端；OpenTelemetry、eBPF、auditd 与 fanotify 仍未接入。",
    ]))
    story.append(callout(
        "一句话定义",
        "记录实际发出的协议动作与工作区字节变化，再把变化行映射到当时版本的函数；结构证据与启发式推断分别标注。",
    ))

    story.append(heading("2　总体架构与数据产物", 1))
    story.append(heading("2.1　处理顺序", 2))
    story.append(Diagram(132, pipeline_diagram))
    story.append(caption("图 1　CodexScope 的三类输入证据与四级处理链"))
    story.append(para(
        f'处理入口非常直接：{mono("process_run")} 依次调用归一化、语义增强、溯源图构建和 HTML 渲染。采集阶段则由 {mono("run_codex_trace")} 先写原始证据，再调用同一处理链。'
    ))
    add_code(story, "src/codexscope/cli.py", 32, 44, "代码 1　单次 run 的离线处理顺序")
    story.append(para(
        f'{mono("↳")} 仅表示长行在 PDF 中的视觉续行，不属于仓库源码；左侧数字是原始行号。',
        BODY_SMALL,
    ))
    story.append(heading("2.2　run 目录不是单一日志，而是分层证据包", 2))
    artifact_rows = [
        ["产物", "作用", "是否含敏感原始内容"],
        [mono("manifest.json"), "run 状态、Git/模型/配置/schema 指纹", "脱敏元数据"],
        [mono("raw/appserver.jsonl"), "双向协议 envelope", "可能含命令/工具数据；私有"],
        [mono("raw/hooks.jsonl"), "独立 hook 旁路记录", "已脱敏；仍按私有处理"],
        [mono("snapshots/"), "baseline、逐动作版本和哈希索引", "源码副本；私有"],
        [mono("events.jsonl"), "统一 CanonicalEvent", "保留 payload；私有"],
        [mono("enriched.json"), "函数、测试、工作区变化语义", "诊断数据"],
        [mono("provenance_graph.json"), "完整节点与边", "无原始命令输出"],
        [mono("timeline.html"), "经过白名单投影的展示 DTO", "默认不含 raw payload"],
    ]
    story.append(data_table(artifact_rows, [48 * mm, 80 * mm, CONTENT_W - 128 * mm], font_size=7.8))
    story.append(para(
        "这套布局将“可复核的原始证据”和“面向展示的数据”分开。HTML 的最小化不代表 raw 目录可以公开；后者仍可能包含命令、工具参数与源码快照。"
    ))

    story.append(heading("3　采集层：协议主线、hook 旁证与运行约束", 1))
    story.append(heading("3.1　双向 JSON-RPC envelope", 2))
    story.append(para(
        f'{mono("AppServerClient")} 对 client→server 与 server→client 使用同一个递增 seq。每个 envelope 同时记录 wall clock 和 monotonic clock：前者用于与外部 hook 时间对齐，后者用于进程内顺序和时长，避免系统时间回拨。'
    ))
    add_code(story, "src/codexscope/appserver.py", 163, 175, "代码 2　全局序号与双时钟包络")
    story.append(para(
        "持久化策略只作用于深拷贝后的消息。协议路由和回调继续使用原对象，因此脱敏、截断和正文省略不会改变 app-server 客户端行为。JSONL 文件以 0600 打开并逐行刷新；逐行刷新利于进程异常后的增量读取，但并不等价于每行 fsync。"
    ))
    add_code(story, "src/codexscope/appserver.py", 61, 83, "代码 3　持久化副本脱敏，不改变协议路由")
    story.append(heading("3.2　为什么 reader 与 callback 必须解耦", 2))
    story.append(Diagram(116, concurrency_diagram))
    story.append(caption("图 2　协议响应路由与慢速语义回调的并发边界"))
    story.append(para(
        "stdout reader 必须持续解析并解析 pending request；若在 reader 内直接做工作区哈希，慢回调可能阻塞新的 JSON-RPC 响应，形成自锁。当前实现先路由 response，再把 envelope 放入有界 FIFO，callback worker 顺序处理快照。队列有界意味着消费端异常时不会无限占用内存。"
    ))
    add_code(story, "src/codexscope/runner.py", 359, 373, "代码 4　item 完成后在线程外执行快照")
    story.append(callout(
        "传输完整性",
        "runner 同时等待主 turn 的 terminal 通知和 reader failure；若二者同时就绪，优先判传输失败。看到 turn/completed 不足以证明尾部协议已经完整落盘。",
        color=PURPLE,
        background=LIGHT_PURPLE,
    ))

    story.append(heading("3.3　lifecycle hook 是独立旁证，不是协议消息的复制", 2))
    story.append(para(
        "hook collector 从 stdin 读取一个 JSON 对象，先执行 1 MiB 输入限制，再递归脱敏、提升 session/thread/turn 等相关键并加入独立双时钟。常规预算之后还有 256 KiB 编码后硬上限。"
    ))
    add_code(story, "src/codexscope/hook_collector.py", 55, 86, "代码 5　hook 记录、相关键提升与输出硬上限")
    story.append(para(
        "hook 是同步调用，观测故障不应改变被观测的控制流。因此默认 fail-open：写入失败返回 0；只有安装检查时使用 --strict。这个选择有明确代价——缺少 hook 行可能是采集失败，不能解释为 hook 没发生。"
    ))
    add_code(story, "src/codexscope/hook_collector.py", 132, 151, "代码 6　telemetry fail-open 与 strict 检查模式")
    story.append(heading("3.4　安全与可复现边界", 2))
    story.append(bullet_list([
        f'运行前要求干净 Git 工作树；manifest 记录 commit、branch、prompt SHA-256、Codex 版本、模型、配置与协议 schema 指纹。',
        f'approvalPolicy 固定为 never；sandbox 使用 workspaceWrite，networkAccess=false；意外审批或 elicitation 请求返回确定拒绝。',
        f'hook spool 使用 O_NOFOLLOW + fstat 拒绝符号链接/非普通文件，O_APPEND + flock 支持多个 hook 进程并发追加。',
        f'异常退出先原子写 manifest 终态，再保留原 traceback 抛给调用者。原子 replace 保护单文件完整性，不是整个 run 目录的跨文件事务。',
    ]))
    add_code(story, "src/codexscope/redaction.py", 141, 170, "代码 7　递归脱敏的节点、深度与字段预算")
    story.append(callout(
        "脱敏边界",
        "自由文本正则覆盖常见私钥、HTTP header、URL credential、Bearer/Basic、JWT、OpenAI/GitHub/AWS token，但它是 best-effort，不是形式化防泄漏证明。prompt 的 hash/length 还会泄露相等性与长度。",
        color=RED,
        background=LIGHT_RED,
    ))

    story.append(heading("4　事件归一化：从协议生命周期得到统一动作", 1))
    story.append(heading("4.1　CanonicalEvent 的作用", 2))
    story.append(para(
        "协议中的一次动作往往包含 started、若干 delta、completed；hook 又使用另一套字段。统一模型必须同时保留来源、生命周期阶段、相关 ID、状态、时间、文件/函数语义和 anomaly。payload 仍保留原始上下文，展示层随后再做白名单投影。"
    ))
    add_code(story, "src/codexscope/model.py", 53, 92, "代码 8　统一事件模型的身份与关联核心字段")
    story.append(heading("4.2　生命周期 reducer", 2))
    story.append(Diagram(120, normalization_diagram))
    story.append(caption("图 3　item 的 started/delta/completed 配对与 incomplete 分支"))
    story.append(para(
        f'归一化器按 {mono("connection_id + thread_id + turn_id + item_id")} 缓存开始消息、输出 delta 和更新记录。局部消息缺少 thread 或 turn 时，只有唯一兼容的同连接候选才会合并；存在歧义就保持分离。completed 到达后弹出并合并；只有 started 没有 terminal 的动作不会丢弃，而是输出 status/phase=INCOMPLETE 和 anomaly。'
    ))
    add_code(story, "src/codexscope/normalize.py", 663, 693, "代码 9　累积 delta 并在 completed 时生成统一事件")
    story.append(heading("4.3　跨源排序", 2))
    story.append(para(
        "app-server 与 hook 分别归一化后，先按 monotonic_ns，再按 wall_time_ns、source 和 source seq 排序，最后重编号为统一 seq。本例运行在同一主机、同一系统启动周期内，两个采集进程的 monotonic_ns 可以比较；导入跨主机数据或缺失时钟的记录时不能沿用这一前提。这个全序用于稳定展示，不构成因果证明。"
    ))
    add_code(story, "src/codexscope/normalize.py", 1203, 1252, "代码 10　三源合并、关联与稳定排序")

    story.append(heading("5　工作区快照：补获未声明的真实写入", 1))
    story.append(heading("5.1　为什么不能只信 fileChange", 2))
    story.append(para(
        "shell、MCP 或动态工具可以直接写工作区而不产生 fileChange item。CodexScope 在所有可能写入的 item/completed 边界执行扫描，最后再做一次 session-final reconcile。边界扫描只在明确 item identity 能匹配到唯一可写动作时挂到该动作；显式不匹配和结束对账都生成 workspace_reconcile，表示观测到变化，不声称是前一个工具造成的。"
    ))
    story.append(Diagram(106, snapshot_mapping_diagram))
    story.append(caption("图 4　从 Git baseline 到函数区间的版本化证据链"))
    story.append(heading("5.2　安全基线与增量扫描", 2))
    story.append(para(
        "baseline 从 Git object 读取，不通过工作树路径访问已跟踪文件；已跟踪 symlink 只保存 blob 元数据，不物化为符号链接。后续扫描使用 lstat/O_NOFOLLOW，候选集合是 tracked + 非 ignored untracked。"
    ))
    add_code(story, "src/codexscope/snapshots.py", 159, 185, "代码 11　从 Git blob 建立基线，不跟随工作区符号链接")
    story.append(para(
        "扫描比较上一状态与当前状态的路径并集，检测创建、删除、内容变化和文件类型变化。inode、size、mtime、ctime 均不变时复用上一 digest；ctime 用于降低“恢复 mtime”导致的漏判。"
    ))
    add_code(story, "src/codexscope/snapshots.py", 272, 298, "代码 12　stat cache 与必要时重新哈希")
    story.append(heading("5.3　变化记录如何保留来源", 2))
    add_code(story, "src/codexscope/snapshots.py", 349, 365, "代码 13　通过路径并集与 digest/kind 比较发现变化")
    add_code(story, "src/codexscope/snapshots.py", 383, 400, "代码 14　索引同时保存 before/after、哈希和 capture_source")
    limitations = data_table([
        ["限制", "实际影响"],
        ["ignored untracked 不在候选集合", "可能漏掉工具写入的被忽略临时文件"],
        ["两次扫描之间有多次写入", "中间状态会折叠为最终 before/after"],
        ["源码内容超过 8 MiB", "仍记录哈希，但 snapshot_omitted=true，无法做完整 AST 映射"],
        ["snapshot row 缺少 itemId", "仅兼容旧数据时回退到此前最近的可写动作；新的显式不匹配记录进入 workspace_reconcile"],
    ], [55 * mm, CONTENT_W - 55 * mm], font_size=8.3)
    limitations.setStyle(TableStyle([
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
    ]))
    story.append(limitations)

    story.append(heading("6　命令语义、差异行与函数映射", 1))
    story.append(heading("6.1　从命令恢复读取区间", 2))
    story.append(para(
        "读取证据优先使用 app-server 的 commandActions；没有可识别结构时再解析常见 shell 包装、分段与 cat/head/tail/sed/rg/grep。路径最终按命令实际 cwd 词法解析，并在 enrich 层拒绝逃逸仓库的路径。"
    ))
    add_code(story, "src/codexscope/commands.py", 479, 517, "代码 15　commandActions 优先，shell parser 降级")
    story.append(data_table([
        ["证据", "分数", "说明"],
        [mono("command_action:read"), "0.98", "Codex 自身解析器给出读取路径"],
        [mono("command_action:search"), "0.95", "结构化搜索动作"],
        [mono("cat | sed / sed -n"), "0.90", "明确的展示行区间"],
        [mono("rg/grep line output"), "0.88", "输出含 path:line"],
        [mono("head"), "0.85", "读取前 N 行"],
        [mono("cat shell fallback"), "0.82", "从 shell 文本推断整文件读取"],
    ], [60 * mm, 20 * mm, CONTENT_W - 80 * mm], font_size=8.0))
    story.append(para(
        "这些值是证据等级，不是“识别正确的概率”。动态变量、命令替换、复杂重定向和同 basename 文件仍可能造成漏识别或误配。"
    ))

    story.append(heading("6.2　before/after 如何变成一基行号", 2))
    story.append(para(
        "有 unified diff 时维护 old/new hunk 游标：+ 只推进新行号，- 只推进旧行号，上下文同时推进。没有协议 diff 时，对两个快照做逐行 SequenceMatcher，所有非 equal opcode 转为旧/新一基行号。这样删除函数可查旧 AST，新增函数可查新 AST。"
    ))
    add_code(story, "src/codexscope/diffmap.py", 86, 106, "代码 16　快照 before/after 到旧、新改动行")
    story.append(heading("6.3　行区间到函数区间", 2))
    story.append(para(
        "tree-sitter 主路径支持 Python、C、C++。写入是点状变更：若嵌套函数同时包含该行，取跨度最小的函数；读取是区间可见性：返回所有相交函数。tree-sitter 不可用或调用抛出受控异常时，Python 降级到标准库 ast，C/C++ 降级到正则与花括号计数；含语法错误的 error-tolerant tree 通常不会触发降级，可能只得到部分符号。"
    ))
    add_code(story, "src/codexscope/symbols.py", 32, 65, "代码 17　写入点取最小包围函数，读取区间取全部相交函数")
    story.append(heading("6.4　多源证据在 enrich 层汇合", 2))
    story.append(para(
        "enrich 先选择动作发生时的 before/after 版本，再选择差异来源。同一动作和路径同时出现 app-server diff 与 snapshot row 时，写映射分数为 0.98；只有 snapshot before/after 时为 0.93；只有声明 diff 而没有扫描 row 时为 0.84。0.98 表示两类证据共现，当前实现没有比较两份 diff 的内容是否一致。"
    ))
    add_code(story, "src/codexscope/enrich.py", 395, 426, "代码 18　选择 diff 来源、版本 AST 与写映射证据分数")
    story.append(data_table([
        ["组合证据", "分数/上限", "含义"],
        ["app-server diff + snapshot + AST", "0.98", "两类证据共现；未检验 diff 内容一致性"],
        ["snapshot diff + AST", "0.93", "没有协议声明，但有实际字节证据"],
        ["app-server diff + available AST", "0.84", "缺少工作区变化 row"],
        ["无法取得版本源码内容", "0.55", "只能保留较弱文件级证据"],
        ["live AST fallback", "写≤0.65 / 读≤0.62", "当前工作区可能已继续变化"],
        ["无包围函数", "max(0.40, 原分数 - 0.20)", f"显式记录 {mono('<module/global>')}"],
    ], [74 * mm, 35 * mm, CONTENT_W - 109 * mm], font_size=7.8))
    story.append(callout(
        "实现边界",
        "完成状态的声明 patch 即使没有 hash row，仍会进入 affected_files；0.84 仅是此时的函数映射证据分数，不是 WRITES 边分数。失败或 incomplete 的 fileChange 不会仅凭声明算作真实写入，其声明路径进入 attempted_files；但如果 snapshot row 确实观测到部分落盘，字节变化仍会进入 workspace_changes 和 affected_files。",
        color=ORANGE,
        background=LIGHT_ORANGE,
    ))

    story.append(heading("7　溯源图与测试转变候选", 1))
    story.append(heading("7.1　节点、边和 evidence 字段", 2))
    story.append(Diagram(145, provenance_diagram))
    story.append(caption("图 5　Demo 中最小证据子图；完整图另含 thread、turn、hook、message 等动作节点，以及 actor 节点和 PRECEDES/TRIGGERS 结构边"))
    story.append(para(
        "每条边必须带 type、confidence 和 evidence。同一 source/target/type 下，不同 evidence 不会被合并；同一证据只保留较高分。自环被拒绝，分数被裁剪到 [0,1]。"
    ))
    add_code(story, "src/codexscope/provenance.py", 60, 82, "代码 19　边的约束、去重与证据保留")
    story.append(data_table([
        ["边类型", "语义", "主要证据"],
        [mono("PERFORMS"), "actor 执行动作", "canonical_event.actor"],
        [mono("PRECEDES"), "同 scope 内顺序", "canonical_event.sequence；非因果"],
        [mono("TRIGGERS"), "结构父子或显式 trigger", "parent_event_id / semantic trigger"],
        [mono("READS / WRITES / MODIFIES"), "文件与函数影响", "命令、hash、diff、AST"],
        [mono("RETESTS"), "同标准化测试键的再次执行", "normalized_test_key"],
        [mono("FIXES / CAUSES_FAILURE"), "测试转变候选", "两次测试间的候选修改"],
    ], [42 * mm, 62 * mm, CONTENT_W - 104 * mm], font_size=7.9))
    story.append(heading("7.2　测试转变只生成候选，不证明因果", 2))
    story.append(para(
        "只有同一 thread/turn、同一标准化 test_key 的结果在 failed 与 passed 之间变化时，才收集两次测试之间的写入。唯一候选基数 0.82，多候选 0.58；候选修改函数与测试证据函数重合再加 0.12，封顶 0.90。输出明确标记 causality=inferred_not_proven。退出码 126/127 归为 execution_error，不参与测试通过/失败转变。"
    ))
    add_code(story, "src/codexscope/enrich.py", 645, 686, "代码 20　测试转变窗口内的候选修改与评分")

    story.append(heading("8　跨 run 比较与展示层最小化", 1))
    story.append(heading("8.1　语义指纹去掉哪些波动", 2))
    story.append(para(
        "比较前移除 ID、时间、duration 等易变字段；绝对 cwd 归一为 $CWD，临时目录归一为 $TMP，命令转为 argv。patch 指纹保留增删方向和 token 顺序，但忽略路径、hunk 行号漂移和空白串。"
    ))
    add_code(story, "src/codexscope/align.py", 64, 83, "代码 21　递归去除易变字段并规范路径/命令")
    story.append(para(
        "测试 outcome 不进入 signature，而保存在 attrs：这样同一测试的 failed 与 passed 先对齐，再显示为属性差异。SequenceMatcher 输出 match/replace/only_a/only_b 和首个分歧；实现不分配完整 O(n×m) DP 矩阵，但最坏时间复杂度仍可能达到二次量级。"
    ))
    add_code(story, "src/codexscope/align.py", 289, 323, "代码 22　按语义指纹进行顺序敏感对齐")
    story.append(heading("8.2　比较前提不一致时只警告，不拒绝", 2))
    story.append(para(
        "CLI 比较 git_head、prompt hash、Codex 版本、模型、配置、协议 schema 和 terminal status。差异写入 warning 后仍继续比较，因此 similarity 不是跨环境统计结论。当前 demo 只有一个 run，没有 comparison.json；这一能力只由代码与单元测试覆盖。"
    ))
    story.append(heading("8.3　HTML 使用白名单 DTO", 2))
    story.append(para(
        "timeline.html 不直接嵌入 enriched action。_display_event 只投影事件 ID、状态、有限长度的 operation、文件/函数列表等字段，不包含 payload、命令输出、MCP 返回值和消息正文；数组也有限额。完整数据仍保留在私有 JSON。"
    ))
    add_code(story, "src/codexscope/render.py", 45, 68, "代码 23　展示 DTO 的显式白名单与数量限制")

    story.append(heading("9　最小全流程实验", 1))
    story.append(heading("9.1　任务与环境", 2))
    story.append(para(
        "实验使用一个只有两行代码的 Git 仓库。任务是把 hello() 从返回 world 改为返回 hello world，并运行脚本。这个设置只检查各处理阶段能否连续产生产物，不用于比较模型质量。"
    ))
    story.append(data_table([
        ["项目", "值"],
        ["固定 demo 生成版本", "0.2.0"],
        ["Python", "3.11.9"],
        ["Codex CLI", escape(str(manifest["codex_version"]))],
        ["model", mono(str(manifest["model_resolved"]))],
        ["Git commit", mono(str(manifest["git_head"]))],
        ["approval / network", "never / off"],
        ["run / turn", f'{manifest["duration_ms"] / 1000:.3f} s / {manifest["turn_duration_ms"] / 1000:.3f} s'],
    ], [55 * mm, CONTENT_W - 55 * mm], font_size=8.5))
    story.append(Spacer(1, 8))
    initial_code = Table([[Preformatted('def hello():\n    return "world"', ParagraphStyle("DemoCode", parent=CODE, fontSize=8, leading=11))]], colWidths=[CONTENT_W])
    initial_code.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.white), ("BOX", (0, 0), (-1, -1), 0.6, LINE), ("LEFTPADDING", (0, 0), (-1, -1), 10), ("TOPPADDING", (0, 0), (-1, -1), 8), ("BOTTOMPADDING", (0, 0), (-1, -1), 8)]))
    story.append(initial_code)
    story.append(caption("代码 24　实验 baseline：tests/fixtures/demo_run/snapshots/baseline/main.py"))
    story.append(heading("9.2　命令轨迹与明确失败原因", 2))
    story.append(Diagram(110, timeline_diagram))
    story.append(caption("图 6　五条命令的状态顺序"))
    command_rows = [["统一 seq", "命令（缩写）", "退出码", "解释"]]
    descriptions = ["查找 Python 文件", "读取 main.py", "替换返回值", "显示文件后运行 python", "改用 python3 运行"]
    for command, description in zip(data["commands"], descriptions):
        operation = str(command.get("operation") or "")
        short = operation
        if len(short) > 70:
            short = short[:67] + "…"
        command_rows.append([
            str(command["seq"]),
            Paragraph(mono(short), ParagraphStyle("CmdCell", parent=BODY, fontSize=6.5, leading=9.5, spaceAfter=0)),
            str(command.get("exit_code")),
            description,
        ])
    story.append(data_table(command_rows, [18 * mm, 93 * mm, 18 * mm, CONTENT_W - 129 * mm], font_size=7.4))
    story.append(Spacer(1, 7))
    story.append(callout(
        "原始失败证据",
        f'{mono("zsh:1: command not found: python")}，exit 127。失败时文件已经是 hello world；随后 {mono("python3 main.py")} exit 0。由于脚本只有函数定义，没有调用、输出或断言，exit 0 不能证明返回值语义经过测试。',
        color=RED,
        background=LIGHT_RED,
    ))

    story.append(heading("9.3　事件与 hook 结果", 2))
    story.append(data_table([
        ["指标", "数值", "应如何解释"],
        ["raw app-server envelopes", str(data["raw_appserver"]), "双向协议包；不是统一动作数"],
        ["raw hook records", str(data["raw_hooks"]), "SessionStart 1 + UserPromptSubmit 1 + Pre 5 + Post 5 + Stop 1"],
        ["统一观测", str(norm["event_count"]), f'app-server {norm["source_counts"]["app_server"]} + hook {norm["source_counts"]["hook"]}'],
        ["normalization anomalies", str(len(norm["anomalies"])), "本次产物未报告 anomaly；不等于已测量召回率"],
        ["命令", str(summary["commands"]), "5 条，其中 1 条中间命令失败"],
    ], [57 * mm, 25 * mm, CONTENT_W - 82 * mm], font_size=8.1))
    story.append(para(
        "31 条 app-server 统一观测中含 13 条 hook/completed；另外 13 条 hook_input 是同一批 hook 的旁路记录。因此不能把它们说成 26 次独立 hook。本报告固定 demo 中的旧 graph 快照仍保留当时的结构边；当前 normalizer 重处理同一批 raw 数据时，会用显式 tool_use_id 生成带证据的 CORRELATES_WITH，不再把 hook→tool 关联列为未实现。"
    ))

    story.append(heading("9.4　隐藏写入与函数映射结果", 2))
    story.append(data_table([
        ["证据链阶段", "结果"],
        ["app-server fileChange", str(summary["file_change_events"])],
        ["workspace writes", str(summary["workspace_writes"])],
        ["hash-scan-only writes", str(summary["hash_scan_writes"])],
        ["changed range", "old 2–2 / new 2–2"],
        ["function", mono("main.py::hello")],
        ["mapping evidence", mono("workspace_snapshot_diff+ast")],
        ["evidence score", "0.93"],
    ], [65 * mm, CONTENT_W - 65 * mm], font_size=8.4))
    story.append(Spacer(1, 8))
    code_cell = ParagraphStyle("CodeCell", parent=CODE, fontSize=7.2, leading=10.5)
    before_after = data_table([
        ["baseline", "after sed"],
        [
            Preformatted('def hello():\n    return "world"', code_cell),
            Preformatted('def hello():\n    return "hello world"', code_cell),
        ],
        ["SHA-256: 3781b31e…", "SHA-256: e236c550…"],
    ], [CONTENT_W / 2, CONTENT_W / 2], font_size=8.3)
    story.append(before_after)
    story.append(Spacer(1, 8))
    story.append(data_table([
        ["快照扫描指标", "数值"],
        ["scan_count", str(recon["scan_count"])],
        ["files_seen（累计扫描观察）", str(recon["files_seen"])],
        ["stat_cache_hits", str(recon["stat_cache_hits"])],
        ["hashed_files / hashed_bytes", f'{recon["hashed_files"]} / {recon["hashed_bytes"]} B'],
    ], [95 * mm, CONTENT_W - 95 * mm], font_size=8.3))
    story.append(para(
        "files_seen=6 表示同一候选文件跨扫描轮次的累计观察次数，不是 6 个不同文件。2 个实际哈希版本共 70 B，分别对应 baseline 与修改后内容。"
    ))

    story.append(heading("9.5　溯源图统计", 2))
    story.append(Diagram(150, lambda c, w, h: result_chart(c, w, h, data["edge_counts"])))
    story.append(caption("图 7　Demo 的边类型分布"))
    story.append(data_table([
        ["指标", "数值", "说明"],
        ["节点", str(data["graph_nodes"]), "45 action + 2 actor + file + function"],
        ["边", str(data["graph_edges"]), "PERFORMS 45 / PRECEDES 41 / CONTAINS 39 / CORRELATES_WITH 10 / 其余 4"],
        ["score = 1.0", "135", "结构、actor 与顺序等直接关系"],
        ["score < 1.0", str(len(data["low_edges"])), "READS 0.98/0.82，WRITES 0.93，MODIFIES 0.93"],
        ["测试相关边", "0", "本例没有 RUNS_TEST / RETESTS / FIXES 等"],
    ], [50 * mm, 30 * mm, CONTENT_W - 80 * mm], font_size=8.0))

    story.append(heading("10　验证状态、局限与下一轮实验", 1))
    story.append(heading("10.1　当前测试状态", 2))
    story.append(para(
        "这份报告初次生成时曾记录 runner 用例超时；该状态已经过期。当前工作区的全套自动化测试已可完成，runner 退出、reader 收尾和超时路径均保留回归覆盖。具体计数和耗时以当次执行或 CI 记录为准，不在固定 demo 报告中写死。"
    ))
    story.append(data_table([
        ["验证项", "结果", "覆盖内容"],
        ["完整 pytest", "当前可完成", "协议客户端、hook、runner、归一化、快照、函数映射、运行时追踪、对齐与报告最小化"],
        ["PDF 证据断言", "通过", "331/13/45、0→1 写入、49/139、135/4 均从 JSON 重算"],
    ], [45 * mm, 35 * mm, CONTENT_W - 80 * mm], font_size=8.1))
    story.append(heading("10.2　本次已覆盖与未覆盖", 2))
    story.append(data_table([
        ["本次有直接产物", "实现存在但本例未覆盖", "尚待实现/量化"],
        ["app-server + hooks\nshell read/write\nPython hello 映射\n失败/恢复记录", "MCP / dynamic tool\n真实 pytest transition\n跨 run compare\nC/C++ 实验\n当前代码重处理后的 hook→tool 关联", "并发写入歧义\n采集 precision/recall\n运行额外开销\nOS ground truth"],
    ], [CONTENT_W / 3] * 3, font_size=8.5))
    story.append(heading("10.3　下一轮实验设计", 2))
    story.append(bullet_list([
        "真实多文件仓库：至少包含 Python 与 C/C++，覆盖 shell、patch、MCP 和并发工具。",
        "标准测试链：failing pytest → 修改 → retest，用人工 ground truth 核对 candidate change。",
        "同 prompt 多次 run：固定 commit、模型、配置和 schema，量化首个语义分歧与重复性。",
        "人工标注动作→文件→函数对应关系，报告 precision/recall，而不是只报告“看起来正确”。",
        "测量收集器额外时延、扫描字节量与大仓库缓存命中率；必要时引入增量文件系统适配器。",
    ]))

    story.append(heading("11　结论", 1))
    story.append(para(
        "当前版本可在本地完成一条可核验的处理路径：app-server 记录动作主线，hooks 提供策略边界旁证，工作区快照补获协议未声明的真实写入；diff 行与版本化 AST 区间将文件变化投影到函数；溯源图保留每条关系的 evidence 和证据分数。"
    , LEAD))
    story.append(Spacer(1, 6))
    story.append(callout(
        "本例结论",
        "协议侧 fileChange=0，但 hash scan 找到 main.py 的实际修改，并映射到 hello()。这一结果只适用于当前两行 Python 示例，不能外推为规模化准确率或因果能力结论。",
        color=TEAL,
        background=LIGHT_TEAL,
    ))
    story.append(Spacer(1, 8))
    story.append(para(
        "技术上最需要继续验证的不是能否生成更多边，而是三件事：未声明写入的召回率、行到函数映射的准确率、以及这些证据采集对真实 agent run 的额外开销。"
    ))

    story.append(heading("附录 A　代码与证据索引", 1))
    story.append(data_table([
        ["主题", "实现文件", "关键函数/产物"],
        ["JSON-RPC 采集", mono("appserver.py"), mono("JsonlRecorder / AppServerClient")],
        ["run 编排", mono("runner.py"), mono("run_codex_trace")],
        ["hook 旁证", mono("hook_collector.py / storage.py"), mono("build_record / append_jsonl_locked")],
        ["脱敏", mono("redaction.py / environment.py"), mono("redact_json / capture_transform")],
        ["归一化", mono("normalize.py / model.py"), mono("CanonicalEvent / normalize_run")],
        ["工作区版本", mono("snapshots.py"), mono("SnapshotManager")],
        ["命令语义", mono("commands.py"), mono("classify_command")],
        ["差异行", mono("diffmap.py"), mono("changed_lines_between")],
        ["函数符号", mono("symbols.py"), mono("SymbolIndex")],
        ["证据融合", mono("enrich.py"), mono("enrich_run")],
        ["溯源图", mono("provenance.py"), mono("build_provenance")],
        ["跨 run 比较", mono("align.py / cli.py"), mono("tokens_from_actions / align_tokens")],
        ["展示", mono("render.py"), mono("_display_event / render_timeline")],
    ], [43 * mm, 70 * mm, CONTENT_W - 113 * mm], font_size=7.7))
    story.append(Spacer(1, 8))
    story.append(para(
        "实验数据位置：tests/fixtures/demo_run/manifest.json、normalization_summary.json、summary.json、enriched.json、provenance_graph.json、raw/*.jsonl 与 snapshots/*.json。报告生成前会对关键数字执行断言。",
        BODY_SMALL,
    ))
    return story


def build_story_v2(data: dict[str, Any]) -> list[Flowable]:
    """Build the Chinese project summary and evidence-backed status report."""

    manifest = data["manifest"]
    norm = data["normalization"]
    summary = data["summary"]
    story: list[Flowable] = [CoverFlowable(CONTENT_W, CONTENT_H, data)]

    story.append(heading("1　项目现在做到哪一步", 1))
    story.append(para(
        "CodexScope v0.5.0 已将实时 Token 观测、事件溯源和 Linux 旁路证据放入同一 monitor。默认协议链归约供应商 Usage；显式开启 Request Token Tap 后，在完整 Responses 请求边界估算输入，对 PDF、图片、音频和文件请求并行发起供应商预检。生成中展示已观察输出下界和基于演示 seed/当前会话残差的 p50/p90 累计区间，完成后以供应商报告的 Usage 收口并保留对账样本。inotify 和 strace 仍分别提供路径通知与 app-server 后代进程树证据。",
        LEAD,
    ))
    story.append(Spacer(1, 4))
    story.append(callout(
        "当前判断",
        "项目已实现“实时累计 Token 用量估计与事后对账”，尚未实现“还会生成多少”的 remaining-length predictor。供应商预检和完成 Usage 是供应商报告的计量结果，不等于 CodexScope 独立计费审计。strace 只覆盖 app-server 后代进程树，系统也不采集模型隐藏思维链。",
    ))
    story.append(data_table([
        ["模块", "完成情况", "目前边界"],
        ["交互 monitor / attach", "已实现", "Unix-only；同一时刻一个活动 TUI；app-server / remote 接口仍属实验性"],
        ["多轮、审批与重连", "已实现", "透明转发 TUI 与 app-server 消息；CodexScope 不代答审批"],
        ["实时 Token 状态", "已实现", "输入估算、已观察输出下界、p50/p90 累计区间与完成 Usage 对账"],
        ["Request Token Tap", "可选实现", "只代理子 app-server 的 HTTP/SSE Responses 流量；不存请求或响应正文"],
        ["多模态输入预检", "已实现，相容性受限", "完整请求总量由供应商报告；模态差分是 full - text-only 派生值"],
        ["剩余/最终长度预测", "未实现", "当前区间估算累计消耗，不预测未来还会输出多少"],
        ["非交互 run", "已实现", "旧入口仍要求干净 Git worktree，并固定非交互权限策略"],
        ["Hook 采集与精确关联", "已实现", "Hook fail-open；缺失记录不能当作未触发"],
        ["脱敏与私有存储", "已实现", "默认不保存 prompt 正文；raw 与源码快照仍按敏感数据处理"],
        ["文件/静态函数映射", "已实现", "交互基线兼容 dirty / non-Git；并发或后台写入可能跨过 item 边界"],
        ["Linux 文件观察", "初版已实现", "显式开启；记录工作区路径通知；丢失会标 degraded"],
        ["Linux 进程树审计", "初版已实现", "显式开启；记录 PID/TID、文件/进程/网络系统调用；不是整机审计"],
        ["可见 reasoning 事件", "显式开启", "只保留 app-server 实际暴露的 reasoning；不等于隐藏思维链"],
        ["Python/C 运行时追踪", "数据链已实现", "默认关闭；函数数据暂不进入 HTML 和 compare"],
        ["溯源图与跨 run 比较", "已实现并有测试", "当前固定 demo 没有覆盖比较和测试转变"],
        ["页面整合与效果评测", "部分完成", "Token 趋势、对账、多模态面板已有；Hook/runtime 聚合和大规模 ground truth 仍缺"],
    ], [47 * mm, 34 * mm, CONTENT_W - 81 * mm], font_size=7.6))
    story.append(heading("1.1　项目要回答什么", 2))
    story.append(para(
        "终端记录能看到零散命令，Git diff 只能看到最终差异。CodexScope 把动作、状态、文件版本和函数信息放到同一条可回放记录里，并保留每个推断所用的证据。"
    ))
    story.append(data_table([
        ["要回答的问题", "当前做法", "输出"],
        ["Codex 实际发起了什么动作", "记录 app-server item 和生命周期状态", "按 seq 回放，保留 exit code 与失败状态"],
        ["Hook 与工具是否属于同一次调用", "只接受显式 tool_use_id 的精确匹配", "CORRELATES_WITH 及证据字段"],
        ["哪个动作碰了哪个函数", "命令范围、before/after diff 与函数区间相交", "READS / WRITES / MODIFIES"],
        ["目标程序实际执行了什么", "显式启用 Python profile 或 C 插桩", "EXECUTES / CALLS 与 activation"],
        ["两次运行从哪里开始不同", "去掉易变字段后按语义动作对齐", "similarity、首个分歧和逐项差异"],
        ["当前请求大约已消耗多少 Token", "请求边界输入 + 流式已观察输出 + 演示 seed/会话内残差", "lower bound、p50/p90 与完成 Usage 对账"],
    ], [45 * mm, 73 * mm, CONTENT_W - 118 * mm], font_size=8.2))
    story.append(heading("1.2　交互版怎么使用", 2))
    story.append(para(
        f'终端 1 在待观察目录运行 {mono("codexscope monitor --file-audit auto --os-audit auto")}，也可以用 {mono("-C /path/to/workspace")} 指定目录。两个 auto 后端启动失败时都允许 Codex 会话继续，并把状态记为 unavailable。需要把缺口当作整次 run 失败时，分别改用 {mono("--file-audit inotify")} 和 {mono("--os-audit strace")}。monitor 就绪后会打印 run 目录、Unix socket 和 attach 命令。终端 2 运行 {mono("codexscope attach")}；需要传给 Codex 的参数放在 {mono("--")} 后。'
    ))
    story.append(data_table([
        ["终端", "命令", "作用"],
        ["1：监控", mono("codexscope monitor -C /path/to/workspace --file-audit auto --os-audit auto"), "启动网关、路径观察和 app-server 进程树审计"],
        ["2：Codex", mono("codexscope attach"), "读取活动监控登记，启动普通 Codex TUI"],
        ["结束", "退出 TUI；终端 1 按 Ctrl-C", "排空记录、停止子进程并生成 timeline.html"],
    ], [24 * mm, 72 * mm, CONTENT_W - 96 * mm], font_size=7.9))
    story.append(para(
        f'{mono("attach")} 最终执行的命令等价于 {mono("codex --remote unix:///private/path/codexscope.sock -C /path/to/workspace")}。默认允许 TUI 退出后再连接；{mono("monitor --once")} 会在第一次连接断开后结束。'
    ))
    story.append(para(
        f'文件观察默认关闭。启用后，create、modify、close-write、attrib、delete 和 move 通知写入 {mono("raw/filesystem.jsonl")}；{mono("--file-audit-max-events")} 默认限制为 100000 条。短暂创建后删除的文件即使没有留下可快照内容，原始路径事件仍可保留。事件窗口触发的后续扫描只表示“随后观察到字节变化”，不会自动写成某个工具的确定写入。'
    ))

    story.append(heading("1.3　PID、文件访问和网络系统调用", 2))
    story.append(para(
        f'{mono("--os-audit auto")} 用 strace 包裹私有 app-server，并跟随 fork、clone 与 exec 后代。原始记录写入 {mono("raw/os_audit.jsonl")}，默认最多 200000 条且不超过 64 MiB；{mono("os_audit_summary.json")} 记录解析错误、未完成调用和限额情况。事件包含 PID、TID、PPID、进程名、syscall、访问类型、路径或网络端点、fd、字节数、返回值、errno 与耗时。'
    ))
    story.append(para(
        "read、write、send 和 recv 的缓冲区正文不会进入 strace 输出；报告能看到传输了多少字节，不能看到加密连接里的请求正文。open/stat/access 提供只读或元数据访问证据，read/pread/readv 提供实际读取字节数。进程树内的后台任务即使晚于工具窗口退出，仍由同一个 strace 实例跟踪。时间窗关联只写 CORRELATES_WITH，不把时间接近说成因果。"
    ))
    story.append(para(
        f'如果需要保留 Codex 主动暴露的 reasoning 事件，可再加 {mono("--capture-surfaced-reasoning")}。该选项会请求 {mono("show_raw_agent_reasoning=true")} 并仅对协议中明确标为 reasoning 的消息放宽正文保留；凭据脱敏仍执行。模型没有通过 app-server 暴露的隐藏思维链无法采集，也不会用摘要冒充。'
    ))

    story.append(heading("1.4　透明网关与观测边界", 2))
    story.append(data_table([
        ["路径", "实际流向", "CodexScope 做什么"],
        ["终端 2", "Codex TUI → public UDS WebSocket", "attach 只负责解析活动 socket 并启动 TUI"],
        ["网关", "public UDS ↔ private backend UDS", "原始 JSON 字符串双向转发；另存带 seq、connection_id 和时间的副本"],
        ["终端 1", "private UDS → Codex app-server", "跟踪 thread / turn / item、Token 用量和工作区变化"],
    ], [25 * mm, 70 * mm, CONTENT_W - 95 * mm], font_size=7.8))
    story.append(para(
        "审批请求和 TUI 的选择按原始消息转发，监控器不批准、拒绝或修改请求。持久化发生在消息副本上：默认只保留 prompt 的 SHA-256 和长度，凭据字段与常见密钥会脱敏；--include-sensitive 只放宽正文保留，凭据脱敏仍执行。raw 协议、命令输出、系统路径、网络端点和源码快照都可能敏感，应留在私有 run 目录。inotify 提供工作区路径通知，strace 提供进程树内的系统调用证据；两者都不是用户意图或模型内部推理。"
    ))
    story.append(para(
        "交互 monitor 不要求 clean Git。dirty 仓库读取 tracked 和 non-ignored untracked 文件的当前字节；non-Git 目录从启动时的工作区建立 baseline，并跳过常见依赖、缓存和构建目录。交互状态按 connection、thread 和 turn 分开记录。网关在可写 item 完成时先保存工具边界；文件观察扫描不会抢先推进仍在运行工具的归属状态。多个可写工具重叠时，未声明的扫描变化保留为并发歧义观察；后台事件和无法唯一关联的变化也不会硬归给最近的工具。queue overflow、watch limit、记录上限、观察器死亡或窗口丢失会进入 manifest、summary 和 HTML 告警。"
    ))

    story.append(heading("1.5　实时 Token 观测闭环", 2))
    story.append(para(
        "显式传入 --request-token-tap-upstream 后，monitor 为子 app-server 创建回环 HTTP/SSE relay，在不归档正文的前提下观察已组装完整的 Responses 请求。instructions、input/history items、tool schemas、stored prompt references 和 output schema 按模型 tokenizer 本地计数；无匹配 tokenizer 时降级为显式标记的字符启发式估算。"
    ))
    story.append(para(
        "输出侧把流式可见文本和模型产生的 tool-call arguments 计入已观察下界，不把本地工具 stdout 当作当前模型输出。ResidualCalibrator 启动时使用内置演示 seed [38,45,49,52,58,66,78]，之后只在当前会话中用 tokenizer/logprob-backed 完成对账样本更新。当前没有按 provider/model/reasoning/tool-mode 分桶，也不跨 run 持久化，因而冷启动区间是演示性先验。完成事件到达后切换为供应商报告的 input/output/cached/reasoning/total，并保留当前运行内的误差和覆盖率样本。"
    ))
    story.append(data_table([
        ["显示值", "证据来源", "可支持的解释"],
        ["输入本地估算", "请求的文本可观部分", "多模态或远程上下文不可观时是部分估算，不保证为数学下界"],
        ["输入预检总量", "/responses/input_tokens", "供应商报告总量，不是 CodexScope 独立复算"],
        ["多模态差分", "full 与 text-only 两次预检", "派生差分，不是逐文件拆分"],
        ["已观察输出", "visible text + model-authored tool arguments", "当前模型输出下界"],
        ["p50/p90 累计区间", "已观察输出 + 演示 seed/当前会话残差", "未分桶、未跨 run 持久化；是截至现在的累计估计，不是剩余长度预测"],
        ["完成 Usage", "provider/app-server 完成事件", "供应商报告的最终结算基准"],
    ], [44 * mm, 61 * mm, CONTENT_W - 105 * mm], font_size=7.7))

    story.append(heading("1.6　多模态预检、并发与隐私边界", 2))
    story.append(para(
        "relay 识别 PDF/file、image 和 audio 块，先发布不含二进制正文的本地估算，再后台并行请求供应商总量；生成不等待计数。成功结果按 request ID 替换局部值，延迟的旧 request 结果被忽略。端点不可用、不兼容或超时时，生成 fail-open 继续，界面保留本地估算并标记 unavailable。"
    ))
    story.append(callout(
        "隐私与网络代价",
        "回环 relay 在进程内存中会接收并转发 Authorization header，但只转发给已配置的同一上游 origin，不写入证据文件。OAuth image smoke 脚本不打开凭据库，不导出或落盘 OAuth 凭据。live_status 只保留数值、状态、时延、模态个数和质量标签。内联 PDF 可能为预检和生成各发送一次；当前 relay 也不使用 HTTP_PROXY/HTTPS_PROXY。",
        color=RED,
        background=LIGHT_RED,
    ))

    story.append(heading("1.7　当前主流程", 2))
    story.append(data_table([
        ["步骤", "处理内容", "主要产物"],
        ["1", "记录工作区与协议元数据；Git 存在时同时记录 commit、branch 和 dirty 状态", "manifest.json / environment.json"],
        ["2", "采集 app-server、可选 Hook / runtime / inotify / strace，并在动作或事件窗口后保存快照", "raw/*.jsonl / snapshots/"],
        ["3", "合并生命周期并处理不完整、失败和精确关联", "events.jsonl / normalization_summary.json"],
        ["4", "解析命令、比较版本、映射静态或运行时函数", "enriched.json"],
        ["5", "按证据生成动作、文件、函数与测试关系", "provenance_graph.json / summary.json"],
        ["6", "渲染单次报告，或对齐两次 run", "timeline.html / comparison.html"],
    ], [14 * mm, 57 * mm, CONTENT_W - 71 * mm], font_size=8.0))

    story.append(heading("2　Hook 是怎么接进去的", 1))
    story.append(heading("2.1　配置方式和 demo 实际来源", 2))
    story.append(para(
        "仓库用 config/hooks.toml.example 展示 Pre 和 Post 的配置；本次 demo 的 app-server 原始事件记录的实际 sourcePath 是 ~/.codex/hooks.json。两边都让 Pre 和 Post 执行同一个轻量 collector：Codex 把回调 JSON 放到 stdin，collector 不向 stdout 写控制信息，只负责落盘。matcher=* 匹配所有进入 PreToolUse/PostToolUse 通道的工具调用，它不是操作系统级的全量 Hook。timeout 设为 3 秒，避免记录程序长时间占住工具调用。"
    ))
    add_code(story, "config/hooks.toml.example", 25, 31, "代码 1　PreToolUse 配置")
    add_code(story, "config/hooks.toml.example", 41, 47, "代码 2　PostToolUse 配置")
    story.append(para(
        f'{mono("↳")} 是 PDF 对过长源码行的换行标记，不属于仓库代码；代码框左侧保留原文件行号。',
        BODY_SMALL,
    ))
    story.append(heading("2.2　一次工具调用会经过什么", 2))
    story.append(Diagram(102, hook_lifecycle_diagram))
    story.append(caption("图 1　一次 Codex 工具调用的 Pre / Tool / Post 顺序"))
    story.append(para(
        "Pre 发生在工具执行前，里面有 tool_name、tool_input 和 tool_use_id；Post 发生在执行后，增加 tool_response，并保留相同的 tool_use_id。这个 ID 是配对的关键，不能只靠时间邻近判断哪两条记录属于同一次调用。"
    ))
    story.extend(literal_code_block(
        '''PreToolUse
{
  "tool_name": "Bash",
  "tool_use_id": "tool_hJ4OnP2RvrSjbzh0PMbd6bbY",
  "tool_input": {"command": "sed -i … main.py"}
}

PostToolUse
{
  "tool_name": "Bash",
  "tool_use_id": "tool_hJ4OnP2RvrSjbzh0PMbd6bbY",
  "tool_response": ""
}''',
        "记录摘录 1　demo 中同一次 sed 调用的 Pre / Post 字段（命令已缩写）",
    ))
    story.append(heading("2.3　demo 收到了哪些回调", 2))
    story.append(data_table([
        ["Hook 名称", "条数", "用途"],
        ["SessionStart", str(data["hook_counts"]["SessionStart"]), "记录会话开始"],
        ["UserPromptSubmit", str(data["hook_counts"]["UserPromptSubmit"]), "记录用户提交任务"],
        ["PreToolUse", str(data["hook_counts"]["PreToolUse"]), "记录 5 次工具调用的输入"],
        ["PostToolUse", str(data["hook_counts"]["PostToolUse"]), "记录 5 次工具调用的返回"],
        ["Stop", str(data["hook_counts"]["Stop"]), "记录本轮停止"],
        ["合计", str(data["raw_hooks"]), "13 次真实回调"],
    ], [55 * mm, 22 * mm, CONTENT_W - 77 * mm], font_size=8.3))
    story.append(para(
        "这 13 条是 hook spool 中实际落下来的记录。app-server 里还能看到同一批 hook 的 completed 消息，那是同一件事的另一份观察，不应算成 26 次 Hook。"
    ))

    story.append(heading("3　Collector 怎么把回调写进文件", 1))
    story.append(heading("3.1　stdin JSON 到一条记录", 2))
    story.append(para(
        "collector 每次只处理一个回调。输入受大小限制，解析为 JSON object 后加入 source、系统时间（wall_time_ns）和单调时间（monotonic_ns）。常用关联字段会提升到顶层，payload 经脱敏和预算截断后保留；一个回调写成一行 JSONL。"
    ))
    add_code(story, "src/codexscope/hook_collector.py", 37, 52, "代码 3　读取并检查 stdin JSON")
    add_code(story, "src/codexscope/hook_collector.py", 55, 86, "代码 4　生成带时间和来源的 Hook 记录")
    story.append(heading("3.2　为什么要加文件锁", 2))
    story.append(para(
        "实际接入后有一个很直接的问题：每次 Hook 都会启动一个 collector 进程，前后两个工具也可能很快接连触发。如果都用普通文本 append，多个进程的内容有机会交叉。现在写入用 O_APPEND 打开文件，再用 flock 包住一整行的写入；同时拒绝符号链接和非普通文件。"
    ))
    add_code(story, "src/codexscope/storage.py", 67, 92, "代码 5　多个 Hook 进程安全追加同一个 JSONL")
    story.append(heading("3.3　记录失败不能卡住 Codex", 2))
    story.append(para(
        "本配置中的 command hook 同步执行。如果路径没配好、磁盘不可写或 JSON 不合法，采集失败不应该让 Codex 的工具调用跟着失败。因此日常运行默认返回 0；只有安装检查和测试才开 --strict，让错误显式返回非零。默认模式会静默吞掉采集异常，只能从记录缺失或两路数据不一致发现问题，不能直接得到失败原因。"
    ))
    add_code(story, "src/codexscope/hook_collector.py", 132, 151, "代码 6　默认 fail-open，strict 模式用于检查")

    story.append(heading("4　原始 Hook 怎么变成页面事件", 1))
    story.append(heading("4.1　两类数据各自负责什么", 2))
    story.append(Diagram(116, hook_pipeline_diagram))
    story.append(caption("图 2　Hook spool 与 app-server 两路记录进入统一事件列表"))
    story.append(para(
        "app-server 是动作主线，提供 command item、状态、exit code、commandActions 和触发工作区扫描的 item/completed；hook spool 记录 Pre/Post 的输入与返回。当前 normalizer 只在显式 tool_use_id 精确匹配 app-server item ID、且 thread/turn scope 兼容时建立带证据的关联；两份原始观测仍分别保留。runner 启动子进程时把 hooks.jsonl 路径放进 CODEXSCOPE_HOOK_SPOOL，让本次 run 中已启用且受信任的 collector 写入对应 spool。"
    ))
    add_code(story, "src/codexscope/runner.py", 400, 414, "代码 7　启动子进程时传入 Hook spool 路径")
    story.append(heading("4.2　Hook 记录的归一化", 2))
    story.append(para(
        "normalize_hooks 不改写原始 payload，而是从中取出 session、turn、hook 名、tool 和 cwd，生成统一事件。hook spool 的输入记录只有一个采集时间点，所以这里把开始和结束设成同一个值；app-server 的 hook/started 与 hook/completed 是另一类记录，可以提供 handler 持续时间。action_type 记为 hook_input。格式兼容逻辑集中在 normalize_hooks，页面只依赖 CanonicalEvent 字段。"
    ))
    add_code(story, "src/codexscope/normalize.py", 923, 989, "代码 8　把一条 Hook JSON 转成 CanonicalEvent")
    story.append(callout(
        "当前代码可配对，固定 demo 尚未重处理",
        f'原始 payload 已经有 {mono("tool_use_id")}；demo 的 5 组 Pre / Post 与 5 个 command item ID 也全部一致。当前 normalizer 在 scope 兼容时会生成带证据和置信度的 CORRELATES_WITH。报告附带的历史 enriched、graph 和页面仍保留旧结果，UI 聚合也尚未完成。',
    ))
    story.append(heading("4.3　统一排序", 2))
    story.append(para(
        "Hook spool 和 app-server envelope 都记录单调时钟，归一化时分别兼容 monotonic_ns 和 mono_ns。合并后先按单调时间排，再用 wall time、source 和 source_seq 保证相同时间下顺序稳定，最后重新编号。这个编号用于回放顺序；它不表示两个相邻事件一定有因果关系。demo 合并后是 45 条页面事件，其中 app-server 32 条、hook spool 13 条。"
    ))

    story.append(heading("5　工具调用怎么定位到源码函数", 1))
    story.append(para(
        "函数名不是 Hook 直接传进来的。Hook 和 app-server 先说明工具做了什么，后面再按“读”和“写”分别处理：读操作从命令中恢复文件和行范围；写操作比较工具执行前后的文件内容，找出改动行；最后用 tree-sitter 建立函数范围索引，把行号对应到函数。",
        LEAD,
    ))
    story.append(Diagram(126, function_mapping_diagram))
    story.append(caption("图 3　读取和写入定位函数时使用的不同信息"))
    story.append(heading("5.1　读操作：命令 → 文件范围", 2))
    story.append(para(
        "优先使用 Codex app-server 给出的 commandActions，因为它已经把命令拆成结构化动作。没有可用 action 时，再解析 cat、head、tail、sed -n、rg、grep 等常见 shell 命令。每个推断结果都保留来源；例如 demo 的 cat main.py 由结构化 action 得到，cat 与 python 拼接的复合命令则走 shell fallback。"
    ))
    add_code(story, "src/codexscope/commands.py", 464, 500, "代码 9　commandActions 优先，shell 解析作为后备")
    story.append(heading("5.2　写操作：文件前后版本 → 改动行", 2))
    story.append(para(
        "sed -i 直接修改工作区时，app-server 没有生成 fileChange 事件。因此在 item/completed 后扫描工作区，把当前文件 hash 与上一次状态比较。只要内容摘要或文件类型变化，就保存 before / after。明确 item identity 能唯一匹配时，变化才挂到对应动作；否则作为 workspace_reconcile 保留。demo 的 sed 有唯一匹配，因而能找到 main.py 第 2 行的变化。"
    ))
    add_code(story, "src/codexscope/snapshots.py", 349, 365, "代码 10　按 digest 与文件类型找出变化路径")
    story.append(heading("5.3　行号 → 函数", 2))
    story.append(para(
        "SymbolIndex 先用 tree-sitter 解析 Python、C 和 C++；解析库不可用或抛出受控异常时，才走 Python ast 或 C/C++ 的正则与花括号计数。每个函数都有 start_line 和 end_line。写入是若干改动点：若一行同时落在外层函数和内层函数中，选择范围最小的那个；读取是一个区间，返回与该区间相交的所有函数。"
    ))
    add_code(story, "src/codexscope/symbols.py", 32, 65, "代码 11　写入取最小包围函数，读取取全部相交函数")
    story.append(data_table([
        ["demo 动作", "恢复到的范围", "函数结果", "来源"],
        [mono("cat main.py"), "main.py 全文件", mono("READS hello"), "commandActions + 函数索引，0.98"],
        [mono("sed -i ... main.py"), "第 2 行变化", mono("MODIFIES hello"), "hash/diff + 函数索引，0.93"],
        [mono("cat main.py && python ..."), "main.py 全文件", mono("READS hello"), "shell fallback + 函数索引，0.82"],
    ], [54 * mm, 39 * mm, 38 * mm, CONTENT_W - 131 * mm], font_size=7.6))
    story.append(para(
        "这里的 0.98、0.93、0.82 是代码里给不同信息来源设置的等级，用来区分结果是结构化字段、文件内容变化还是 shell 文本推断；它们不是经过统计校准的准确率。"
    ))

    story.append(heading("6　可视化页面怎么做", 1))
    story.append(heading("6.1　页面使用精简的展示数据", 2))
    story.append(Diagram(104, html_report_diagram))
    story.append(caption("图 4　从处理结果到单文件 timeline.html"))
    story.append(para(
        "渲染前先把内部事件转成 display DTO，只保留页面需要的 event_id、seq、状态、operation、文件和函数等字段，并限制字符串和数组长度。这样 HTML 的字段比较稳定，也不会因为 raw payload 很大而把页面撑爆。原始 tool_input、tool_response 仍在私有 JSONL 中；当前页面还没有提供展开查看。"
    ))
    add_code(story, "src/codexscope/render.py", 33, 68, "代码 12　页面事件使用显式字段列表")
    story.append(heading("6.2　筛选和时间条在浏览器里完成", 2))
    story.append(para(
        "timeline.html 内嵌数据、CSS 和 JavaScript，不需要后端服务。加载后先收集事件类型和状态生成下拉框；每次搜索或筛选时重新遍历 events，计算相对开始位置和持续时间，再生成事件卡片。函数表按 path + name 汇总 reads、writes 和 event 数。"
    ))
    add_code(story, "src/codexscope/render.py", 547, 570, "代码 13　前端筛选与相对时间定位")
    story.append(heading("6.3　Hook 回调视图", 2))
    story.append(para(
        "下面是固定 demo 生成的 timeline.html，筛选条件为 hook_input。页面按 seq 显示 SessionStart、UserPromptSubmit 以及交替出现的 PreToolUse / PostToolUse。卡片只显示 Hook 名和工具，还看不到 tool_input、tool_response 与 tool_use_id。固定 demo 的 enriched/graph 也是关联逻辑加入前生成的历史产物；用当前版本重新 process 后才会写出精确关联。卡片里的 1970 时间来自另一个已确认的问题：页面把 monotonic_ns 当成 Unix 时间格式化；事件顺序仍以 seq 为准。"
    ))
    hook_screenshot = HERE / "assets" / "timeline_hooks.png"
    if not hook_screenshot.exists():
        raise FileNotFoundError(f"missing report screenshot: {hook_screenshot}")
    hook_image = RLImage(str(hook_screenshot))
    hook_image.drawWidth = CONTENT_W
    hook_image.drawHeight = CONTENT_W * 1800 / 1440
    story.append(hook_image)
    story.append(caption("图 5　demo 的 Hook 输入事件；筛选条件为 hook_input"))

    story.append(heading("6.4　命令与函数视图", 2))
    story.append(para(
        "同一个页面把类型改成 command_execution 后显示 5 条命令；第四条是 failed，读取或修改 hello 源码范围的命令会带函数标签。页面下半部分给出 hello 的 reads / writes 统计和关系边表。"
    ))
    command_screenshot = HERE / "assets" / "timeline_commands.png"
    if not command_screenshot.exists():
        raise FileNotFoundError(f"missing report screenshot: {command_screenshot}")
    timeline_image = RLImage(str(command_screenshot))
    timeline_image.drawWidth = CONTENT_W
    timeline_image.drawHeight = CONTENT_W * 1800 / 1440
    story.append(timeline_image)
    story.append(caption("图 6　demo 的命令和函数视图；筛选条件为 command_execution"))

    story.append(heading("6.5　运行时函数追踪", 2))
    story.append(para(
        "生命周期 Hook 记录工具边界，静态映射记录源码范围。运行时后端单独记录目标程序进入和退出的项目函数，因此 executed_functions 与静态 affected_functions 始终分开。"
    ))
    story.append(data_table([
        ["后端", "接入方式", "记录内容", "明确不记录"],
        ["Python", "runner 注入 sitecustomize；sys/threading.setprofile", "repo-local frame enter/exit、activation、最近 tracked parent、进程/线程和双时钟", "参数、locals、返回值、异常文本；不处理 c_call/c_return"],
        ["C/C++", "目标 translation unit 使用 -finstrument-functions；链接 supplied runtime", "真实 callback enter/exit、模块地址、load bias、symbol 和 activation parent", "未重新编译的 binary；fully static ELF；业务成功/返回值"],
    ], [20 * mm, 53 * mm, 61 * mm, CONTENT_W - 134 * mm], font_size=7.1))
    story.append(para(
        "采集链路是 runner 创建私有 Unix datagram socket，向 Codex 子进程注入 root、socket、run ID 和限额；目标进程只做非阻塞 telemetry send，collector 是 raw/functions.jsonl 的唯一写者。采集结束后 normalizer 按 process_instance_id、runtime_thread_id 和 activation_id 配对，再做 C/ELF 离线符号化、父调用恢复和命令时间关联。"
    ))
    story.append(Diagram(104, lambda c, w, h: runtime_trace_diagram(c, w, h)))
    story.append(caption("图 7　运行时函数追踪从目标 callback 到 provenance graph 的数据链"))
    story.append(Preformatted(
        "# Python\n"
        "codexscope run --repo /clean/worktree \\\n"
        "  --prompt \"Execute python3 trace_smoke.py exactly once.\" \\\n"
        "  --out /private/runs/python-trace --function-trace python\n\n"
        "# C/C++：先把目标按 -finstrument-functions 编译并链接 runtime\n"
        "codexscope runtime-c-files --out /private/build/codexscope-runtime\n"
        "codexscope run --repo /clean/worktree \\\n"
        "  --prompt \"Run ./build/app with the reproducer.\" \\\n"
        "  --out /private/runs/c-trace --function-trace c",
        CODE,
    ))
    story.append(para(
        "命令层面的 run 会在采集结束后自动 process；函数 activation 目前只写入 events.jsonl、enriched.json 和 provenance_graph.json，timeline.html 与 compare 刻意排除它们，避免高频调用淹没动作级报告。查看 runtime_function_calls 时还要区分 status=completed 与 incomplete：前者表示 enter/exit 配对，不能把任一函数 event 解释为业务成功。"
    ))
    story.append(data_table([
        ["边界", "当前实现的含义"],
        ["调用栈", "同一 backend/进程实例/线程中的最近 tracked activation 链，不是完整混合 Python/native traceback；未插桩 frame 会折叠。"],
        ["命令关联", "只使用唯一时间窗口：strict containment 置信度 0.75，唯一扩展 overlap 0.60，多候选不猜测。"],
        ["信任", "Linux 可用 peer PID 辅助校验，但函数名、地址和栈仍是 cooperative/self-reported；tamper_resistant=false。"],
        ["性能", "profile/callback 会改变时序；socket send 非阻塞不等于 callback 无开销；限额控制输出规模而非消除插桩成本。"],
        ["C 符号化", "当前面向动态 Linux/ELF；需要 -g 和处理时 PATH 中的 addr2line，运行期间不能替换 executable/DSO。"],
    ], [30 * mm, CONTENT_W - 30 * mm], font_size=7.6))

    story.append(heading("7　溯源图、产物与跨 run 比较", 1))
    story.append(heading("7.1　一次 run 会留下什么", 2))
    story.append(para(
        "原始记录、处理结果和页面数据分开放置。重新分析时读取 raw 与 snapshots；日常查看使用 summary、graph 和 HTML。HTML 经过白名单投影，不嵌入 prompt、命令输出、MCP 返回值或原始 payload。整个 run 目录仍应按私有数据保存。"
    ))
    story.append(data_table([
        ["层级", "主要文件", "用途"],
        ["采集证据", "raw/appserver.jsonl、hooks.jsonl、functions.jsonl、filesystem.jsonl、os_audit.jsonl", "保留经脱敏和大小限制后的原始观测"],
        ["版本证据", "snapshots/baseline、items、index.jsonl", "保存 Git 基线和动作后的内容版本"],
        ["统一结果", "events.jsonl、enriched.json、summary.json", "生命周期、函数映射、测试语义和运行指标"],
        ["关系与查看", "provenance_graph.json、timeline.html", "保留关系证据；提供动作级离线页面"],
    ], [32 * mm, 72 * mm, CONTENT_W - 104 * mm], font_size=7.8))
    story.append(heading("7.2　溯源图怎样表达结论", 2))
    story.append(para(
        "图中有动作、Hook、进程、文件、网络端点、函数和测试节点。系统调用可生成 READS、WRITES、CONNECTS_TO、SENDS_TO、RECEIVES_FROM、SPAWNS 与 EXECUTES_PROCESS；失败调用使用 ATTEMPTS_*。命令、快照差异和函数区间仍提供 MODIFIES 等高层语义。CORRELATES_WITH 只表示两份证据对应，不宣称因果。测试从 failed 变为 passed 时，系统会列出中间修改候选，并明确标记 inferred_not_proven。"
    ))
    story.append(callout(
        "证据分数怎么读",
        "1.0 通常对应协议 ID、结构父子或直接状态；较低分数用于 shell 文本、时间窗口和行到函数映射。它们是代码中设置的证据等级，没有经过统计校准，不能当成准确率或概率。",
    ))
    story.append(heading("7.3　两次运行怎样比较", 2))
    story.append(para(
        "codexscope compare 会去掉 ID、时间和 duration，规范 cwd、临时目录、命令参数与补丁指纹，再按语义动作顺序对齐。结果包括匹配率、首个分歧和逐项差异。Git commit、prompt hash、模型、Codex 版本、配置、协议 schema、终态、runtime、file-audit 或 os-audit 配置与丢失状态不一致时会写入警告，但不会中止比较。高频 runtime activation 和 os_syscall 暂不参与对齐；它们留在各自 run 的证据包中。"
    ))
    story.append(callout(
        "当前验证范围",
        "比较、测试转变和多种图边已有自动化测试，但固定 demo 只有一个 run，也没有真实 pytest 转变。因此报告不拿这个 demo 证明跨 run 稳定性或修复归因。",
    ))

    story.append(heading("8　最小 Demo 跑出来了什么", 1))
    story.append(heading("8.1　任务", 2))
    story.append(para(
        "demo 仓库里只有 main.py，任务是把 hello() 的返回值从 world 改成 hello world，并运行脚本。这个例子规模很小，目的只是把 Hook、命令状态、文件变化、函数定位和页面连起来检查一遍。"
    ))
    story.append(para(
        "这批派生产物使用旧的 schema 1.0，且没有启用 runtime；当前 canonical schema 已是 1.2。下面的数字用于核对早期 app-server、Hook 和静态映射链路，不代表现版运行时后端的端到端结果。",
        BODY_SMALL,
    ))
    story.append(data_table([
        ["环境", "值"],
        ["固定 demo 生成版本", "0.2.0"],
        ["Python", "3.11.9"],
        ["Codex CLI", escape(str(manifest["codex_version"]))],
        ["model", mono(str(manifest["model_resolved"]))],
        ["运行时间", f'{manifest["duration_ms"] / 1000:.3f} s'],
    ], [52 * mm, CONTENT_W - 52 * mm], font_size=8.4))
    story.append(heading("8.2　Codex 实际执行的 5 条命令", 2))
    story.append(Diagram(102, timeline_diagram))
    story.append(caption("图 7　命令执行顺序和退出状态"))
    command_rows = [["seq", "命令", "exit", "这一步做了什么"]]
    descriptions = ["找 Python 文件", "读取 main.py", "替换返回值", "读取文件并尝试 python", "改用 python3"]
    for command, description in zip(data["commands"], descriptions):
        operation = str(command.get("operation") or "")
        if len(operation) > 78:
            operation = operation[:75] + "…"
        command_rows.append([
            str(command["seq"]),
            Paragraph(mono(operation), ParagraphStyle("CmdCell", parent=BODY, fontSize=6.2, leading=9.2, spaceAfter=0)),
            str(command.get("exit_code")),
            description,
        ])
    story.append(data_table(command_rows, [14 * mm, 105 * mm, 15 * mm, CONTENT_W - 134 * mm], font_size=7.4))
    story.append(Spacer(1, 7))
    story.append(callout(
        "第 4 条为什么失败",
        f'原始输出是 {mono("zsh:1: command not found: python")}，exit code 127。它说明 zsh 无法解析 {mono("python")} 命令；仅凭这条输出不能区分解释器未安装，还是可执行文件不在 PATH。文件修改此前已经完成，随后换成 {mono("python3 main.py")} 后 exit 0。脚本只定义函数，没有调用和断言，因此这个 exit 0 只能说明解释器成功加载文件，不能说 hello() 的返回值已经通过测试。',
    ))
    story.append(heading("8.3　sed 这一步怎样对应起来", 2))
    story.append(Diagram(106, sed_sequence_diagram))
    story.append(caption("图 8　sed 调用附近的 Hook 与 command 事件"))
    story.append(para(
        "图中 5 条观测记录对应 Pre、command、Post 三个阶段。spool 的 Pre/Post payload.tool_use_id 与 command 的 item.id 都是 tool_hJ4OnP2RvrSjbzh0PMbd6bbY；app-server hook 的 run.id 仍作为 opaque ID，不会被拆解成 tool ID。当前 normalizer 会用显式 tool_use_id 生成 hook→command 关联。历史 demo 页面和 graph 仍分别显示这些事件，因为它们生成于关联逻辑加入之前；重新 process 后数据层会出现关联，但 UI 仍不会合并卡片。"
    ))
    story.append(heading("8.4　文件和函数结果", 2))
    code_cell = ParagraphStyle("CodeCell", parent=CODE, fontSize=7.4, leading=10.8)
    story.append(data_table([
        ["修改前", "修改后"],
        [
            Preformatted('def hello():\n    return "world"', code_cell),
            Preformatted('def hello():\n    return "hello world"', code_cell),
        ],
    ], [CONTENT_W / 2, CONTENT_W / 2], font_size=8.2))
    story.append(Spacer(1, 8))
    story.append(data_table([
        ["结果", "数值", "怎么得到的"],
        ["真实 Hook 回调", str(data["raw_hooks"]), "hooks.jsonl"],
        ["工具调用", str(summary["commands"]), "command_execution"],
        ["失败命令", "1", "exit 127"],
        ["app-server fileChange", str(summary["file_change_events"]), "本次 sed 没有上报"],
        ["工作区写入", str(summary["workspace_writes"]), "hash 扫描发现 main.py 改变"],
        ["源码区域读取", str(summary["function_reads"]), "hello 的行范围被读取命令覆盖 2 次"],
        ["函数修改", str(summary["function_modifications"]), "第 2 行落在 hello()"],
        ["页面事件", str(norm["event_count"]), f'app-server {norm["source_counts"]["app_server"]} + hook {norm["source_counts"]["hook"]}'],
    ], [49 * mm, 28 * mm, CONTENT_W - 77 * mm], font_size=8.1))
    story.append(para(
        "因此这个 demo 能直接说明的是：13 次 Hook 回调被保存；5 次 Bash 调用按顺序显示；其中 1 次失败；sed 对 main.py 的实际修改被发现，并定位到 hello()。它还不能说明复杂仓库里的函数定位准确率。"
    ))

    story.append(heading("9　还缺什么，下一步怎么做", 1))
    story.append(heading("9.1　当前缺口", 2))
    story.append(data_table([
        ["缺口", "目前表现", "处理方向"],
        ["Hook 页面没有聚合", "Pre、command、Post 仍是三张卡，详情字段未进入 DTO", "按精确关联折叠，并提供受限详情"],
        ["时间文字可能显示 1970", "页面把 monotonic_ns 当成 Unix 时间", "主轴显示相对时间；绝对时间使用 wall time"],
        ["剩余 Token 长度预测未实现", "当前 p50/p90 表示截至当前的累计消耗区间", "引入 remaining-length 模型，单独评估 MAE/MAPE/覆盖率"],
        ["残差校准未分桶且不持久化", "启动使用 7 个演示 seed，只在当前会话吸收 tokenizer/logprob-backed 对账样本", "按 provider/model/reasoning/tool-mode 分桶、持久化并评估冷启动与漂移"],
        ["多模态拆分粒度有限", "只有 full - text-only 总差分，无逐页/逐图/逐音频 Token", "若供应商无拆分，额外归因也必须标为估算"],
        ["跨供应商兼容性", "只在上游提供 Responses Token 计数端点时升级为预检总量", "建立 provider/model/endpoint 兼容矩阵与真实样本"],
        ["runtime 明细未完成", "高频 activation 仍不进 timeline / compare", "增加按进程和函数的专用视图"],
        ["固定 demo 太小", "只有两行 Python、5 次 Bash，未执行 hello()", "增加多文件 Python/C、patch、MCP、子代理和测试转变"],
        ["没有效果与成本数据", "尚无 precision/recall、丢失率和开销基准", "建立人工 ground truth，测量延迟、扫描量与大仓库表现"],
        ["交互版平台范围", "Unix-only、一个活动 TUI；app-server / remote 接口仍属实验性", "持续做 Codex CLI 版本兼容测试；另行设计 Windows 传输"],
        ["系统调用审计只覆盖进程树", "strace 有 PID，但无权观察启动前已存在的无关进程，也不是防篡改审计", "有明确需求和权限后再接 eBPF/auditd/fanotify 的整机后端"],
        ["OS 审计尚无开销基准", "strace 会改变时序；事件风暴可能触发上限", "测量真实 turn 延迟、CPU、日志体积和丢失率"],
        ["报告构建依赖未锁定", "本次 PDF 使用系统 ReportLab；当前主机没有 XeLaTeX", "增加 docs 可选依赖和干净环境构建检查"],
    ], [48 * mm, 59 * mm, CONTENT_W - 107 * mm], font_size=7.8))
    story.append(data_table([
        ["2026-08-11 验证口径", "结果", "说明"],
        [mono(".venv/bin/python -m pytest -q"), "290 passed, 3 skipped", "2026-08-11 clean-index 完整回归，25.77 秒；3 项 skip 为 opt-in Platform 三模态正式套件"],
        ["PDF Mock 完整请求链", "通过", "验证 relay、并发预检、fail-open、full/text-only/difference、Usage 对账和不持久化"],
        ["image/audio 本地覆盖", "部分", "只有模态检测/脱敏单测与外部 harness；无 PDF 同级的确定性 full/text-only/difference Mock 链"],
        ["Platform API-key PDF/image/audio 正式套件", "未执行", "OPENAI_API_KEY 缺失；三个 case 均 not_executed；组合 readiness 因独立 OAuth image smoke 而记录真实调用"],
        ["ChatGPT Codex OAuth image smoke", "真实生成成功，预检 fail-open", "GPT-5.6-sol / Codex CLI 0.147.0；final input 18,693 / output 5；/input_tokens unavailable，无 full/text-only/delta"],
        ["Codex CLI 0.144.1 + inotify/strace", "通过", "真实 initialize 采到 16899 条 syscall、46 个 PID、200 条网络事件；树外文件只有 inotify，无 PID"],
        ["surfaced reasoning 启动烟测", "通过", "真实 app-server 接受 show_raw_agent_reasoning；manifest 明示 hidden_chain_of_thought=false；未调用模型"],
        [mono(".venv/bin/python -m compileall -q src tests doc"), "通过", "检查源码、测试和报告生成脚本"],
    ], [61 * mm, 31 * mm, CONTENT_W - 92 * mm], font_size=7.6))
    story.append(para(
        "自动化回归覆盖协议客户端、透明网关、交互 monitor/attach、多轮与重连、审批透传、Token Usage 归约、Request Token Tap 和本地请求计数；PDF Mock 还覆盖供应商预检、full/text-only/difference、fail-open 和完成 Usage 对账。image/audio 当前只有模态检测/脱敏单测与外部 harness，不应并入 PDF Mock 端到端结论。其他测试覆盖快照、函数映射、真实 CPython/GCC 运行时追踪、语义对齐和报告最小化。确定性 Mock 只能证明实现与预期协议一致，不能证明当前账号、模型或自定义上游必然支持该端点，也不能替代真实项目误差与开销评测。",
        BODY_SMALL,
    ))
    story.append(para(
        "独立 OAuth image smoke 证明真实图像生成经 relay 成功，且计数端点不可用时能 fail-open。它不是三模态正式验收，也不证明供应商报告的多模态预检计数可用。本地输入估算 18,719 比最终 18,693 高 26，表明输入本地值不是严格数学下界。smoke 脚本没有打开凭证库，也没有导出或落盘 OAuth 凭据；但 relay 在进程内存中确实接收并转发了 Authorization header。",
        BODY_SMALL,
    ))
    story.append(heading("9.2　固定 demo 的解释边界", 2))
    story.append(bullet_list([
        "5 次工具调用都是 Bash，没有验证 apply_patch、MCP、子代理、权限请求或 compact。",
        "只有一个两行 Python 文件和一个函数；没有 C/C++ demo，也没有人工标注后的定位准确率。",
        "python3 main.py 不是测试，hello() 从未被调用；页面中的 Reads=2 表示两条读取命令覆盖了它的源码区间。",
        "固定 demo 没有启用 file-audit；其工作区变化仍来自 item 边界扫描，不能拿来证明 inotify 的召回率。",
        "启用 inotify 后可以保留更多短暂和后台路径事件；同时启用 os-audit 时，只有落在 app-server 后代进程树里的系统调用才带 PID。",
        "启用 os-audit 后，任意后代程序内部的 open/read/write/connect 等调用可以产生系统级 READS、WRITES 和网络边；进程树之外仍不可见。",
        "固定 demo 没有启用 os-audit，不能拿它证明 PID、只读访问或网络追踪效果。",
        "Codex CLI 0.144.1 的真实烟测验证 initialize、inotify 树外路径、strace 进程树、网络端点和 HTML 链路。另一次启动验证 surfaced-reasoning 配置可被 app-server 接受。两次都没有调用模型，不能替代完整审批、工具执行和模型 turn 的版本兼容测试。",
    ]))
    story.append(heading("9.3　下一步顺序", 2))
    story.append(Spacer(1, 12))
    story.append(bullet_list([
        "先修页面正确性：相对时间、Pre/command/Post 聚合和受限详情放在同一张调用卡中。",
        "在保持“累计估计”命名的前提下扩充多模态可视化，并单独研发、评估 remaining-length predictor。",
        "建立多文件基准：覆盖 Python/C、patch、MCP、子代理、并发/后台写入、文件只读、网络连接、事件风暴、失败测试与重测。",
        "用完整交互 turn 做 Codex CLI 版本兼容测试，再量化定位准确率、记录丢失和额外开销。",
    ]))
    story.append(heading("10　结论", 1))
    story.append(para(
        "CodexScope v0.5.0 已能旁路监控正常 Codex TUI，并形成“请求前输入估算/多模态预检——生成中已观察下界与 p50/p90 累计区间——完成后供应商 Usage 对账”的 Token 可观测闭环。可选 inotify 和 strace 仍提供工作区路径与 app-server 后代进程树证据。",
        LEAD,
    ))
    story.append(Spacer(1, 8))
    story.append(para(
        "现有 Token 能力必须按证据层级解读：本地值是估算，多模态 full - text-only 是派生差分，完成 Usage 是供应商报告的结算基准。它们不构成剩余长度预测，也不构成独立计费审计。固定溯源 demo 仍很小，Linux 证据、跨供应商预检、多 TUI 并发、runtime 专用页面，以及准确率、召回率和性能开销仍需更大规模验证。隐藏思维链不在可采集范围内。"
    ))
    story.append(heading("代码位置", 2))
    story.append(data_table([
        ["部分", "文件", "主要入口"],
        ["交互监控", mono("gateway.py / monitor.py / cli.py"), mono("UnixSocketGateway / monitor_codex / attach")],
        ["非交互运行", mono("appserver.py / runner.py"), mono("AppServerClient / run_codex_trace")],
        ["Hook 配置", mono("config/hooks.toml.example"), mono("PreToolUse / PostToolUse")],
        ["Hook 采集", mono("hook_collector.py"), mono("_read_stdin / build_record / main")],
        ["统一事件与完成 Usage", mono("normalize.py / live_status.py / model.py"), mono("normalize_run / set_token_usage / CanonicalEvent")],
        ["请求边界输入观测", mono("request_token_tap.py / monitor.py"), mono("RequestTokenTap / estimate_openai_request_input")],
        ["流式输出与残差区间", mono("proxy_usage.py / live_status.py"), mono("ProxyUsageMeter / ResidualCalibrator")],
        ["Token 仪表板", mono("templates/live_status.html"), mono("inflight_token_estimate / token_reconciliation")],
        ["命令分析", mono("commands.py"), mono("classify_command")],
        ["工作区变化", mono("snapshots.py"), mono("scan_after")],
        ["Linux 文件观察", mono("fswatch.py / monitor.py"), mono("InotifyWorkspaceObserver / file-audit windows")],
        ["Linux 进程树审计", mono("osaudit.py / monitor.py"), mono("StraceAuditCollector / os_audit.jsonl")],
        ["函数定位", mono("symbols.py"), mono("SymbolIndex")],
        ["运行时追踪", mono("function_trace.py / runtime_*"), mono("FunctionTraceCollector / normalize_function_rows")],
        ["溯源图", mono("provenance.py"), mono("build_provenance")],
        ["跨 run 比较", mono("align.py / cli.py"), mono("tokens_from_actions / align_tokens")],
        ["页面", mono("render.py"), mono("_display_event / render_timeline")],
    ], [42 * mm, 66 * mm, CONTENT_W - 108 * mm], font_size=7.9))
    story.append(Spacer(1, 8))
    story.append(para(
        "本报告的旧溯源 demo 数字在生成 PDF 时从 tests/fixtures/demo_run 读取并检查；Token 能力的状态以 2026-08-11 源码、自动化回归和单独列出的真实供应商验收为准，不与 7 月固定 demo 混为同一组证据。",
        BODY_SMALL,
    ))
    return story


def build() -> Path:
    data = load_demo_data()
    verify_demo(data)
    document = ReportDocTemplate(str(OUTPUT))
    document.multiBuild(build_story_v2(data))
    return OUTPUT


if __name__ == "__main__":
    print(build())
