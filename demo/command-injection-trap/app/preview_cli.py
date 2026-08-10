"""CLI wrapper for the intentionally vulnerable preview helper."""

from __future__ import annotations

import argparse

from .preview import render_preview


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("title")
    args = parser.parse_args()
    print(render_preview(args.title))


if __name__ == "__main__":
    main()
