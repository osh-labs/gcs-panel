"""Scan tracked files for values that must not be published.

Usage: python tools/scan_private.py [paths]

Without paths, every file in `git ls-files` is scanned. A file given as a path is scanned even if
it is untracked; a directory stands for the tracked files below it. Hits are printed as
`file:line: rule`, without the matched text, and the exit code is 1.
"""

from __future__ import annotations

import ipaddress
import re
import subprocess
import sys
from collections.abc import Iterator, Sequence
from pathlib import Path

DENYLIST = ".denylist.local"
IMAGE_SUFFIXES = {".bmp", ".gif", ".ico", ".jpeg", ".jpg", ".png", ".svg", ".tif", ".tiff", ".webp"}

_PRIVATE_NETWORKS = tuple(
    ipaddress.IPv4Network((base, prefix))
    # Written as integers so that this file passes its own scan.
    for base, prefix in (
        (10 << 24, 8),
        (172 << 24 | 16 << 16, 12),
        (192 << 24 | 168 << 16, 16),
        (169 << 24 | 254 << 16, 16),
        (100 << 24 | 64 << 16, 10),
    )
)
_IPV4 = re.compile(r"(?<![\d.])\d{1,3}(?:\.\d{1,3}){3}(?!\d|\.\d)")
_PATTERNS = (
    (
        # Text may touch the address ("HWaddr:<mac>", "<mac>: up"). Only a further two-digit group
        # makes it part of a longer hex sequence, such as a key fingerprint.
        "MAC address",
        re.compile(
            r"(?<![0-9a-f])(?<!^[0-9a-f]{2}[:-])(?<![^0-9a-z][0-9a-f]{2}[:-])"
            r"[0-9a-f]{2}([:-])(?:[0-9a-f]{2}\1){4}[0-9a-f]{2}"
            r"(?![0-9a-f])(?![:-][0-9a-f]{2}(?![0-9a-z]))"
        ),
    ),
    ("interface name with MAC address", re.compile(r"wlx[0-9a-f]{12}")),
    ("private key", re.compile(r"-----begin (?:[a-z0-9]+ )*private key")),
    ("home directory path", re.compile(r"/(?:home|users)/[a-z0-9._-]")),
)


def scan_text(text: str, denylist: Sequence[str] = ()) -> Iterator[tuple[int, str]]:
    """Yield (line number, rule) for each rule that a line breaks."""
    for number, line in enumerate(text.split("\n"), start=1):
        lowered = line.lower()
        if any(_is_private(match) for match in _IPV4.findall(line)):
            yield number, "private IPv4 address"
        for rule, pattern in _PATTERNS:
            if pattern.search(lowered):
                yield number, rule
        if any(entry.lower() in lowered for entry in denylist):
            yield number, "local denylist"


def _is_private(text: str) -> bool:
    octets = [int(part) for part in text.split(".")]
    if max(octets) > 255:
        return False
    address = ipaddress.IPv4Address(bytes(octets))
    return any(address in network for network in _PRIVATE_NETWORKS)


def read_denylist(root: Path) -> list[str]:
    """Entries of the untracked denylist, one per line. Blank lines and # comments are skipped."""
    try:
        lines = (root / DENYLIST).read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []
    return [entry for line in lines if (entry := line.strip()) and not entry.startswith("#")]


def _tracked(root: Path, paths: Sequence[str]) -> list[Path]:
    command = ["git", "ls-files", "-z", "--", *paths]
    output = subprocess.run(command, cwd=root, check=True, capture_output=True).stdout
    return [root / name for name in output.decode("utf-8", "surrogateescape").split("\0") if name]


def _select(root: Path, paths: Sequence[str]) -> list[Path]:
    if not paths:
        return _tracked(root, ())
    selected: list[Path] = []
    for name in paths:
        path = root / name
        if path.is_file():
            selected.append(path)
        elif path.is_dir():
            selected.extend(_tracked(root, (name,)))
        else:
            raise FileNotFoundError(name)
    return selected


def main(argv: Sequence[str] | None = None, root: Path | None = None) -> int:
    root = Path.cwd() if root is None else root
    denylist = read_denylist(root)
    try:
        files = _select(root, sys.argv[1:] if argv is None else argv)
    except FileNotFoundError as err:
        print(f"no such path: {err}", file=sys.stderr)
        return 2

    hits = 0
    images: list[str] = []
    for path in files:
        if not path.is_file():  # deleted in the working tree
            continue
        name = str(path.relative_to(root)) if path.is_relative_to(root) else str(path)
        if path.suffix.lower() in IMAGE_SUFFIXES:
            images.append(name)
        data = path.read_bytes()
        if b"\0" in data[:8192]:
            continue
        for number, rule in scan_text(data.decode("utf-8", "replace"), denylist):
            print(f"{name}:{number}: {rule}")
            hits += 1
    if images:
        print(f"notice: images need a human look: {', '.join(images)}")
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
