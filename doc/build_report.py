#!/usr/bin/env python3
"""Build the Chinese CodexScope group-meeting deck as a 16:9 PDF.

The source is intentionally self-contained: all diagrams and charts are drawn
with Matplotlib, and every experimental number is tied to a repository artifact
named on the corresponding slide.  Run from this directory:

    python3 build_report.py
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

os.environ.setdefault(
    "MPLCONFIGDIR", str(Path(tempfile.gettempdir()) / "codexscope-mpl-cache")
)

import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.font_manager import FontProperties
from matplotlib.patches import Circle, FancyArrowPatch, FancyBboxPatch, Rectangle


ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "report.pdf"

INK = "#17233A"
MUTED = "#64748B"
CANVAS = "#F4F7FB"
LINE = "#DCE5F0"
WHITE = "#FFFFFF"
BLUE = "#246BCE"
TEAL = "#0C8F8A"
ORANGE = "#E98936"
RED = "#D45151"
GREEN = "#238B63"
PURPLE = "#7656C9"


def _first_existing(*paths: str) -> str:
    for raw in paths:
        path = Path(raw)
        if path.exists():
            return str(path)
    raise FileNotFoundError(
        "A Chinese font was not found. Install fonts-noto-cjk or set up one "
        "of the font paths documented in COMPILE.md."
    )


REGULAR_PATH = _first_existing(
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf",
)
BOLD_PATH = _first_existing(
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf",
)
MONO_PATH = _first_existing(
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    "/usr/share/fonts/truetype/liberation2/LiberationMono-Regular.ttf",
)

FONT = FontProperties(fname=REGULAR_PATH)
FONT_BOLD = FontProperties(fname=BOLD_PATH)
FONT_MONO = FontProperties(fname=MONO_PATH)


def rgb(color: str, alpha: float) -> tuple[float, float, float, float]:
    color = color.lstrip("#")
    return tuple(int(color[i : i + 2], 16) / 255 for i in (0, 2, 4)) + (alpha,)


def text(
    ax,
    x: float,
    y: float,
    value: str,
    *,
    size: float = 13,
    color: str = INK,
    bold: bool = False,
    mono: bool = False,
    ha: str = "left",
    va: str = "top",
    linespacing: float = 1.35,
    zorder: int = 5,
):
    prop = FONT_MONO if mono else (FONT_BOLD if bold else FONT)
    return ax.text(
        x,
        y,
        value,
        transform=ax.transAxes,
        fontsize=size,
        color=color,
        fontproperties=prop,
        ha=ha,
        va=va,
        linespacing=linespacing,
        zorder=zorder,
    )


def box(
    ax,
    x: float,
    y: float,
    w: float,
    h: float,
    *,
    face: str = WHITE,
    edge: str = LINE,
    linewidth: float = 0.8,
    radius: float = 0.018,
    alpha: float | None = None,
    zorder: int = 1,
):
    patch = FancyBboxPatch(
        (x, y),
        w,
        h,
        transform=ax.transAxes,
        boxstyle=f"round,pad=0.006,rounding_size={radius}",
        facecolor=face,
        edgecolor=edge,
        linewidth=linewidth,
        alpha=alpha,
        zorder=zorder,
    )
    ax.add_patch(patch)
    return patch


def pill(ax, x: float, y: float, label: str, color: str, *, width: float | None = None):
    if width is None:
        width = max(0.075, 0.011 * len(label) + 0.038)
    box(ax, x, y - 0.032, width, 0.045, face=rgb(color, 0.11), edge=rgb(color, 0.22), radius=0.013)
    text(ax, x + width / 2, y - 0.008, label, size=9.2, color=color, bold=True, ha="center", va="center")
    return width


def arrow(ax, start, end, *, color: str = BLUE, linewidth: float = 1.5, dashed: bool = False):
    patch = FancyArrowPatch(
        start,
        end,
        transform=ax.transAxes,
        arrowstyle="-|>",
        mutation_scale=12,
        linewidth=linewidth,
        color=color,
        linestyle="--" if dashed else "-",
        zorder=3,
    )
    ax.add_patch(patch)


def bullet(ax, x: float, y: float, value: str, *, color: str = BLUE, size: float = 12.5):
    ax.add_patch(Circle((x, y - 0.011), 0.0055, transform=ax.transAxes, facecolor=color, edgecolor="none", zorder=6))
    text(ax, x + 0.017, y, value, size=size, va="top")


def metric(ax, x: float, y: float, w: float, value: str, label: str, color: str):
    box(ax, x, y, w, 0.13, edge=rgb(color, 0.35))
    text(ax, x + 0.02, y + 0.102, value, size=24, color=color, bold=True)
    text(ax, x + 0.02, y + 0.037, label, size=9.5, color=MUTED)


def footer(ax, page: int, source: str | None = None):
    text(ax, 0.052, 0.025, "CodexScope · 组会汇报 · 2026.07.19", size=7.7, color=MUTED, va="bottom")
    if source:
        text(ax, 0.50, 0.025, source, size=6.5, color=MUTED, mono=True, ha="center", va="bottom")
    text(ax, 0.948, 0.025, f"{page}/16", size=7.7, color=MUTED, ha="right", va="bottom")


def slide(title: str | None, page: int, *, dark: bool = False):
    fig = plt.figure(figsize=(13.333, 7.5), facecolor=INK if dark else CANVAS)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")
    if title:
        text(ax, 0.052, 0.934, title, size=21.5, bold=True, va="top")
        ax.add_patch(Rectangle((0.052, 0.872), 0.072, 0.004, transform=ax.transAxes, color=BLUE, linewidth=0))
        ax.add_patch(Rectangle((0.124, 0.8735), 0.824, 0.0015, transform=ax.transAxes, color=LINE, linewidth=0))
        footer(ax, page)
    return fig, ax


def finish(pdf: PdfPages, fig):
    pdf.savefig(fig, facecolor=fig.get_facecolor(), bbox_inches=None)
    plt.close(fig)


def slide_01(pdf: PdfPages):
    fig, ax = slide(None, 1, dark=True)
    ax.add_patch(Circle((0.86, 0.86), 0.22, transform=ax.transAxes, color=BLUE, alpha=0.95))
    ax.add_patch(Circle((0.95, 0.12), 0.18, transform=ax.transAxes, color=TEAL, alpha=0.75))
    ax.add_patch(Circle((0.01, 0.94), 0.10, transform=ax.transAxes, color=ORANGE, alpha=0.88))
    text(ax, 0.07, 0.77, "CodexScope", size=36, color=WHITE, bold=True)
    text(ax, 0.07, 0.66, "把一次 Codex 运行还原成可核验的动作链", size=21, color="#DDE7F5", bold=True)
    text(ax, 0.07, 0.595, "本地闭环设计与一次最小端到端示例", size=12.5, color="#9FB0C7")
    labels = ["协议 / hooks", "统一事件", "快照差异", "函数影响", "溯源图"]
    xs = [0.07, 0.255, 0.44, 0.625, 0.81]
    for i, (x, label) in enumerate(zip(xs, labels)):
        box(ax, x, 0.34, 0.145, 0.105, face="#21324B", edge="#53657E", radius=0.016)
        text(ax, x + 0.0725, 0.392, label, size=11, color=WHITE, bold=True, ha="center", va="center")
        if i < len(xs) - 1:
            arrow(ax, (x + 0.148, 0.392), (xs[i + 1] - 0.008, 0.392), color="#91A3B9", linewidth=1.2)
    text(ax, 0.07, 0.095, "组会汇报", size=10.5, color="#9FB0C7", va="bottom")
    text(ax, 0.93, 0.095, "2026 年 7 月 19 日", size=10.5, color="#9FB0C7", ha="right", va="bottom")
    finish(pdf, fig)


def slide_02(pdf: PdfPages):
    fig, ax = slide("切入：协议没有上报 fileChange，工作区却真的变了", 2)
    footer(ax, 2, "summary.json · snapshots/baseline/main.py · snapshots/items/.../main.py")
    box(ax, 0.055, 0.15, 0.235, 0.65)
    pill(ax, 0.075, 0.755, "协议侧", BLUE)
    text(ax, 0.075, 0.64, "0", size=38, color=BLUE, bold=True)
    text(ax, 0.075, 0.55, "fileChange 事件", size=15, bold=True)
    text(ax, 0.075, 0.40, "只看协议，会得到\n“没有文件修改”的结论。", size=12.5, color=MUTED)

    box(ax, 0.315, 0.15, 0.40, 0.65)
    pill(ax, 0.337, 0.755, "工作区字节", GREEN, width=0.105)
    text(ax, 0.337, 0.68, "baseline / main.py", size=8.7, color=MUTED, mono=True)
    box(ax, 0.337, 0.51, 0.356, 0.13, face="#F8FAFC")
    text(ax, 0.355, 0.61, 'def hello():\n    return "world"', size=11, mono=True)
    text(ax, 0.337, 0.45, "after / main.py", size=8.7, color=MUTED, mono=True)
    box(ax, 0.337, 0.28, 0.356, 0.13, face="#F1FAF6", edge=rgb(GREEN, 0.35))
    text(ax, 0.355, 0.38, 'def hello():\n    return "hello world"', size=11, mono=True, color=GREEN)

    box(ax, 0.74, 0.15, 0.205, 0.65, edge=rgb(ORANGE, 0.45))
    pill(ax, 0.762, 0.755, "要回答的问题", ORANGE, width=0.12)
    bullet(ax, 0.77, 0.63, "哪条动作改了文件？", color=ORANGE)
    bullet(ax, 0.77, 0.50, "具体落在哪个函数？", color=ORANGE)
    bullet(ax, 0.77, 0.37, "结论来自哪类证据？", color=ORANGE)
    finish(pdf, fig)


def slide_03(pdf: PdfPages):
    fig, ax = slide("目标不是猜“为什么这样想”，而是核对“实际发生了什么”", 3)
    footer(ax, 3, "README.md · src/codexscope/provenance.py")
    inputs = [(0.08, 0.68, "app-server 协议流"), (0.08, 0.48, "lifecycle hook 旁路记录"), (0.08, 0.28, "Git baseline 与工作区版本")]
    for x, y, label in inputs:
        box(ax, x, y, 0.25, 0.12)
        text(ax, x + 0.125, y + 0.06, label, size=12.2, bold=True, ha="center", va="center")
    box(ax, 0.42, 0.39, 0.25, 0.23, face=rgb(BLUE, 0.08), edge=rgb(BLUE, 0.45))
    text(ax, 0.545, 0.535, "按 run / turn / item 对齐", size=13.5, color=BLUE, bold=True, ha="center")
    text(ax, 0.545, 0.46, "保留动作、状态、时刻\n以及每条关系的证据来源", size=11.8, ha="center")
    for _, y, _ in inputs:
        arrow(ax, (0.33, y + 0.06), (0.42, 0.505), linewidth=1.1)
    for y, label in [(0.62, "时间线与状态"), (0.39, "文件 / 函数影响")]:
        box(ax, 0.75, y, 0.18, 0.12)
        text(ax, 0.84, y + 0.06, label, size=12.2, bold=True, ha="center", va="center")
        arrow(ax, (0.67, 0.505), (0.75, y + 0.06), linewidth=1.1)
    box(ax, 0.70, 0.15, 0.23, 0.14, edge=rgb(ORANGE, 0.42))
    text(ax, 0.72, 0.25, "当前边界", size=11.5, color=ORANGE, bold=True)
    text(ax, 0.72, 0.205, "记录外显动作；分数表示证据强弱，\n不重建思维链，也不当作概率。", size=9.8, color=MUTED)
    finish(pdf, fig)


def slide_04(pdf: PdfPages):
    fig, ax = slide("当前闭环分为五步：采集、归一化、快照、映射、报告", 4)
    footer(ax, 4, "src/codexscope/cli.py · runner.py · redaction.py · render.py")
    stages = [
        ("1 采集", "app-server\n+ hooks", BLUE),
        ("2 归一化", "生命周期配对\n+ 统一排序", PURPLE),
        ("3 快照", "Git baseline\n+ 内容哈希", ORANGE),
        ("4 映射", "diff 行区间\n+ AST 函数区间", TEAL),
        ("5 输出", "溯源图\n+ HTML 时间线", GREEN),
    ]
    xs = [0.055, 0.24, 0.425, 0.61, 0.795]
    for i, (x, (label, detail, color)) in enumerate(zip(xs, stages)):
        box(ax, x, 0.45, 0.15, 0.29)
        pill(ax, x + 0.018, 0.70, label, color, width=0.11)
        text(ax, x + 0.075, 0.585, detail, size=11.8, ha="center", va="center")
        if i < 4:
            arrow(ax, (x + 0.153, 0.595), (xs[i + 1] - 0.006, 0.595), linewidth=1.2)
    box(ax, 0.055, 0.14, 0.89, 0.21)
    rows = [
        ("编排入口", "runner.py 采集；cli.py 依次调用 normalize → enrich → provenance → render"),
        ("运行约束", "干净 Git 工作树；trace 在仓库外；记录版本、模型、配置与协议 schema 指纹"),
        ("隐私边界", "递归脱敏并限制大小；公开 HTML 不嵌入 raw payload、prompt 或命令输出"),
    ]
    for i, (k, v) in enumerate(rows):
        yy = 0.303 - i * 0.063
        text(ax, 0.075, yy, k, size=10.4, color=BLUE, bold=True)
        text(ax, 0.18, yy, v, size=10.3)
    finish(pdf, fig)


def slide_05(pdf: PdfPages):
    fig, ax = slide("app-server 给出主线，hooks 在工具边界提供独立旁证", 5)
    footer(ax, 5, "appserver.py · hook_collector.py · test/demo-run/raw/hooks.jsonl")
    text(ax, 0.055, 0.70, "app-server", size=12, color=BLUE, bold=True)
    text(ax, 0.055, 0.38, "hook spool", size=12, color=TEAL, bold=True)
    ax.plot([0.17, 0.70], [0.71, 0.71], transform=ax.transAxes, color=LINE, linewidth=2)
    ax.plot([0.17, 0.70], [0.39, 0.39], transform=ax.transAxes, color=LINE, linewidth=2)
    events = [(0.22, 0.71, "hook completed", BLUE), (0.43, 0.71, "command", ORANGE), (0.65, 0.71, "hook completed", BLUE)]
    hooks = [(0.25, 0.39, "PreToolUse", TEAL), (0.68, 0.39, "PostToolUse", TEAL)]
    for x, y, label, color in events + hooks:
        ax.add_patch(Circle((x, y), 0.008, transform=ax.transAxes, facecolor=color, edgecolor="none", zorder=6))
        text(ax, x, y + (0.04 if y > 0.5 else -0.04), label, size=9.2, color=color, bold=True, ha="center", va="bottom" if y > 0.5 else "top")
    arrow(ax, (0.25, 0.41), (0.43, 0.69), color=MUTED, linewidth=1.0, dashed=True)
    arrow(ax, (0.43, 0.69), (0.68, 0.41), color=MUTED, linewidth=1.0, dashed=True)
    text(ax, 0.465, 0.53, "raw 记录中用同一 tool_use_id 核对", size=9.2, color=MUTED, ha="center")
    box(ax, 0.76, 0.57, 0.18, 0.18, edge=rgb(BLUE, 0.4))
    text(ax, 0.78, 0.72, "app-server", size=11.5, color=BLUE, bold=True)
    text(ax, 0.78, 0.66, "thread / turn / item\n状态、命令、退出码", size=9.6)
    box(ax, 0.76, 0.35, 0.18, 0.16, edge=rgb(TEAL, 0.4))
    text(ax, 0.78, 0.48, "hooks", size=11.5, color=TEAL, bold=True)
    text(ax, 0.78, 0.42, "Pre/PostToolUse\n会话与权限边界", size=9.6)
    box(ax, 0.76, 0.15, 0.18, 0.14, edge=rgb(ORANGE, 0.45))
    text(ax, 0.78, 0.255, "当前限制", size=10, color=ORANGE, bold=True)
    text(ax, 0.78, 0.215, "显式 hook → tool 图边\n仍待实现。", size=9.1, color=MUTED)
    finish(pdf, fig)


def slide_06(pdf: PdfPages):
    fig, ax = slide("331 条协议包与 13 条旁路记录，被归并为 44 条统一观测", 6)
    footer(ax, 6, "raw/appserver.jsonl · raw/hooks.jsonl · normalization_summary.json")
    for y, value, label, color in [(0.62, "331", "app-server envelopes", BLUE), (0.42, "13", "hook spool records", TEAL)]:
        box(ax, 0.07, y, 0.20, 0.14)
        text(ax, 0.095, y + 0.11, value, size=23, color=color, bold=True)
        text(ax, 0.095, y + 0.045, label, size=9.2, color=MUTED, mono=True)
    box(ax, 0.36, 0.42, 0.23, 0.34, face=rgb(PURPLE, 0.07), edge=rgb(PURPLE, 0.4))
    text(ax, 0.475, 0.68, "归一化 reducer", size=13.5, color=PURPLE, bold=True, ha="center")
    text(ax, 0.475, 0.59, "start / delta / completed\n配对、累积、保留 incomplete", size=11, ha="center")
    arrow(ax, (0.27, 0.69), (0.36, 0.63), linewidth=1.2)
    arrow(ax, (0.27, 0.49), (0.36, 0.55), linewidth=1.2)
    box(ax, 0.68, 0.49, 0.23, 0.23, face=rgb(BLUE, 0.07), edge=rgb(BLUE, 0.42))
    text(ax, 0.795, 0.67, "44", size=30, color=BLUE, bold=True, ha="center")
    text(ax, 0.795, 0.57, "统一观测记录", size=12.5, bold=True, ha="center")
    arrow(ax, (0.59, 0.59), (0.68, 0.605), linewidth=1.2)
    metric(ax, 0.68, 0.27, 0.105, "31", "app-server", BLUE)
    metric(ax, 0.805, 0.27, 0.105, "13", "hook", TEAL)
    box(ax, 0.07, 0.16, 0.52, 0.18)
    text(ax, 0.095, 0.305, "180 reasoning delta → 6 reasoning 观测", size=10.5, color=PURPLE, bold=True)
    text(ax, 0.095, 0.25, "68 message delta → 1 agent message 观测", size=10.5, color=ORANGE, bold=True)
    text(ax, 0.095, 0.195, "本次 anomaly = 0；这不等于已测得采集召回率。", size=9.8, color=MUTED)
    finish(pdf, fig)


def slide_07(pdf: PdfPages):
    fig, ax = slide("快照补漏：在工具完成边界核对“工作区字节是否变化”", 7)
    footer(ax, 7, "src/codexscope/snapshots.py · snapshots/reconciliation_summary.json")
    stages = [
        ("baseline", "直接读取\nGit blob", BLUE),
        ("工具结束", "command / MCP\n/ patch", ORANGE),
        ("扫描", "lstat +\nstat cache", PURPLE),
        ("比较", "SHA-256 +\n内容版本", TEAL),
    ]
    xs = [0.055, 0.235, 0.415, 0.595]
    for i, (x, (label, detail, color)) in enumerate(zip(xs, stages)):
        box(ax, x, 0.53, 0.145, 0.22)
        pill(ax, x + 0.018, 0.71, label, color, width=0.105)
        text(ax, x + 0.0725, 0.605, detail, size=10.8, ha="center", va="center")
        if i < 3:
            arrow(ax, (x + 0.148, 0.64), (xs[i + 1] - 0.006, 0.64), linewidth=1.15)
    box(ax, 0.235, 0.31, 0.505, 0.12, face=rgb(GREEN, 0.08), edge=rgb(GREEN, 0.42))
    text(ax, 0.4875, 0.37, "没有 fileChange 也输出 before / after，并按 item 归属", size=11.2, color=GREEN, bold=True, ha="center", va="center")
    arrow(ax, (0.668, 0.53), (0.69, 0.43), color=GREEN, linewidth=1.1)
    metric(ax, 0.78, 0.62, 0.16, "6", "扫描轮次", PURPLE)
    metric(ax, 0.78, 0.45, 0.16, "4", "stat cache hits", BLUE)
    metric(ax, 0.78, 0.28, 0.16, "2 / 70 B", "实际哈希文件 / 字节", TEAL)
    box(ax, 0.055, 0.15, 0.685, 0.10)
    text(ax, 0.075, 0.22, "候选 = tracked + 非 ignored untracked；读取不跟随符号链接。", size=10.4)
    text(ax, 0.075, 0.178, "这是工作区证据，不是内核级文件系统真值。", size=9.2, color=MUTED)
    finish(pdf, fig)


def slide_08(pdf: PdfPages):
    fig, ax = slide("函数映射：把读区间或差异行投影到当时版本的 AST 区间", 8)
    footer(ax, 8, "commands.py · diffmap.py · symbols.py · enrich.py")
    labels = ["commandActions\n或 shell parser", "读取区间\n或 diff hunk", "tree-sitter\n函数起止行", "相交 / 包围\n函数集合"]
    xs = [0.055, 0.235, 0.415, 0.595]
    for i, (x, label) in enumerate(zip(xs, labels)):
        color = TEAL if i == 3 else BLUE
        box(ax, x, 0.62, 0.145, 0.15, face=rgb(color, 0.05), edge=rgb(color, 0.3))
        text(ax, x + 0.0725, 0.695, label, size=10.4, ha="center", va="center", bold=i == 3, color=color if i == 3 else INK)
        if i < 3:
            arrow(ax, (x + 0.148, 0.695), (xs[i + 1] - 0.006, 0.695), linewidth=1.1)
    box(ax, 0.055, 0.25, 0.685, 0.27)
    text(ax, 0.08, 0.465, "1", size=10, color=MUTED, mono=True)
    text(ax, 0.115, 0.465, "def hello():", size=11.5, mono=True)
    ax.add_patch(Rectangle((0.071, 0.31), 0.62, 0.085, transform=ax.transAxes, facecolor=rgb(ORANGE, 0.10), edgecolor="none"))
    text(ax, 0.08, 0.375, "2", size=10, color=MUTED, mono=True)
    text(ax, 0.115, 0.375, 'return "hello world"', size=11.5, mono=True)
    pill(ax, 0.51, 0.465, "hello = lines 1–2", TEAL, width=0.16)
    text(ax, 0.08, 0.285, "差异发生在第 2 行，落入 hello() 的 1–2 行区间。", size=10.7)
    cards = [("显式 cat 读取", "READS hello", "0.98", BLUE), ("复合命令 fallback", "READS hello", "0.82", ORANGE), ("快照差异 + AST", "MODIFIES hello", "0.93", TEAL)]
    for i, (label, rel, score, color) in enumerate(cards):
        y = 0.60 - i * 0.17
        box(ax, 0.78, y, 0.16, 0.135, edge=rgb(color, 0.4))
        text(ax, 0.795, y + 0.105, label, size=9.2, color=color, bold=True)
        text(ax, 0.795, y + 0.05, rel, size=9.3, mono=True)
        text(ax, 0.925, y + 0.05, score, size=11, color=color, bold=True, ha="right")
    finish(pdf, fig)


def slide_09(pdf: PdfPages):
    fig, ax = slide("溯源图只表达有证据的关系；分数表示证据强弱，不是概率", 9)
    footer(ax, 9, "src/codexscope/provenance.py · enrich.py")
    box(ax, 0.055, 0.15, 0.62, 0.65)
    nodes = {
        "agent": (0.13, 0.49, BLUE, "agent"),
        "cat": (0.31, 0.64, ORANGE, "cat main.py"),
        "sed": (0.31, 0.34, ORANGE, "sed -i ..."),
        "fn": (0.54, 0.64, TEAL, "function: hello"),
        "file": (0.54, 0.34, TEAL, "file: main.py"),
    }
    for _, (x, y, color, label) in nodes.items():
        w = 0.13 if label != "agent" else 0.08
        box(ax, x - w / 2, y - 0.047, w, 0.094, face=rgb(color, 0.09), edge=rgb(color, 0.45))
        text(ax, x, y, label, size=9.7, color=color, bold=True, ha="center", va="center", mono="main.py" in label or "sed" in label)
    arrow(ax, (0.17, 0.51), (0.245, 0.62), color=BLUE, linewidth=1.1)
    arrow(ax, (0.17, 0.47), (0.245, 0.36), color=BLUE, linewidth=1.1)
    arrow(ax, (0.375, 0.64), (0.475, 0.64), color=TEAL, linewidth=1.1)
    arrow(ax, (0.375, 0.37), (0.475, 0.61), color=ORANGE, linewidth=1.1)
    arrow(ax, (0.375, 0.34), (0.475, 0.34), color=ORANGE, linewidth=1.1)
    text(ax, 0.41, 0.675, "READS 0.98", size=8, color=TEAL, ha="center", mono=True)
    text(ax, 0.43, 0.505, "MODIFIES 0.93", size=8, color=ORANGE, ha="center", mono=True)
    text(ax, 0.425, 0.31, "WRITES 0.93", size=8, color=ORANGE, ha="center", mono=True)
    text(ax, 0.365, 0.205, "聚焦子图：展示证据关系，而不是把全部节点堆成“毛线团”。", size=9.3, color=MUTED, ha="center")
    info = [("结构关系", "parent / actor / 顺序\nscore = 1.0", BLUE), ("函数关系", "命令、快照、diff\n与 AST 的组合证据", TEAL), ("因果候选", "测试转换最高 0.9\ninferred_not_proven", ORANGE)]
    for i, (label, detail, color) in enumerate(info):
        y = 0.61 - i * 0.20
        box(ax, 0.72, y, 0.22, 0.17, edge=rgb(color, 0.42))
        text(ax, 0.74, y + 0.135, label, size=11, color=color, bold=True)
        text(ax, 0.74, y + 0.08, detail, size=9.5, color=MUTED)
    finish(pdf, fig)


def slide_10(pdf: PdfPages):
    fig, ax = slide("最小实验只验证链路，不评测模型能力", 10)
    footer(ax, 10, "test/demo-run/manifest.json · snapshots/baseline/main.py")
    box(ax, 0.055, 0.15, 0.54, 0.65)
    pill(ax, 0.08, 0.755, "任务", BLUE)
    text(ax, 0.08, 0.68, "把 hello() 的返回值从 “world” 改成\n“hello world”，并运行脚本。", size=13.2, bold=True)
    box(ax, 0.08, 0.39, 0.47, 0.16, face="#F8FAFC")
    text(ax, 0.105, 0.515, 'def hello():\n    return "world"', size=12, mono=True)
    box(ax, 0.08, 0.22, 0.47, 0.10, face=rgb(BLUE, 0.06), edge=rgb(BLUE, 0.35))
    text(ax, 0.315, 0.27, "两行 Python 文件、单次 run：只检查端到端证据链是否闭合。", size=10.5, color=BLUE, ha="center", va="center")
    box(ax, 0.63, 0.15, 0.315, 0.65)
    pill(ax, 0.655, 0.755, "运行环境", TEAL, width=0.10)
    rows = [
        ("CodexScope", "0.2.0"), ("Python", "3.11.9"), ("Codex CLI", "0.144.1"),
        ("model", "kimi-for-coding"), ("network", "off"), ("approval", "never"),
        ("Git commit", "30d4b25"), ("run / turn", "18.301 s / 16.953 s"),
    ]
    for i, (k, v) in enumerate(rows):
        y = 0.68 - i * 0.061
        text(ax, 0.66, y, k, size=9.8, color=MUTED, mono=k in {"model", "Git commit"})
        text(ax, 0.92, y, v, size=9.8, bold=True, ha="right", mono=k in {"model", "Git commit"})
        if i < len(rows) - 1:
            ax.plot([0.66, 0.92], [y - 0.035, y - 0.035], transform=ax.transAxes, color=LINE, linewidth=0.5)
    finish(pdf, fig)


def slide_11(pdf: PdfPages):
    fig, ax = slide("一次运行经历了“查找—读取—修改—失败—恢复”", 11)
    footer(ax, 11, "test/demo-run/enriched.json · raw/appserver.jsonl")
    xs = [0.09, 0.285, 0.48, 0.675, 0.87]
    ax.plot([xs[0], xs[-1]], [0.61, 0.61], transform=ax.transAxes, color=LINE, linewidth=3)
    events = [
        ("1", "find", "找 Python 文件", "exit 0", GREEN),
        ("2", "cat", "读取 main.py", "exit 0", GREEN),
        ("3", "sed", "替换返回值", "exit 0", GREEN),
        ("4", "python", "复合命令", "exit 127", RED),
        ("5", "python3", "运行脚本", "exit 0", GREEN),
    ]
    for x, (num, cmd, detail, status, color) in zip(xs, events):
        ax.add_patch(Circle((x, 0.61), 0.013, transform=ax.transAxes, facecolor=color, edgecolor=WHITE, linewidth=1.5, zorder=6))
        text(ax, x, 0.68, cmd, size=11.3, color=color, bold=True, ha="center", mono=True)
        box(ax, x - 0.022, 0.545, 0.044, 0.044, face=rgb(color, 0.12), edge=rgb(color, 0.25), radius=0.02)
        text(ax, x, 0.567, num, size=8.5, color=color, bold=True, ha="center", va="center")
        text(ax, x, 0.48, detail + "\n" + status, size=9.5, color=RED if color == RED else MUTED, ha="center")
    box(ax, 0.055, 0.18, 0.53, 0.16, edge=rgb(RED, 0.45))
    pill(ax, 0.075, 0.305, "失败证据", RED, width=0.09)
    text(ax, 0.075, 0.25, "zsh:1: command not found: python", size=11.3, color=RED, mono=True)
    text(ax, 0.555, 0.25, "exit 127", size=11.3, color=RED, bold=True, ha="right", mono=True)
    box(ax, 0.62, 0.18, 0.325, 0.16, edge=rgb(ORANGE, 0.45))
    text(ax, 0.64, 0.30, "解释边界", size=10.5, color=ORANGE, bold=True)
    text(ax, 0.64, 0.255, "python3 main.py 只证明进程 exit 0；\n文件没有调用或断言 hello()。", size=9.6)
    finish(pdf, fig)


def slide_12(pdf: PdfPages):
    fig, ax = slide("结果一：5 条命令都有 Pre/Post 旁证，但 44 不等于 44 个独立动作", 12)
    footer(ax, 12, "normalization_summary.json · raw/hooks.jsonl")
    box(ax, 0.055, 0.15, 0.60, 0.65)
    pill(ax, 0.08, 0.755, "13 次 hook invocation", TEAL, width=0.17)
    xs = [0.12, 0.23, 0.34, 0.45, 0.56]
    for i, x in enumerate(xs, start=1):
        for y, label, color in [(0.62, "Pre", TEAL), (0.50, f"cmd {i}", ORANGE), (0.38, "Post", TEAL)]:
            box(ax, x - 0.035, y - 0.028, 0.07, 0.056, face=rgb(color, 0.09), edge=rgb(color, 0.32), radius=0.012)
            text(ax, x, y, label, size=8.5, color=color, bold=True, ha="center", va="center", mono="cmd" in label)
        arrow(ax, (x, 0.59), (x, 0.535), color=MUTED, linewidth=0.8)
        arrow(ax, (x, 0.47), (x, 0.415), color=MUTED, linewidth=0.8)
    extras = [(0.10, "SessionStart ×1"), (0.29, "UserPromptSubmit ×1"), (0.50, "Stop ×1")]
    for x, label in extras:
        box(ax, x, 0.22, 0.15, 0.065, face=rgb(BLUE, 0.07), edge=rgb(BLUE, 0.3), radius=0.012)
        text(ax, x + 0.075, 0.2525, label, size=8.2, color=BLUE, ha="center", va="center")
    text(ax, 0.08, 0.18, "5 对 Pre/Post + SessionStart + UserPromptSubmit + Stop = 13", size=9, color=MUTED)
    metric(ax, 0.70, 0.62, 0.24, "31", "app-server 统一观测", BLUE)
    metric(ax, 0.70, 0.45, 0.24, "13", "hook 旁路观测", TEAL)
    box(ax, 0.70, 0.20, 0.24, 0.18, edge=rgb(ORANGE, 0.45))
    text(ax, 0.72, 0.34, "为什么不是 26 次 hook？", size=10.3, color=ORANGE, bold=True)
    text(ax, 0.72, 0.29, "31 条里含 13 条 app-server\nhook/completed；与旁路记录\n观察的是同一批调用。", size=9.2, color=MUTED)
    finish(pdf, fig)


def slide_13(pdf: PdfPages):
    fig, ax = slide("结果二：0 次协议 fileChange，快照仍找到 1 次真实写入", 13)
    footer(ax, 13, "summary.json · enriched.json · snapshots/index.jsonl")
    box(ax, 0.055, 0.15, 0.54, 0.65)
    pill(ax, 0.08, 0.755, "before / after", ORANGE, width=0.13)
    text(ax, 0.08, 0.68, "baseline", size=8.8, color=MUTED, mono=True)
    box(ax, 0.08, 0.53, 0.47, 0.11, face="#FFF7F7", edge=rgb(RED, 0.25))
    text(ax, 0.10, 0.615, 'def hello():\n-   return "world"', size=10.8, color=RED, mono=True)
    text(ax, 0.08, 0.47, "after sed", size=8.8, color=MUTED, mono=True)
    box(ax, 0.08, 0.32, 0.47, 0.11, face="#F1FAF6", edge=rgb(GREEN, 0.3))
    text(ax, 0.10, 0.405, 'def hello():\n+   return "hello world"', size=10.8, color=GREEN, mono=True)
    text(ax, 0.08, 0.25, "workspace_hash_scan → line 2 changed → hello(1–2)", size=10, color=TEAL, mono=True)
    metric(ax, 0.64, 0.65, 0.29, "0", "file_change_events", RED)
    metric(ax, 0.64, 0.48, 0.29, "1", "hash_scan_writes", GREEN)
    metric(ax, 0.64, 0.31, 0.29, "1", "function_modifications", TEAL)
    box(ax, 0.64, 0.15, 0.29, 0.11, edge=rgb(TEAL, 0.45))
    text(ax, 0.66, 0.23, "sed -i → main.py::hello", size=10.3, color=TEAL, bold=True, mono=True)
    text(ax, 0.66, 0.185, "score 0.93 · reported_by_app_server=false", size=8.6, color=MUTED, mono=True)
    finish(pdf, fig)


def slide_14(pdf: PdfPages):
    fig, ax = slide("结果三：47 个节点、115 条边把动作、文件和函数串起来", 14)
    footer(ax, 14, "test/demo-run/provenance_graph.json")
    box(ax, 0.055, 0.15, 0.57, 0.65)
    pill(ax, 0.08, 0.755, "边类型", BLUE)
    names = ["PERFORMS", "PRECEDES", "TRIGGERS", "READS", "WRITES", "MODIFIES"]
    values = [44, 40, 27, 2, 1, 1]
    colors = [BLUE, PURPLE, MUTED, TEAL, ORANGE, GREEN]
    max_v = 44
    for i, (name, val, color) in enumerate(zip(names, values, colors)):
        y = 0.68 - i * 0.083
        text(ax, 0.085, y, name, size=9, bold=True, mono=True)
        ax.add_patch(Rectangle((0.21, y - 0.006), 0.32 * val / max_v, 0.027, transform=ax.transAxes, facecolor=color, edgecolor="none", alpha=0.84))
        text(ax, 0.22 + 0.32 * val / max_v, y + 0.007, str(val), size=9.3, color=color, bold=True, va="center")
    box(ax, 0.67, 0.59, 0.26, 0.21, edge=rgb(BLUE, 0.42))
    text(ax, 0.70, 0.75, "47", size=27, color=BLUE, bold=True)
    text(ax, 0.70, 0.66, "nodes", size=9, color=MUTED, mono=True)
    text(ax, 0.82, 0.75, "115", size=27, color=PURPLE, bold=True)
    text(ax, 0.82, 0.66, "edges", size=9, color=MUTED, mono=True)
    text(ax, 0.70, 0.615, "47 = 44 观测 + actor + file + function", size=8.4, color=MUTED)
    box(ax, 0.67, 0.31, 0.26, 0.22, edge=rgb(ORANGE, 0.45))
    pill(ax, 0.695, 0.49, "111 条 score = 1.0", BLUE, width=0.17)
    pill(ax, 0.695, 0.42, "4 条 score < 1.0", ORANGE, width=0.17)
    text(ax, 0.695, 0.35, "READS 0.98 / 0.82\nWRITES 0.93 · MODIFIES 0.93", size=9, color=MUTED, mono=True)
    box(ax, 0.67, 0.15, 0.26, 0.10, face=rgb(TEAL, 0.06), edge=rgb(TEAL, 0.35))
    text(ax, 0.80, 0.20, "4 条非满分关系来自命令、快照、diff\n与 AST 的组合证据；分数未做概率校准。", size=9.2, color=TEAL, bold=True, ha="center", va="center")
    finish(pdf, fig)


def slide_15(pdf: PdfPages):
    fig, ax = slide("这次 demo 验证了链路，但还没有验证泛化和因果诊断", 15)
    footer(ax, 15, "summary.json · tests/ · README.md build order")
    box(ax, 0.055, 0.15, 0.43, 0.65, edge=rgb(GREEN, 0.42))
    pill(ax, 0.08, 0.755, "本例有证据支持", GREEN, width=0.15)
    items = [
        "两路记录可统一排序，未报告 anomaly",
        "未上报的 shell 写入被快照发现",
        "变更行映射到 Python hello()",
        "命令失败原因与恢复路径被保留",
    ]
    for i, item in enumerate(items):
        bullet(ax, 0.085, 0.67 - i * 0.095, item, color=GREEN, size=10.7)
    box(ax, 0.08, 0.22, 0.38, 0.12, face=rgb(GREEN, 0.05), edge=rgb(GREEN, 0.25))
    text(ax, 0.10, 0.31, "当前测试现状", size=9.8, color=GREEN, bold=True)
    text(ax, 0.10, 0.27, "当前全套自动化测试可完成；runner 退出、reader\n收尾与超时路径均已有回归覆盖。", size=8.8, color=MUTED)
    box(ax, 0.515, 0.15, 0.43, 0.65, edge=rgb(ORANGE, 0.45))
    pill(ax, 0.54, 0.755, "本例不能回答", ORANGE, width=0.13)
    limits = [
        "test transitions = 0：未验证 FIXES / CAUSES_FAILURE",
        "只有单 run：未展示跨运行比较",
        "两行单文件：不能给出召回率、准确率或规模结论",
        "hook→tool 已精确关联；UI 聚合与并发歧义展示仍待实现",
    ]
    for i, item in enumerate(limits):
        bullet(ax, 0.545, 0.67 - i * 0.095, item, color=ORANGE, size=9.7)
    box(ax, 0.54, 0.20, 0.38, 0.14, face=rgb(ORANGE, 0.05), edge=rgb(ORANGE, 0.28))
    text(ax, 0.56, 0.31, "下一轮实验", size=9.8, color=ORANGE, bold=True)
    text(ax, 0.56, 0.27, "多文件真实仓库；failing pytest → patch → retest；\n人工标注写入/函数 ground truth；测准确率与额外开销。", size=8.7, color=MUTED)
    finish(pdf, fig)


def slide_16(pdf: PdfPages):
    fig, ax = slide("结论：目前得到的是可核验的本地溯源闭环", 16)
    cards = [
        (0.055, "01", "双源采集", "app-server 记录动作主线，\nhooks 提供工具边界旁证；\n统一为可排序的观测记录。", BLUE),
        (0.36, "02", "字节补漏", "每个工具完成后核对工作区版本；\n本例在 0 次 fileChange 下\n找到了 1 次真实写入。", TEAL),
        (0.665, "03", "函数归因", "diff 行与 AST 区间相交，\n把 main.py 的变化归到 hello()，\n并保留证据分数。", ORANGE),
    ]
    for x, num, title_, detail, color in cards:
        box(ax, x, 0.30, 0.28, 0.46, edge=rgb(color, 0.43))
        text(ax, x + 0.025, 0.70, num, size=25, color=color, bold=True)
        text(ax, x + 0.025, 0.61, title_, size=17, bold=True)
        text(ax, x + 0.025, 0.52, detail, size=11.1, color=MUTED)
    box(ax, 0.055, 0.15, 0.89, 0.09, face=INK, edge=INK, radius=0.016)
    text(ax, 0.50, 0.195, "下一步不是继续堆功能，而是用标准任务量化采集准确性、函数映射质量与运行开销。", size=12, color=WHITE, bold=True, ha="center", va="center")
    footer(ax, 16)
    finish(pdf, fig)


def build() -> Path:
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    with PdfPages(OUTPUT, metadata={"Title": "CodexScope 组会汇报", "Author": "CodexScope"}) as pdf:
        slide_01(pdf)
        slide_02(pdf)
        slide_03(pdf)
        slide_04(pdf)
        slide_05(pdf)
        slide_06(pdf)
        slide_07(pdf)
        slide_08(pdf)
        slide_09(pdf)
        slide_10(pdf)
        slide_11(pdf)
        slide_12(pdf)
        slide_13(pdf)
        slide_14(pdf)
        slide_15(pdf)
        slide_16(pdf)
    return OUTPUT


if __name__ == "__main__":
    path = build()
    print(path)
