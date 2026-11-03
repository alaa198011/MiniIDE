"""Persist build settings with QSettings (registry on Windows, ~/.config on Linux)."""
from __future__ import annotations

import dataclasses
from typing import Any

from PySide6.QtCore import QSettings

from .fonts import DEFAULT_FONT_SIZE, clamp_size
from .toolchain import BuildSettings

_PREFIX = "build/"


def load_build_settings(qs: QSettings) -> BuildSettings:
    defaults = BuildSettings()
    values = {}
    for f in dataclasses.fields(BuildSettings):
        default = getattr(defaults, f.name)
        kind = bool if isinstance(default, bool) else str
        values[f.name] = qs.value(_PREFIX + f.name, default, type=kind)
    return BuildSettings(**values)


def save_build_settings(qs: QSettings, settings: BuildSettings) -> None:
    for f in dataclasses.fields(BuildSettings):
        qs.setValue(_PREFIX + f.name, getattr(settings, f.name))
    qs.sync()


@dataclasses.dataclass(frozen=True)
class Appearance:
    """Fonts of the editor and the console (colours are the theme's business)."""

    font_family: str = ""               # "" = the system's fixed-width font
    font_size: int = DEFAULT_FONT_SIZE  # editor, in points; Zoom changes this
    console_font_size: int = 0          # 0 = the same as the editor (so Zoom moves both); > 0 = fixed

    @property
    def console_size(self) -> int:
        return self.console_font_size or self.font_size

    def normalised(self) -> "Appearance":
        return Appearance(
            font_family=self.font_family.strip(),
            font_size=clamp_size(self.font_size),
            console_font_size=clamp_size(self.console_font_size) if self.console_font_size > 0 else 0,
        )


def _int(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def load_appearance(qs: QSettings) -> Appearance:
    family = qs.value("editor/font_family", "")
    return Appearance(
        font_family=family if isinstance(family, str) else "",
        font_size=_int(qs.value("editor/font_size", DEFAULT_FONT_SIZE), DEFAULT_FONT_SIZE),
        console_font_size=_int(qs.value("console/font_size", 0), 0),
    ).normalised()


def save_appearance(qs: QSettings, appearance: Appearance) -> None:
    qs.setValue("editor/font_family", appearance.font_family)
    qs.setValue("editor/font_size", appearance.font_size)
    qs.setValue("console/font_size", appearance.console_font_size)
