"""Read-only settings: validation state, configuration files, warnings, and every value."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFontMetrics, QResizeEvent
from PySide6.QtWidgets import (
    QButtonGroup,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from gcspanel.config import LoadedConfig, config_rows, validation_status
from gcspanel_app import theme
from gcspanel_app.widgets import Pager, StateBadge, TouchButton
from gcspanel_app.widgets.buttons import no_keyboard
from gcspanel_app.widgets.labels import ElidedLabel, text_label
from gcspanel_app.widgets.panel import Panel

ROWS_PER_PAGE = 14
SECTIONS_PER_ROW = 6
_LEFT_PX = 440
_KEY_MAX_PX = 300


class _Body(QWidget):
    resized = Signal()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self.resized.emit()


def _column_label(*, dim: bool = False) -> QLabel:
    """A label whose text follows its size, so it must not set that size."""
    label = text_label(dim=dim)
    label.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
    label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
    return label


class _ValidationRow(QWidget):
    """Group name and the LOCKED badge, then the validation text."""

    def __init__(self, name: str, text: str, locked: bool) -> None:
        super().__init__()
        self.name = ElidedLabel(font=theme.label_font(bold=True))
        self.name.show_text(name)
        self.text = ElidedLabel(dim=True, font=theme.small_font())
        self.text.show_text(text)
        self.badge = StateBadge()
        self.badge.set_small(True)
        self.badge.set_state("LOCKED")
        self.badge.setVisible(locked)
        layout = QGridLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setHorizontalSpacing(theme.SPACING_PX)
        layout.setVerticalSpacing(0)
        layout.addWidget(self.name, 0, 0)
        layout.addWidget(self.badge, 0, 1, Qt.AlignmentFlag.AlignRight)
        layout.addWidget(self.text, 1, 0, 1, 2)
        layout.setColumnStretch(0, 1)


class _PagedLines(QWidget):
    """Lines wrapped at any character, as many per page as fit, and a pager when needed."""

    def __init__(self, lines: Sequence[str]) -> None:
        super().__init__()
        self._lines = tuple(lines)
        self._pages: list[str] = [""]
        self.body = _Body()
        self.label = _column_label()
        self.label.setFont(theme.label_font())
        inner = QVBoxLayout(self.body)
        inner.setContentsMargins(0, 0, 0, 0)
        inner.addWidget(self.label)
        self.pager = Pager()
        policy = self.pager.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        self.pager.setSizePolicy(policy)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(theme.SPACING_PX)
        layout.addWidget(self.body, 1)
        layout.addWidget(self.pager, 0, Qt.AlignmentFlag.AlignRight)
        self.body.resized.connect(self._paginate)
        self.pager.pageChanged.connect(self._show_page)

    def _paginate(self) -> None:
        metrics = self.label.fontMetrics()
        parts = [part for line in self._lines for part in _wrap(line, metrics, self.body.width())]
        size = _capacity(metrics, self.body.height())
        pages = ["\n".join(parts[at : at + size]) for at in range(0, len(parts), size)]
        self._pages = pages or [""]
        self.pager.set_page_count(len(self._pages))
        self.pager.setVisible(len(self._pages) > 1)
        self._show_page()

    def _show_page(self) -> None:
        self.label.setText(self._pages[self.pager.page()])


class SettingsView(QWidget):
    """Three panels. Long text is wrapped and paged, never cut."""

    def __init__(self, cfg: LoadedConfig) -> None:
        super().__init__()
        self.lines = _content(cfg)
        self.sections = _sections(config_rows(cfg.config))
        self._names = tuple(self.sections)
        self._section = 0
        self._pages: list[list[tuple[str, str]]] = [[]]

        self.validation_panel = Panel(1, "HARDWARE VALIDATION")
        self.validation_rows = [
            _ValidationRow(_group_name(item.group), item.text, item.locked)
            for item in validation_status(cfg.config)
        ]
        for row in self.validation_rows:
            self.validation_panel.body.addWidget(row)
        self.validation_panel.body.addStretch(1)

        self.files_panel = Panel(2, "CONFIGURATION FILES")
        self.files = _PagedLines(_files(cfg))
        self.files_panel.body.addWidget(self.files, 1)

        self.settings_panel = Panel(3, "SETTINGS")
        grid = QGridLayout()
        grid.setSpacing(theme.SPACING_PX)
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self.section_buttons: list[TouchButton] = []
        for index, name in enumerate(self._names):
            button = TouchButton(name)
            button.setFont(theme.label_font())
            button.setCheckable(True)
            no_keyboard(button)
            self._group.addButton(button, index)
            self.section_buttons.append(button)
            grid.addWidget(button, index // SECTIONS_PER_ROW, index % SECTIONS_PER_ROW)
        for column in range(SECTIONS_PER_ROW):
            grid.setColumnStretch(column, 1)
        if self.section_buttons:
            self.section_buttons[0].setChecked(True)
        self._group.idClicked.connect(self._choose)

        self.rows_body = _Body()
        self.key_label = _column_label(dim=True)
        self.value_label = _column_label()
        metrics = self.key_label.fontMetrics()
        widest = max(
            (metrics.horizontalAdvance(key) for rows in self.sections.values() for key, _ in rows),
            default=0,
        )
        self.key_label.setFixedWidth(min(_KEY_MAX_PX, widest + theme.SPACING_PX))
        # Fixed, not Ignored: a layout gives an Ignored item no width, whatever its minimum.
        self.key_label.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Ignored)
        columns = QHBoxLayout(self.rows_body)
        columns.setContentsMargins(0, 0, 0, 0)
        columns.setSpacing(theme.SPACING_PX)
        columns.addWidget(self.key_label)
        columns.addWidget(self.value_label, 1)
        self.pager = Pager()
        self.settings_panel.body.addLayout(grid)
        self.settings_panel.body.addWidget(self.rows_body, 1)
        self.settings_panel.body.addWidget(self.pager, 0, Qt.AlignmentFlag.AlignRight)

        left_widget = QWidget()
        left_widget.setFixedWidth(_LEFT_PX)
        left = QVBoxLayout(left_widget)
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(theme.SPACING_PX)
        left.addWidget(self.validation_panel)
        left.addWidget(self.files_panel, 1)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(*(theme.SPACING_PX,) * 4)
        layout.setSpacing(theme.SPACING_PX)
        layout.addWidget(left_widget)
        layout.addWidget(self.settings_panel, 1)

        self.rows_body.resized.connect(self._paginate)
        self.pager.pageChanged.connect(self._show_page)

    def section(self) -> str:
        """The name of the chosen section, or "" when there is none."""
        return self._names[self._section] if self._names else ""

    def _choose(self, index: int) -> None:
        self._section = index
        self.pager.set_page(0)
        self._paginate()

    def _paginate(self) -> None:
        metrics = self.value_label.fontMetrics()
        key_px = self.key_label.width()
        value_px = self.rows_body.width() - key_px - theme.SPACING_PX
        rows = []
        for key, value in self.sections.get(self.section(), ()):
            keys = _wrap(key, metrics, key_px - theme.SPACING_PX)
            values = _wrap(value, metrics, value_px)
            height = max(len(keys), len(values))
            keys += [""] * (height - len(keys))
            values += [""] * (height - len(values))
            rows.append(list(zip(keys, values, strict=True)))
        self._pages = _pack(rows, _capacity(metrics, self.rows_body.height()), ROWS_PER_PAGE)
        self.pager.set_page_count(len(self._pages))
        self._show_page()

    def _show_page(self) -> None:
        page = self._pages[self.pager.page()]
        self.key_label.setText("\n".join(key for key, _ in page))
        self.value_label.setText("\n".join(value for _, value in page))


def _group_name(group: str) -> str:
    return group.replace("_", " ").capitalize()


def _content(cfg: LoadedConfig) -> tuple[str, ...]:
    status = [
        f"{_group_name(item.group)}: {item.text}" + (" (locked)" if item.locked else "")
        for item in validation_status(cfg.config)
    ]
    return (
        "HARDWARE VALIDATION",
        *status,
        "",
        "CONFIGURATION FILES, later files win",
        *(str(path) for path in cfg.sources),
        "",
        "CONFIGURATION WARNINGS",
        *(cfg.warnings or ("none",)),
        "",
        "SETTINGS, read-only",
        *(f"{key} = {value or '(empty)'}" for key, value in config_rows(cfg.config)),
    )


def _files(cfg: LoadedConfig) -> tuple[str, ...]:
    return (
        "FILES, later files win",
        *((str(path) for path in cfg.sources) if cfg.sources else ("none",)),
        "",
        "WARNINGS",
        *(cfg.warnings or ("none",)),
    )


def _sections(rows: Sequence[tuple[str, str]]) -> dict[str, tuple[tuple[str, str], ...]]:
    """Rows by section, in the order of `config_rows`. Keys lose their section prefix."""
    result: dict[str, list[tuple[str, str]]] = {}
    for name, value in rows:
        section, _, key = name.partition(".")
        result.setdefault(section, []).append((key or section, value or "(empty)"))
    return {section: tuple(items) for section, items in result.items()}


def _capacity(metrics: QFontMetrics, height: int) -> int:
    return max(1, height // theme.lines_height(metrics, 1))


def _pack(
    rows: Sequence[Sequence[tuple[str, str]]], capacity: int, max_rows: int
) -> list[list[tuple[str, str]]]:
    """Whole rows to a page while they fit. A row longer than a page continues on the next."""
    pages: list[list[tuple[str, str]]] = [[]]
    used = count = 0
    for row in rows:
        if count >= max_rows or (used and used + len(row) > capacity):
            pages.append([])
            used = count = 0
        for at in range(0, len(row), capacity):
            if at:
                pages.append([])
                used = count = 0
            chunk = row[at : at + capacity]
            pages[-1].extend(chunk)
            used += len(chunk)
        count += 1
    return pages


def _wrap(text: str, metrics: QFontMetrics, width: int) -> list[str]:
    """Break at any character, because paths have no spaces."""
    parts = []
    for line in text.splitlines() or [""]:
        start = 0
        for end in range(1, len(line) + 1):
            if end - start > 1 and metrics.size(0, line[start:end]).width() > width:
                parts.append(line[start : end - 1])
                start = end - 1
        parts.append(line[start:])
    return parts
