"""The soak tool: the slope fit, the exit codes, and one short run."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

from tools import soak
from tools.scan_private import scan_text
from tools.soak import Sample, SoakError, Summary, exit_code, summarize

ROOT = Path(__file__).resolve().parents[2]
UNPRIVILEGED = 65534


def ramp(mb_per_hour: float, *, warmup_jump_kb: int = 0) -> list[Sample]:
    """One hour of samples with an exact slope, after a jump that ends with the warm-up."""
    kb_per_s = mb_per_hour * 1e6 / 1024 / 3600
    return [
        Sample(t, round(200_000 + kb_per_s * t) - (warmup_jump_kb if t < 600 else 0), t * 0.03)
        for t in range(0, 3601, 10)
    ]


@pytest.mark.parametrize("slope", [-2.0, 0.0, 0.5, 5.0])
def test_slope_ignores_the_warmup(slope: float) -> None:
    summary = summarize(ramp(slope, warmup_jump_kb=50_000), 600)
    assert summary.slope_mb_per_hour == pytest.approx(slope, abs=0.01)
    assert summary.cpu_percent == pytest.approx(3.0)
    assert summary.samples == 301


def test_slope_is_a_fit_and_not_the_difference_of_the_ends() -> None:
    samples = [Sample(t, rss, 0.0) for t, rss in ((0, 100), (10, 100), (20, 100), (30, 140))]
    # By hand: covariance 600, variance 500, so 1.2 kB/s. The ends alone would give 1.33 kB/s.
    assert summarize(samples, 0).slope_mb_per_hour == pytest.approx(1.2 * 3600 * 1024 / 1e6)


def test_too_few_samples_is_an_error() -> None:
    with pytest.raises(SoakError):
        summarize(ramp(0.0)[:62], 610)


@pytest.mark.parametrize(("slope", "code"), [(-3.0, 0), (0.999, 0), (1.0, 1), (7.0, 1)])
def test_exit_code(slope: float, code: int) -> None:
    assert exit_code(Summary(10, slope, 1.0)) == code


@pytest.mark.parametrize(
    ("error", "text"),
    [(SoakError("the simulator stopped"), "the simulator stopped"), (OSError("/x"), "OSError")],
)
def test_an_error_during_the_run_is_exit_code_2(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: Exception, text: str
) -> None:
    def broken(*_args: object) -> list[Sample]:
        raise error

    monkeypatch.setattr(soak, "_run", broken)
    monkeypatch.setattr(os, "geteuid", lambda: 1000)
    out = tmp_path / "soak.log"
    assert soak.main(["--out", str(out)]) == 2
    log = out.read_text(encoding="utf-8")
    assert "RESULT: ERROR" in log and text in log
    assert "/x" not in log


def test_refuses_root_without_writing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(os, "geteuid", lambda: 0)
    out = tmp_path / "soak.log"
    assert soak.main(["--out", str(out)]) == 2
    assert not out.exists()


@pytest.fixture
def out_dir() -> Iterator[Path]:
    """A directory for the unprivileged user, who cannot enter the `tmp_path` of root."""
    path = Path(tempfile.mkdtemp(prefix="gcspanel-test-"))
    if os.geteuid() == 0:
        os.chown(path, UNPRIVILEGED, UNPRIVILEGED)
    yield path
    shutil.rmtree(path)


@pytest.mark.parametrize("extra", [[], ["--mavlink"]], ids=["link", "mavlink"])
def test_short_run(out_dir: Path, extra: list[str]) -> None:
    out = out_dir / "soak.log"
    command = [sys.executable, str(ROOT / "tools" / "soak.py"), "--out", str(out)]
    command += ["--minutes", "0.2", "--warmup", "0.05", "--interval", "1", *extra]
    user = UNPRIVILEGED if os.geteuid() == 0 else None
    groups: list[int] | None = [] if user is not None else None
    done = subprocess.run(
        command,
        user=user,
        group=user,
        extra_groups=groups,
        cwd=out_dir,
        capture_output=True,
        text=True,
        timeout=60,
    )
    # The slope of such a short run means nothing, so both results are accepted. A run that gets no
    # link data, or no heartbeat with --mavlink, exits with 2.
    assert done.returncode in (0, 1), done.stderr

    log = out.read_text(encoding="utf-8")
    header, samples, summary = log.split("\n\n")
    arguments = ["--minutes 0.2 --warmup 0.05 --interval 1 --scenario clean", *extra]
    assert f"arguments: {' '.join(arguments)}" in header.splitlines()
    assert re.search(r"^PySide6-Essentials: \d", header, re.MULTILINE)
    assert re.search(r"^git_sha: ([0-9a-f]{40}(-dirty)?|unknown)$", header, re.MULTILINE)
    title, columns, *rows = samples.splitlines()
    assert (title, columns) == ("# samples", "elapsed_s,rss_kb,cpu_s")
    assert 11 <= len(rows) <= 13
    assert all(re.fullmatch(r"\d+\.\d,\d+,\d+\.\d\d", row) for row in rows)
    assert re.search(r"^slope_mb_per_hour: -?\d", summary, re.MULTILINE)
    assert re.search(
        r"^cpu_percent_of_one_core: \d.*build container, not the target machine",
        summary,
        re.MULTILINE,
    )
    assert "not evidence" in summary
    assert log.endswith(f"RESULT: {'PASS' if done.returncode == 0 else 'FAIL'}\n")

    assert list(scan_text(log)) == []
    assert str(ROOT) not in log and str(out_dir) not in log
