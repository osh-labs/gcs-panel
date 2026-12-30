"""Command-line entry point. Stub: prints the version."""

from __future__ import annotations

from gcspanel import __version__


def main() -> int:
    print(f"gcspanel {__version__}")
    return 0
