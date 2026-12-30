from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest

from gcspanel.system import readers
from gcspanel.system.readers import CommandResult, SystemReaders, is_allowed_command

ACTIVE = ("systemctl", "is-active", "wifibroadcast@gs")
NMCLI = ("nmcli", "-t", "-f", "DEVICE,STATE", "device", "status")


@pytest.mark.parametrize(
    "argv",
    [
        ACTIVE,
        ("systemctl", "is-enabled", "wifibroadcast"),
        NMCLI,
        ("iw", "dev", "sim0", "info"),
    ],
)
def test_allowed_shapes(argv: tuple[str, ...]) -> None:
    assert is_allowed_command(argv)


@pytest.mark.parametrize(
    "argv",
    [
        (),
        ("systemctl",),
        ("systemctl", "is-active"),
        (*ACTIVE, "extra"),
        ("systemctl", "restart", "wifibroadcast"),
        ("systemctl", "is-active", ""),
        ("systemctl", "is-active", "--help"),
        ("systemctl", "is-active", "a;b"),
        ("systemctl", "is-active", "$(id)"),
        ("systemctl", "is-active", "a b"),
        ("systemctl", "is-active", "a\n"),
        ("systemctl", "is-active", "../unit"),
        ("/usr/bin/systemctl", "is-active", "wifibroadcast"),
        ("nmcli", "device", "status"),
        (*NMCLI, "extra"),
        ("iw", "dev", "sim0", "set", "channel", "165"),
        ("iw", "dev", "sim0", "del"),
        ("iw", "dev", "sim0|id", "info"),
        ("iw", "dev", "sim0\n", "info"),
        ("iw", "dev", "/dev/null", "info"),
        ("iw", "dev", "sim0", "info", "extra"),
        ("sh", "-c", "id"),
        ("sudo", *ACTIVE),
    ],
)
def test_other_commands_are_refused(argv: tuple[str, ...], monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*args: Any, **kwargs: Any) -> None:
        pytest.fail("a refused command was started")

    monkeypatch.setattr(subprocess, "run", fail)
    assert not is_allowed_command(argv)
    with pytest.raises(ValueError, match="not on the allowed list"):
        SystemReaders().run(argv)


def test_run_uses_no_shell_a_timeout_and_the_c_locale(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    def fake(argv: tuple[str, ...], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        seen.update(kwargs, argv=argv)
        return subprocess.CompletedProcess(argv, 3, stdout="inactive\n")

    monkeypatch.setattr(subprocess, "run", fake)
    assert SystemReaders(timeout_s=0.5).run(ACTIVE) == CommandResult(3, "inactive\n")
    assert seen["argv"] == ACTIVE
    assert not seen.get("shell", False)
    assert seen["timeout"] == 0.5
    assert seen["env"]["LC_ALL"] == "C"


def test_missing_program_gives_none(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    # The program is looked up on a path that holds nothing, so no real command can start.
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setattr(readers, "_EXTRA_PATH", ())
    assert SystemReaders().run(ACTIVE) is None


def test_timeout_gives_none(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake(argv: tuple[str, ...], **kwargs: Any) -> None:
        raise subprocess.TimeoutExpired(argv, kwargs["timeout"])

    monkeypatch.setattr(subprocess, "run", fake)
    assert SystemReaders().run(ACTIVE) is None


def test_file_readers(tmp_path: Path) -> None:
    (tmp_path / "b").write_bytes(b"42\n\xff")
    (tmp_path / "a").symlink_to("target/driver")
    system = SystemReaders()
    assert system.read_text(str(tmp_path / "b")) == "42\n\ufffd"
    assert system.list_dir(str(tmp_path)) == ("a", "b")
    assert system.read_link(str(tmp_path / "a")) == "target/driver"
    assert system.kernel_release()


def test_missing_files_give_none(tmp_path: Path) -> None:
    missing = str(tmp_path / "missing")
    system = SystemReaders()
    assert system.read_text(missing) is None
    assert system.read_text("bad\0name") is None
    assert system.list_dir(missing) is None
    assert system.read_link(missing) is None


def test_disk_free_uses_the_nearest_existing_parent(tmp_path: Path) -> None:
    system = SystemReaders()
    free = system.disk_free_mb(str(tmp_path / "not" / "created"))
    assert free is not None and free > 0
    assert system.disk_free_mb("bad\0name") is None
