"""Settings > Appearance: fonts, theme and your own colours, with a live preview of editor and console.

Nothing is applied to the application while the dialog is open (only the preview changes); the window reads the
results after *OK* - ``appearance()``, ``theme_choice()`` and ``custom_theme()`` - and cancelling changes nothing.
"""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QRegularExpression, Qt, Signal
from PySide6.QtGui import QColor, QFont, QRegularExpressionValidator, QTextCursor
from PySide6.QtWidgets import (
    QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox, QFontComboBox, QFormLayout, QGroupBox,
    QHBoxLayout, QLabel, QLineEdit, QListWidget, QPushButton, QScrollArea, QSpinBox, QTabWidget, QVBoxLayout, QWidget,
)

from .editor import CodeEditor
from .fonts import DEFAULT_FONT_SIZE, MAX_FONT_SIZE, MIN_FONT_SIZE, make_font
from .panels import ConsolePanel
from .settings import Appearance
from .theme import (
    COLOR_GROUPS, CUSTOM, SYSTEM, THEMES, Theme, contrast_issues, theme_by_name, theme_from_dict, theme_to_dict,
    with_color,
)
from .toolchain import Language

SAMPLE_CODE = '''#include <stdio.h>

/* Count the words in a line. */
static int count_words(const char *text) {
    int words = 0, in_word = 0;
    for (; *text != '\\0'; text++) {
        if (*text == ' ') {
            in_word = 0;
        } else if (!in_word) {
            in_word = 1;
            words++;
        }
    }
    return words;   // done
}

int main(void) {
    printf("%d words\\n", count_words("hello brave new world"));
    return 0;
}
'''
TAB_FONTS, TAB_COLORS = "fonts", "colors"
_HEX = QRegularExpression("^#[0-9a-fA-F]{6}$")


class _ColorRow(QWidget):
    """One colour: a label, a swatch that opens the colour chooser, and a hex field you can type or paste into."""

    changed = Signal(str, QColor)          # field, new colour

    def __init__(self, field: str, label: str, color: QColor, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.field, self._label_text = field, label
        self._color = QColor(color)
        self.swatch = QPushButton(self)
        self.swatch.setFixedSize(46, 24)
        self.swatch.setAccessibleName(f"{label} colour")
        self.swatch.setToolTip(f"Choose the colour of: {label}")
        self.swatch.clicked.connect(self._pick)
        self.hex = QLineEdit(self)
        self.hex.setFixedWidth(84)
        self.hex.setMaxLength(7)
        self.hex.setAccessibleName(f"{label} colour as #rrggbb")
        self.hex.setValidator(QRegularExpressionValidator(QRegularExpression("^#?[0-9a-fA-F]{0,6}$"), self.hex))
        self.hex.textEdited.connect(self._typed)
        text = QLabel(label, self)
        text.setBuddy(self.hex)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(text, 1)
        layout.addWidget(self.swatch)
        layout.addWidget(self.hex)
        self._show()

    def color(self) -> QColor:
        return QColor(self._color)

    def set_color(self, color: QColor) -> None:
        """Show ``color`` without announcing a change."""
        self._color = QColor(color)
        self._show()

    def set_editable(self, editable: bool) -> None:
        self.swatch.setEnabled(editable)
        self.hex.setEnabled(editable)

    def _show(self) -> None:
        self.swatch.setStyleSheet(f"QPushButton {{ background-color: {self._color.name()}; border: 1px solid #808080; border-radius: 3px; }}")
        if self.hex.text().lower().lstrip("#") != self._color.name()[1:]:
            self.hex.setText(self._color.name())

    def _commit(self, color: QColor) -> None:
        if color.isValid() and color.name() != self._color.name():
            self._color = QColor(color)
            self._show()
            self.changed.emit(self.field, QColor(color))

    def _pick(self) -> None:
        self._commit(QColorDialog.getColor(self._color, self, f"Colour for: {self._label_text}"))

    def _typed(self, text: str) -> None:
        text = text if text.startswith("#") else "#" + text
        if _HEX.match(text).hasMatch():                    # only complete values count; half-typed ones are ignored
            self._commit(QColor(text))


class AppearanceDialog(QDialog):
    def __init__(self, appearance: Appearance, theme_choice: str, custom_theme: Optional[Theme], system_theme: Theme,
                 current_theme: Optional[Theme] = None, parent: Optional[QWidget] = None, tab: str = TAB_FONTS):
        """``system_theme`` is what "System" looks like right now, ``current_theme`` what is on screen (it is where a
        first custom theme starts from)."""
        super().__init__(parent)
        self.setWindowTitle("Appearance")
        self.setModal(True)
        self._system_theme = system_theme
        self._working: Optional[Theme] = custom_theme              # the custom theme being edited (None = not made yet)
        self._family = appearance.font_family
        self._last_shown: Theme = current_theme or system_theme
        if theme_choice == CUSTOM and self._working is None:       # "Edit custom theme" before one exists
            self._working = theme_from_dict(theme_to_dict(self._last_shown), base=self._last_shown)

        self.preview = CodeEditor(theme=self._last_shown)
        self.preview.set_language(Language.C)
        self.preview.setPlainText(SAMPLE_CODE)
        self.preview.setReadOnly(True)
        self.preview.setMinimumSize(430, 300)
        self.preview.set_diagnostic_lines({18: "error", 14: "warning"})
        cursor = QTextCursor(self.preview.document().findBlockByNumber(3))
        cursor.setPosition(cursor.block().position() + 12)
        cursor.setPosition(self.preview.document().findBlockByNumber(4).position() + 16, QTextCursor.MoveMode.KeepAnchor)
        self.preview.setTextCursor(cursor)
        self.console_preview = ConsolePanel()
        self.console_preview.stdin_row.hide()
        self.console_preview.setMinimumHeight(120)
        for text, kind in (("Project demo [Debug]\n", "status"), ("main.c:18:5: error: expected ';'\n", "error"),
                           ("4 words\n", "out"), ("Name? ", "out"), ("Ada\n", "input")):
            self.console_preview.append_text(text, kind)

        self.tabs = QTabWidget(self)
        self.tabs.addTab(self._build_fonts_tab(appearance), "&Fonts")
        self.tabs.addTab(self._build_colors_tab(theme_choice), "&Colours")
        self.tabs.setCurrentIndex(1 if tab == TAB_COLORS else 0)

        right = QVBoxLayout()
        right.addWidget(QLabel("Preview"))
        right.addWidget(self.preview, 3)
        right.addWidget(self.console_preview, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        body = QHBoxLayout()
        body.addWidget(self.tabs, 0)
        body.addLayout(right, 1)
        layout = QVBoxLayout(self)
        layout.addLayout(body, 1)
        layout.addWidget(buttons)
        self.resize(1020, 660)
        self._refresh()

    # -- building ------------------------------------------------------------
    def _build_fonts_tab(self, appearance: Appearance) -> QWidget:
        self.system_font_check = QCheckBox("Use the system's fixed-width font")
        self.system_font_check.setChecked(not appearance.font_family)
        self.font_combo = QFontComboBox()
        self.font_combo.setFontFilters(QFontComboBox.FontFilter.MonospacedFonts)
        self.font_combo.blockSignals(True)
        self.font_combo.setCurrentFont(make_font(appearance.font_family, DEFAULT_FONT_SIZE))
        self.font_combo.blockSignals(False)
        self.font_combo.setEnabled(bool(appearance.font_family))
        self.size_spin = QSpinBox()
        self.size_spin.setRange(MIN_FONT_SIZE, MAX_FONT_SIZE)
        self.size_spin.setSuffix(" pt")
        self.size_spin.setValue(appearance.font_size)
        self.follow_check = QCheckBox("The console uses the editor's size")
        self.follow_check.setChecked(appearance.console_font_size == 0)
        self.console_spin = QSpinBox()
        self.console_spin.setRange(MIN_FONT_SIZE, MAX_FONT_SIZE)
        self.console_spin.setSuffix(" pt")
        self.console_spin.setValue(appearance.console_font_size or appearance.font_size)
        self.console_spin.setEnabled(appearance.console_font_size > 0)
        reset = QPushButton("Reset fonts")
        reset.clicked.connect(self._reset_fonts)

        self.system_font_check.toggled.connect(self._on_system_font_toggled)
        self.font_combo.currentFontChanged.connect(self._on_font_chosen)
        self.size_spin.valueChanged.connect(self._refresh_fonts)
        self.follow_check.toggled.connect(self._on_follow_toggled)
        self.console_spin.valueChanged.connect(self._refresh_fonts)

        form = QFormLayout()
        form.addRow(self.system_font_check)
        form.addRow("&Font:", self.font_combo)
        form.addRow("Editor &size:", self.size_spin)
        form.addRow(self.follow_check)
        form.addRow("&Console size:", self.console_spin)
        hint = QLabel("Zoom (Ctrl+= / Ctrl+- / Ctrl + mouse wheel) changes the editor size and, unless you set a "
                      "console size here, the console too. Ctrl+0 returns to the default.")
        hint.setWordWrap(True)
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addLayout(form)
        layout.addWidget(hint)
        layout.addWidget(reset, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addStretch(1)
        page.setMinimumWidth(400)
        return page

    def _build_colors_tab(self, theme_choice: str) -> QWidget:
        self.theme_combo = QComboBox()
        for key, title in [(SYSTEM, "System (follow the OS)")] + [(t.name, t.title) for t in THEMES] + [(CUSTOM, "Custom")]:
            self.theme_combo.addItem(title, key)
        index = self.theme_combo.findData(theme_choice)
        self.theme_combo.setCurrentIndex(index if index >= 0 else 0)
        self.start_combo = QComboBox()
        for theme in THEMES:
            self.start_combo.addItem(theme.title, theme.name)
        self.copy_button = QPushButton("Copy these colours")
        self.copy_button.setToolTip("Replace the custom colours with the chosen built-in theme")
        self.copy_button.clicked.connect(self._copy_start_colors)
        self.rows: dict[str, _ColorRow] = {}
        inner = QWidget()
        inner_layout = QVBoxLayout(inner)
        shown = self._shown_theme()
        for title, entries in COLOR_GROUPS:
            box = QGroupBox(title)
            box_layout = QVBoxLayout(box)
            for field, label in entries:
                row = _ColorRow(field, label, getattr(shown, field))
                row.changed.connect(self._on_color_changed)
                self.rows[field] = row
                box_layout.addWidget(row)
            inner_layout.addWidget(box)
        inner_layout.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(inner)
        scroll.setMinimumHeight(260)
        self.contrast_label = QLabel()
        self.contrast_label.setWordWrap(True)
        self.contrast_list = QListWidget()
        self.contrast_list.setMaximumHeight(96)
        self.contrast_list.setAccessibleName("Colour pairs that are hard to read")
        self.theme_combo.currentIndexChanged.connect(self._on_theme_changed)

        top = QFormLayout()
        top.addRow("&Theme:", self.theme_combo)
        start = QHBoxLayout()
        start.addWidget(self.start_combo, 1)
        start.addWidget(self.copy_button)
        start_label = QLabel("&Start from:")
        start_label.setBuddy(self.start_combo)
        top.addRow(start_label, start)
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addLayout(top)
        layout.addWidget(scroll, 1)
        layout.addWidget(self.contrast_label)
        layout.addWidget(self.contrast_list)
        page.setMinimumWidth(400)
        return page

    # -- what is shown -------------------------------------------------------
    def _shown_theme(self) -> Theme:
        key = self.theme_combo.currentData() if hasattr(self, "theme_combo") else None
        if key == CUSTOM:
            return self._working or self._last_shown
        return theme_by_name(key) or (self._system_theme if key == SYSTEM else self._last_shown)

    def _refresh(self) -> None:
        self._refresh_fonts()
        self._refresh_colors()

    def _refresh_fonts(self) -> None:
        a = self.appearance()
        self.preview.set_editor_font(a.font_family, a.font_size)
        self.console_preview.set_console_font(a.font_family, a.console_size)

    def _refresh_colors(self) -> None:
        theme = self._shown_theme()
        editable = self.theme_combo.currentData() == CUSTOM
        for field, row in self.rows.items():
            row.set_color(getattr(theme, field))
            row.set_editable(editable)
        self.start_combo.setEnabled(editable)
        self.copy_button.setEnabled(editable)
        self.preview.apply_theme(theme)
        self.console_preview.apply_theme(theme)
        self._last_shown = theme
        issues = contrast_issues(theme)
        self.contrast_list.clear()
        self.contrast_list.addItems([issue.message for issue in issues])
        self.contrast_list.setVisible(bool(issues))
        if issues:
            self.contrast_label.setText(f"{len(issues)} colour pair{'s are' if len(issues) != 1 else ' is'} hard to read. "
                                        "You can still use this theme.")
        else:
            self.contrast_label.setText("All colour pairs are easy to read.")

    # -- reactions -----------------------------------------------------------
    def _on_system_font_toggled(self, checked: bool) -> None:
        self.font_combo.setEnabled(not checked)
        self._family = "" if checked else self.font_combo.currentFont().family()
        self._refresh_fonts()

    def _on_font_chosen(self, font: QFont) -> None:
        if not self.system_font_check.isChecked():
            self._family = font.family()
            self._refresh_fonts()

    def _on_follow_toggled(self, follow: bool) -> None:
        self.console_spin.setEnabled(not follow)
        self._refresh_fonts()

    def _reset_fonts(self) -> None:
        self.system_font_check.setChecked(True)
        self.size_spin.setValue(DEFAULT_FONT_SIZE)
        self.follow_check.setChecked(True)

    def _on_theme_changed(self) -> None:
        if self.theme_combo.currentData() == CUSTOM and self._working is None:
            # the first time: start from the theme that was on screen a moment ago
            self._working = theme_from_dict(theme_to_dict(self._last_shown), base=self._last_shown)
        self._refresh_colors()

    def _on_color_changed(self, field: str, color: QColor) -> None:
        if self._working is None or self.theme_combo.currentData() != CUSTOM:
            return
        self._working = with_color(self._working, field, color)
        self._refresh_colors()

    def _copy_start_colors(self) -> None:
        base = theme_by_name(self.start_combo.currentData())
        if base is not None:
            self._working = theme_from_dict(theme_to_dict(base), base=base)
            self._refresh_colors()

    # -- results -------------------------------------------------------------
    def appearance(self) -> Appearance:
        return Appearance(
            font_family="" if self.system_font_check.isChecked() else self._family,
            font_size=self.size_spin.value(),
            console_font_size=0 if self.follow_check.isChecked() else self.console_spin.value(),
        ).normalised()

    def theme_choice(self) -> str:
        return self.theme_combo.currentData()

    def custom_theme(self) -> Optional[Theme]:
        """The custom theme as edited here (``None`` if there is none and it was never opened)."""
        return self._working
