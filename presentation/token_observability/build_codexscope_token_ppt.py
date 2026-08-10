#!/usr/bin/env python3
"""Build the CodexScope token-observability group-meeting deck.

The visual language follows the user-provided science-camp deck: 16:9, white
canvas, OPPOSans typography, cobalt accent, compact top navigation, thin rules,
and restrained light-gray content fields. All diagrams are editable PPT shapes.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Inches, Pt


ROOT = Path("/home/abc/zju")
WORK_DIR = ROOT / "codexscope/presentation/token_observability"
OUTPUT_DIR = WORK_DIR / "output"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
OUTPUT_PATH = OUTPUT_DIR / "final_presentation_cn.pptx"
DELIVERY_PATH = ROOT / "CodexScope-Token观测组会汇报.pptx"
LOGO_PATH = WORK_DIR / "reference_inspection/media/image2.png"

SLIDE_W = 13.333333
SLIDE_H = 7.5

FONT_REGULAR = "OPPOSans R"
FONT_BOLD = "OPPOSans B"
FONT_HEAVY = "OPPOSans H"

WHITE = "FFFFFF"
BLACK = "101828"
TEXT = "1D2939"
MUTED = "667085"
LINE = "D8DEE8"
SOFT = "F5F7FA"
BLUE = "0E3DBC"
NAVY = "173B63"
PALE_BLUE = "EEF3FF"
TEAL = "0B8389"
PALE_TEAL = "EAF6F6"
ORANGE = "D97706"
PALE_ORANGE = "FFF4E5"
GREEN = "287A4B"
PALE_GREEN = "EAF5EE"
RED = "B54747"
PALE_RED = "FDECEC"

SECTIONS = ["问题背景", "请求观测", "Token 估计", "对账边界"]


def rgb(value: str) -> RGBColor:
    return RGBColor.from_string(value.replace("#", ""))


def set_east_asian_font(run, name: str) -> None:
    rpr = run._r.get_or_add_rPr()
    for tag in ("a:latin", "a:ea", "a:cs"):
        element = rpr.find(qn(tag))
        if element is None:
            element = OxmlElement(tag)
            rpr.append(element)
        element.set("typeface", name)


def set_run_style(
    run,
    *,
    size: float,
    color: str = TEXT,
    font: str = FONT_REGULAR,
    bold: bool = False,
) -> None:
    run.font.name = font
    set_east_asian_font(run, font)
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.color.rgb = rgb(color)


def no_line(shape) -> None:
    shape.line.fill.background()


def add_text(
    slide,
    x: float,
    y: float,
    w: float,
    h: float,
    text: str,
    *,
    size: float = 14,
    color: str = TEXT,
    font: str = FONT_REGULAR,
    bold: bool = False,
    align=PP_ALIGN.LEFT,
    valign=MSO_ANCHOR.MIDDLE,
    margin: float = 0.02,
):
    box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = box.text_frame
    tf.clear()
    tf.word_wrap = True
    tf.margin_left = Inches(margin)
    tf.margin_right = Inches(margin)
    tf.margin_top = Inches(margin)
    tf.margin_bottom = Inches(margin)
    tf.vertical_anchor = valign
    p = tf.paragraphs[0]
    p.alignment = align
    p.space_before = Pt(0)
    p.space_after = Pt(0)
    p.line_spacing = 1.0
    run = p.add_run()
    run.text = text
    set_run_style(run, size=size, color=color, font=font, bold=bold)
    return box


def add_multiline(
    slide,
    x: float,
    y: float,
    w: float,
    h: float,
    lines: list[str],
    *,
    size: float = 14,
    color: str = TEXT,
    font: str = FONT_REGULAR,
    bold: bool = False,
    bullet: str | None = None,
    line_spacing: float = 1.12,
):
    box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = box.text_frame
    tf.clear()
    tf.word_wrap = True
    tf.margin_left = Inches(0.04)
    tf.margin_right = Inches(0.03)
    tf.margin_top = Inches(0.03)
    tf.margin_bottom = Inches(0.03)
    tf.vertical_anchor = MSO_ANCHOR.TOP
    for idx, line in enumerate(lines):
        p = tf.paragraphs[0] if idx == 0 else tf.add_paragraph()
        p.alignment = PP_ALIGN.LEFT
        p.space_before = Pt(0)
        p.space_after = Pt(5)
        p.line_spacing = line_spacing
        run = p.add_run()
        run.text = f"{bullet or ''}{line}"
        set_run_style(run, size=size, color=color, font=font, bold=bold)
    return box


def add_box(
    slide,
    x: float,
    y: float,
    w: float,
    h: float,
    *,
    fill: str = WHITE,
    line: str = LINE,
    radius: bool = True,
    line_width: float = 1.0,
):
    shape_type = MSO_SHAPE.ROUNDED_RECTANGLE if radius else MSO_SHAPE.RECTANGLE
    shape = slide.shapes.add_shape(
        shape_type, Inches(x), Inches(y), Inches(w), Inches(h)
    )
    shape.fill.solid()
    shape.fill.fore_color.rgb = rgb(fill)
    shape.line.color.rgb = rgb(line)
    shape.line.width = Pt(line_width)
    return shape


def put_shape_text(
    shape,
    text: str,
    *,
    size: float = 14,
    color: str = TEXT,
    font: str = FONT_REGULAR,
    bold: bool = False,
    align=PP_ALIGN.CENTER,
):
    tf = shape.text_frame
    tf.clear()
    tf.word_wrap = True
    tf.margin_left = Inches(0.08)
    tf.margin_right = Inches(0.08)
    tf.margin_top = Inches(0.04)
    tf.margin_bottom = Inches(0.04)
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    p = tf.paragraphs[0]
    p.alignment = align
    p.space_before = Pt(0)
    p.space_after = Pt(0)
    run = p.add_run()
    run.text = text
    set_run_style(run, size=size, color=color, font=font, bold=bold)
    return shape


def add_arrow(slide, x: float, y: float, w: float, h: float, color: str = BLUE):
    arrow = slide.shapes.add_shape(
        MSO_SHAPE.RIGHT_ARROW, Inches(x), Inches(y), Inches(w), Inches(h)
    )
    arrow.fill.solid()
    arrow.fill.fore_color.rgb = rgb(color)
    no_line(arrow)
    return arrow


def add_down_arrow(
    slide, x: float, y: float, w: float, h: float, color: str = BLUE
):
    arrow = slide.shapes.add_shape(
        MSO_SHAPE.DOWN_ARROW, Inches(x), Inches(y), Inches(w), Inches(h)
    )
    arrow.fill.solid()
    arrow.fill.fore_color.rgb = rgb(color)
    no_line(arrow)
    return arrow


def add_line(
    slide,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    *,
    color: str = LINE,
    width: float = 1.0,
):
    connector = slide.shapes.add_connector(
        MSO_CONNECTOR.STRAIGHT,
        Inches(x1),
        Inches(y1),
        Inches(x2),
        Inches(y2),
    )
    connector.line.color.rgb = rgb(color)
    connector.line.width = Pt(width)
    return connector


def add_dashed_vertical(slide, x: float, y: float, h: float, color: str = RED):
    step = 0.19
    dash_h = 0.09
    current = y
    while current < y + h:
        dash = slide.shapes.add_shape(
            MSO_SHAPE.RECTANGLE,
            Inches(x),
            Inches(current),
            Inches(0.025),
            Inches(min(dash_h, y + h - current)),
        )
        dash.fill.solid()
        dash.fill.fore_color.rgb = rgb(color)
        no_line(dash)
        current += step


def add_circle_label(
    slide,
    x: float,
    y: float,
    diameter: float,
    text: str,
    *,
    fill: str = BLUE,
    color: str = WHITE,
    size: float = 13,
):
    circle = slide.shapes.add_shape(
        MSO_SHAPE.OVAL, Inches(x), Inches(y), Inches(diameter), Inches(diameter)
    )
    circle.fill.solid()
    circle.fill.fore_color.rgb = rgb(fill)
    no_line(circle)
    return put_shape_text(
        circle, text, size=size, color=color, font=FONT_BOLD, bold=True
    )


def set_background(slide, color: str = WHITE) -> None:
    fill = slide.background.fill
    fill.solid()
    fill.fore_color.rgb = rgb(color)


def add_header(slide, *, section: int, title: str, page: int, source: str) -> None:
    set_background(slide)
    add_text(
        slide,
        0.35,
        0.13,
        2.4,
        0.36,
        "CODEXSCOPE",
        size=10.5,
        color=BLUE,
        font=FONT_BOLD,
        bold=True,
    )
    nav_x = [5.05, 6.94, 8.83, 10.72]
    for idx, label in enumerate(SECTIONS):
        if idx == section:
            tab = add_box(
                slide,
                nav_x[idx] - 0.08,
                0.0,
                1.78,
                0.66,
                fill=BLUE,
                line=BLUE,
                radius=False,
            )
            put_shape_text(
                tab,
                label,
                size=11.5,
                color=WHITE,
                font=FONT_BOLD,
                bold=True,
            )
        else:
            add_text(
                slide,
                nav_x[idx],
                0.13,
                1.55,
                0.34,
                label,
                size=11.5,
                color=TEXT,
                align=PP_ALIGN.CENTER,
            )
    add_line(slide, 0.35, 0.72, 13.0, 0.72, color=LINE, width=0.8)
    add_text(
        slide,
        0.35,
        0.84,
        2.3,
        0.28,
        SECTIONS[section],
        size=12,
        color=BLUE,
        font=FONT_BOLD,
        bold=True,
    )
    accent = slide.shapes.add_shape(
        MSO_SHAPE.CHEVRON, Inches(2.33), Inches(0.91), Inches(0.23), Inches(0.13)
    )
    accent.fill.solid()
    accent.fill.fore_color.rgb = rgb(BLUE)
    no_line(accent)
    add_text(
        slide,
        0.35,
        1.12,
        12.3,
        0.5,
        title,
        size=24,
        color=BLACK,
        font=FONT_HEAVY,
        bold=True,
    )
    add_line(slide, 0.35, 7.17, 13.0, 7.17, color=LINE, width=0.7)
    add_text(
        slide,
        0.35,
        7.2,
        10.5,
        0.2,
        source,
        size=7.5,
        color=MUTED,
    )
    add_text(
        slide,
        12.35,
        7.18,
        0.55,
        0.23,
        f"{page:02d}",
        size=8.5,
        color=BLUE,
        font=FONT_BOLD,
        bold=True,
        align=PP_ALIGN.RIGHT,
    )


def add_takeaway(slide, text: str, *, fill: str = PALE_BLUE, color: str = NAVY):
    band = add_box(
        slide,
        0.35,
        6.36,
        12.63,
        0.58,
        fill=fill,
        line=fill,
        radius=True,
    )
    bar = slide.shapes.add_shape(
        MSO_SHAPE.RECTANGLE,
        Inches(0.35),
        Inches(6.36),
        Inches(0.08),
        Inches(0.58),
    )
    bar.fill.solid()
    bar.fill.fore_color.rgb = rgb(BLUE)
    no_line(bar)
    add_text(
        slide,
        0.57,
        6.43,
        12.0,
        0.42,
        text,
        size=14,
        color=color,
        font=FONT_BOLD,
        bold=True,
    )
    return band


def add_notes(slide, text: str) -> None:
    slide.notes_slide.notes_text_frame.text = text.strip()


def add_cover(prs: Presentation) -> None:
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    set_background(slide)
    if LOGO_PATH.exists():
        slide.shapes.add_picture(
            str(LOGO_PATH), Inches(0.72), Inches(0.38), width=Inches(4.35)
        )
    add_line(slide, 0.72, 1.33, 2.0, 1.33, color=BLUE, width=3.0)
    add_text(
        slide,
        0.72,
        1.86,
        11.8,
        0.95,
        "CodexScope 实时 Token 观测",
        size=40,
        color=BLACK,
        font=FONT_HEAVY,
        bold=True,
    )
    add_text(
        slide,
        0.74,
        2.88,
        11.2,
        0.55,
        "从 Request Token Tap 到 Official Usage 对账",
        size=23,
        color=BLUE,
        font=FONT_BOLD,
        bold=True,
    )
    add_text(
        slide,
        0.74,
        3.62,
        10.8,
        0.44,
        "组会汇报  ·  CodexScope Token Observability",
        size=14,
        color=MUTED,
    )
    meta1 = add_box(
        slide, 0.72, 6.28, 5.75, 0.62, fill=SOFT, line="CDD3DC", radius=False
    )
    meta2 = add_box(
        slide, 6.85, 6.28, 5.75, 0.62, fill=SOFT, line="CDD3DC", radius=False
    )
    put_shape_text(
        meta1,
        "汇报人    陈圣友",
        size=12.5,
        color=TEXT,
        font=FONT_REGULAR,
        align=PP_ALIGN.LEFT,
    )
    put_shape_text(
        meta2,
        "内容    请求 Token 实时观测与对账",
        size=12.5,
        color=TEXT,
        font=FONT_REGULAR,
        align=PP_ALIGN.LEFT,
    )
    add_notes(
        slide,
        """
这次汇报主要介绍我在 CodexScope 中完成的实时 Token 观测功能。核心工作包括：在请求边界加入 Request Token Tap、对完整客户端请求做分组件 Tokenization、根据历史对账残差推断隐藏部分，并在 Provider 返回 Official Usage 后完成精确对账。
""",
    )


def add_problem_slide(prs: Presentation) -> None:
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    add_header(
        slide,
        section=0,
        title="抓到请求仍看不到 Provider 内部 Token",
        page=2,
        source="问题定义：API 请求边界与 Provider 内部 Tokenization",
    )
    left = add_box(slide, 0.6, 2.1, 2.8, 2.65, fill=PALE_BLUE, line=BLUE)
    put_shape_text(left, "客户端可见\n\nText / JSON\n完整 HTTP 请求", size=18, color=NAVY, font=FONT_BOLD, bold=True)
    add_arrow(slide, 3.5, 3.17, 0.7, 0.34, BLUE)
    provider = add_box(
        slide, 4.35, 1.87, 4.35, 3.12, fill=PALE_ORANGE, line=ORANGE
    )
    add_text(
        slide,
        4.65,
        2.03,
        3.75,
        0.42,
        "Provider 内部",
        size=18,
        color=ORANGE,
        font=FONT_BOLD,
        bold=True,
        align=PP_ALIGN.CENTER,
    )
    for idx, label in enumerate(["上下文展开", "特殊 Framing", "模型 Tokenizer"]):
        pill = add_box(
            slide,
            5.05,
            2.62 + idx * 0.68,
            2.95,
            0.48,
            fill=WHITE,
            line="E5B66E",
        )
        put_shape_text(pill, label, size=14, color=TEXT, font=FONT_BOLD, bold=True)
    add_arrow(slide, 8.85, 3.17, 0.7, 0.34, GREEN)
    right = add_box(slide, 9.7, 2.1, 2.98, 2.65, fill=PALE_GREEN, line=GREEN)
    put_shape_text(right, "Provider 生成\n\nToken ID 序列\n精确 Token 数", size=18, color=GREEN, font=FONT_BOLD, bold=True)
    add_dashed_vertical(slide, 4.06, 1.78, 3.5, RED)
    add_text(
        slide,
        3.25,
        1.62,
        1.75,
        0.28,
        "客户端观测边界",
        size=10,
        color=RED,
        font=FONT_BOLD,
        bold=True,
        align=PP_ALIGN.CENTER,
    )
    add_text(
        slide,
        0.7,
        5.27,
        12.0,
        0.45,
        "同一个网络请求在不同内部上下文、模型快照或 Tokenizer 下，可以产生不同的 Token 序列。",
        size=14,
        color=MUTED,
        align=PP_ALIGN.CENTER,
    )
    add_takeaway(slide, "Token ID 在 Provider 内部生成，网络请求只能提供客户端侧证据。")
    add_notes(
        slide,
        """
我最开始考虑通过网络抓包直接统计精确 Token，但抓包拿到的只是请求 JSON。真正的 Token ID 是 Provider 在展开远程上下文、添加消息或工具 Framing，并选择实际模型 Tokenizer 后才生成的。即使把 HTTPS 解密，也只能看到左侧的 API 请求，无法看到中间这些内部步骤。因此这里的限制不是抓包工具不够强，而是 Token 序列从来没有经过客户端网络。
""",
    )


def add_tap_slide(prs: Presentation) -> None:
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    add_header(
        slide,
        section=1,
        title="Request Token Tap 把观测点推进到请求边界",
        page=3,
        source="实现：src/codexscope/request_token_tap.py",
    )
    app = add_box(slide, 0.75, 1.95, 3.0, 1.05, fill=WHITE, line=BLUE)
    put_shape_text(app, "Codex App Server", size=17, color=NAVY, font=FONT_BOLD, bold=True)
    add_arrow(slide, 3.92, 2.3, 0.8, 0.34, BLUE)
    tap = add_box(slide, 4.95, 1.76, 3.35, 1.42, fill=BLUE, line=BLUE)
    put_shape_text(tap, "Request Token Tap\n本地 HTTP / SSE 中继", size=17, color=WHITE, font=FONT_BOLD, bold=True)
    add_arrow(slide, 8.48, 2.3, 0.8, 0.34, BLUE)
    provider = add_box(slide, 9.5, 1.95, 2.95, 1.05, fill=WHITE, line=BLUE)
    put_shape_text(provider, "Provider", size=17, color=NAVY, font=FONT_BOLD, bold=True)
    add_down_arrow(slide, 6.35, 3.25, 0.38, 0.55, TEAL)
    add_line(slide, 1.35, 4.28, 11.9, 4.28, color=TEAL, width=2.0)
    steps = [
        (1.15, "01", "完整请求捕获"),
        (4.1, "02", "分组件计数"),
        (7.25, "03", "质量与完整性标记"),
        (10.35, "04", "实时状态展示"),
    ]
    for x, number, label in steps:
        add_circle_label(slide, x, 4.02, 0.52, number, fill=TEAL, size=10.5)
        add_text(
            slide,
            x - 0.55,
            4.66,
            1.65,
            0.42,
            label,
            size=13.5,
            color=TEXT,
            font=FONT_BOLD,
            bold=True,
            align=PP_ALIGN.CENTER,
        )
    strip = add_box(slide, 0.75, 5.32, 11.7, 0.55, fill=SOFT, line=LINE)
    put_shape_text(
        strip,
        "请求 Body 保持语义不变   ·   正文与凭证不落盘   ·   SSE 响应边观察边透传",
        size=13,
        color=MUTED,
        font=FONT_REGULAR,
    )
    add_takeaway(slide, "Tap 获得的是已组装客户端请求；Provider 内部 Token 仍不可见。")
    add_notes(
        slide,
        """
针对这个边界，我没有继续做被动抓包，而是在 Codex App Server 和 Provider 之间加入可选的 Request Token Tap。App Server 把已经组装完成的请求先发给本地回环代理，代理读取结构化 JSON、产生数值观测，再把原始请求 Body 转发给真实 Provider。Provider 的 SSE 响应则被逐块转发，避免破坏流式体验。代理运行时会接触请求和认证 Header，但不会把正文或凭证写入日志，落盘的是 Token 数、组件计数和质量状态。
""",
    )


def add_tokenization_slide(prs: Presentation) -> None:
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    add_header(
        slide,
        section=1,
        title="完整请求被拆成可解释的组件计数",
        page=4,
        source="实现：request_token_tap.py / proxy_usage.py",
    )
    add_text(slide, 0.55, 1.7, 3.3, 0.35, "模型可见请求字段", size=14, color=BLUE, font=FONT_BOLD, bold=True)
    labels = ["Instructions", "Input / History", "Tools / Schema", "Output Format"]
    for idx, label in enumerate(labels):
        y = 2.12 + idx * 0.73
        bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.62), Inches(y), Inches(0.07), Inches(0.49))
        bar.fill.solid()
        bar.fill.fore_color.rgb = rgb(BLUE)
        no_line(bar)
        add_text(slide, 0.86, y, 2.65, 0.49, label, size=15, color=TEXT, font=FONT_BOLD, bold=True)
        add_arrow(slide, 3.45, y + 0.1, 0.7, 0.25, BLUE)
    tokenizer = slide.shapes.add_shape(MSO_SHAPE.HEXAGON, Inches(4.25), Inches(2.35), Inches(2.55), Inches(2.25))
    tokenizer.fill.solid()
    tokenizer.fill.fore_color.rgb = rgb(PALE_BLUE)
    tokenizer.line.color.rgb = rgb(BLUE)
    tokenizer.line.width = Pt(1.5)
    put_shape_text(tokenizer, "模型 Tokenizer\n\ntiktoken", size=17, color=BLUE, font=FONT_BOLD, bold=True)
    add_arrow(slide, 6.93, 3.34, 0.7, 0.28, TEAL)
    result = add_box(slide, 7.82, 1.83, 4.85, 3.92, fill=SOFT, line="C8D0DD")
    add_text(slide, 8.15, 2.08, 4.1, 0.38, "RequestInputEstimate", size=16, color=NAVY, font=FONT_BOLD, bold=True)
    add_line(slide, 8.12, 2.56, 12.35, 2.56, color=LINE, width=1.0)
    entries = [
        ("input_tokens", "可见请求总计"),
        ("component_tokens", "各组件贡献"),
        ("tokenizer_source", "计数方法"),
        ("context_complete", "上下文完整性"),
    ]
    for idx, (name, desc) in enumerate(entries):
        y = 2.78 + idx * 0.62
        add_text(slide, 8.18, y, 2.1, 0.34, name, size=12.5, color=BLUE, font=FONT_BOLD, bold=True)
        add_text(slide, 10.35, y, 1.95, 0.34, desc, size=12.5, color=MUTED)
    ladder = add_box(slide, 3.65, 5.11, 3.75, 0.58, fill=PALE_TEAL, line=PALE_TEAL)
    put_shape_text(ladder, "具体模型  →  o200k_base  →  Heuristic", size=12.5, color=TEAL, font=FONT_BOLD, bold=True)
    add_takeaway(slide, "分项统计用于定位上下文开销，仍属于客户端可复现的估计。")
    add_notes(
        slide,
        """
拿到完整请求以后，我会提取 instructions、input、history、tools、functions 和输出格式等模型可见字段，并根据模型名称选择 tiktoken。找不到具体模型映射时，GPT-5 系列回退到 o200k_base；Tokenizer 不可用时才使用字符 Heuristic。系统既统计完整可见请求，也记录每个组件的 Token 数和 Tokenizer 来源。需要注意，Provider 未必使用相同的 JSON 序列化和消息包装，所以这些组件计数用于定位开销来源，不是官方逐组件账单，各组件分别统计后也不保证严格等于整体 Tokenization。
""",
    )


def add_quality_slide(prs: Presentation) -> None:
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    add_header(
        slide,
        section=1,
        title="无法展开的上下文会被显式降级",
        page=5,
        source="实现：live_status.py / monitor.py",
    )
    add_text(slide, 0.6, 1.74, 4.0, 0.34, "观测来源质量由低到高", size=13.5, color=MUTED, font=FONT_BOLD, bold=True)
    segments = [
        (0.65, 2.15, 2.65, PALE_ORANGE, ORANGE, "Partial / Heuristic"),
        (3.32, 2.15, 2.65, SOFT, MUTED, "Codex Preflight"),
        (5.99, 2.15, 3.3, PALE_BLUE, BLUE, "Request Body Tokenized"),
        (9.31, 2.15, 3.35, PALE_GREEN, GREEN, "Provider Exact Preflight"),
    ]
    for x, y, w, fill, line, label in segments:
        shape = add_box(slide, x, y, w, 0.68, fill=fill, line=line, radius=False)
        put_shape_text(shape, label, size=12.5, color=line, font=FONT_BOLD, bold=True)
    add_text(slide, 10.05, 2.84, 1.9, 0.3, "预留，当前未接入", size=9.5, color=GREEN, font=FONT_BOLD, bold=True, align=PP_ALIGN.CENTER)
    left = add_box(slide, 0.65, 3.42, 5.65, 2.36, fill=PALE_ORANGE, line="E7B56A")
    add_text(slide, 0.98, 3.66, 4.8, 0.36, "客户端无法展开", size=16, color=ORANGE, font=FONT_BOLD, bold=True)
    add_multiline(
        slide,
        1.0,
        4.13,
        4.8,
        1.2,
        ["图片、音频和文件", "previous_response_id", "Conversation / Stored Prompt"],
        size=13.5,
        color=TEXT,
        bullet="!  ",
    )
    status = add_box(slide, 3.83, 5.28, 2.05, 0.35, fill=WHITE, line=ORANGE)
    put_shape_text(status, "context_complete = false", size=10.5, color=ORANGE, font=FONT_BOLD, bold=True)
    right = add_box(slide, 6.75, 3.42, 5.9, 2.36, fill=PALE_GREEN, line="8BC5A4")
    add_text(slide, 7.08, 3.66, 5.0, 0.36, "客户端请求可完整统计", size=16, color=GREEN, font=FONT_BOLD, bold=True)
    add_multiline(
        slide,
        7.1,
        4.13,
        4.95,
        1.2,
        ["Instructions / Input / History", "Tools / Schema / Format", "模型 Tokenizer 已解析"],
        size=13.5,
        color=TEXT,
        bullet="✓  ",
    )
    status2 = add_box(slide, 10.06, 5.28, 2.12, 0.35, fill=WHITE, line=GREEN)
    put_shape_text(status2, "request_body_tokenized", size=10.2, color=GREEN, font=FONT_BOLD, bold=True)
    add_takeaway(slide, "系统同时展示数值、来源与覆盖范围，低质量观测不能覆盖高质量结果。")
    add_notes(
        slide,
        """
有些请求即使经过 Tap 也无法完整统计。例如图片和音频的 Token 由 Provider 预处理决定；previous_response_id、Conversation 和 Stored Prompt 在网络中只有引用，真正内容由服务端展开。遇到这些情况，我把 context_complete 设为 false，并将来源标记为 Partial。不同来源按质量排序：Provider 精确 Preflight 最高，其次是完整请求体 Tokenizer、Codex Preflight，最后是 Partial 或 Heuristic。当前代码预留了 Provider Exact Preflight，但正常链路尚未真正接入。完整、Partial 和 Heuristic 请求的后续误差样本也会分开保存。
""",
    )


def add_live_estimate_slide(prs: Presentation) -> None:
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    add_header(
        slide,
        section=2,
        title="实时估计由输入、可见输出和历史残差组成",
        page=6,
        source="实现：live_status.py / proxy_usage.py",
    )
    formula = add_box(slide, 0.55, 1.78, 12.25, 1.23, fill=PALE_BLUE, line=BLUE)
    put_shape_text(
        formula,
        "Live p50 / p90  =  Exact Baseline  +  Input p50 / p90  +  Observed Output  +  Hidden Residual p50 / p90",
        size=17.2,
        color=NAVY,
        font=FONT_BOLD,
        bold=True,
    )
    widths = [2.7, 2.65, 2.85, 3.2]
    labels = [
        ("Exact Baseline", "已完成调用的官方累计值", NAVY, PALE_BLUE),
        ("Input p50 / p90", "本地请求计数 + 输入残差", BLUE, "F2F5FF"),
        ("Observed Output", "可见文本 + 模型工具参数", TEAL, PALE_TEAL),
        ("Hidden Residual", "历史输出残差分位数", ORANGE, PALE_ORANGE),
    ]
    x = 0.68
    for width, (head, body, color, fill) in zip(widths, labels):
        band = add_box(slide, x, 3.35, width, 1.15, fill=fill, line=color, radius=False)
        add_text(slide, x + 0.16, 3.48, width - 0.32, 0.34, head, size=14, color=color, font=FONT_BOLD, bold=True, align=PP_ALIGN.CENTER)
        add_text(slide, x + 0.12, 3.88, width - 0.24, 0.36, body, size=11.5, color=MUTED, align=PP_ALIGN.CENTER)
        x += width + 0.08
    left = add_box(slide, 0.68, 4.85, 5.75, 0.92, fill=SOFT, line=LINE)
    put_shape_text(left, "Input p50 = Local Input + Input Residual p50\n无 Tap 时回退到上一调用上下文 + 工具结果 + 当前 Prompt", size=12.2, color=TEXT, font=FONT_REGULAR)
    right = add_box(slide, 6.78, 4.85, 5.87, 0.92, fill=SOFT, line=LINE)
    put_shape_text(right, "Observed Output = Visible Text + Tool Arguments\n本地工具 stdout 进入下一次请求输入", size=12.2, color=TEXT, font=FONT_REGULAR)
    add_takeaway(slide, "实时页面显示经验范围；估计值与已完成调用的官方累计值物理分离。")
    add_notes(
        slide,
        """
实时总量由四部分组成。Exact Baseline 是之前已经完成调用的官方累计值。当前输入首先来自 Request Token Tap 的本地计数，再加上同质量历史请求的 Input Residual p50 或 p90。可见输出优先使用完整 logprobs 的条目数；没有 logprobs 时，会不断拼接完整输出前缀后重新 Tokenize，避免按 SSE Chunk 分别统计造成边界重复。模型生成的工具参数属于当前输出，本地工具 stdout 则进入下一次调用的输入。最后再加入历史 Hidden Residual 的 p50 或 p90，形成当前调用的经验范围。
""",
    )


def add_hidden_slide(prs: Presentation) -> None:
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    add_header(
        slide,
        section=2,
        title="隐藏 Token 通过历史对账残差推断",
        page=7,
        source="实现：ResidualCalibrator / live_status._reconcile_inflight",
    )
    history = add_box(slide, 0.58, 2.0, 2.45, 1.25, fill=PALE_BLUE, line=BLUE)
    put_shape_text(history, "历史已完成调用\nOfficial Output", size=16, color=NAVY, font=FONT_BOLD, bold=True)
    add_arrow(slide, 3.18, 2.43, 0.7, 0.32, BLUE)
    equation = add_box(slide, 4.0, 1.83, 3.55, 1.58, fill=SOFT, line="B8C2D1")
    put_shape_text(equation, "Residual\n= Official Output\n− Observed Output", size=16, color=TEXT, font=FONT_BOLD, bold=True)
    add_arrow(slide, 7.72, 2.43, 0.7, 0.32, TEAL)
    chart = add_box(slide, 8.58, 1.75, 4.05, 2.05, fill=WHITE, line=LINE)
    add_text(slide, 8.85, 1.92, 3.35, 0.3, "Residual History", size=13, color=MUTED, font=FONT_BOLD, bold=True, align=PP_ALIGN.CENTER)
    baseline_y = 3.38
    add_line(slide, 9.0, baseline_y, 12.15, baseline_y, color="98A2B3", width=1.0)
    heights = [0.28, 0.46, 0.72, 0.95, 0.66, 0.42, 0.24]
    for idx, height in enumerate(heights):
        bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(9.15 + idx * 0.39), Inches(baseline_y - height), Inches(0.24), Inches(height))
        bar.fill.solid()
        bar.fill.fore_color.rgb = rgb(TEAL if idx < 5 else ORANGE)
        no_line(bar)
    add_line(slide, 10.47, 2.35, 10.47, 3.48, color=BLUE, width=1.4)
    add_text(slide, 10.18, 2.19, 0.55, 0.25, "p50", size=10.5, color=BLUE, font=FONT_BOLD, bold=True, align=PP_ALIGN.CENTER)
    add_line(slide, 11.27, 2.35, 11.27, 3.48, color=ORANGE, width=1.4)
    add_text(slide, 10.98, 2.19, 0.55, 0.25, "p90", size=10.5, color=ORANGE, font=FONT_BOLD, bold=True, align=PP_ALIGN.CENTER)
    current = add_box(slide, 0.58, 4.24, 7.0, 1.32, fill=PALE_TEAL, line=TEAL)
    put_shape_text(current, "当前输出范围\nObserved Output + Residual p50 / p90", size=17, color=TEAL, font=FONT_BOLD, bold=True)
    note = add_box(slide, 8.0, 4.24, 4.63, 1.32, fill=PALE_ORANGE, line=ORANGE)
    put_shape_text(note, "Residual 同时混合\nreasoning、framing、漏观测与 tokenizer 差异", size=13.2, color=ORANGE, font=FONT_BOLD, bold=True)
    add_text(slide, 0.72, 5.77, 11.9, 0.3, "首个可见 Token 出现前，只根据等待时间提供低置信度进度信号。", size=12, color=MUTED, align=PP_ALIGN.CENTER)
    add_takeaway(slide, "隐藏部分来自历史“官方输出减去可见输出”，不能等同于精确 Reasoning Tokens。")
    add_notes(
        slide,
        """
隐藏部分不是通过猜测 Prompt 内容得到的，而是通过历史官方对账建立经验残差。每次调用完成后，用 Official Output 减去客户端已经观察到的文本和模型工具参数，得到 Residual。历史 Residual 的 p50 和 p90 用于推断当前调用尚不可见的范围。这个差值可能同时包含隐藏 reasoning、Provider Framing、本地漏观测以及 Tokenizer 差异，所以它不能直接解释成精确 Reasoning Tokens。第一个可见 Token 出现前，代码会根据等待时间提供低置信度进度，但排队、网络和推理时间混在一起，因此不会把时间推断当作精确下界。
""",
    )


def add_reconciliation_slide(prs: Presentation) -> None:
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    add_header(
        slide,
        section=3,
        title="Official Usage 将实时估计收敛为官方总量",
        page=8,
        source="实现：live_status.set_token_usage / _reconcile_inflight",
    )
    nodes = [
        (0.75, 2.05, 3.0, 1.05, PALE_BLUE, BLUE, "实时估计\nLower / p50 / p90"),
        (5.15, 2.05, 3.0, 1.05, PALE_GREEN, GREEN, "Provider 完成\nresponse.completed"),
        (9.55, 2.05, 3.0, 1.05, PALE_GREEN, GREEN, "Official Usage\nInput / Output / Total"),
        (7.35, 4.12, 3.0, 1.05, PALE_ORANGE, ORANGE, "精确对账\nResidual 与误差"),
        (2.95, 4.12, 3.0, 1.05, PALE_TEAL, TEAL, "校准后续请求\n按质量 Cohort 分离"),
    ]
    for x, y, w, h, fill, line, text in nodes:
        node = add_box(slide, x, y, w, h, fill=fill, line=line)
        put_shape_text(node, text, size=14.5, color=line, font=FONT_BOLD, bold=True)
    add_arrow(slide, 3.95, 2.41, 0.9, 0.32, BLUE)
    add_arrow(slide, 8.35, 2.41, 0.9, 0.32, GREEN)
    add_down_arrow(slide, 10.85, 3.2, 0.4, 0.65, GREEN)
    left_arrow = slide.shapes.add_shape(MSO_SHAPE.LEFT_ARROW, Inches(6.15), Inches(4.45), Inches(0.9), Inches(0.32))
    left_arrow.fill.solid(); left_arrow.fill.fore_color.rgb = rgb(TEAL); no_line(left_arrow)
    up_arrow = slide.shapes.add_shape(MSO_SHAPE.UP_ARROW, Inches(1.75), Inches(3.35), Inches(0.4), Inches(1.35))
    up_arrow.fill.solid(); up_arrow.fill.fore_color.rgb = rgb(TEAL); no_line(up_arrow)
    return_arrow = slide.shapes.add_shape(MSO_SHAPE.LEFT_ARROW, Inches(1.95), Inches(4.45), Inches(0.82), Inches(0.32))
    return_arrow.fill.solid(); return_arrow.fill.fore_color.rgb = rgb(TEAL); no_line(return_arrow)
    badge = add_box(slide, 0.88, 5.5, 2.75, 0.45, fill=PALE_ORANGE, line=ORANGE)
    put_shape_text(badge, "estimate_not_billable = true", size=11.5, color=ORANGE, font=FONT_BOLD, bold=True)
    add_text(slide, 4.05, 5.49, 2.65, 0.45, "cached_input ⊂ input", size=12.3, color=BLUE, font=FONT_BOLD, bold=True, align=PP_ALIGN.CENTER)
    add_text(slide, 6.78, 5.49, 2.8, 0.45, "reasoning ⊂ output", size=12.3, color=TEAL, font=FONT_BOLD, bold=True, align=PP_ALIGN.CENTER)
    add_text(slide, 9.65, 5.49, 2.45, 0.45, "total = input + output", size=12.3, color=GREEN, font=FONT_BOLD, bold=True, align=PP_ALIGN.CENTER)
    add_takeaway(slide, "调用结束后估计被 Official Usage 替换，并产生新的校准样本。")
    add_notes(
        slide,
        """
Provider 完成调用后会返回 Official Usage，包括 input、cached input、output、reasoning output 和 total。这里 Cached Input 是 Input 的子项，Reasoning 是 Output 的子项，Total 等于 Input 加 Output，不能把所有字段再次相加。系统先使用官方值替换当前估计，再计算输入和输出 Residual、误差百分比以及 p90 是否覆盖官方结果。新样本按照完整 Tokenizer、Partial 或 Heuristic 等质量 Cohort 分开保存，用于后续同类请求。实时估计始终带 estimate_not_billable，不会混入官方累计值。
""",
    )


def add_boundary_slide(prs: Presentation) -> None:
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    add_header(
        slide,
        section=3,
        title="当前实现完成实时观测与事后精确对账",
        page=9,
        source="CodexScope 当前实现能力边界",
    )
    add_text(slide, 0.65, 1.82, 7.0, 0.68, "已完成：请求边界观测 + 实时估计 + 官方对账闭环", size=20, color=BLUE, font=FONT_HEAVY, bold=True)
    add_line(slide, 7.78, 1.75, 7.78, 5.9, color=LINE, width=1.2)
    done = [
        "捕获已组装的完整客户端请求",
        "展示组件计数、来源和完整性",
        "用历史 Residual 形成 p50 / p90",
        "完成后以 Official Usage 收敛",
    ]
    for idx, item in enumerate(done):
        y = 2.75 + idx * 0.68
        add_circle_label(slide, 0.72, y, 0.36, "✓", fill=GREEN, size=11)
        add_text(slide, 1.28, y - 0.03, 5.9, 0.42, item, size=15, color=TEXT, font=FONT_BOLD, bold=True)
    add_text(slide, 8.22, 1.86, 4.15, 0.48, "仍由 Provider 决定", size=18, color=ORANGE, font=FONT_HEAVY, bold=True)
    limits = [
        "内部 Token ID 序列",
        "隐藏上下文与特殊 Framing",
        "完成前的官方精确计数",
        "官方总量的精确组件拆分",
    ]
    for idx, item in enumerate(limits):
        y = 2.75 + idx * 0.68
        add_circle_label(slide, 8.28, y, 0.36, "×", fill=ORANGE, size=11)
        add_text(slide, 8.84, y - 0.03, 3.65, 0.42, item, size=14.2, color=TEXT, font=FONT_BOLD, bold=True)
    final_band = add_box(slide, 0.55, 5.75, 12.15, 0.58, fill=BLUE, line=BLUE)
    put_shape_text(final_band, "请求进行中提供可解释范围；请求完成后使用 Provider 官方总量完成对账。", size=15, color=WHITE, font=FONT_BOLD, bold=True)
    add_takeaway(slide, "真正的实时精确值仍需要 Provider 开放 Exact Preflight 或 Token-Level Usage。")
    add_notes(
        slide,
        """
目前这部分工作已经形成完整闭环：请求发送前，通过 Tap 获取尽可能完整的客户端请求；请求进行中，展示带来源、完整性和 p50/p90 范围的实时估计；请求完成后，使用 Provider Official Usage 完成精确总量对账并更新残差样本。仍然无法直接获得的是 Provider 内部 Token ID、隐藏上下文和特殊 Framing，也无法在完成前得到权威精确计数。后续如果 Provider 开放 Exact Preflight 或流式 Token-Level Usage，现有优先级和对账框架可以直接接入。
""",
    )


def build() -> None:
    prs = Presentation()
    prs.slide_width = Inches(SLIDE_W)
    prs.slide_height = Inches(SLIDE_H)
    props = prs.core_properties
    props.title = "CodexScope 实时 Token 观测"
    props.subject = "Request Token Tap、实时估计、隐藏残差与 Official Usage 对账"
    props.author = "陈圣友"
    props.keywords = "CodexScope, Token observability, Request Token Tap, Official Usage"
    props.comments = "Visual style adapted from the user-provided science-camp deck."

    add_cover(prs)
    add_problem_slide(prs)
    add_tap_slide(prs)
    add_tokenization_slide(prs)
    add_quality_slide(prs)
    add_live_estimate_slide(prs)
    add_hidden_slide(prs)
    add_reconciliation_slide(prs)
    add_boundary_slide(prs)

    prs.save(OUTPUT_PATH)
    shutil.copy2(OUTPUT_PATH, DELIVERY_PATH)


if __name__ == "__main__":
    build()
