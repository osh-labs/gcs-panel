"""Repository rules, checked on the syntax tree of every module under `src/`.

The allowlists below are part of the plan. A module that needs a new exception is a design
question, not a reason to extend a list.
"""

from __future__ import annotations

import ast
import subprocess
import sys
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from gcspanel.system.readers import is_allowed_command

SRC = Path(__file__).resolve().parents[2] / "src"
SIM = "gcspanel/sim/"

# An allowed entry that ends in "/" covers the directory.
PROCESS_ALLOWED = (
    "gcspanel/system/readers.py",
    "gcspanel/control/helper.py",
    "gcspanel/control/client.py",
    "gcspanel/control/launch.py",
    "gcspanel/airunit/transport.py",
)
BIND_ALLOWED = (SIM, "gcspanel/mavlink/listener.py")
SEND_ALLOWED = (SIM,)
WRITE_ALLOWED = (
    "gcspanel/recorder.py",
    "gcspanel/mavlink/armed.py",
    "gcspanel/control/actionlog.py",
    "gcspanel/thermal/runlog.py",
    SIM,
)
# The send rule does not see an HTTP client, so the HTTP modules have their own rule.
HTTP_ALLOWED = ("gcspanel/thermal/page.py", SIM)
HTTP_MODULES = ("http.client", "http.server", "urllib.request", "socketserver")

# The root helper runs alone under the system Python, so it uses only these modules.
HELPER = "gcspanel/control/helper.py"
HELPER_IMPORTS = {
    "__future__",
    "collections.abc",
    "dataclasses",
    "fnmatch",
    "json",
    "os",
    "re",
    "stat",
    "subprocess",
    "sys",
    "time",
    "tomllib",
    "typing",
}
# The GUI reaches these only through the engine.
GUI_FORBIDDEN = (
    "gcspanel.control.helper",
    "gcspanel.control.client",
    "gcspanel.airunit.transport",
)

# Modules whose `open` takes the mode as its second argument, as the builtin does.
OPEN_MODULES = {"builtins", "bz2", "codecs", "gzip", "io", "lzma"}

type Rule = Callable[[ast.Module], Iterator[int]]


def imported_names(tree: ast.Module) -> Iterator[tuple[int, str, str]]:
    """Yield (line, local name, full dotted name) for every import, at any depth."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                local = alias.asname or alias.name.partition(".")[0]
                yield node.lineno, local, alias.name
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            for alias in node.names:
                yield node.lineno, alias.asname or alias.name, f"{node.module}.{alias.name}"


def references(tree: ast.Module) -> Iterator[tuple[ast.expr, str]]:
    """Yield every name or attribute chain with import aliases resolved."""
    aliases: dict[str, str] = {}
    for _, local, full in imported_names(tree):
        # `import os.path` binds `os`, not `os.path`.
        aliases[local] = local if full.startswith(f"{local}.") else full

    def dotted(node: ast.expr) -> str:
        if isinstance(node, ast.Name):
            return aliases.get(node.id, node.id)
        if isinstance(node, ast.Attribute):
            return f"{dotted(node.value)}.{node.attr}"
        return "?"

    for node in ast.walk(tree):
        if isinstance(node, ast.Name | ast.Attribute):
            yield node, dotted(node)


def module_imports(tree: ast.Module, modules: set[str]) -> Iterator[int]:
    for line, _, full in imported_names(tree):
        if full.partition(".")[0] in modules:
            yield line


def uses(tree: ast.Module, names: set[str]) -> Iterator[int]:
    for node, name in references(tree):
        if name in names:
            yield node.lineno


def calls(tree: ast.Module, methods: set[str]) -> Iterator[int]:
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
            if name in methods:
                yield node.lineno


def starts_process(tree: ast.Module) -> Iterator[int]:
    yield from module_imports(tree, {"subprocess"})
    yield from uses(tree, {"os.system", "os.popen"})


def binds_socket(tree: ast.Module) -> Iterator[int]:
    yield from calls(tree, {"bind", "listen"})


def sends_on_socket(tree: ast.Module) -> Iterator[int]:
    yield from calls(tree, {"send", "sendall", "sendto"})


def writes_file(tree: ast.Module) -> Iterator[int]:
    yield from module_imports(tree, {"shutil"})
    yield from uses(tree, {"os.replace", "os.remove"})
    yield from calls(tree, {"write_text", "write_bytes"})
    resolved = {id(node): name for node, name in references(tree)}
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and _opens_for_writing(node, resolved.get(id(node.func), "")):
            yield node.lineno


def _opens_for_writing(call: ast.Call, name: str) -> bool:
    owner, _, function = name.rpartition(".")
    if function != "open" and not (
        isinstance(call.func, ast.Attribute) and call.func.attr == "open"
    ):
        return False
    if owner == "os":  # flags instead of a mode; no module outside the list needs it
        return True
    second = owner == "" or owner in OPEN_MODULES
    position = 1 if second else 0
    mode: ast.expr | None = call.args[position] if len(call.args) > position else None
    named = False
    for keyword in call.keywords:
        if keyword.arg == "mode":
            mode, named = keyword.value, True
    if mode is None:
        return False
    if isinstance(mode, ast.Constant):
        text = mode.value
        return (
            isinstance(text, str) and set(text) <= set("rwaxbt+U") and bool(set(text) & set("wax+"))
        )
    # A computed mode cannot be checked. `something.open(x)` may not be a file at all.
    return second or named


def gui_reaches_system(tree: ast.Module) -> Iterator[int]:
    yield from module_imports(tree, {"socket", "subprocess", "pymavlink"})


def reaches_network_or_mavlink(tree: ast.Module) -> Iterator[int]:
    yield from module_imports(tree, {"socket", "pymavlink"})


def uses_http(tree: ast.Module) -> Iterator[int]:
    """Imports of an HTTP module in any form, including `__import__` and `import_module`."""

    def is_http(name: str) -> bool:
        return any(f"{name}.".startswith(f"{module}.") for module in HTTP_MODULES)

    for line, _, full in imported_names(tree):
        if is_http(full):
            yield line
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and node.args:
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
            first = node.args[0]
            if (
                name in {"__import__", "import_module"}
                and isinstance(first, ast.Constant)
                and isinstance(first.value, str)
                and is_http(first.value)
            ):
                yield node.lineno


def gui_reaches_privileged(tree: ast.Module) -> Iterator[int]:
    for line, _, full in imported_names(tree):
        if any(f"{full}.".startswith(f"{module}.") for module in GUI_FORBIDDEN):
            yield line


def helper_imports_other(tree: ast.Module) -> Iterator[int]:
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            if any(alias.name not in HELPER_IMPORTS for alias in node.names):
                yield node.lineno
        elif isinstance(node, ast.ImportFrom) and (node.level or node.module not in HELPER_IMPORTS):
            yield node.lineno


def is_allowed(module: str, allowed: tuple[str, ...]) -> bool:
    return any(module.startswith(a) if a.endswith("/") else module == a for a in allowed)


def violations(rule: Rule, allowed: tuple[str, ...], below: str = "") -> list[str]:
    found = []
    for path in sorted((SRC / below).rglob("*.py")):
        module = path.relative_to(SRC).as_posix()
        if not is_allowed(module, allowed):
            tree = ast.parse(path.read_text(encoding="utf-8"), str(path))
            found += [f"{module}:{line}" for line in sorted(set(rule(tree)))]
    return found


def test_processes_start_only_in_listed_modules() -> None:
    assert violations(starts_process, PROCESS_ALLOWED) == []


def test_sockets_bind_only_in_simulators_and_mavlink_listener() -> None:
    assert violations(binds_socket, BIND_ALLOWED) == []


def test_only_simulators_send_on_sockets() -> None:
    assert violations(sends_on_socket, SEND_ALLOWED) == []


def test_files_are_written_only_by_listed_modules() -> None:
    assert violations(writes_file, WRITE_ALLOWED) == []


def test_http_modules_are_imported_only_by_listed_modules() -> None:
    assert violations(uses_http, HTTP_ALLOWED) == []


def test_gui_does_not_reach_sockets_processes_or_pymavlink() -> None:
    assert violations(gui_reaches_system, (), "gcspanel_app") == []


def test_gui_does_not_import_helper_client_or_transport() -> None:
    assert violations(gui_reaches_privileged, (), "gcspanel_app") == []


@pytest.mark.parametrize("package", ["gcspanel/control", "gcspanel/airunit"])
def test_control_packages_do_not_import_socket_or_pymavlink(package: str) -> None:
    assert violations(reaches_network_or_mavlink, (), package) == []


def test_helper_imports_only_listed_modules() -> None:
    path = SRC / HELPER
    source = path.read_text(encoding="utf-8") if path.exists() else ""
    assert list(helper_imports_other(ast.parse(source, HELPER))) == []


@pytest.mark.parametrize(
    "command",
    [
        "systemctl start wifibroadcast@gs",
        "systemctl stop wifibroadcast@gs",
        "systemctl restart wifibroadcast@gs",
        "modprobe 88XXau_wfb",
        "modprobe -r 88XXau_wfb",
        "iw dev sim0 set txpower fixed -100",
        "iw dev sim0 set channel 165",
        "ssh 127.0.0.2",
        "pkexec systemctl is-active wifibroadcast@gs",
        "sudo -n systemctl is-active wifibroadcast@gs",
    ],
)
def test_system_readers_reject_commands_that_change_state(command: str) -> None:
    assert not is_allowed_command(tuple(command.split()))


PROBE = """
import importlib, sys

BLOCKED = {"PySide6", "shiboken6", "pyqtgraph"}

class Blocker:
    def find_spec(self, name, path=None, target=None):
        if name.partition(".")[0] in BLOCKED:
            raise ImportError(f"{name} is blocked in the core package")
        return None

sys.meta_path.insert(0, Blocker())
for name in sys.argv[1:]:
    importlib.import_module(name)
"""


def test_every_core_module_imports_without_qt() -> None:
    names = []
    for path in sorted((SRC / "gcspanel").rglob("*.py")):
        parts = path.relative_to(SRC).with_suffix("").parts
        if parts[-1] == "__main__":
            continue
        names.append(".".join(parts[:-1] if parts[-1] == "__init__" else parts))
    result = subprocess.run(
        [sys.executable, "-c", PROBE, *names], capture_output=True, text=True, timeout=60
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(
    ("rule", "source"),
    [
        (starts_process, "import subprocess"),
        (starts_process, "def f():\n    from subprocess import run"),
        (starts_process, "import os\nos.system('x')"),
        (starts_process, "import os as o\no.popen('x')"),
        (starts_process, "from os import system as s\ns('x')"),
        (binds_socket, "sock.bind(('127.0.0.1', 0))"),
        (binds_socket, "self.sock.listen()"),
        (sends_on_socket, "sock.send(b'')"),
        (sends_on_socket, "sock.sendall(b'')"),
        (sends_on_socket, "sock.sendto(b'', a)"),
        (writes_file, "open('f', 'w')"),
        (writes_file, "open('f', mode='ab')"),
        (writes_file, "open('f', m)"),
        (writes_file, "import io\nio.open('f', 'r+')"),
        (writes_file, "import os\nos.open('f', os.O_WRONLY)"),
        (writes_file, "path.open('x')"),
        (writes_file, "Path('f').open(mode='w')"),
        (writes_file, "Path('f').write_text('')"),
        (writes_file, "path.write_bytes(b'')"),
        (writes_file, "import os\nos.replace(a, b)"),
        (writes_file, "from os import remove\nremove(a)"),
        (writes_file, "import shutil"),
        (uses_http, "import http.client"),
        (uses_http, "import http.server as s"),
        (uses_http, "from http import client"),
        (uses_http, "from http.client import HTTPConnection"),
        (uses_http, "def f():\n    from urllib import request"),
        (uses_http, "import urllib.request"),
        (uses_http, "from urllib.request import urlopen"),
        (uses_http, "import socketserver"),
        (uses_http, "from socketserver import TCPServer"),
        (uses_http, "__import__('http.client')"),
        (uses_http, "import importlib\nimportlib.import_module('urllib.request')"),
        (gui_reaches_system, "from socket import socket"),
        (gui_reaches_system, "import pymavlink.dialects"),
        (reaches_network_or_mavlink, "import socket"),
        (reaches_network_or_mavlink, "from pymavlink import mavutil"),
        (gui_reaches_privileged, "import gcspanel.control.helper as h"),
        (gui_reaches_privileged, "from gcspanel.control import client"),
        (gui_reaches_privileged, "from gcspanel.airunit.transport import X"),
        (helper_imports_other, "import gcspanel.config"),
        (helper_imports_other, "import os, shutil"),
        (helper_imports_other, "from . import types"),
        (helper_imports_other, "def f():\n    from collections import OrderedDict"),
    ],
)
def test_rule_catches(rule: Rule, source: str) -> None:
    assert list(rule(ast.parse(source)))


@pytest.mark.parametrize(
    ("rule", "source"),
    [
        (starts_process, "import os.path\nos.path.join('a')"),
        (binds_socket, "bind = 1"),
        (writes_file, "open('f')\nopen('f', 'rb')\npath.open()\npath.open('rb')"),
        (writes_file, "'a'.replace('a', 'b')"),
        (writes_file, "dialog.open(slot)"),
        (uses_http, "from http import HTTPStatus\nimport http.cookies"),
        (uses_http, "from urllib.parse import urlsplit\nimport urllib.error"),
        (uses_http, "import socket\nimport_module('json')"),
        (gui_reaches_privileged, "from gcspanel.control.types import X"),
        (helper_imports_other, "import os, re\nfrom collections.abc import Mapping"),
    ],
)
def test_rule_passes(rule: Rule, source: str) -> None:
    assert list(rule(ast.parse(source))) == []
