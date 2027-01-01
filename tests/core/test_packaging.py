"""The helper packaging templates: parsed and checked, never installed."""

from __future__ import annotations

import io
import json
import tomllib
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from gcspanel.control.helper import CONFIG_DIR, CONFIG_PATH, EXIT, HELPER_PATH, main
from tools.scan_private import read_denylist, scan_text

ROOT = Path(__file__).resolve().parents[2]
PACKAGING = ROOT / "packaging" / "helper"
CONFIG_TEMPLATE = PACKAGING / "helper.toml"
POLICY = PACKAGING / "org.gcspanel.helper.policy"
SUDOERS = PACKAGING / "gcspanel-helper.sudoers.in"
FILES = (
    CONFIG_TEMPLATE,
    POLICY,
    SUDOERS,
    PACKAGING / "README.md",
    ROOT / "docs" / "proposals" / "stats-port-firewall.md",
)


class TemplateBackend:
    """Serves the shipped configuration; every system command is refused by the test."""

    def __init__(self) -> None:
        self.runs: list[tuple[str, ...]] = []

    def euid(self) -> int:
        return 0

    def run(self, argv: tuple[str, ...], timeout_s: float) -> tuple[int, str] | None:
        self.runs.append(argv)
        if argv[:2] == ("systemctl", "is-active"):
            return (3, "inactive\n")
        return (0, "")

    def read_text(self, path: str) -> str | None:
        if path == CONFIG_PATH:
            return CONFIG_TEMPLATE.read_text(encoding="utf-8")
        return None

    def list_dir(self, path: str) -> tuple[str, ...] | None:
        return ()

    def read_link(self, path: str) -> str | None:
        return None

    def owner_and_mode(self, path: str) -> tuple[int, int] | None:
        modes = {HELPER_PATH: 0o755, CONFIG_DIR: 0o755, CONFIG_PATH: 0o644}
        return (0, modes[path]) if path in modes else None

    def sleep(self, seconds: float) -> None:
        pass


def call(backend: TemplateBackend, *argv: str) -> tuple[int, dict[str, object]]:
    out = io.StringIO()
    status = main(list(argv), backend=backend, stdout=out)
    reply = json.loads(out.getvalue())
    assert isinstance(reply, dict)
    return status, reply


def test_shipped_configuration_is_accepted_by_the_helper() -> None:
    backend = TemplateBackend()
    status, reply = call(backend, "link-stop")
    assert (status, reply["code"]) == (EXIT["OK"], "OK")
    assert backend.runs[0] == ("systemctl", "stop", "wifibroadcast@gs")


def test_shipped_power_allowlist_is_the_bench_index_only() -> None:
    values = tomllib.loads(CONFIG_TEMPLATE.read_text(encoding="utf-8"))
    assert values["power_allowlist"] == [1]
    backend = TemplateBackend()
    status, reply = call(backend, "set-power", "2")
    assert (status, reply["code"]) == (EXIT["NOT_ALLOWED"], "NOT_ALLOWED")
    assert backend.runs == []


def test_policy_names_the_helper_and_grants_active_sessions_only() -> None:
    root = ET.parse(POLICY).getroot()
    assert root.tag == "policyconfig"
    actions = root.findall("action")
    assert len(actions) == 1
    action = actions[0]
    paths = [
        node.text
        for node in action.findall("annotate")
        if node.get("key") == "org.freedesktop.policykit.exec.path"
    ]
    assert paths == [HELPER_PATH]
    defaults = action.find("defaults")
    assert defaults is not None
    settings = {node.tag: (node.text or "").strip() for node in defaults}
    assert settings == {"allow_any": "no", "allow_inactive": "no", "allow_active": "yes"}


def test_sudoers_template_has_one_rule_for_the_helper() -> None:
    text = SUDOERS.read_text(encoding="utf-8")
    rules = [line for line in text.splitlines() if line.strip() and not line.startswith("#")]
    assert rules == [f"@USER@ ALL=(root) NOPASSWD: {HELPER_PATH}"]
    assert "*" not in text
    assert rules[0].split()[-1] == HELPER_PATH


@pytest.mark.parametrize("path", FILES, ids=lambda path: path.name)
def test_file_passes_the_private_value_scan(path: Path) -> None:
    hits = list(scan_text(path.read_text(encoding="utf-8"), read_denylist(ROOT)))
    assert hits == []
