"""The Preferences dialog must stay responsive while tools are being queried."""
import threading
import time

import pytest

from miniide import dialogs, toolchain
from miniide.dialogs import PreferencesDialog
from miniide.toolchain import BuildSettings

from conftest import wait_until


@pytest.fixture
def fake_tools(tmp_path):
    """Two files that count as 'existing tools' (their version query is monkeypatched in each test)."""
    paths = {}
    for name in ("a_tool", "b_tool"):
        f = tmp_path / name
        f.write_text("x", encoding="utf-8")
        paths[name] = str(f)
    return paths


def test_dialog_opens_instantly_even_if_a_tool_hangs(qapp, fake_tools, monkeypatch):
    release = threading.Event()

    def hanging(path, timeout=5.0):
        release.wait(10)                                   # a tool that never answers (until released)
        return "slow 1.0"

    monkeypatch.setattr(dialogs, "tool_version_cached", hanging)
    t0 = time.monotonic()
    dlg = PreferencesDialog(BuildSettings(gcc_path=fake_tools["a_tool"], gxx_path=fake_tools["b_tool"]))
    elapsed = time.monotonic() - t0
    assert elapsed < 1.5, f"dialog construction blocked for {elapsed:.1f}s"
    assert dlg.probing and "checking" in dlg.gcc.status.text()
    assert not dlg.gcc.has_problem                          # "checking" is not an error
    release.set()
    assert wait_until(lambda: not dlg.probing)
    assert "slow 1.0" in dlg.gcc.status.text() and "slow 1.0" in dlg.gxx.status.text()


def test_older_answers_never_overwrite_newer_ones(qapp, fake_tools, monkeypatch):
    def fake(path, timeout=5.0):
        if path == fake_tools["a_tool"]:
            time.sleep(0.8)
            return "OLD answer"
        return "NEW answer"

    monkeypatch.setattr(dialogs, "tool_version_cached", fake)
    dlg = PreferencesDialog(BuildSettings(python_path=fake_tools["a_tool"]))      # slow query starts
    dlg.python.edit.setText(fake_tools["b_tool"])                                 # user changes the path
    dlg.python.edit.editingFinished.emit()                                        # fast query starts
    assert wait_until(lambda: not dlg.probing)
    time.sleep(1.0)                                                               # let the slow, stale query finish
    for _ in range(20):
        qapp.processEvents()
    assert "NEW answer" in dlg.python.status.text() and "OLD" not in dlg.python.status.text()


def test_closing_the_dialog_with_checks_running_is_safe(qapp, fake_tools, monkeypatch, capfd):
    def slow(path, timeout=5.0):
        time.sleep(0.6)
        return "late"

    monkeypatch.setattr(dialogs, "tool_version_cached", slow)
    dlg = PreferencesDialog(BuildSettings(gcc_path=fake_tools["a_tool"]))
    dlg.done(0)
    dlg.deleteLater()
    dlg = None
    deadline = time.monotonic() + 1.5
    while time.monotonic() < deadline:                      # let the worker finish and try to report
        qapp.processEvents()
        time.sleep(0.02)
    err = capfd.readouterr().err
    assert "Traceback" not in err and "RuntimeError" not in err


def test_accept_waits_for_the_checks_and_then_judges(qapp, fake_tools, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    monkeypatch.setattr(dialogs, "tool_version_cached", lambda p, timeout=5.0: (time.sleep(0.3), None)[1])  # "found but cannot run"
    asked = []
    monkeypatch.setattr("miniide.dialogs.QMessageBox.question",
                        lambda *a, **k: asked.append(a[2]) or QMessageBox.StandardButton.No)
    dlg = PreferencesDialog(BuildSettings(gdb_path=fake_tools["a_tool"]))
    dlg.accept()
    assert asked and "Debugger (gdb)" in asked[0] and dlg.result() == 0


def test_version_cache_remembers_successes_not_failures(tmp_path, monkeypatch):
    f = tmp_path / "tool"
    f.write_text("x", encoding="utf-8")
    calls = []
    answers = iter([None, "tool 1.0", "should not be asked again"])
    monkeypatch.setattr(toolchain, "tool_version", lambda p, timeout=5.0: (calls.append(p), next(answers))[1])
    toolchain._VERSION_CACHE.clear()
    assert toolchain.tool_version_cached(str(f)) is None            # failure: not cached
    assert toolchain.tool_version_cached(str(f)) == "tool 1.0"      # asked again, success: cached
    assert toolchain.tool_version_cached(str(f)) == "tool 1.0"
    assert len(calls) == 2
    f.write_text("changed content", encoding="utf-8")               # file changed: cache key changes
    assert toolchain.tool_version_cached(str(f)) == "should not be asked again"
    assert toolchain.tool_version_cached(str(tmp_path / "missing")) is None and toolchain.tool_version_cached("") is None
    toolchain._VERSION_CACHE.clear()
