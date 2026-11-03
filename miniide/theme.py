"""Colour themes for the editor and (optionally) the whole application.

* ``Theme`` holds the colours of one theme; ``THEMES`` lists the built-in ones.  Every theme is checked against
  WCAG contrast rules in ``tests/test_themes.py`` so text stays readable whatever you pick.
* ``palette_for_theme`` turns a theme into a full ``QPalette`` so menus, docks, buttons and the console follow it.
* ``AppTheming`` applies a theme to the running application and restores the system look on request ("System").
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, replace
from typing import Any, Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QGuiApplication, QIcon, QPainter, QPalette, QPen, QPixmap
from PySide6.QtWidgets import QApplication


@dataclass(frozen=True)
class Theme:
    name: str            # stable id used in settings: "light", "dark", ...
    title: str           # shown in the menu
    background: QColor
    foreground: QColor
    selection: QColor
    current_line: QColor
    gutter_bg: QColor
    gutter_fg: QColor
    keyword: QColor
    type_: QColor
    builtin: QColor
    function: QColor
    string: QColor
    comment: QColor
    number: QColor
    preproc: QColor
    error: QColor
    warning: QColor

    @property
    def is_dark(self) -> bool:
        return self.background.lightness() < 128


def _c(hex_: str) -> QColor:
    return QColor(hex_)


def _theme(name: str, title: str, **colors: str) -> Theme:
    return Theme(name=name, title=title, **{key: _c(value) for key, value in colors.items()})


LIGHT = _theme(
    "light", "Light",
    background="#ffffff", foreground="#1f2328", selection="#b6d7ff", current_line="#f1f5fb",
    gutter_bg="#f4f4f4", gutter_fg="#6b7078",
    keyword="#0033b3", type_="#00696b", builtin="#7a3e9d", function="#00627a", string="#067d17",
    comment="#6e737b", number="#1750eb", preproc="#9e5a00", error="#c62828", warning="#8a6100",
)

DARK = _theme(
    "dark", "Dark",
    background="#1e1f22", foreground="#d4d7dc", selection="#2f4f7f", current_line="#26282c",
    gutter_bg="#1a1b1e", gutter_fg="#7c828b",
    keyword="#cf8e6d", type_="#4ec9b0", builtin="#d193cb", function="#56b6f7", string="#6aab73",
    comment="#8a909a", number="#2aacb8", preproc="#bbb529", error="#f0616a", warning="#e5c07b",
)

SEPIA = _theme(
    "sepia", "Sepia",
    background="#f6f0e1", foreground="#3b3228", selection="#dcc58a", current_line="#efe6d0",
    gutter_bg="#ebe2cb", gutter_fg="#7d715d",
    keyword="#8a3b00", type_="#1f6b5c", builtin="#7a3b8c", function="#1e5a8c", string="#4a7316",
    comment="#7a6f5c", number="#a0471d", preproc="#80560a", error="#b3261e", warning="#7a5800",
)

OCEAN = _theme(
    "ocean", "Ocean",
    background="#0f1b2d", foreground="#d6e2f0", selection="#254a73", current_line="#15263d",
    gutter_bg="#0b1522", gutter_fg="#7390b0",
    keyword="#ff9e64", type_="#5ccfe6", builtin="#d4a1ff", function="#82aaff", string="#a6d189",
    comment="#7f98b5", number="#f5c97b", preproc="#e6b450", error="#ff7b72", warning="#e5c07b",
)

MIDNIGHT = _theme(
    "midnight", "Midnight",
    background="#0a0a0a", foreground="#e6e6e6", selection="#33425f", current_line="#171717",
    gutter_bg="#000000", gutter_fg="#808080",
    keyword="#ff7eb6", type_="#4dd0e1", builtin="#b69cff", function="#8be28b", string="#e6d27a",
    comment="#8c8c8c", number="#ffa76b", preproc="#ffcf5c", error="#ff6b6b", warning="#ffcf5c",
)

HIGH_CONTRAST = _theme(
    "high-contrast", "High Contrast",
    background="#000000", foreground="#ffffff", selection="#1b3f9c", current_line="#1c1c1c",
    gutter_bg="#000000", gutter_fg="#c8c8c8",
    keyword="#ffa84d", type_="#00ffff", builtin="#ff9eff", function="#8fd3ff", string="#8fff8f",
    comment="#c0c0c0", number="#ffe066", preproc="#ffc266", error="#ff7a7a", warning="#ffe066",
)

THEMES: tuple[Theme, ...] = (LIGHT, DARK, SEPIA, OCEAN, MIDNIGHT, HIGH_CONTRAST)
SYSTEM = "system"                                  # setting value: follow the operating system
CUSTOM = "custom"                                  # setting value: the theme the user composed (stored in the settings)


def theme_by_name(name: str) -> Optional[Theme]:
    return next((t for t in THEMES if t.name == name), None)


def theme_for_palette(palette: QPalette) -> Theme:
    """The built-in theme that fits a (system) palette: Dark for dark palettes, Light otherwise."""
    return DARK if palette.color(QPalette.ColorRole.Window).lightness() < 128 else LIGHT


def toggle_partner(theme: Theme) -> Theme:
    """What the Light/Dark toggle switches to."""
    return LIGHT if theme.is_dark else DARK


# ---------------------------------------------------------------------- colour maths
def mix(a: QColor, b: QColor, t: float) -> QColor:
    """``a`` blended towards ``b`` by ``t`` (0 = a, 1 = b)."""
    return QColor(
        round(a.red() + (b.red() - a.red()) * t),
        round(a.green() + (b.green() - a.green()) * t),
        round(a.blue() + (b.blue() - a.blue()) * t),
    )


def _linear(channel: int) -> float:
    c = channel / 255
    return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4


def relative_luminance(color: QColor) -> float:
    return 0.2126 * _linear(color.red()) + 0.7152 * _linear(color.green()) + 0.0722 * _linear(color.blue())


def contrast_ratio(a: QColor, b: QColor) -> float:
    """WCAG contrast ratio, 1 (identical) to 21 (black on white)."""
    la, lb = relative_luminance(a), relative_luminance(b)
    if la < lb:
        la, lb = lb, la
    return (la + 0.05) / (lb + 0.05)


# ---------------------------------------------------------------------- custom themes
# What the colour editor shows: (heading, ((field, label), ...)).  Every colour field of Theme appears exactly once.
COLOR_GROUPS: tuple[tuple[str, tuple[tuple[str, str], ...]], ...] = (
    ("Editor", (("background", "Background"), ("foreground", "Text"), ("selection", "Selection"),
                ("current_line", "Current line"))),
    ("Panels and line numbers", (("gutter_bg", "Panels and line-number background"), ("gutter_fg", "Line numbers"))),
    ("Syntax", (("keyword", "Keywords"), ("type_", "Types"), ("builtin", "Built-ins"), ("function", "Functions"),
                ("string", "Strings"), ("comment", "Comments"), ("number", "Numbers"),
                ("preproc", "Preprocessor lines"))),
    ("Messages", (("error", "Errors"), ("warning", "Warnings"))),
)
COLOR_FIELDS: tuple[str, ...] = tuple(field for _title, rows in COLOR_GROUPS for field, _label in rows)
COLOR_LABELS: dict[str, str] = {field: label for _title, rows in COLOR_GROUPS for field, label in rows}
_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


def theme_to_dict(theme: Theme) -> dict[str, str]:
    return {field: getattr(theme, field).name() for field in COLOR_FIELDS}


def theme_from_dict(data: Any, base: Theme = LIGHT, name: str = CUSTOM, title: str = "Custom") -> Theme:
    """A theme from ``{"keyword": "#aabbcc", ...}``.  Missing, unknown or malformed entries fall back to ``base``."""
    values = data if isinstance(data, dict) else {}
    colors = {}
    for field in COLOR_FIELDS:
        raw = values.get(field)
        colors[field] = QColor(raw) if isinstance(raw, str) and _HEX.match(raw) else QColor(getattr(base, field))
    return Theme(name=name, title=title, **colors)


def theme_to_json(theme: Theme) -> str:
    return json.dumps(theme_to_dict(theme), sort_keys=True)


def theme_from_json(text: Any, base: Theme = LIGHT) -> Optional[Theme]:
    """The custom theme stored as JSON, or ``None`` when there is none (empty, unreadable or not an object)."""
    if not isinstance(text, str) or not text.strip():
        return None
    try:
        data = json.loads(text)
    except ValueError:
        return None
    return theme_from_dict(data, base) if isinstance(data, dict) else None


def with_color(theme: Theme, field: str, color: QColor) -> Theme:
    if field not in COLOR_FIELDS:
        raise KeyError(field)
    return replace(theme, **{field: QColor(color)})


_TOKEN_FIELDS = ("keyword", "type_", "builtin", "function", "string", "number", "preproc")
# (foreground field, background field, minimum contrast ratio) - the levels WCAG calls AA for text, 3:1 for marks.
CONTRAST_RULES: tuple[tuple[str, str, float], ...] = (
    ("foreground", "background", 4.5), ("foreground", "current_line", 4.5), ("foreground", "selection", 4.5),
    ("foreground", "gutter_bg", 4.5),
    *[(token, "background", 4.5) for token in _TOKEN_FIELDS],
    *[(token, "current_line", 3.0) for token in _TOKEN_FIELDS],
    *[(token, "selection", 3.0) for token in _TOKEN_FIELDS],
    ("comment", "background", 3.0), ("comment", "current_line", 3.0),
    ("error", "background", 4.5), ("warning", "background", 3.0),
    ("error", "gutter_bg", 3.0), ("warning", "gutter_bg", 3.0),
    ("gutter_fg", "gutter_bg", 3.0),
    ("selection", "background", 1.25), ("selection", "current_line", 1.2),
)


@dataclass(frozen=True)
class ContrastIssue:
    foreground: str       # field names
    background: str
    ratio: float
    minimum: float

    @property
    def message(self) -> str:
        what, where = COLOR_LABELS[self.foreground], COLOR_LABELS[self.background].lower()
        if self.foreground == "selection":
            return f"{what} is hard to see against the {where}: contrast {self.ratio:.2f}:1, at least {self.minimum:g}:1 is advised"
        return f"{what} on {where}: contrast {self.ratio:.2f}:1, at least {self.minimum:g}:1 is advised"


def contrast_issues(theme: Theme) -> list[ContrastIssue]:
    """Colour pairs of ``theme`` that are drawn on top of each other but are hard to read (empty = all fine)."""
    issues = []
    for fg, bg, minimum in CONTRAST_RULES:
        ratio = contrast_ratio(getattr(theme, fg), getattr(theme, bg))
        if ratio < minimum:
            issues.append(ContrastIssue(fg, bg, ratio, minimum))
    return issues


# ---------------------------------------------------------------------- application palette
def window_color(theme: Theme) -> QColor:
    """The colour of menus, docks and panels (the editor itself uses ``theme.background``)."""
    return theme.gutter_bg


def palette_for_theme(theme: Theme) -> QPalette:
    """A complete application palette derived from ``theme``."""
    window = window_color(theme)
    fg, bg = theme.foreground, theme.background
    button = mix(window, fg, 0.12)
    pal = QPalette(button, window)                       # also derives the 3-D shades (light, mid, dark, shadow)
    roles = QPalette.ColorRole
    colors = {
        roles.Window: window, roles.WindowText: fg, roles.Base: bg, roles.AlternateBase: theme.current_line,
        roles.Text: fg, roles.Button: button, roles.ButtonText: fg, roles.BrightText: theme.error,
        roles.ToolTipBase: bg, roles.ToolTipText: fg, roles.Highlight: theme.selection, roles.HighlightedText: fg,
        roles.Link: theme.function, roles.LinkVisited: theme.builtin, roles.PlaceholderText: mix(bg, fg, 0.6),
    }
    accent = getattr(roles, "Accent", None)             # Qt >= 6.6
    if accent is not None:
        colors[accent] = theme.selection
    for role, color in colors.items():
        pal.setColor(role, color)
    dim = mix(window, fg, 0.45)
    for role in (roles.WindowText, roles.Text, roles.ButtonText):
        pal.setColor(QPalette.ColorGroup.Disabled, role, dim)
    pal.setColor(QPalette.ColorGroup.Disabled, roles.Highlight, mix(window, theme.selection, 0.5))
    return pal


_MESSAGE_COLORS = {                                      # (on a light background, on a dark background)
    "error": ("#b3261e", "#ff7b72"),
    "ok": ("#17692f", "#7ee787"),
}


def message_color(kind: str, palette: QPalette) -> str:
    """Hex colour for an error / success message that stays readable on ``palette``'s window colour."""
    light, dark = _MESSAGE_COLORS[kind]
    return dark if palette.color(QPalette.ColorRole.Window).lightness() < 128 else light


def toggle_icon(color: QColor, size: int = 32) -> QIcon:
    """A half-filled circle (the usual light/dark symbol), drawn in ``color``."""
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(color, max(size // 16, 1)))
    margin = size // 6
    rect = (margin, margin, size - 2 * margin, size - 2 * margin)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawEllipse(*rect)
    painter.setBrush(color)
    painter.drawPie(*rect, 90 * 16, 180 * 16)
    painter.end()
    return QIcon(pixmap)


def tinted_icon(icon: QIcon, color: QColor, size: int = 32) -> QIcon:
    """``icon`` redrawn as a flat silhouette in ``color`` (dimmed when disabled).

    The style's own media icons (play, stop, ...) are fixed dark glyphs and vanish on a dark theme."""
    source = icon.pixmap(size, size)
    result = QIcon()
    for mode, tint in ((QIcon.Mode.Normal, color), (QIcon.Mode.Disabled, QColor(color.red(), color.green(), color.blue(), 90))):
        pixmap = QPixmap(source.size())
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.drawPixmap(0, 0, source)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
        painter.fillRect(pixmap.rect(), tint)
        painter.end()
        result.addPixmap(pixmap, mode)
    return result


# ---------------------------------------------------------------------- applying a theme to the application
class AppTheming:
    """Applies a theme to the whole running application and can go back to the system look.

    The original style and palette are remembered on the ``QApplication`` itself (so several windows or helper
    objects share them) the first time anything is changed."""

    _STYLE, _PALETTE, _SCHEME = "miniideBaseStyle", "miniideBasePalette", "miniideBaseScheme"

    def __init__(self, app: Optional[QApplication] = None):
        self._app = app or QApplication.instance()

    @staticmethod
    def current_scheme() -> str:
        """"dark", "light" or "unknown", as reported by the operating system (Qt >= 6.5)."""
        try:
            scheme = QGuiApplication.styleHints().colorScheme()
        except AttributeError:
            return "unknown"
        return {Qt.ColorScheme.Dark: "dark", Qt.ColorScheme.Light: "light"}.get(scheme, "unknown")

    def _remember_base(self) -> None:
        if self._app.property(self._STYLE) is None:
            self._app.setProperty(self._STYLE, self._app.style().objectName())
            self._app.setProperty(self._PALETTE, QPalette(self._app.palette()))
            self._app.setProperty(self._SCHEME, self.current_scheme())

    @property
    def customised(self) -> bool:
        return bool(self._app.property("miniideCustom"))

    def system_theme(self) -> Theme:
        """The built-in theme that matches the system look, without changing anything."""
        palette = self._app.property(self._PALETTE) if self.customised else self._app.palette()
        return theme_for_palette(palette)

    def apply(self, theme: Optional[Theme]) -> Theme:
        """Apply ``theme`` everywhere; ``None`` restores the system look.  Returns the theme the editor should use."""
        if theme is None:
            return self._restore_system()
        self._remember_base()
        if self._app.style().objectName().lower() != "fusion":    # native styles (Windows) ignore palettes
            self._app.setStyle("Fusion")
        self._app.setPalette(palette_for_theme(theme))             # after setStyle: changing the style resets it
        self._app.setProperty("miniideCustom", True)
        return theme

    def _restore_system(self) -> Theme:
        if self.customised:
            base_style = self._app.property(self._STYLE)
            if base_style and self._app.style().objectName() != base_style:
                self._app.setStyle(base_style)
            scheme = self.current_scheme()
            if scheme != "unknown" and scheme != self._app.property(self._SCHEME):
                # the OS switched between light and dark while a fixed theme was active: our saved palette is stale
                self._app.setPalette(palette_for_theme(DARK if scheme == "dark" else LIGHT))
            else:
                self._app.setPalette(self._app.property(self._PALETTE))
            self._app.setProperty("miniideCustom", False)
        return theme_for_palette(self._app.palette())


def app_icon():
    """The application icon (``resources/icon.svg``), or an empty icon if the SVG plugin is missing."""
    from pathlib import Path

    return QIcon(str(Path(__file__).resolve().parent / "resources" / "icon.svg"))
