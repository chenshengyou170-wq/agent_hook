"""PyInstaller entry point for the self-contained CodexScope desktop sidecar."""

from codexscope.cli import main


if __name__ == "__main__":
    raise SystemExit(main())
