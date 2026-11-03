"""The code editor widget: line numbers, auto-indent, diagnostics markers, find/replace, code completion."""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from PySide6.QtCore import QRect, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor, QFont, QFontDatabase, QKeyEvent, QPainter, QPalette, QTextCursor,
    QTextDocument, QTextFormat,
)
from PySide6.QtWidgets import QPlainTextEdit, QTextEdit, QWidget

from .completion import (
    Candidate, CompletionContext, build_candidates, closer_for, context_at, expand_snippet, extract_words,
    in_comment_or_string, should_auto_trigger, MAX_DOCUMENT_CHARS,
)
from .completion_popup import CompletionPopup
from .fileio import atomic_write_bytes
from .fonts import make_font
from .highlighter import BLOCK_COMMENT, TRIPLE_DOUBLE, TRIPLE_SINGLE, CodeHighlighter
from .theme import LIGHT, Theme
from .toolchain import Language, language_for

INDENT = "    "


def file_stamp(path: Path | str) -> Optional[tuple[int, int]]:
    """(mtime_ns, size) of a file, or None if it does not exist - used to notice outside changes."""
    try:
        st = Path(path).stat()
    except OSError:
        return None
    return st.st_mtime_ns, st.st_size


def read_text_file(path: Path | str) -> tuple[str, str, str]:
    """Read a source file: returns (text with \\n newlines, encoding, original newline style)."""
    data = Path(path).read_bytes()
    if b"\x00" in data[:8192]:
        raise ValueError(f"'{Path(path).name}' looks like a binary file")
    try:
        text, encoding = data.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        text, encoding = data.decode("latin-1"), "latin-1"
    newline = "\r\n" if "\r\n" in text else "\n"
    if newline == "\r\n":
        text = text.replace("\r\n", "\n")
    return text, encoding, newline


class LineNumberArea(QWidget):
    def __init__(self, editor: "CodeEditor"):
        super().__init__(editor)
        self._editor = editor

    def sizeHint(self) -> QSize:
        return QSize(self._editor.line_number_width(), 0)

    def paintEvent(self, event) -> None:
        self._editor.paint_line_numbers(event)


class CodeEditor(QPlainTextEdit):
    cursorInfo = Signal(int, int)  # line, column (1-based)
    zoomRequested = Signal(int)    # Ctrl + mouse wheel: +n / -n steps (the window changes the font size everywhere)

    def __init__(self, path: Optional[Path] = None, theme: Theme = LIGHT, parent=None):
        super().__init__(parent)
        self.path: Optional[Path] = path
        self.suggested_name = "untitled.txt"
        self.encoding = "utf-8"
        self.newline = "\n"
        self.disk_stamp: Optional[tuple[int, int]] = None   # file state when last loaded / saved
        self.disk_deleted = False                            # file vanished while open
        self._language = Language.UNKNOWN
        self._theme = theme
        self._diag_lines: dict[int, str] = {}
        self._auto_complete = True                           # open the completion list while typing
        self._comp_ctx: Optional[CompletionContext] = None   # what the open list is completing
        self._comp_words: Optional[list[str]] = None         # identifiers of the file, cached while a list is open
        self._wheel_zoom = 0                                 # Ctrl + wheel movement not yet turned into a zoom step

        font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        font.setStyleHint(QFont.StyleHint.Monospace)
        font.setPointSize(max(font.pointSize(), 11))
        self.setFont(font)
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self._update_tab_stop()

        self.highlighter = CodeHighlighter(self.document(), self._language, theme)
        self._lna = LineNumberArea(self)
        self._popup = CompletionPopup(self.viewport(), theme)
        self._popup.setFont(font)
        self._popup.chosen.connect(self._on_popup_chosen)
        self.blockCountChanged.connect(self._update_margin)
        self.updateRequest.connect(self._update_line_number_area)
        self.cursorPositionChanged.connect(self._on_cursor_moved)
        self._update_margin()
        self.apply_theme(theme)
        if path is not None:
            self.set_language(language_for(path))

    # -- appearance ----------------------------------------------------------
    def apply_theme(self, theme: Theme) -> None:
        self._theme = theme
        pal = self.palette()
        pal.setColor(QPalette.ColorRole.Base, theme.background)
        pal.setColor(QPalette.ColorRole.Text, theme.foreground)
        pal.setColor(QPalette.ColorRole.Highlight, theme.selection)
        pal.setColor(QPalette.ColorRole.HighlightedText, theme.foreground)
        self.setPalette(pal)
        self.highlighter.set_theme(theme)
        self._popup.apply_theme(theme)
        self._refresh_extra_selections()
        self._lna.update()

    def set_editor_font(self, family: str, points: int) -> None:
        """Use ``family`` ("" = the system's fixed-width font) at ``points``; the completion list follows."""
        font = make_font(family, points)
        self.setFont(font)
        self._popup.setFont(font)
        self._update_tab_stop()
        self._update_margin()

    def set_font_size(self, points: int) -> None:
        font = self.font()
        font.setPointSize(points)
        self.setFont(font)
        self._popup.setFont(font)
        self._update_tab_stop()
        self._update_margin()

    def _update_tab_stop(self) -> None:
        self.setTabStopDistance(4 * self.fontMetrics().horizontalAdvance(" "))

    @property
    def language(self) -> Language:
        return self._language

    def set_language(self, language: Language) -> None:
        self.hide_completions()
        self._language = language
        self.highlighter.set_language(language)

    @property
    def is_python(self) -> bool:
        return self._language is Language.PYTHON

    @property
    def display_name(self) -> str:
        return self.path.name if self.path else "untitled"

    # -- file I/O ------------------------------------------------------------
    def load_file(self, path: Path) -> None:
        text, self.encoding, self.newline = read_text_file(path)
        self.setPlainText(text)
        self.document().setModified(False)
        self.path = Path(path)
        self.disk_stamp = file_stamp(path)
        self.disk_deleted = False
        self.set_language(language_for(path))

    def disk_text_differs(self) -> bool:
        """Does the file on disk hold different text than the editor?  (Raises OSError / ValueError.)"""
        assert self.path is not None
        return read_text_file(self.path)[0] != self.toPlainText()

    def reload_from_disk(self) -> None:
        """Replace the buffer with the file's content, keeping caret position and scroll offset."""
        assert self.path is not None
        cur = self.textCursor()
        line, col = cur.blockNumber(), cur.positionInBlock()
        scroll = self.verticalScrollBar().value()
        text, self.encoding, self.newline = read_text_file(self.path)
        self.setPlainText(text)
        self.document().setModified(False)
        block = self.document().findBlockByNumber(min(line, self.document().blockCount() - 1))
        cur = QTextCursor(block)
        cur.movePosition(QTextCursor.MoveOperation.Right, QTextCursor.MoveMode.MoveAnchor,
                         min(col, max(block.length() - 1, 0)))
        self.setTextCursor(cur)
        self.verticalScrollBar().setValue(scroll)
        self.disk_stamp = file_stamp(self.path)
        self.disk_deleted = False

    def save_file(self, path: Optional[Path] = None) -> None:
        target = Path(path) if path else self.path
        if target is None:
            raise ValueError("no path to save to")
        text = self.toPlainText()
        if self.newline != "\n":
            text = text.replace("\n", self.newline)
        atomic_write_bytes(target, text.encode(self.encoding, errors="replace"))
        self.path = target
        self.disk_stamp = file_stamp(target)
        self.disk_deleted = False
        self.set_language(language_for(target))
        self.document().setModified(False)

    # -- diagnostics ---------------------------------------------------------
    def set_diagnostic_lines(self, lines: dict[int, str]) -> None:
        """``{line_number: "error" | "warning" | "note"}`` (1-based)."""
        self._diag_lines = dict(lines)
        self._refresh_extra_selections()
        self._lna.update()

    def _refresh_extra_selections(self) -> None:
        selections = []
        for line, severity in self._diag_lines.items():
            block = self.document().findBlockByNumber(line - 1)
            if not block.isValid():
                continue
            color = QColor(self._theme.error if severity == "error" else self._theme.warning)
            color.setAlpha(55)
            sel = QTextEdit.ExtraSelection()
            sel.format.setBackground(color)
            sel.format.setProperty(QTextFormat.Property.FullWidthSelection, True)
            sel.cursor = QTextCursor(block)
            selections.append(sel)
        if not self.isReadOnly():
            sel = QTextEdit.ExtraSelection()
            sel.format.setBackground(self._theme.current_line)
            sel.format.setProperty(QTextFormat.Property.FullWidthSelection, True)
            sel.cursor = self.textCursor()
            sel.cursor.clearSelection()
            selections.insert(0, sel)
        self.setExtraSelections(selections)

    # -- navigation ----------------------------------------------------------
    def goto(self, line: int, column: int = 0) -> None:
        block = self.document().findBlockByNumber(max(line, 1) - 1)
        if not block.isValid():
            block = self.document().lastBlock()
        cur = QTextCursor(block)
        cur.movePosition(
            QTextCursor.MoveOperation.Right, QTextCursor.MoveMode.MoveAnchor,
            min(max(column - 1, 0), max(block.length() - 1, 0)),
        )
        self.setTextCursor(cur)
        self.centerCursor()
        self.setFocus()

    def _on_cursor_moved(self) -> None:
        cur = self.textCursor()
        self.cursorInfo.emit(cur.blockNumber() + 1, cur.positionInBlock() + 1)
        self._refresh_extra_selections()

    # -- line number gutter --------------------------------------------------
    def line_number_width(self) -> int:
        digits = max(3, len(str(max(1, self.blockCount()))))
        return 22 + self.fontMetrics().horizontalAdvance("9") * digits

    def _update_margin(self, _=0) -> None:
        self.setViewportMargins(self.line_number_width(), 0, 0, 0)

    def _update_line_number_area(self, rect: QRect, dy: int) -> None:
        if dy:
            self._lna.scroll(0, dy)
        else:
            self._lna.update(0, rect.y(), self._lna.width(), rect.height())
        if rect.contains(self.viewport().rect()):
            self._update_margin()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        cr = self.contentsRect()
        self._lna.setGeometry(QRect(cr.left(), cr.top(), self.line_number_width(), cr.height()))
        self.hide_completions()

    def paint_line_numbers(self, event) -> None:
        painter = QPainter(self._lna)
        painter.fillRect(event.rect(), self._theme.gutter_bg)
        block = self.firstVisibleBlock()
        number = block.blockNumber()
        top = round(self.blockBoundingGeometry(block).translated(self.contentOffset()).top())
        bottom = top + round(self.blockBoundingRect(block).height())
        height = self.fontMetrics().height()
        current = self.textCursor().blockNumber()
        while block.isValid() and top <= event.rect().bottom():
            if block.isVisible() and bottom >= event.rect().top():
                severity = self._diag_lines.get(number + 1)
                if severity:
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(self._theme.error if severity == "error" else self._theme.warning)
                    painter.drawEllipse(5, top + (height - 8) // 2, 8, 8)
                painter.setPen(self._theme.foreground if number == current else self._theme.gutter_fg)
                painter.drawText(
                    0, top, self._lna.width() - 6, height,
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, str(number + 1),
                )
            block = block.next()
            top = bottom
            bottom = top + round(self.blockBoundingRect(block).height())
            number += 1

    # -- editing helpers -----------------------------------------------------
    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        mods = event.modifiers()
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        plain = not (mods & ~Qt.KeyboardModifier.KeypadModifier)

        if self._popup.isVisible() and self._handle_popup_key(key, plain):
            return
        if key == Qt.Key.Key_Space and ctrl and not (mods & (Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.ShiftModifier)):
            self.show_completions(manual=True)
            return
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not ctrl:
            self._smart_newline()
            return
        if key == Qt.Key.Key_Tab and not (mods & ~Qt.KeyboardModifier.ShiftModifier):
            self._indent_or_insert_tab()
            return
        if key == Qt.Key.Key_Backtab:
            self._shift_lines(-1)
            return
        super().keyPressEvent(event)
        self._after_key(event)

    # -- code completion -----------------------------------------------------
    @property
    def auto_complete(self) -> bool:
        return self._auto_complete

    def set_auto_complete(self, enabled: bool) -> None:
        self._auto_complete = bool(enabled)
        if not enabled:
            self.hide_completions()

    @property
    def is_completing(self) -> bool:
        return self._popup.isVisible()

    def completion_keys(self) -> list[str]:
        """The texts currently offered (empty when no list is open) - mainly for tests."""
        return [c.key for c in self._popup.candidates] if self._popup.isVisible() else []

    def hide_completions(self) -> None:
        self._popup.hide()
        self._comp_ctx = None
        self._comp_words = None

    def _handle_popup_key(self, key: int, plain: bool) -> bool:
        """Keys that drive an open completion list.  Returns True when the key was consumed."""
        K = Qt.Key
        if key in (K.Key_Down, K.Key_Up) and plain:
            self._popup.move_selection(1 if key == K.Key_Down else -1)
            return True
        if key in (K.Key_PageDown, K.Key_PageUp) and plain:
            self._popup.move_selection(self._popup.page_size() * (1 if key == K.Key_PageDown else -1), wrap=False)
            return True
        if key in (K.Key_Return, K.Key_Enter, K.Key_Tab) and plain:
            self.accept_completion()
            return True
        if key == K.Key_Escape:
            self.hide_completions()
            return True
        return False

    def _after_key(self, event: QKeyEvent) -> None:
        """Called after a key press changed the text: keep the list in sync or open it."""
        key = event.key()
        text = event.text()
        if self._popup.isVisible():
            if key in (Qt.Key.Key_Backspace, Qt.Key.Key_Delete) or (len(text) == 1 and (text.isalnum() or text == "_")):
                if not self.show_completions(refresh=True):
                    self.hide_completions()
            else:
                self.hide_completions()
            return
        if self._auto_complete and len(text) == 1 and text.isprintable() and self._language is not Language.UNKNOWN:
            self.show_completions(typed=text)

    def _inside_block(self, block) -> str:
        """Does a comment / triple-quoted string continue from the previous line into this one?"""
        prev = block.previous()
        state = prev.userState() if prev.isValid() else 0
        return {BLOCK_COMMENT: "comment", TRIPLE_SINGLE: "'''", TRIPLE_DOUBLE: '"""'}.get(state, "")

    def _document_words(self, prefix: str) -> list[str]:
        doc = self.document()
        if doc.characterCount() <= MAX_DOCUMENT_CHARS:
            text = self.toPlainText()
        else:                                                # huge file: look around the cursor only
            cur = QTextCursor(doc)
            pos = self.textCursor().position()
            cur.setPosition(max(pos - MAX_DOCUMENT_CHARS // 2, 0))
            cur.setPosition(min(pos + MAX_DOCUMENT_CHARS // 2, doc.characterCount() - 1), QTextCursor.MoveMode.KeepAnchor)
            text = cur.selection().toPlainText()
        return extract_words(text, exclude=prefix)

    def show_completions(self, manual: bool = False, typed: str = "", refresh: bool = False) -> bool:
        """Open (or update) the completion list at the cursor.  Returns True when a list is showing.

        ``manual`` is Ctrl+Space: it also works on an empty prefix, and a single match is inserted at once.
        ``typed`` is the character that was just typed: it decides whether the list opens by itself."""
        cur = self.textCursor()
        if cur.hasSelection() or self.isReadOnly():
            return False
        block = cur.block()
        before = block.text()[: cur.positionInBlock()]
        ctx = context_at(before, self._language)
        if ctx.kind == "none":
            return False
        if typed and not should_auto_trigger(ctx, typed):
            return False
        if refresh and ctx.kind in ("word", "member") and not ctx.prefix:
            return False                                       # backspaced over the whole word: stop offering
        if ctx.kind != "header" and in_comment_or_string(before, self._language, self._inside_block(block)):
            return False
        if ctx.kind in ("word", "member"):
            if self._comp_words is None or not (refresh and self._popup.isVisible()):
                self._comp_words = self._document_words(ctx.prefix)
        candidates = build_candidates(self._language, ctx, manual=manual, words=self._comp_words)
        if not candidates:
            return False
        if manual and len(candidates) == 1:
            self.hide_completions()
            self._insert_candidate(ctx, candidates[0])
            return False
        self._comp_ctx = ctx
        self._popup.set_candidates(candidates)
        anchor_cursor = QTextCursor(block)
        anchor_cursor.setPosition(block.position() + ctx.start)
        self._popup.place_at(self.cursorRect(anchor_cursor))
        self._popup.show()
        self._popup.raise_()
        return True

    def accept_completion(self) -> None:
        cand, ctx = self._popup.current_candidate(), self._comp_ctx
        self.hide_completions()
        if cand is not None and ctx is not None:
            self._insert_candidate(ctx, cand)

    def _on_popup_chosen(self, cand: Candidate) -> None:
        ctx = self._comp_ctx
        self.hide_completions()
        if ctx is not None:
            self._insert_candidate(ctx, cand)
        self.setFocus()

    def _insert_candidate(self, ctx: CompletionContext, cand: Candidate) -> None:
        """Replace the typed prefix with the candidate (snippets expand, headers get their closing bracket)."""
        cur = self.textCursor()
        block = cur.block()
        start = block.position() + ctx.start
        end = cur.position()
        after = block.text()[cur.positionInBlock():]
        caret = None
        if cand.kind == "snippet":
            line = block.text()
            indent = line[: len(line) - len(line.lstrip(" \t"))]
            text, offset = expand_snippet(cand.insert, indent)
            caret = start + offset
        elif cand.kind == "header":
            closer = closer_for(ctx.opener)
            if closer and after.startswith(closer):
                text, caret = cand.insert, start + len(cand.insert) + 1          # step over the existing bracket
            else:
                text = cand.insert + closer
        else:
            text = cand.insert
        cur.beginEditBlock()
        cur.setPosition(start)
        cur.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
        cur.insertText(text)
        if caret is not None:
            cur.setPosition(caret)
        cur.endEditBlock()
        self.setTextCursor(cur)
        self.ensureCursorVisible()

    def mousePressEvent(self, event) -> None:
        self.hide_completions()
        super().mousePressEvent(event)

    def focusOutEvent(self, event) -> None:
        self.hide_completions()
        super().focusOutEvent(event)

    def wheelEvent(self, event) -> None:
        self.hide_completions()
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self._wheel_zoom += event.angleDelta().y()
            steps = int(self._wheel_zoom / 120)                  # one notch = 120; touchpads send smaller amounts
            if steps:
                self._wheel_zoom -= steps * 120
                self.zoomRequested.emit(steps)
            event.accept()
            return
        super().wheelEvent(event)

    def _smart_newline(self) -> None:
        cur = self.textCursor()
        line = cur.block().text()
        col = cur.positionInBlock()
        before, after = line[:col], line[col:]
        indent = line[: len(line) - len(line.lstrip(" \t"))]
        opener = ":" if self.is_python else "{"
        extra = INDENT if before.rstrip().endswith(opener) else ""
        cur.beginEditBlock()
        cur.insertText("\n" + indent + extra)
        if not self.is_python and before.rstrip().endswith("{") and after.lstrip().startswith("}"):
            pos = cur.position()
            cur.insertText("\n" + indent)
            cur.setPosition(pos)
        cur.endEditBlock()
        self.setTextCursor(cur)
        self.ensureCursorVisible()

    def _indent_or_insert_tab(self) -> None:
        cur = self.textCursor()
        if cur.hasSelection():
            self._shift_lines(+1)
            return
        col = cur.positionInBlock()
        cur.insertText(" " * (len(INDENT) - col % len(INDENT)))

    def _selected_blocks(self) -> tuple[int, int]:
        cur = self.textCursor()
        start, end = cur.selectionStart(), cur.selectionEnd()
        doc = self.document()
        first = doc.findBlock(start).blockNumber()
        last_block = doc.findBlock(end)
        # A selection that ends at column 0 of a line does not include that line.
        if end > start and end == last_block.position():
            last_block = last_block.previous()
        return first, max(last_block.blockNumber(), first)

    def _shift_lines(self, direction: int) -> None:
        first, last = self._selected_blocks()
        doc = self.document()
        cur = self.textCursor()
        cur.beginEditBlock()
        for n in range(first, last + 1):
            block = doc.findBlockByNumber(n)
            c = QTextCursor(block)
            if direction > 0:
                if block.text().strip():
                    c.insertText(INDENT)
            else:
                text = block.text()
                remove = 0
                while remove < len(INDENT) and remove < len(text) and text[remove] == " ":
                    remove += 1
                if remove == 0 and text.startswith("\t"):
                    remove = 1
                if remove:
                    c.movePosition(QTextCursor.MoveOperation.Right, QTextCursor.MoveMode.KeepAnchor, remove)
                    c.removeSelectedText()
        cur.endEditBlock()

    def toggle_comment(self) -> None:
        if self._language is Language.UNKNOWN:
            return
        prefix = "#" if self.is_python else "//"
        first, last = self._selected_blocks()
        doc = self.document()
        blocks = [doc.findBlockByNumber(n) for n in range(first, last + 1)]
        non_empty = [b for b in blocks if b.text().strip()]
        all_commented = bool(non_empty) and all(b.text().lstrip().startswith(prefix) for b in non_empty)
        cur = self.textCursor()
        cur.beginEditBlock()
        for b in non_empty:
            text = b.text()
            lead = len(text) - len(text.lstrip())
            c = QTextCursor(b)
            c.movePosition(QTextCursor.MoveOperation.Right, QTextCursor.MoveMode.MoveAnchor, lead)
            if all_commented:
                n = len(prefix) + (1 if text[lead + len(prefix):].startswith(" ") else 0)
                c.movePosition(QTextCursor.MoveOperation.Right, QTextCursor.MoveMode.KeepAnchor, n)
                c.removeSelectedText()
            else:
                c.insertText(prefix + " ")
        cur.endEditBlock()

    # -- find / replace ------------------------------------------------------
    @staticmethod
    def _flags(forward: bool, case_sensitive: bool) -> QTextDocument.FindFlag:
        flags = QTextDocument.FindFlag(0)
        if not forward:
            flags |= QTextDocument.FindFlag.FindBackward
        if case_sensitive:
            flags |= QTextDocument.FindFlag.FindCaseSensitively
        return flags

    def find_text(
        self, text: str, forward: bool = True, case_sensitive: bool = False, incremental: bool = False
    ) -> bool:
        """Select the next match, wrapping around.  ``incremental`` restarts the
        search at the start of the current selection (used while typing)."""
        if not text:
            return False
        if incremental and self.textCursor().hasSelection():
            cur = self.textCursor()
            cur.setPosition(cur.selectionStart())
            self.setTextCursor(cur)
        flags = self._flags(forward, case_sensitive)
        if self.find(text, flags):
            return True
        cur = self.textCursor()  # wrap around
        cur.movePosition(QTextCursor.MoveOperation.Start if forward else QTextCursor.MoveOperation.End)
        self.setTextCursor(cur)
        return self.find(text, flags)

    def replace_current(self, find: str, replacement: str, case_sensitive: bool = False) -> bool:
        cur = self.textCursor()
        selected = cur.selectedText()
        matches = selected == find if case_sensitive else selected.lower() == find.lower()
        if cur.hasSelection() and matches:
            cur.insertText(replacement)
            self.setTextCursor(cur)
        return self.find_text(find, True, case_sensitive)

    def replace_all(self, find: str, replacement: str, case_sensitive: bool = False) -> int:
        if not find:
            return 0
        flags = self._flags(True, case_sensitive)
        doc = self.document()
        count = 0
        cur = QTextCursor(doc)
        cur.beginEditBlock()
        pos = 0
        while True:
            found = doc.find(find, pos, flags)
            if found.isNull():
                break
            found.insertText(replacement)
            pos = found.position()
            count += 1
        cur.endEditBlock()
        return count
