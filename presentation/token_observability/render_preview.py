#!/usr/bin/env python3
"""Render a lightweight PNG preview of this deck for visual QA.

This is intentionally limited to the editable shapes used by the generated
deck. It is not a replacement for PowerPoint/LibreOffice rendering.
"""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE, MSO_SHAPE_TYPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN


PPTX = Path("/home/abc/zju/codexscope/presentation/token_observability/output/final_presentation_cn.pptx")
OUT_DIR = Path("/home/abc/zju/codexscope/presentation/token_observability/output/rendered")
DPI = 120
REGULAR = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
BOLD = "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"


def px(emu: int) -> int:
    return round(emu / 914400 * DPI)


def color_value(color, default: str) -> str:
    try:
        value = color.rgb
        if value is not None:
            return f"#{value}"
    except (AttributeError, TypeError, ValueError):
        pass
    return default


def shape_colors(shape) -> tuple[str | None, str | None, int]:
    fill = None
    line = None
    width = 1
    try:
        if shape.fill.type is not None:
            fill = color_value(shape.fill.fore_color, "#FFFFFF")
    except (AttributeError, TypeError, ValueError):
        pass
    try:
        if shape.line.fill.type is not None:
            line = color_value(shape.line.color, "#D8DEE8")
        if shape.line.width:
            width = max(1, round(shape.line.width.pt / 72 * DPI))
    except (AttributeError, TypeError, ValueError):
        pass
    return fill, line, width


def font_for(shape) -> tuple[ImageFont.FreeTypeFont, str]:
    size = 14.0
    bold = False
    color = "#1D2939"
    if getattr(shape, "has_text_frame", False):
        for paragraph in shape.text_frame.paragraphs:
            for run in paragraph.runs:
                if run.font.size:
                    size = run.font.size.pt
                if run.font.bold or (run.font.name and run.font.name.endswith((" B", " H"))):
                    bold = True
                try:
                    if run.font.color.type is not None:
                        color = color_value(run.font.color, color)
                except (AttributeError, TypeError, ValueError):
                    pass
                return ImageFont.truetype(BOLD if bold else REGULAR, max(8, round(size / 72 * DPI))), color
    return ImageFont.truetype(REGULAR, round(size / 72 * DPI)), color


def wrap_line(draw: ImageDraw.ImageDraw, text: str, font, max_width: int) -> list[str]:
    if not text:
        return [""]
    result: list[str] = []
    current = ""
    for char in text:
        candidate = current + char
        if current and draw.textbbox((0, 0), candidate, font=font)[2] > max_width:
            result.append(current)
            current = char
        else:
            current = candidate
    if current or not result:
        result.append(current)
    return result


def draw_text(draw: ImageDraw.ImageDraw, shape, box: tuple[int, int, int, int], overflow: list[str], slide_no: int) -> None:
    if not getattr(shape, "has_text_frame", False) or not shape.text:
        return
    x1, y1, x2, y2 = box
    margin_x = max(3, round(0.06 * DPI))
    margin_y = max(2, round(0.03 * DPI))
    font, color = font_for(shape)
    raw_lines = shape.text.replace("\v", "\n").split("\n")
    lines: list[str] = []
    for raw in raw_lines:
        lines.extend(wrap_line(draw, raw, font, max(10, x2 - x1 - 2 * margin_x)))
    bbox = draw.textbbox((0, 0), "国Ag", font=font)
    line_h = max(1, bbox[3] - bbox[1] + round(0.03 * DPI))
    total_h = len(lines) * line_h
    # Tiny navigation/footer labels intentionally use tight boxes. Pillow's
    # fallback CJK metrics over-report those by a few pixels, so only flag
    # content boxes large enough to represent a genuine text-flow risk.
    if total_h > y2 - y1 - 2 * margin_y and (y2 - y1) >= round(0.42 * DPI):
        overflow.append(f"slide {slide_no}: {shape.name}: {shape.text[:60]!r}")
    valign = getattr(shape.text_frame, "vertical_anchor", None)
    if valign == MSO_ANCHOR.TOP:
        y = y1 + margin_y
    elif valign == MSO_ANCHOR.BOTTOM:
        y = y2 - margin_y - total_h
    else:
        y = y1 + max(margin_y, (y2 - y1 - total_h) // 2)
    alignment = shape.text_frame.paragraphs[0].alignment
    for line in lines:
        width = draw.textbbox((0, 0), line, font=font)[2]
        if alignment == PP_ALIGN.CENTER:
            x = x1 + (x2 - x1 - width) // 2
        elif alignment == PP_ALIGN.RIGHT:
            x = x2 - margin_x - width
        else:
            x = x1 + margin_x
        draw.text((x, y), line, font=font, fill=color)
        y += line_h


def draw_auto_shape(draw: ImageDraw.ImageDraw, shape, box: tuple[int, int, int, int]) -> None:
    x1, y1, x2, y2 = box
    fill, line, width = shape_colors(shape)
    kind = getattr(shape, "auto_shape_type", None)
    if kind == MSO_SHAPE.OVAL:
        draw.ellipse(box, fill=fill, outline=line, width=width)
    elif kind == MSO_SHAPE.ROUNDED_RECTANGLE:
        draw.rounded_rectangle(box, radius=max(4, round(0.1 * DPI)), fill=fill, outline=line, width=width)
    elif kind == MSO_SHAPE.HEXAGON:
        dx = (x2 - x1) * 0.18
        points = [(x1 + dx, y1), (x2 - dx, y1), (x2, (y1 + y2) / 2), (x2 - dx, y2), (x1 + dx, y2), (x1, (y1 + y2) / 2)]
        draw.polygon(points, fill=fill, outline=line)
    elif kind == MSO_SHAPE.CHEVRON:
        dx = (x2 - x1) * 0.35
        points = [(x1, y1), (x2 - dx, y1), (x2, (y1 + y2) / 2), (x2 - dx, y2), (x1, y2), (x1 + dx, (y1 + y2) / 2)]
        draw.polygon(points, fill=fill, outline=line)
    elif kind in (MSO_SHAPE.RIGHT_ARROW, MSO_SHAPE.LEFT_ARROW, MSO_SHAPE.UP_ARROW, MSO_SHAPE.DOWN_ARROW):
        if kind in (MSO_SHAPE.RIGHT_ARROW, MSO_SHAPE.LEFT_ARROW):
            mid = (y1 + y2) / 2
            head = min((x2 - x1) * 0.38, (y2 - y1) * 1.15)
            points = [(x1, y1 + (y2 - y1) * .25), (x2 - head, y1 + (y2 - y1) * .25), (x2 - head, y1), (x2, mid), (x2 - head, y2), (x2 - head, y1 + (y2 - y1) * .75), (x1, y1 + (y2 - y1) * .75)]
            if kind == MSO_SHAPE.LEFT_ARROW:
                points = [(x1 + x2 - x, y) for x, y in points]
        else:
            mid = (x1 + x2) / 2
            head = min((y2 - y1) * 0.38, (x2 - x1) * 1.15)
            points = [(x1 + (x2 - x1) * .25, y1), (x1 + (x2 - x1) * .25, y2 - head), (x1, y2 - head), (mid, y2), (x2, y2 - head), (x1 + (x2 - x1) * .75, y2 - head), (x1 + (x2 - x1) * .75, y1)]
            if kind == MSO_SHAPE.UP_ARROW:
                points = [(x, y1 + y2 - y) for x, y in points]
        draw.polygon(points, fill=fill, outline=line)
    else:
        draw.rectangle(box, fill=fill, outline=line, width=width)


def render() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    prs = Presentation(PPTX)
    width, height = px(prs.slide_width), px(prs.slide_height)
    previews: list[Image.Image] = []
    overflow: list[str] = []
    for slide_no, slide in enumerate(prs.slides, 1):
        canvas = Image.new("RGB", (width, height), "white")
        draw = ImageDraw.Draw(canvas)
        for shape in slide.shapes:
            box = (px(shape.left), px(shape.top), px(shape.left + shape.width), px(shape.top + shape.height))
            if shape.shape_type == MSO_SHAPE_TYPE.PICTURE:
                try:
                    picture = Image.open(BytesIO(shape.image.blob)).convert("RGBA")
                    picture.thumbnail((max(1, box[2] - box[0]), max(1, box[3] - box[1])))
                    canvas.paste(picture, (box[0], box[1]), picture)
                except OSError:
                    pass
            elif shape.shape_type == MSO_SHAPE_TYPE.LINE:
                _, line, line_w = shape_colors(shape)
                draw.line((box[0], box[1], box[2], box[3]), fill=line or "#D8DEE8", width=line_w)
            elif shape.shape_type == MSO_SHAPE_TYPE.AUTO_SHAPE:
                draw_auto_shape(draw, shape, box)
                draw_text(draw, shape, box, overflow, slide_no)
            else:
                draw_text(draw, shape, box, overflow, slide_no)
        path = OUT_DIR / f"slide-{slide_no:02d}.png"
        canvas.save(path)
        thumb = canvas.copy()
        thumb.thumbnail((640, 360))
        previews.append(thumb)

    cols = 2
    cell_w, cell_h = 680, 405
    rows = (len(previews) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * cell_w, rows * cell_h), "#E7EAF0")
    label_font = ImageFont.truetype(BOLD, 18)
    sheet_draw = ImageDraw.Draw(sheet)
    for idx, image in enumerate(previews):
        col, row = idx % cols, idx // cols
        x = col * cell_w + 20
        y = row * cell_h + 28
        sheet.paste(image, (x, y))
        sheet_draw.text((x, 5 + row * cell_h), f"Slide {idx + 1}", font=label_font, fill="#173B63")
    sheet.save(OUT_DIR / "contact-sheet.png")
    (OUT_DIR / "preview_overflow.txt").write_text("\n".join(overflow) or "none\n", encoding="utf-8")


if __name__ == "__main__":
    render()
