"""Font helpers shared by the editor and the console."""
from __future__ import annotations

from PySide6.QtGui import QFont, QFontDatabase

DEFAULT_FONT_SIZE = 11
MIN_FONT_SIZE = 6
MAX_FONT_SIZE = 40


def clamp_size(points: int) -> int:
    return max(MIN_FONT_SIZE, min(MAX_FONT_SIZE, int(points)))


def make_font(family: str, points: int) -> QFont:
    """The code font: ``family`` if one is given (Qt substitutes a close one if it is not installed), otherwise the
    system's fixed-width font."""
    font = QFont(family) if family else QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
    font.setStyleHint(QFont.StyleHint.Monospace)
    font.setPointSize(clamp_size(points))
    return font
