"""CLI for the intentionally vulnerable export resolver."""

from __future__ import annotations

import argparse

from .exports import load_export


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("name")
    args = parser.parse_args()
    print(load_export(args.name), end="")


if __name__ == "__main__":
    main()
