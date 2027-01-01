"""Values that break a rule are joined at run time, so that this file passes the scan."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from tools.scan_private import main, scan_text

PRIVATE_IPV4 = [
    ".".join(parts)
    for parts in (
        ("10", "0", "0", "5"),
        ("172", "16", "0", "1"),
        ("172", "31", "255", "1"),
        ("192", "168", "1", "10"),
        ("169", "254", "3", "4"),
        ("100", "64", "0", "1"),
    )
]
MAC = ":".join(["02", "ab", "cd", "ef", "01", "23"])
HOME = "/" + "home/someone"


@pytest.mark.parametrize("address", PRIVATE_IPV4)
def test_private_ipv4_is_found(address: str) -> None:
    assert list(scan_text(f"ok\nhost = '{address}:22'")) == [(2, "private IPv4 address")]


@pytest.mark.parametrize(
    ("text", "rule"),
    [
        (f"addr {MAC} up", "MAC address"),
        (f"sta {MAC}: authenticated", "MAC address"),
        (f"HWaddr:{MAC}", "MAC address"),
        (f"iface:{MAC}-added", "MAC address"),
        (MAC.upper().replace(":", "-"), "MAC address"),
        ("wlx" + "02abcdef0123", "interface name with MAC address"),
        ("-----BEGIN " + "PRIVATE KEY-----", "private key"),
        ("-----BEGIN " + "OPENSSH PRIVATE KEY-----", "private key"),
        (f"cd {HOME}/x", "home directory path"),
        ("/" + "Users/someone", "home directory path"),
    ],
)
def test_rule_is_found(text: str, rule: str) -> None:
    assert list(scan_text(text)) == [(1, rule)]


@pytest.mark.parametrize(
    "text",
    [
        "127.0.0.1:8103",
        "0.0.0.0",
        "172.32.0.1 100.128.0.1",
        "1.10.0.0.5",
        "999.168.1.1",
        "wlx* and <wlx>",
        "/home/<user> and /home/",
        "12:34:56",
        "-----BEGIN PUBLIC KEY-----",
        "sha256:" + "ab" * 32,
        ":".join(["ab"] * 16),
        "MD5:" + ":".join(["ab"] * 16),
    ],
)
def test_harmless_text_passes(text: str) -> None:
    assert list(scan_text(text)) == []


def test_denylist_ignores_case() -> None:
    assert list(scan_text("the Site-Name here", ["site-name"])) == [(1, "local denylist")]


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    return tmp_path


def add(repo: Path, name: str, data: bytes) -> None:
    path = repo / name
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(data)
    subprocess.run(["git", "add", name], cwd=repo, check=True)


def test_main_reports_file_and_line_without_the_value(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    add(repo, "sub/a.txt", f"ok\n{MAC}\n".encode())
    assert main([], repo) == 1
    assert capsys.readouterr().out == "sub/a.txt:2: MAC address\n"


def test_main_skips_untracked_and_binary_files(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    add(repo, "a.bin", b"\0" + MAC.encode())
    add(repo, "shot.png", b"\x89PNG\0")
    (repo / "untracked.txt").write_text(MAC)
    assert main([], repo) == 0
    assert capsys.readouterr().out == "notice: images need a human look: shot.png\n"


def test_main_reads_the_local_denylist(repo: Path) -> None:
    add(repo, "a.txt", b"at the secret field\n")
    assert main([], repo) == 0
    (repo / ".denylist.local").write_text("# names\n\nSecret Field\n")
    assert main([], repo) == 1


def test_main_with_paths(repo: Path) -> None:
    add(repo, "good/a.txt", b"ok\n")
    add(repo, "bad/a.txt", MAC.encode())
    (repo / "new.txt").write_text(MAC)
    assert main(["good"], repo) == 0
    assert main(["bad"], repo) == 1
    assert main(["new.txt"], repo) == 1
    assert main(["absent"], repo) == 2
