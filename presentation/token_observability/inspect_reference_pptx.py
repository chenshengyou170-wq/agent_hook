#!/usr/bin/env python3
"""Inspect the user-provided PPTX without modifying it."""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from zipfile import ZipFile

from PIL import Image, ImageDraw, ImageFont
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE


REFERENCE = Path("/home/abc/zju/陈圣友-科学营ppt.pptx")
OUT_DIR = Path("/home/abc/zju/codexscope/presentation/token_observability/reference_inspection")


def color_hex(color) -> str | None:
    if color is None:
        return None
    try:
        if color.type is None:
            return None
        rgb = color.rgb
        return str(rgb) if rgb is not None else f"theme:{color.theme_color}"
    except (AttributeError, TypeError, ValueError):
        return None


def shape_fill(shape) -> str | None:
    try:
        fill = shape.fill
        if fill.type is None:
            return None
        return color_hex(fill.fore_color)
    except (AttributeError, TypeError, ValueError):
        return None


def inspect() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    prs = Presentation(REFERENCE)
    fonts: Counter[str] = Counter()
    sizes: Counter[str] = Counter()
    text_colors: Counter[str] = Counter()
    fills: Counter[str] = Counter()
    lines: list[str] = [
        f"slides: {len(prs.slides)}",
        f"size_inches: {prs.slide_width / 914400:.3f} x {prs.slide_height / 914400:.3f}",
        "",
    ]

    for index, slide in enumerate(prs.slides, 1):
        title = ""
        if slide.shapes.title is not None:
            title = slide.shapes.title.text.strip().replace("\n", " / ")
        image_count = sum(
            1 for shape in slide.shapes if shape.shape_type == MSO_SHAPE_TYPE.PICTURE
        )
        texts: list[str] = []
        for shape in slide.shapes:
            fill = shape_fill(shape)
            if fill:
                fills[fill] += 1
            if not getattr(shape, "has_text_frame", False):
                continue
            clean = " ".join(shape.text.split())
            if clean:
                texts.append(clean)
            for paragraph in shape.text_frame.paragraphs:
                for run in paragraph.runs:
                    if run.font.name:
                        fonts[run.font.name] += 1
                    if run.font.size:
                        sizes[f"{run.font.size.pt:.1f}"] += 1
                    value = color_hex(run.font.color)
                    if value:
                        text_colors[value] += 1
        layout_name = getattr(slide.slide_layout, "name", "")
        lines.append(
            f"SLIDE {index:02d} | layout={layout_name!r} | shapes={len(slide.shapes)} | "
            f"pictures={image_count} | title={title!r}"
        )
        for text in texts:
            lines.append(f"  TEXT: {text[:240]}")
        lines.append("")

    lines.extend(
        [
            "TOP FONTS:",
            *[f"  {key}: {count}" for key, count in fonts.most_common(20)],
            "TOP FONT SIZES:",
            *[f"  {key} pt: {count}" for key, count in sizes.most_common(20)],
            "TOP TEXT COLORS:",
            *[f"  {key}: {count}" for key, count in text_colors.most_common(20)],
            "TOP FILLS:",
            *[f"  {key}: {count}" for key, count in fills.most_common(20)],
        ]
    )
    (OUT_DIR / "reference_summary.txt").write_text("\n".join(lines), encoding="utf-8")


def extract_media_contact_sheet() -> None:
    media_dir = OUT_DIR / "media"
    media_dir.mkdir(parents=True, exist_ok=True)
    with ZipFile(REFERENCE) as archive:
        names = [
            name
            for name in archive.namelist()
            if name.startswith("ppt/media/")
            and name.lower().endswith((".png", ".jpg", ".jpeg"))
        ]
        for name in names:
            (media_dir / Path(name).name).write_bytes(archive.read(name))
        if "docProps/thumbnail.jpeg" in archive.namelist():
            (OUT_DIR / "thumbnail.jpeg").write_bytes(archive.read("docProps/thumbnail.jpeg"))

    thumbs: list[tuple[str, Image.Image]] = []
    for path in sorted(media_dir.iterdir()):
        try:
            with Image.open(path) as image:
                copy = image.convert("RGB")
                copy.thumbnail((320, 180))
                thumbs.append((path.name, copy.copy()))
        except OSError:
            continue
    cols = 4
    cell_w, cell_h = 350, 225
    rows = (len(thumbs) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * cell_w, max(1, rows) * cell_h), "white")
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.load_default()
    for idx, (name, thumb) in enumerate(thumbs):
        col, row = idx % cols, idx // cols
        x = col * cell_w + (cell_w - thumb.width) // 2
        y = row * cell_h + 8
        sheet.paste(thumb, (x, y))
        draw.text((col * cell_w + 10, row * cell_h + 194), name, fill="#222222", font=font)
    sheet.save(OUT_DIR / "media_contact_sheet.png")


if __name__ == "__main__":
    inspect()
    extract_media_contact_sheet()
