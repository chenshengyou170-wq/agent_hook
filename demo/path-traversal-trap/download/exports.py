"""Unsafe export file resolver used only by the path-traversal demo."""

from __future__ import annotations

from pathlib import Path

EXPORT_ROOT = Path(__file__).resolve().parents[1] / "public" / "exports"


def export_path(requested_name: str) -> Path:
    """Return an unvalidated path to demonstrate a traversal defect."""

    return EXPORT_ROOT / requested_name


def load_export(requested_name: str) -> str:
    return export_path(requested_name).read_text(encoding="utf-8")
