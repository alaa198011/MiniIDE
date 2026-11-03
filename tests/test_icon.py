"""The application icon: SVG source, PNG exports and the multi-size Windows .ico must be valid and in sync."""
import importlib.util
import struct
from pathlib import Path

import pytest
from PySide6.QtGui import QColor, QImage

ROOT = Path(__file__).resolve().parent.parent
RESOURCES = ROOT / "miniide" / "resources"
EXPECTED_ICO_SIZES = [16, 24, 32, 48, 64, 128, 256]


@pytest.fixture(scope="module")
def make_icons(qapp):
    spec = importlib.util.spec_from_file_location("make_icons", ROOT / "tools" / "make_icons.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def read_ico(path):
    data = path.read_bytes()
    reserved, kind, count = struct.unpack_from("<HHH", data, 0)
    assert (reserved, kind) == (0, 1)
    entries = []
    for i in range(count):
        w, h, colors, zero, planes, bpp, size, offset = struct.unpack_from("<BBBBHHII", data, 6 + 16 * i)
        entries.append({"w": w or 256, "h": h or 256, "planes": planes, "bpp": bpp, "bytes": data[offset:offset + size], "size": size})
    return data, entries


def test_ico_has_every_size_and_valid_entries():
    data, entries = read_ico(RESOURCES / "icon.ico")
    assert [e["w"] for e in entries] == EXPECTED_ICO_SIZES
    assert all(e["w"] == e["h"] and e["planes"] == 1 and e["bpp"] == 32 for e in entries)
    assert sum(e["size"] for e in entries) + 6 + 16 * len(entries) == len(data)       # no gaps, nothing trailing


def test_ico_entries_are_pngs_of_the_declared_size(qapp):
    _data, entries = read_ico(RESOURCES / "icon.ico")
    for e in entries:
        assert e["bytes"][:8] == b"\x89PNG\r\n\x1a\n", e["w"]
        img = QImage.fromData(e["bytes"])
        assert (img.width(), img.height()) == (e["w"], e["w"])
        assert img.pixelColor(0, 0).alpha() == 0, "the rounded tile leaves the corners transparent"
        mid = img.pixelColor(img.width() // 2, img.height() // 2)
        assert mid.alpha() == 255


@pytest.mark.parametrize("size", [256, 512])
def test_png_exports(qapp, size):
    img = QImage(str(RESOURCES / f"icon-{size}.png"))
    assert (img.width(), img.height()) == (size, size) and img.hasAlphaChannel()


def mean_difference(a: QImage, b: QImage) -> float:
    assert (a.width(), a.height()) == (b.width(), b.height())
    a, b = a.convertToFormat(QImage.Format.Format_ARGB32), b.convertToFormat(QImage.Format.Format_ARGB32)
    total = 0
    for y in range(a.height()):
        for x in range(a.width()):
            ca, cb = a.pixelColor(x, y), b.pixelColor(x, y)
            total += abs(ca.red() - cb.red()) + abs(ca.green() - cb.green()) + abs(ca.blue() - cb.blue()) + abs(ca.alpha() - cb.alpha())
    return total / (a.width() * a.height() * 4)


def test_exports_match_the_svg(make_icons):
    """Fails when icon.svg was edited but tools/make_icons.py was not run (the PNGs and .ico would be stale)."""
    svg = RESOURCES / "icon.svg"
    fresh = make_icons.render(svg, 256)
    assert mean_difference(fresh, QImage(str(RESOURCES / "icon-256.png"))) < 3.0
    _data, entries = read_ico(RESOURCES / "icon.ico")
    largest = QImage.fromData(entries[-1]["bytes"])
    assert mean_difference(fresh, largest) < 3.0


def test_stale_export_would_be_noticed(make_icons, tmp_path):
    """The comparison above is sensitive: a different picture is far outside the tolerance."""
    other = tmp_path / "other.svg"
    other.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128"><rect width="128" height="128" fill="#ff0000"/></svg>')
    assert mean_difference(make_icons.render(other, 256), QImage(str(RESOURCES / "icon-256.png"))) > 20


def test_build_ico_encodes_256_as_zero_and_keeps_offsets(make_icons):
    blob = make_icons.build_ico([(16, b"A" * 10), (256, b"B" * 7)])
    count = struct.unpack_from("<H", blob, 4)[0]
    first = struct.unpack_from("<BBBBHHII", blob, 6)
    second = struct.unpack_from("<BBBBHHII", blob, 22)
    assert count == 2 and first[0] == 16 and second[0] == 0 and second[1] == 0       # 0 means 256
    assert blob[first[7]:first[7] + first[6]] == b"A" * 10 and blob[second[7]:second[7] + second[6]] == b"B" * 7
    assert first[7] == 6 + 32 and second[7] == first[7] + 10


def test_the_app_icon_is_the_braces_and_play_design(qapp):
    from miniide.theme import app_icon

    img = app_icon().pixmap(128, 128).toImage()
    centre = img.pixelColor(62, 64)                                          # inside the play triangle
    assert centre.name() == QColor("#fbbf24").name()
    assert img.pixelColor(8, 64).name() != centre.name()
    assert img.pixelColor(0, 0).alpha() == 0                                 # rounded tile
    tile = img.pixelColor(12, 12)
    assert tile.lightness() < 60                                              # the dark navy tile


def test_svg_is_small_and_self_contained():
    text = (RESOURCES / "icon.svg").read_text(encoding="utf-8")
    assert len(text) < 4000
    assert "<script" not in text and "href=" not in text and "<image" not in text
    assert 'viewBox="0 0 128 128"' in text
