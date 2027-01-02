"""GUI entry point."""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from gcspanel.config import LoadedConfig, load_config
from gcspanel.engine import build_engine
from gcspanel_app import theme
from gcspanel_app.pages.bench import BenchPage
from gcspanel_app.pages.controls import ControlsPage
from gcspanel_app.pages.link import LinkPage
from gcspanel_app.pages.preflight import PreflightPage
from gcspanel_app.pages.telemetry import TelemetryPage
from gcspanel_app.pages.thermal import ThermalPage
from gcspanel_app.session import Session
from gcspanel_app.shell import MainWindow, PageSpec

# Every page title the window can have; Telemetry only when MAVLink is on, Thermal only when
# thermal is on.
PAGE_TITLES = ("Link", "Preflight", "Telemetry", "Thermal", "Controls", "Bench", "Settings")


def build_window(cfg: LoadedConfig, session: Session) -> MainWindow:
    """Create the pages and the window, and connect them to the session."""
    link = LinkPage(cfg.config)
    preflight = PreflightPage(cfg.config)
    pages = [PageSpec("Link", link), PageSpec("Preflight", preflight)]
    if cfg.config.mavlink.enabled:
        pages.append(PageSpec("Telemetry", TelemetryPage(cfg.config)))
    thermal: ThermalPage | None = None
    if cfg.config.thermal.enabled:
        thermal = ThermalPage(cfg.config)
        pages.append(PageSpec("Thermal", thermal))
    controls = ControlsPage(cfg.config)
    pages.append(PageSpec("Controls", controls))
    bench = BenchPage(cfg.config)
    pages.append(PageSpec("Bench", bench))
    window = MainWindow(cfg, session, pages)

    window.markRequested.connect(session.mark)
    window.noteChosen.connect(session.set_note)
    link.windowChanged.connect(session.set_window)
    link.exportRequested.connect(window.open_export)
    preflight.manualToggled.connect(session.set_manual)
    preflight.activeChanged.connect(session.set_preflight_active)
    controls.actionRequested.connect(session.run_control)
    controls.launchRequested.connect(session.launch_app)
    controls.activeChanged.connect(session.set_controls_active)
    bench.readRequested.connect(session.bench_read)
    bench.changeRequested.connect(session.bench_change)
    bench.restoreRequested.connect(session.bench_restore)
    bench.propsToggled.connect(lambda value: session.set_manual("props_off", value))
    bench.activeChanged.connect(session.set_bench_active)
    if thermal is not None:
        thermal.startRequested.connect(session.start_run)
        thermal.stopRequested.connect(session.stop_run)

    # The name of the current session file is known from the first snapshot on.
    link.export_button.setEnabled(False)
    session.snapshot.connect(window.offer)
    session.snapshot.connect(lambda _snap: link.export_button.setEnabled(True))
    session.failed.connect(window.show_failure)
    return window


def _page_title(text: str) -> str:
    for title in PAGE_TITLES:
        if title.lower() == text.lower():
            return title
    raise argparse.ArgumentTypeError(
        f"unknown page {text!r}; choose from {', '.join(t.lower() for t in PAGE_TITLES)}"
    )


def show_page(window: MainWindow, title: str) -> bool:
    """Select a page through its button, as a tap would. False when the window has no such page."""
    for button in window.page_buttons.buttons():
        if button.text().lower() == title.lower():
            button.click()
            return True
    return False


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="gcspanel-gui", description="Ground station link panel")
    parser.add_argument("--windowed", action="store_true", help="do not use the full screen")
    parser.add_argument(
        "--exit-after", type=float, metavar="SECONDS", help="close the window after this time"
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help="run the ground controls against a simulated system; nothing is changed",
    )
    parser.add_argument(
        "--page",
        type=_page_title,
        metavar="TITLE",
        help="the page shown at start, by its title (letter case ignored)",
    )
    args = parser.parse_args(argv)
    if os.geteuid() == 0:
        print("gcspanel-gui: refusing to run as root", file=sys.stderr)
        return 2

    loaded = load_config()
    if args.page == "Telemetry" and not loaded.config.mavlink.enabled:
        parser.error("page 'telemetry' is not shown: MAVLink is off in the configuration")
    app = QApplication.instance()
    if not isinstance(app, QApplication):
        app = QApplication(sys.argv[:1])
    theme.apply_theme(app)
    try:
        engine = build_engine(loaded.config, demo=args.demo)
    except OSError as error:
        reason = error.strerror or type(error).__name__
        print(f"gcspanel-gui: cannot create the session log: {reason}", file=sys.stderr)
        return 1
    session = Session(engine, loaded.config)
    try:
        window = build_window(loaded, session)
        if args.demo:
            window.setWindowTitle("GCS Panel (DEMO)")
        if args.page is not None and not show_page(window, args.page):
            window.close()
            parser.error(f"page {args.page.lower()!r} is not shown in this window")
        session.start()
        if args.windowed:
            window.show()
        else:
            window.showFullScreen()
        if args.exit_after is not None:
            QTimer.singleShot(round(max(0.0, args.exit_after) * 1000), window.close)
        return app.exec()
    finally:
        session.stop()
