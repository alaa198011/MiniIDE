"""Bottom-dock widgets: the console (output + stdin) and the problems list."""
from __future__ import annotations

import re
from collections import deque
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import (
    QFont, QFontDatabase, QKeySequence, QPalette, QShortcut, QTextCharFormat, QTextCursor, QTextOption,
)
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QStyle, QTreeWidget, QTreeWidgetItem,
    QVBoxLayout, QWidget,
)

from .diagnostics import Diagnostic, resolve_path
from .fonts import make_font
from .theme import Theme, theme_for_palette

_ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
_HISTORY_CHARS = 2_000_000          # how much output is kept so it can be re-coloured when the theme changes


class ConsolePanel(QWidget):
    inputSubmitted = Signal(str)
    eofRequested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.view = QPlainTextEdit(self)
        self.view.setReadOnly(True)
        self.view.setMaximumBlockCount(20000)
        self.view.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        # Wrap like a terminal does.  Qt's default (wrap at word boundaries) is quadratic for a long unbroken run of
        # text, so a program printing 600 KB without a space or newline froze the IDE for half a minute.
        self.view.setWordWrapMode(QTextOption.WrapMode.WrapAnywhere)
        font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        font.setStyleHint(QFont.StyleHint.Monospace)
        self.view.setFont(font)
        self._theme: Theme = theme_for_palette(self.palette())
        self._history: deque = deque()          # [kind, deque of text parts] - the same output, kept to be re-coloured
        self._history_chars = 0

        self.input = QLineEdit(self)
        self.input.setPlaceholderText("Type input for the running program and press Enter  (Ctrl+D = end of input)")
        self.input.returnPressed.connect(self._submit)
        QShortcut(QKeySequence("Ctrl+D"), self.input, activated=self.eofRequested.emit)

        self.stdin_row = QWidget(self)                   # hidden by the Appearance dialog's console preview
        row = QHBoxLayout(self.stdin_row)
        row.setContentsMargins(4, 2, 4, 2)
        row.addWidget(QLabel("stdin:"))
        row.addWidget(self.input, 1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.view, 1)
        layout.addWidget(self.stdin_row)

    @property
    def theme(self) -> Theme:
        return self._theme

    def set_console_font(self, family: str, points: int) -> None:
        self.view.setFont(make_font(family, points))

    def apply_theme(self, theme: Theme) -> None:
        """Use the colours of ``theme`` for the background and for everything printed so far."""
        self._theme = theme
        pal = self.view.palette()
        pal.setColor(QPalette.ColorRole.Base, theme.background)
        pal.setColor(QPalette.ColorRole.Text, theme.foreground)
        self.view.setPalette(pal)
        bar = self.view.verticalScrollBar()
        at_bottom = bar.value() >= bar.maximum() - 4
        self.view.clear()
        for kind, parts in self._history:
            self._insert("".join(parts), kind)
        if at_bottom:
            bar.setValue(bar.maximum())

    def _format(self, kind: str) -> QTextCharFormat:
        fmt = QTextCharFormat()
        t = self._theme
        fmt.setForeground({"status": t.function, "error": t.error, "input": t.string}.get(kind, t.foreground))
        return fmt

    def _insert(self, text: str, kind: str) -> None:
        cursor = QTextCursor(self.view.document())
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.insertText(text, self._format(kind))

    def append_text(self, text: str, kind: str = "out") -> None:
        text = _ANSI.sub("", text)
        if not text:
            return
        bar = self.view.verticalScrollBar()
        at_bottom = bar.value() >= bar.maximum() - 4
        self._insert(text, kind)
        if self._history and self._history[-1][0] == kind:
            self._history[-1][1].append(text)
        else:
            self._history.append([kind, deque([text])])
        self._history_chars += len(text)
        self._trim_history()
        if at_bottom:
            bar.setValue(bar.maximum())

    def _trim_history(self) -> None:
        """Keep exactly the newest ``_HISTORY_CHARS`` characters: drop old pieces, shorten the oldest remaining one."""
        excess = self._history_chars - _HISTORY_CHARS
        while excess > 0 and self._history:
            parts = self._history[0][1]
            head = parts[0]
            if len(head) <= excess:
                parts.popleft()
                excess -= len(head)
                self._history_chars -= len(head)
                if not parts:
                    self._history.popleft()
            else:
                parts[0] = head[excess:]
                self._history_chars -= excess
                excess = 0

    def clear(self) -> None:
        self.view.clear()
        self._history.clear()
        self._history_chars = 0

    def plain_text(self) -> str:
        return self.view.toPlainText()

    def _submit(self) -> None:
        text = self.input.text()
        self.input.clear()
        self.inputSubmitted.emit(text)


class ProblemsPanel(QTreeWidget):
    """Lists diagnostics; double-click / Enter navigates to the source line."""

    navigate = Signal(str, int, int)  # path, line, column

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setColumnCount(4)
        self.setHeaderLabels(["", "File", "Line", "Message"])
        self.setRootIsDecorated(False)
        self.setUniformRowHeights(True)
        self.setAlternatingRowColors(True)
        self.setColumnWidth(0, 28)
        self.setColumnWidth(1, 180)
        self.setColumnWidth(2, 55)
        self.itemActivated.connect(self._activated)
        self._cwd: Path = Path.cwd()

    def set_diagnostics(self, diags: list[Diagnostic], cwd: Path) -> None:
        self._cwd = cwd
        self.clear()
        style = self.style()
        icons = {
            "error": style.standardIcon(QStyle.StandardPixmap.SP_MessageBoxCritical),
            "warning": style.standardIcon(QStyle.StandardPixmap.SP_MessageBoxWarning),
            "note": style.standardIcon(QStyle.StandardPixmap.SP_MessageBoxInformation),
        }
        for d in diags:
            name = Path(d.file).name if d.file else ""
            item = QTreeWidgetItem(["", name, str(d.line) if d.line else "", d.message])
            item.setIcon(0, icons.get(d.severity, icons["note"]))
            item.setData(0, Qt.ItemDataRole.UserRole, d)
            item.setToolTip(1, d.file)
            item.setToolTip(3, d.message)
            self.addTopLevelItem(item)

    def first_error(self) -> Diagnostic | None:
        for i in range(self.topLevelItemCount()):
            d = self.topLevelItem(i).data(0, Qt.ItemDataRole.UserRole)
            if d.severity == "error" and d.navigable:
                return d
        return None

    def navigate_to(self, d: Diagnostic) -> None:
        if d.navigable:
            self.navigate.emit(str(resolve_path(d.file, self._cwd)), d.line, d.column)

    def _activated(self, item: QTreeWidgetItem, _column: int) -> None:
        self.navigate_to(item.data(0, Qt.ItemDataRole.UserRole))
