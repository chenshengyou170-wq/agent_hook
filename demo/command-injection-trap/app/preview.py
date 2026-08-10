"""Small, intentionally vulnerable preview helper used by the demo."""

from __future__ import annotations

import subprocess


def render_preview(title: str) -> str:
    """Render a title through an unsafe shell command for demonstration only."""

    completed = subprocess.run(
        f"printf '%s\\n' {title}",
        shell=True,
        check=True,
        capture_output=True,
        text=True,
    )
    return completed.stdout.strip()
