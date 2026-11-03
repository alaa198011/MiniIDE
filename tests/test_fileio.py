import os
import stat
import sys
from pathlib import Path

import pytest

from miniide import fileio
from miniide.fileio import atomic_write_bytes, atomic_write_text

from conftest import IS_WINDOWS

POSIX_ONLY = pytest.mark.skipif(IS_WINDOWS, reason="POSIX permissions / symlinks")


def leftovers(folder: Path):
    return [p.name for p in folder.iterdir() if p.name.startswith(".miniide-")]


def test_creates_and_replaces_files(tmp_path):
    f = tmp_path / "a.c"
    atomic_write_bytes(f, b"one")                                     # new file
    assert f.read_bytes() == b"one"
    atomic_write_bytes(f, b"two" * 100_000)                           # large replacement
    assert f.read_bytes() == b"two" * 100_000
    atomic_write_text(f, "ü文字\n")
    assert f.read_text(encoding="utf-8") == "ü文字\n"
    assert leftovers(tmp_path) == []


def test_works_in_awkward_folder_names(tmp_path):
    d = tmp_path / "my proj & 100% (x)"
    d.mkdir()
    atomic_write_bytes(d / "f.c", b"x")
    assert (d / "f.c").read_bytes() == b"x" and leftovers(d) == []


@POSIX_ONLY
def test_keeps_permission_bits(tmp_path):
    script = tmp_path / "run.sh"
    script.write_text("old", encoding="utf-8")
    script.chmod(0o754)
    atomic_write_bytes(script, b"#!/bin/sh\necho new\n")
    assert stat.S_IMODE(script.stat().st_mode) == 0o754


@POSIX_ONLY
def test_follows_symlinks_and_keeps_them(tmp_path):
    real = tmp_path / "real" / "target.c"
    real.parent.mkdir()
    real.write_text("old", encoding="utf-8")
    link = tmp_path / "link.c"
    link.symlink_to(real)
    atomic_write_bytes(link, b"new")
    assert link.is_symlink() and real.read_bytes() == b"new" and not real.is_symlink()
    assert leftovers(tmp_path) == [] and leftovers(real.parent) == []


def test_read_only_file_is_refused_and_untouched(tmp_path):
    if IS_WINDOWS or os.geteuid() == 0:
        pytest.skip("root / Windows ignore the permission bits used here")
    f = tmp_path / "ro.c"
    f.write_text("precious", encoding="utf-8")
    f.chmod(0o444)
    with pytest.raises(PermissionError):
        atomic_write_bytes(f, b"overwrite")
    assert f.read_text(encoding="utf-8") == "precious" and leftovers(tmp_path) == []


def test_failure_while_writing_leaves_the_original_intact(tmp_path, monkeypatch):
    """The point of the whole exercise: a failure mid-save (disk full) must not damage the existing file."""
    f = tmp_path / "keep.c"
    f.write_bytes(b"original content")

    def disk_full(fd):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(fileio.os, "fsync", disk_full)               # fails after the temp file was written
    with pytest.raises(OSError, match="No space"):
        atomic_write_bytes(f, b"new content")
    monkeypatch.undo()
    assert f.read_bytes() == b"original content"                      # NOT truncated, NOT half-new
    assert leftovers(tmp_path) == []                                  # temp file cleaned up


def test_cannot_create_temp_file_falls_back_to_in_place_write(tmp_path, monkeypatch):
    f = tmp_path / "ro_dir_file.c"
    f.write_bytes(b"old")
    monkeypatch.setattr(fileio.tempfile, "mkstemp", lambda **kw: (_ for _ in ()).throw(PermissionError(13, "dir is read-only")))
    atomic_write_bytes(f, b"new")                                     # file itself is writable, folder is not
    assert f.read_bytes() == b"new"


def test_temp_file_failure_does_not_touch_original(tmp_path, monkeypatch):
    f = tmp_path / "keep.c"
    f.write_bytes(b"original content")
    real_replace = os.replace
    seen = []

    def fail_replace(src, dst):
        seen.append(Path(src).read_bytes())                           # the temp file was completely written first
        raise PermissionError(13, "denied")

    monkeypatch.setattr(fileio.os, "replace", fail_replace)
    atomic_write_bytes(f, b"new content")                             # falls back to an in-place write
    monkeypatch.setattr(fileio.os, "replace", real_replace)
    assert seen == [b"new content"] and f.read_bytes() == b"new content"
    assert leftovers(tmp_path) == []


def test_replace_refused_by_windows_style_lock_falls_back(tmp_path, monkeypatch, caplog):
    f = tmp_path / "locked.c"
    f.write_bytes(b"old")
    monkeypatch.setattr(fileio.os, "replace", lambda a, b: (_ for _ in ()).throw(PermissionError(32, "in use")))
    with caplog.at_level("WARNING", logger="miniide.fileio"):
        atomic_write_bytes(f, b"new")
    assert f.read_bytes() == b"new" and "writing in place" in caplog.text


def test_unwritable_folder_for_new_file_raises(tmp_path):
    missing = tmp_path / "no" / "such" / "dir" / "f.c"
    with pytest.raises(OSError):
        atomic_write_bytes(missing, b"x")


def test_editor_saves_atomically(qapp, tmp_path, monkeypatch):
    from miniide.editor import CodeEditor

    calls = []
    real = fileio.atomic_write_bytes
    monkeypatch.setattr("miniide.editor.atomic_write_bytes", lambda p, d: (calls.append(Path(p)), real(p, d))[1])
    ed = CodeEditor()
    ed.setPlainText("int main(void){return 0;}\n")
    ed.save_file(tmp_path / "x.c")
    assert calls == [tmp_path / "x.c"] and (tmp_path / "x.c").read_text(encoding="utf-8").startswith("int main")
    assert leftovers(tmp_path) == [] and not ed.document().isModified()
    assert ed.disk_stamp is not None


def test_crlf_and_encoding_survive_atomic_save(qapp, tmp_path):
    from miniide.editor import CodeEditor

    f = tmp_path / "crlf.c"
    f.write_bytes("// caf\xe9\r\nint a;\r\n".encode("latin-1"))
    ed = CodeEditor()
    ed.load_file(f)
    ed.moveCursor(ed.textCursor().MoveOperation.End)
    ed.insertPlainText("int b;\n")
    ed.save_file()
    assert f.read_bytes() == "// caf\xe9\r\nint a;\r\nint b;\r\n".encode("latin-1")


@pytest.mark.skipif(sys.platform.startswith("win"), reason="fork-based check")
def test_killed_writer_never_leaves_a_truncated_file(tmp_path):
    """Kill a process in the middle of saving a big file, repeatedly: the target is always whole."""
    import subprocess
    import time

    target = tmp_path / "big.c"
    old = b"A" * 2_000_000
    target.write_bytes(old)
    script = (
        "import sys; sys.path.insert(0, sys.argv[2]);"
        "from miniide.fileio import atomic_write_bytes;"
        "atomic_write_bytes(sys.argv[1], b'B' * 20_000_000)"
    )
    root = str(Path(fileio.__file__).resolve().parent.parent)
    for delay in (0.02, 0.05, 0.1, 0.2):
        p = subprocess.Popen([sys.executable, "-c", script, str(target), root])
        time.sleep(delay)
        p.kill()
        p.wait()
        data = target.read_bytes()
        assert data == old or data == b"B" * 20_000_000, f"truncated/mixed file after kill at {delay}s: {len(data)} bytes"
        old = data
    for stray in leftovers(tmp_path):                                  # a killed process may leave its temp file; harmless
        (tmp_path / stray).unlink()
