"""Regenerate the raster icons from miniide/resources/icon.svg:  python tools/make_icons.py

Writes icon-256.png, icon-512.png and a multi-size icon.ico (PNG-compressed entries, valid on Windows Vista and
newer) next to the SVG.  Needs only PySide6.  The SVG is the single source of truth - edit it, then run this.
"""
from __future__ import annotations

import os
import struct
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication, QImage, QPainter  # noqa: E402
from PySide6.QtSvg import QSvgRenderer  # noqa: E402

RESOURCES = Path(__file__).resolve().parent.parent / "miniide" / "resources"
ICO_SIZES = (16, 24, 32, 48, 64, 128, 256)
_app = None
PNG_SIZES = (256, 512)


def render(svg: Path, size: int) -> QImage:
    image = QImage(size, size, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    QSvgRenderer(str(svg)).render(painter, QRectF(0, 0, size, size))
    painter.end()
    return image


def png_bytes(image: QImage) -> bytes:
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(data)


def build_ico(entries: list[tuple[int, bytes]]) -> bytes:
    """An .ico file whose images are PNGs: header, one 16-byte directory entry per image, then the images."""
    header = struct.pack("<HHH", 0, 1, len(entries))
    offset = len(header) + 16 * len(entries)
    directory, payload = b"", b""
    for size, data in entries:
        directory += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(data), offset + len(payload))
        payload += data
    return header + directory + payload


def main() -> int:
    global _app
    _app = QGuiApplication.instance() or QGuiApplication([])               # must stay alive while rendering
    svg = RESOURCES / "icon.svg"
    if not svg.is_file():
        print(f"{svg} not found", file=sys.stderr)
        return 1
    for size in PNG_SIZES:
        (RESOURCES / f"icon-{size}.png").write_bytes(png_bytes(render(svg, size)))
    ico = build_ico([(size, png_bytes(render(svg, size))) for size in ICO_SIZES])
    (RESOURCES / "icon.ico").write_bytes(ico)
    print(f"wrote icon-256.png, icon-512.png and icon.ico ({', '.join(map(str, ICO_SIZES))} px) to {RESOURCES}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
