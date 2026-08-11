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

SECTIONS = ["问题边界", "请求与多模态", "实时估计", "证据与路线"]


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
        "CodexScope 多模态 Token 观测",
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
        "从请求边界预检到实时累计与完成后对账",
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
        "正式汇报  ·  2026-08-11  ·  CodexScope Token Observability",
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
        "内容    多模态输入计数、实时累计、可视化与验收",
        size=12.5,
        color=TEXT,
        font=FONT_REGULAR,
        align=PP_ALIGN.LEFT,
    )
    add_notes(
        slide,
        """
这次汇报介绍 CodexScope 当前已经实现的 Token 观测闭环：请求边界捕获、文本组件计数、多模态输入的 Provider 预检、流式输出累计、历史残差区间，以及完成后与 Provider-reported Usage 对账。需要先强调：当前系统估计的是“截至此刻已经消耗了多少”，并没有预测“最终还会生成多少”。
""",
    )


def add_problem_slide(prs: Presentation) -> None:
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    add_header(
        slide,
        section=0,
        title="Token 观测与剩余长度预测是两个不同任务",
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
    observed = add_box(slide, 0.72, 5.18, 5.68, 0.66, fill=PALE_TEAL, line=TEAL)
    put_shape_text(observed, "C_obs(t) + H_hat(t)：当前累计用量估计", size=14, color=TEAL, font=FONT_BOLD, bold=True)
    remaining = add_box(slide, 6.92, 5.18, 5.68, 0.66, fill=PALE_ORANGE, line=ORANGE)
    put_shape_text(remaining, "R_hat(t)：未来剩余生成长度（当前未实现）", size=14, color=ORANGE, font=FONT_BOLD, bold=True)
    add_takeaway(slide, "CodexScope 当前解决实时累计观测，不把经验残差包装成终局长度预测。")
    add_notes(
        slide,
        """
我最开始考虑通过网络抓包直接统计精确 Token，但抓包拿到的只是请求 JSON。真正的 Token ID 是 Provider 在展开远程上下文、添加消息或工具 Framing，并选择实际模型 Tokenizer 后才生成的。这里还要分清两类问题：C_obs 加 H_hat 是截至当前的累计用量；R_hat 才是未来还会生成多少。CodexScope 当前实现前者，没有训练终局长度预测器。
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
拿到完整请求以后，我会提取 instructions、input、history、tools、functions 和输出格式等模型可见字段，并根据模型名称选择 tiktoken。找不到具体模型映射时，GPT-5 系列回退到 o200k_base；Tokenizer 不可用时才使用字符 Heuristic。系统既统计完整可见请求，也记录每个组件的 Token 数和 Tokenizer 来源。需要注意，Provider 未必使用相同的 JSON 序列化和消息包装，所以这些组件计数用于定位开销来源，不是 Provider-reported 逐组件账单，各组件分别统计后也不保证严格等于整体 Tokenization。
""",
    )


def add_multimodal_slide(prs: Presentation) -> None:
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    add_header(
        slide,
        section=1,
        title="多模态输入采用 Provider 总量预检与文本差分",
        page=5,
        source="实现：request_token_tap.py；接口：Responses input token counting",
    )
    request = add_box(slide, 0.55, 1.86, 2.35, 1.12, fill=PALE_BLUE, line=BLUE)
    put_shape_text(request, "同一请求\nText + PDF / Image / Audio / File", size=15, color=NAVY, font=FONT_BOLD, bold=True)
    add_arrow(slide, 3.05, 2.25, 0.62, 0.28, BLUE)

    full = add_box(slide, 3.86, 1.65, 3.36, 1.1, fill=PALE_GREEN, line=GREEN)
    put_shape_text(full, "① 完整请求计数\nT_provider(full)", size=15.5, color=GREEN, font=FONT_BOLD, bold=True)
    text_only = add_box(slide, 3.86, 3.12, 3.36, 1.1, fill=PALE_TEAL, line=TEAL)
    put_shape_text(text_only, "② 去除非文本块后计数\nT_provider(text-only)", size=15.5, color=TEAL, font=FONT_BOLD, bold=True)
    add_arrow(slide, 7.42, 2.04, 0.65, 0.28, GREEN)
    add_arrow(slide, 7.42, 3.51, 0.65, 0.28, TEAL)

    result = add_box(slide, 8.28, 1.55, 4.45, 2.84, fill=SOFT, line="B8C2D1")
    add_text(slide, 8.62, 1.78, 3.75, 0.36, "可展示的三项数值", size=16, color=NAVY, font=FONT_BOLD, bold=True, align=PP_ALIGN.CENTER)
    rows = [
        ("完整输入", "T_provider(full)", GREEN),
        ("纯文本基线", "T_provider(text-only)", TEAL),
        ("多模态差分", "full − text-only（派生）", ORANGE),
    ]
    for idx, (label, value, color) in enumerate(rows):
        y = 2.32 + idx * 0.58
        add_text(slide, 8.66, y, 1.36, 0.3, label, size=12.5, color=color, font=FONT_BOLD, bold=True)
        add_text(slide, 10.08, y, 2.22, 0.3, value, size=12.2, color=TEXT)

    privacy = add_box(slide, 0.62, 4.72, 5.78, 0.98, fill=PALE_BLUE, line=BLUE)
    put_shape_text(privacy, "隐私：本地只落模态数量、Token 数、状态与延迟\n不落 base64、文件正文或认证 Header", size=13.2, color=NAVY, font=FONT_BOLD, bold=True)
    fallback = add_box(slide, 6.82, 4.72, 5.78, 0.98, fill=PALE_ORANGE, line=ORANGE)
    put_shape_text(fallback, "可用性：计数与生成并行，失败时 fail-open\n页面保留本地文本估算并标注 unavailable / unsupported", size=13.2, color=ORANGE, font=FONT_BOLD, bold=True)
    add_takeaway(slide, "差分是多模态整体贡献的派生量，不等于 Provider 原生的逐页、逐图或逐音频拆分。")
    add_notes(
        slide,
        """
多模态请求不能靠本地 Tokenizer 可靠计数，因此 Request Token Tap 在不中断生成的前提下，并行调用同源 Responses input token counting：先计完整请求，再计去掉 PDF、图片、音频和文件块后的纯文本请求。完整输入减去纯文本基线得到多模态整体差分。这个差分便于展示与审计，但不是 Provider 提供的逐文件、逐页拆分。若计数端点失败或某种模态不受支持，主生成请求仍继续，页面降级到本地文本与结构估算。真实 image smoke 中该估算比完成值高 26，不能称作数学下界。真实 Provider 支持范围必须由外部验收确认，不能只凭 Mock 测试下结论。
""",
    )


def add_quality_slide(prs: Presentation) -> None:
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    add_header(
        slide,
        section=1,
        title="无法展开的上下文会被显式降级",
        page=6,
        source="实现：live_status.py / monitor.py",
    )
    add_text(slide, 0.6, 1.74, 4.0, 0.34, "观测来源质量由低到高", size=13.5, color=MUTED, font=FONT_BOLD, bold=True)
    segments = [
        (0.65, 2.15, 2.65, PALE_ORANGE, ORANGE, "Partial / Heuristic"),
        (3.32, 2.15, 2.65, SOFT, MUTED, "Codex Preflight"),
        (5.99, 2.15, 3.3, PALE_BLUE, BLUE, "Request Body Tokenized"),
        (9.31, 2.15, 3.35, PALE_GREEN, GREEN, "Provider Count Preflight"),
    ]
    for x, y, w, fill, line, label in segments:
        shape = add_box(slide, x, y, w, 0.68, fill=fill, line=line, radius=False)
        put_shape_text(shape, label, size=12.5, color=line, font=FONT_BOLD, bold=True)
    add_text(slide, 10.05, 2.84, 1.9, 0.3, "多模态路径已接入", size=9.5, color=GREEN, font=FONT_BOLD, bold=True, align=PP_ALIGN.CENTER)
    left = add_box(slide, 0.65, 3.42, 5.65, 2.36, fill=PALE_ORANGE, line="E7B56A")
    add_text(slide, 0.98, 3.66, 4.8, 0.36, "客户端无法展开", size=16, color=ORANGE, font=FONT_BOLD, bold=True)
    add_multiline(
        slide,
        1.0,
        4.13,
        4.8,
        1.2,
        ["计数端点不支持的模态", "previous_response_id", "Conversation / Stored Prompt"],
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
        ["完整文本请求可本地复现", "多模态可由 Provider 计总量", "结果携带来源、状态与延迟"],
        size=13.5,
        color=TEXT,
        bullet="✓  ",
    )
    status2 = add_box(slide, 10.06, 5.28, 2.12, 0.35, fill=WHITE, line=GREEN)
    put_shape_text(status2, "provider_exact / tokenized", size=10.2, color=GREEN, font=FONT_BOLD, bold=True)
    add_takeaway(slide, "系统同时展示数值、来源与覆盖范围，低质量观测不能覆盖高质量结果。")
    add_notes(
        slide,
        """
有些请求即使经过 Tap 也无法完整统计。例如计数端点不支持的模态、previous_response_id、Conversation 和 Stored Prompt，客户端都无法自行展开。不同来源按质量排序：Provider count preflight 最高，其次是完整请求体 Tokenizer、Codex Preflight，最后是 Partial 或 Heuristic。当前多模态路径已经接入 Provider preflight，并对 stale callback 做 request-id 校验；但真实 Provider 的 PDF、图片与音频支持仍需凭证环境下逐项验收。Provider 返回值遵循其自身请求语义，但不等于独立 verified。完整、Partial 和 Heuristic 请求的后续误差样本分开保存。
""",
    )


def add_live_estimate_slide(prs: Presentation) -> None:
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    add_header(
        slide,
        section=2,
        title="实时页面估计截至当前的累计用量",
        page=7,
        source="实现：live_status.py / proxy_usage.py",
    )
    formula = add_box(slide, 0.55, 1.78, 12.25, 1.23, fill=PALE_BLUE, line=BLUE)
    put_shape_text(
        formula,
        "C_live(t)  =  Exact Baseline  +  Current Input  +  C_obs(t)  +  H_hat(t)",
        size=18.2,
        color=NAVY,
        font=FONT_BOLD,
        bold=True,
    )
    widths = [2.7, 2.65, 2.85, 3.2]
    labels = [
        ("Exact Baseline", "已完成调用的 Provider-reported 累计值", NAVY, PALE_BLUE),
        ("Current Input", "Provider 预检或本地估计", BLUE, "F2F5FF"),
        ("C_obs(t)", "已见文本 + 模型工具参数", TEAL, PALE_TEAL),
        ("H_hat(t)", "演示 seed + 当前进程残差分位数", ORANGE, PALE_ORANGE),
    ]
    x = 0.68
    for width, (head, body, color, fill) in zip(widths, labels):
        band = add_box(slide, x, 3.35, width, 1.15, fill=fill, line=color, radius=False)
        add_text(slide, x + 0.16, 3.48, width - 0.32, 0.34, head, size=14, color=color, font=FONT_BOLD, bold=True, align=PP_ALIGN.CENTER)
        add_text(slide, x + 0.12, 3.88, width - 0.24, 0.36, body, size=11.5, color=MUTED, align=PP_ALIGN.CENTER)
        x += width + 0.08
    left = add_box(slide, 0.68, 4.85, 5.75, 0.92, fill=SOFT, line=LINE)
    put_shape_text(left, "Current Input = Provider count preflight（若可用）\n否则：Local Input + Input Residual p50 / p90", size=12.2, color=TEXT, font=FONT_REGULAR)
    right = add_box(slide, 6.78, 4.85, 5.87, 0.92, fill=SOFT, line=LINE)
    put_shape_text(right, "Observed Output = Visible Text + Tool Arguments\n本地工具 stdout 进入下一次请求输入", size=12.2, color=TEXT, font=FONT_REGULAR)
    add_takeaway(slide, "这是 in-flight usage estimation；R_hat(t)——未来剩余生成长度——仍未实现。")
    add_notes(
        slide,
        """
实时累计由四部分组成。Exact Baseline 是之前已经完成调用的 Provider-reported 累计值。Current Input 优先采用 Provider count preflight；这一路径不再叠加本地 input residual。不可用时才采用本地请求计数和同质量残差。C_obs 会不断重 Tokenize 完整可见输出前缀，避免按 SSE chunk 分别统计造成边界重复；模型生成的工具参数属于当前输出，本地工具 stdout 则进入下一次调用输入。H_hat 冷启动采用七个内置演示 seed，随后由当前监控进程的对账样本更新 p50/p90；现在只有一个 session-level calibrator，尚未按 provider、model、reasoning effort 或 tool mode 分桶，也不跨 run 持久化。整个式子估计截至此刻的消耗，而不是最终完成长度。
""",
    )


def add_hidden_slide(prs: Presentation) -> None:
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    add_header(
        slide,
        section=2,
        title="隐藏 Token 由演示先验与当前进程残差推断",
        page=8,
        source="实现：ResidualCalibrator / live_status._reconcile_inflight",
    )
    history = add_box(slide, 0.58, 2.0, 2.45, 1.25, fill=PALE_BLUE, line=BLUE)
    put_shape_text(history, "内置 demo seed +\n当前进程已完成调用", size=15.2, color=NAVY, font=FONT_BOLD, bold=True)
    add_arrow(slide, 3.18, 2.43, 0.7, 0.32, BLUE)
    equation = add_box(slide, 4.0, 1.83, 3.55, 1.58, fill=SOFT, line="B8C2D1")
    put_shape_text(equation, "Residual\n= Provider Output\n− Observed Output", size=16, color=TEXT, font=FONT_BOLD, bold=True)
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
    add_takeaway(slide, "冷启动依赖 7 个 demo seed；当前未分桶、未跨 run 持久化，也不是精确 Reasoning Tokens。")
    add_notes(
        slide,
        """
隐藏部分不是通过猜测 Prompt 内容得到的。当前实现冷启动时使用 [38, 45, 49, 52, 58, 66, 78] 七个内置演示 residual；每次调用完成后，若可见输出来自 tokenizer 或 logprobs 且 Provider Output 不小于观察值，就用两者差值更新同一个当前进程校准器。它尚未按 provider、model、reasoning effort 或 tool mode 分桶，也不会跨 run 持久化。Residual 的 p50 和 p90 用于推断当前调用尚不可见的范围，但其中可能混合隐藏 reasoning、Provider Framing、本地漏观测和 Tokenizer 差异，不能解释成精确 Reasoning Tokens。第一个可见 Token 出现前，代码只会根据等待时间给低置信度信号；即使输入预检精确，总体置信度仍受输出侧残差模型限制。
""",
    )


def add_dashboard_slide(prs: Presentation) -> None:
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    add_header(
        slide,
        section=2,
        title="可视化把数值、来源和不确定性放在同一屏",
        page=9,
        source="实现：templates/live_status.html / templates/timeline.html",
    )

    panel = add_box(slide, 0.52, 1.76, 4.05, 3.9, fill=SOFT, line="C8D0DD")
    add_text(slide, 0.82, 1.95, 3.46, 0.34, "PDF / 多模态输入", size=16, color=NAVY, font=FONT_BOLD, bold=True)
    badge = add_box(slide, 2.95, 2.35, 1.28, 0.34, fill=PALE_GREEN, line=GREEN)
    put_shape_text(badge, "来源标签", size=10.3, color=GREEN, font=FONT_BOLD, bold=True)
    cards = [
        ("完整输入", "T_provider", GREEN),
        ("纯文本基线", "T_text", TEAL),
        ("多模态差分", "T_provider − T_text", ORANGE),
    ]
    for idx, (label, value, color) in enumerate(cards):
        y = 2.88 + idx * 0.72
        card = add_box(slide, 0.82, y, 3.42, 0.56, fill=WHITE, line=LINE)
        add_text(slide, 1.02, y + 0.08, 1.15, 0.28, label, size=11.5, color=color, font=FONT_BOLD, bold=True)
        add_text(slide, 2.22, y + 0.08, 1.72, 0.28, value, size=11.2, color=TEXT, align=PP_ALIGN.RIGHT)
    add_text(slide, 0.86, 5.12, 3.25, 0.26, "模态数量 · 预检状态 · 延迟", size=11.5, color=MUTED, align=PP_ALIGN.CENTER)

    chart = add_box(slide, 4.92, 1.76, 7.88, 3.9, fill=WHITE, line="C8D0DD")
    add_text(slide, 5.28, 1.94, 5.5, 0.34, "Token 时间线：累计值随流式事件更新", size=15.5, color=NAVY, font=FONT_BOLD, bold=True)
    x0, y0, x1, y1 = 5.45, 5.03, 12.3, 2.55
    add_line(slide, x0, y1, x0, y0, color=MUTED, width=1.0)
    add_line(slide, x0, y0, x1, y0, color=MUTED, width=1.0)
    band = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(5.62), Inches(3.12), Inches(5.84), Inches(1.08))
    band.fill.solid(); band.fill.fore_color.rgb = rgb(PALE_BLUE); no_line(band)
    lower_points = [(5.65, 4.77), (6.75, 4.56), (7.85, 4.22), (8.95, 3.94), (10.05, 3.57), (11.45, 3.18)]
    p50_points = [(5.65, 4.49), (6.75, 4.26), (7.85, 3.92), (8.95, 3.64), (10.05, 3.28), (11.45, 2.9)]
    for points, color, width in ((lower_points, TEAL, 2.0), (p50_points, BLUE, 2.4)):
        for (xa, ya), (xb, yb) in zip(points, points[1:]):
            add_line(slide, xa, ya, xb, yb, color=color, width=width)
    add_circle_label(slide, 11.67, 2.68, 0.3, "", fill=GREEN, size=7)
    add_text(slide, 10.75, 2.28, 1.98, 0.28, "完成后 Provider 点", size=10.5, color=GREEN, font=FONT_BOLD, bold=True, align=PP_ALIGN.CENTER)
    add_text(slide, 5.58, 5.1, 1.0, 0.25, "开始", size=9.5, color=MUTED)
    add_text(slide, 11.42, 5.1, 0.8, 0.25, "完成", size=9.5, color=MUTED, align=PP_ALIGN.RIGHT)
    add_text(slide, 5.92, 5.37, 6.0, 0.25, "青：Lower Bound    蓝：p50    浅蓝：p50–p90 区间    绿：完成值", size=10.5, color=MUTED, align=PP_ALIGN.CENTER)

    add_takeaway(slide, "当前是数量与不确定性可视化；patch 热图、跨模态归因和逐页 Token 地图尚未实现。")
    add_notes(
        slide,
        """
实时页将三类信息并列：多模态输入面板展示完整输入、纯文本基线和多模态差分，同时保留来源、状态与延迟；Token 时间线每 250 毫秒刷新，绘制已观察下界、p50、p90 区间与完成后的 Provider-reported 点；误差和覆盖率表用于事后校准。这里的“Token 可视化”是计量与不确定性可视化，不是模型内部 patch-to-token 热图，也不是跨模态因果归因。离线 timeline 已有 Token 专页，但目前尚未把多模态拆分字段完整呈现出来。
""",
    )


def add_reconciliation_slide(prs: Presentation) -> None:
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    add_header(
        slide,
        section=3,
        title="Provider-reported Usage 将估计收敛为完成值",
        page=10,
        source="实现：live_status.set_token_usage / _reconcile_inflight",
    )
    nodes = [
        (0.75, 2.05, 3.0, 1.05, PALE_BLUE, BLUE, "实时估计\nLower / p50 / p90"),
        (5.15, 2.05, 3.0, 1.05, PALE_GREEN, GREEN, "Provider 完成\nresponse.completed"),
        (9.55, 2.05, 3.0, 1.05, PALE_GREEN, GREEN, "Provider-reported Usage\nInput / Output / Total"),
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
    add_takeaway(slide, "调用结束后估计被 Provider-reported Usage 替换，并产生新的校准样本。")
    add_notes(
        slide,
        """
Provider 完成调用后会返回 Usage，包括 input、cached input、output、reasoning output 和 total。这里 Cached Input 是 Input 的子项，Reasoning 是 Output 的子项，Total 等于 Input 加 Output，不能把所有字段再次相加。系统使用 Provider-reported 完成值替换当前估计，再计算输入和输出 Residual、误差百分比以及 p90 是否覆盖完成值。新样本按照观测质量 Cohort 分开保存，用于后续同类请求。实时估计始终带 estimate_not_billable，不会混入结算累计值。
""",
    )


def add_evidence_slide(prs: Presentation) -> None:
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    add_header(
        slide,
        section=3,
        title="验收证据分层：真实图片已生成，精确预检仍未验收",
        page=11,
        source="2026-08-11 本地验收；evidence/openai_multimodal/README.md",
    )
    headers = [(0.55, 2.18, 2.45, "证据层"), (3.02, 2.18, 2.0, "结果"), (5.04, 2.18, 3.62, "能够证明"), (8.68, 2.18, 4.08, "不能证明")]
    for x, y, w, label in headers:
        cell = add_box(slide, x, y, w, 0.55, fill=BLUE, line=WHITE, radius=False)
        put_shape_text(cell, label, size=12.5, color=WHITE, font=FONT_BOLD, bold=True)
    rows = [
        ("全量自动化测试", "290 passed\n3 skipped", "核心 reducer、Tap、页面字段与回归链路", "真实网络、真实模型及供应商兼容性", PALE_GREEN, GREEN),
        ("多模态 Mock E2E", "PDF 路径通过", "两次计数、差分、fail-open、stale 拒绝", "真实 PDF / image / audio 端点支持", PALE_BLUE, BLUE),
        ("真实 image OAuth smoke", "生成成功\npreflight unavailable", "图片经 Tap 到真实模型；失败不阻断生成", "Provider preflight full / text / difference", PALE_GREEN, GREEN),
        ("真实 text-only 运行", "链路跑通；n=3", "estimate → completed usage → reconciliation", "预测精度；现有 p50 MAPE 66.34%", PALE_ORANGE, ORANGE),
        ("Platform 三模态套件", "not_executed", "opt-in harness 已就绪，缺 key 时 fail-fast", "PDF / image / audio 的正式验收结论", PALE_RED, RED),
    ]
    for idx, (level, result, proves, limits, fill, color) in enumerate(rows):
        y = 2.75 + idx * 0.61
        values = [(0.55, 2.45, level), (3.02, 2.0, result), (5.04, 3.62, proves), (8.68, 4.08, limits)]
        for col, (x, w, value) in enumerate(values):
            cell = add_box(slide, x, y, w, 0.59, fill=fill if col < 2 else WHITE, line=LINE, radius=False)
            put_shape_text(cell, value, size=9.7 if col >= 2 else 10.2, color=color if col < 2 else TEXT, font=FONT_BOLD if col < 2 else FONT_REGULAR, bold=col < 2)
    add_takeaway(slide, "真实 image 已验证生成与 fail-open；PDF / audio 与 Provider 预检差分仍待 Platform key。")
    add_notes(
        slide,
        """
验收必须按证据等级陈述。全量自动化测试目前是 290 个通过、3 个外部验收测试跳过。Mock 上游已经验证 PDF 多模态请求的完整计数、纯文本计数、差分、失败回退、过期回调拒绝和页面字段。另有一次真实 ChatGPT OAuth image smoke：gpt-5.6-sol 成功生成，完成值是 input 18,693、output 5；但 token-count preflight unavailable，因此只证明图片经 Tap 的真实生成与 fail-open。历史 text-only 运行只有三个样本，p50 MAPE 为 66.34%，不能宣称预测准确。由于没有 OPENAI_API_KEY，Platform PDF、image、audio 套件没有执行，Provider 预检差分仍未获得真实证据。
""",
    )


def add_boundary_slide(prs: Presentation) -> None:
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    add_header(
        slide,
        section=3,
        title="下一步从可演示原型走向可评测系统",
        page=12,
        source="CodexScope 2026-08-11 能力边界与优先级",
    )
    columns = [
        (0.48, 3.95, "已实现", PALE_GREEN, GREEN, ["请求边界与隐私安全 Tap", "多模态总量预检与差分", "实时累计区间与 Dashboard", "完成值对账与质量分层"]),
        (4.69, 3.95, "近期验收", PALE_BLUE, BLUE, ["真实 PDF / image / audio E2E", "至少 100 次分桶误差评测", "把全部测试接入 CI", "离线页展示多模态拆分"]),
        (8.90, 3.95, "研究问题", PALE_ORANGE, ORANGE, ["R_hat(t) 剩余长度预测", "并发请求与子代理归属", "逐文件 / 逐页 Token 地图", "跨供应商漂移与统一语义"]),
    ]
    for x, w, title, fill, color, items in columns:
        card = add_box(slide, x, 1.9, w, 3.88, fill=fill, line=color)
        add_text(slide, x + 0.28, 2.12, w - 0.56, 0.38, title, size=18, color=color, font=FONT_HEAVY, bold=True, align=PP_ALIGN.CENTER)
        add_line(slide, x + 0.32, 2.64, x + w - 0.32, 2.64, color=color, width=1.0)
        for idx, item in enumerate(items):
            y = 2.92 + idx * 0.65
            add_circle_label(slide, x + 0.28, y, 0.31, str(idx + 1), fill=color, size=9.5)
            add_text(slide, x + 0.72, y - 0.02, w - 1.02, 0.39, item, size=12.6, color=TEXT, font=FONT_BOLD, bold=True)
    add_takeaway(slide, "当前可对外称“多模态输入计量 + in-flight usage estimation”，不能称“可靠的最终 Token 预测”。")
    add_notes(
        slide,
        """
当前实现已经具备可演示闭环：请求边界观测、多模态总量预检和差分、流式累计区间、Dashboard，以及完成后的 Provider-reported Usage 对账。下一阶段的优先级首先是凭 API key 跑完 PDF、image、audio 的真实外部验收；然后积累至少一百次按 provider、model、reasoning effort、工具模式和语言分桶的样本，报告 MAE、MAPE、偏差与 p90 覆盖率；同时把全部测试纳入 CI。更长期才是 R_hat 剩余长度预测、并发与子代理归属、逐页可视化和跨供应商统一。对外命名必须与证据一致。
""",
    )


def build() -> None:
    prs = Presentation()
    prs.slide_width = Inches(SLIDE_W)
    prs.slide_height = Inches(SLIDE_H)
    props = prs.core_properties
    props.title = "CodexScope 多模态 Token 观测"
    props.subject = "多模态输入预检、实时累计估计、可视化与 Provider-reported Usage 对账"
    props.author = "陈圣友"
    props.keywords = "CodexScope, multimodal token observability, in-flight usage estimation"
    props.comments = "Visual style adapted from the user-provided science-camp deck."

    add_cover(prs)
    add_problem_slide(prs)
    add_tap_slide(prs)
    add_tokenization_slide(prs)
    add_multimodal_slide(prs)
    add_quality_slide(prs)
    add_live_estimate_slide(prs)
    add_hidden_slide(prs)
    add_dashboard_slide(prs)
    add_reconciliation_slide(prs)
    add_evidence_slide(prs)
    add_boundary_slide(prs)

    prs.save(OUTPUT_PATH)
    shutil.copy2(OUTPUT_PATH, DELIVERY_PATH)


if __name__ == "__main__":
    build()
