"""The completion list shown under the cursor.

It is an ordinary child widget of the editor's viewport (not a separate window): it never takes keyboard focus,
cannot be misplaced by a window manager and behaves the same on Linux and Windows.  The editor feeds it
candidates and forwards the navigation keys; clicking an entry emits ``chosen``.
"""
from __future__ import annotations

from typing import Optional, Sequence

from PySide6.QtCore import QModelIndex, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetrics, QPainter
from PySide6.QtWidgets import (
    QAbstractItemView, QFrame, QLabel, QListWidget, QListWidgetItem, QStyle, QStyledItemDelegate,
    QStyleOptionViewItem, QVBoxLayout, QWidget,
)

from .completion import Candidate
from .theme import LIGHT, Theme

MAX_ROWS = 9
MIN_WIDTH = 220
MAX_WIDTH = 560
KIND_TEXT = {
    "keyword": "keyword", "type": "type", "builtin": "builtin", "function": "function", "std": "std",
    "constant": "constant", "snippet": "snippet", "header": "header", "module": "module",
    "directive": "directive", "word": "word",
}


def kind_color(theme: Theme, kind: str) -> QColor:
    return {
        "keyword": theme.keyword, "type": theme.type_, "builtin": theme.builtin, "function": theme.function,
        "std": theme.function, "constant": theme.number, "snippet": theme.preproc, "header": theme.preproc,
        "module": theme.type_, "directive": theme.preproc,
    }.get(kind, theme.foreground)


class _Delegate(QStyledItemDelegate):
    def __init__(self, popup: "CompletionPopup"):
        super().__init__(popup)
        self._popup = popup

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        cand: Candidate = index.data(Qt.ItemDataRole.UserRole)
        theme = self._popup.theme
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        rect: QRect = option.rect
        painter.save()
        painter.fillRect(rect, theme.selection if selected else theme.background)
        painter.setFont(self._popup.font())
        fm = QFontMetrics(self._popup.font())
        kind = KIND_TEXT.get(cand.kind, cand.kind)
        kind_w = fm.horizontalAdvance(kind)
        pad = 8
        painter.setPen(theme.foreground if selected else theme.gutter_fg)
        painter.drawText(rect.adjusted(pad, 0, -pad, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, kind)
        label_rect = rect.adjusted(pad, 0, -(kind_w + 2 * pad), 0)
        painter.setPen(theme.foreground if selected else kind_color(theme, cand.kind))
        text = fm.elidedText(cand.label, Qt.TextElideMode.ElideRight, max(label_rect.width(), 10))
        painter.drawText(label_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)
        painter.restore()

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:
        return QSize(10, QFontMetrics(self._popup.font()).height() + 6)


class CompletionPopup(QFrame):
    chosen = Signal(object)                          # a Candidate (the entry was clicked)

    def __init__(self, parent: QWidget, theme: Theme = LIGHT):
        super().__init__(parent)
        self.theme = theme
        self.setObjectName("completionPopup")
        self.setFrameShape(QFrame.Shape.Box)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._candidates: list[Candidate] = []
        self._has_detail = False
        self._detail_full = ""

        self._list = QListWidget(self)
        self._list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._list.setFrameShape(QFrame.Shape.NoFrame)
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerItem)
        self._list.setUniformItemSizes(True)
        self._list.setItemDelegate(_Delegate(self))
        self._list.itemClicked.connect(self._on_clicked)
        self._list.currentRowChanged.connect(self._update_detail)

        self._detail = QLabel(self)
        self._detail.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._detail.setContentsMargins(8, 3, 8, 3)
        self._detail.setTextFormat(Qt.TextFormat.PlainText)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._list)
        layout.addWidget(self._detail)
        self.apply_theme(theme)
        self.hide()

    # -- appearance ----------------------------------------------------------
    def apply_theme(self, theme: Theme) -> None:
        self.theme = theme
        self.setStyleSheet(
            f"QFrame#completionPopup {{ background: {theme.background.name()}; border: 1px solid {theme.gutter_fg.name()}; }}"
            f"QListWidget {{ background: {theme.background.name()}; border: none; }}"
            f"QLabel {{ background: {theme.gutter_bg.name()}; color: {theme.foreground.name()}; "
            f"border-top: 1px solid {theme.gutter_bg.name()}; }}"
        )
        self._list.viewport().update()

    # -- content -------------------------------------------------------------
    @property
    def candidates(self) -> Sequence[Candidate]:
        return self._candidates

    def set_candidates(self, candidates: Sequence[Candidate]) -> None:
        self._candidates = list(candidates)
        self._list.blockSignals(True)
        self._list.clear()
        for cand in self._candidates:
            item = QListWidgetItem(cand.label)
            item.setData(Qt.ItemDataRole.UserRole, cand)
            self._list.addItem(item)
        self._list.blockSignals(False)
        self._has_detail = any(c.detail for c in self._candidates)      # keep the strip's height constant
        self._detail.setVisible(self._has_detail)
        if self._candidates:
            self._list.setCurrentRow(0)
        self._update_detail(0 if self._candidates else -1)
        self._resize_to_content()

    def current_candidate(self) -> Optional[Candidate]:
        row = self._list.currentRow()
        return self._candidates[row] if 0 <= row < len(self._candidates) else None

    def current_row(self) -> int:
        return self._list.currentRow()

    def move_selection(self, delta: int, wrap: bool = True) -> None:
        count = len(self._candidates)
        if not count:
            return
        row = self._list.currentRow() + delta
        if wrap:
            row %= count
        else:
            row = min(max(row, 0), count - 1)
        self._list.setCurrentRow(row)

    def page_size(self) -> int:
        return max(1, min(len(self._candidates), MAX_ROWS) - 1)

    def select_row(self, row: int) -> None:
        if 0 <= row < len(self._candidates):
            self._list.setCurrentRow(row)

    # -- internals -----------------------------------------------------------
    def _on_clicked(self, item: QListWidgetItem) -> None:
        cand = item.data(Qt.ItemDataRole.UserRole)
        if cand is not None:
            self.chosen.emit(cand)

    def _update_detail(self, row: int) -> None:
        cand = self._candidates[row] if 0 <= row < len(self._candidates) else None
        self._detail_full = cand.detail if cand else ""
        self._detail.setToolTip(self._detail_full)
        self._elide_detail()

    def _elide_detail(self) -> None:
        """Show the detail text, shortened with an ellipsis if the popup is not wide enough for it."""
        room = max(self.width() - self._detail.contentsMargins().left() - self._detail.contentsMargins().right() - 4, 20)
        self._detail.setText(QFontMetrics(self.font()).elidedText(self._detail_full, Qt.TextElideMode.ElideRight, room))

    def _resize_to_content(self, max_height: Optional[int] = None) -> None:
        if not self._candidates:
            return
        fm = QFontMetrics(self.font())
        row_h = fm.height() + 6
        rows = min(len(self._candidates), MAX_ROWS)
        if max_height is not None:                                   # a short editor: show fewer rows
            fixed = (fm.height() + 8 if self._has_detail else 0) + 6
            rows = max(1, min(rows, (max_height - fixed) // row_h))
        widest = max(fm.horizontalAdvance(c.label) + fm.horizontalAdvance(KIND_TEXT.get(c.kind, c.kind)) + 56
                     for c in self._candidates)
        widest_detail = max(fm.horizontalAdvance(c.detail) + 24 for c in self._candidates)
        width = min(max(widest, widest_detail, MIN_WIDTH), MAX_WIDTH)
        parent = self.parentWidget()
        if parent is not None:
            width = min(width, max(parent.width() - 8, 120))
        detail_h = fm.height() + 8 if self._has_detail else 0
        self._list.setFixedHeight(rows * row_h + 2)
        if detail_h:
            self._detail.setFixedHeight(detail_h)
        self.setFixedSize(width, rows * row_h + 2 + detail_h + 2)
        self._elide_detail()

    def place_at(self, anchor: QRect) -> None:
        """Show the popup next to ``anchor`` (a cursor rectangle in the parent's coordinates)."""
        parent = self.parentWidget()
        if parent is None:
            return
        self._resize_to_content()
        below_room = parent.height() - (anchor.bottom() + 2)
        above_room = anchor.top() - 2
        if self.height() <= below_room:
            below = True
        elif self.height() <= above_room:
            below = False
        else:                                                        # neither side fits: use the roomier one, shrunk
            below = below_room >= above_room
            self._resize_to_content(max_height=below_room if below else above_room)
        w, h = self.width(), self.height()
        x = min(max(anchor.left(), 0), max(parent.width() - w - 2, 0))
        y = anchor.bottom() + 2 if below else anchor.top() - h - 2
        self.move(x, max(y, 0))
