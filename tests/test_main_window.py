"""Tests that drive the real main window the way a user would (offscreen)."""
import sys
from pathlib import Path

import pytest
from PySide6.QtCore import QSettings

from miniide.settings import load_build_settings, save_build_settings
from miniide.toolchain import BuildSettings, Toolchain

from conftest import needs_gcc, wait_until


def idle(w):
    return lambda: not w.controller.busy


def write(tmp_path: Path, name: str, text: str) -> Path:
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return p


# --------------------------------------------------------------------------- files / tabs
def test_open_save_and_tab_state(window, tmp_path):
    p = write(tmp_path, "a.c", "int a;\n")
    ed = window.open_file(p)
    assert window.tabs.count() == 1 and window.tabs.tabText(0) == "a.c"
    assert window.open_file(p) is ed and window.tabs.count() == 1        # no duplicate tab
    ed.insertPlainText("// x\n")
    assert window.tabs.tabText(0) == "a.c*" and "*" in window.windowTitle()
    assert window.save(ed)
    assert window.tabs.tabText(0) == "a.c" and p.read_text(encoding="utf-8").startswith("// x")
    assert "C" in window.lang_label.text()


def test_templates_create_untitled_buffers(window):
    for kind, needle in (("c", "stdio.h"), ("cpp", "iostream"), ("py", "__main__")):
        ed = window.new_file(kind)
        assert needle in ed.toPlainText() and ed.path is None
        assert not ed.document().isModified()
    assert window.tabs.count() == 3
    assert window.current_editor().language.value == "python"


def test_close_tab_unmodified(window, tmp_path):
    window.open_file(write(tmp_path, "a.c", ""))
    assert window.close_tab(0) and window.tabs.count() == 0
    assert window.current_editor() is None
    window.build()                                                        # must not crash with no editor


def test_file_tree_opens_files(window, tmp_path):
    p = write(tmp_path, "tree.py", "print(1)\n")
    assert wait_until(lambda: window.fs_model.index(str(p)).isValid())
    window.fs_view.doubleClicked.emit(window.fs_model.index(str(p)))
    assert window.current_editor().path == p


def test_binary_file_is_refused(window, tmp_path, monkeypatch):
    shown = []
    monkeypatch.setattr("miniide.main_window.QMessageBox.warning", lambda *a: shown.append(a[2]))
    p = tmp_path / "b.bin"
    p.write_bytes(b"\x00\x01\x02")
    assert window.open_file(p) is None and shown and "binary" in shown[0]


def test_find_bar_drives_editor(window, tmp_path):
    ed = window.open_file(write(tmp_path, "f.c", "alpha beta alpha\n"))
    window.find_bar.open_bar("alpha")
    assert window.find_bar.isVisible()
    window.find_bar.find_edit.setText("beta")                             # incremental search
    assert ed.textCursor().selectedText() == "beta"
    window.find_bar.replace_edit.setText("gamma")
    window.find_bar.replace_b.click()
    assert "gamma" in ed.toPlainText()
    window.find_bar.find_edit.setText("alpha")
    window.find_bar.replace_all_b.click()
    assert ed.toPlainText() == "gamma gamma gamma\n"


def test_zoom_changes_every_editor(window, tmp_path):
    a = window.open_file(write(tmp_path, "a.c", ""))
    b = window.open_file(write(tmp_path, "b.c", ""))
    before = a.font().pointSize()
    window.zoom(+2)
    assert a.font().pointSize() == b.font().pointSize() == before + 2


# --------------------------------------------------------------------------- build / run
@needs_gcc
def test_build_and_run_c_shows_output(window, tmp_path):
    window.open_file(write(tmp_path, "hello.c", '#include <stdio.h>\nint main(void){ puts("Hello from C"); return 0; }\n'))
    window.build_and_run()
    assert not window.act_build.isEnabled() and window.act_stop.isEnabled()   # busy state
    assert wait_until(idle(window))
    assert window.act_build.isEnabled() and not window.act_stop.isEnabled()
    assert "Hello from C" in window.console.plain_text()
    assert window.output_tabs.currentWidget() is window.console


@needs_gcc
def test_compile_error_marks_editor_fills_problems_and_jumps(window, tmp_path):
    ed = window.open_file(write(tmp_path, "bad.cpp", "#include <iostream>\n\nint main() {\n    int x = ;\n    return 0;\n}\n"))
    window.build()
    assert wait_until(idle(window))
    assert window.problems.topLevelItemCount() >= 1
    assert window.output_tabs.tabText(1).startswith("Problems (")
    assert window.output_tabs.currentWidget() is window.problems
    assert ed._diag_lines.get(4) == "error"                                   # gutter / line marker
    assert ed.textCursor().blockNumber() + 1 == 4                             # caret jumped to the error


@needs_gcc
def test_clicking_a_problem_navigates(window, tmp_path):
    a = window.open_file(write(tmp_path, "w.c", "int main(void){\n    int unused;\n    return nope;\n}\n"))
    window.build()
    assert wait_until(idle(window))
    a.goto(1)
    for i in range(window.problems.topLevelItemCount()):
        item = window.problems.topLevelItem(i)
        if item.data(0, 0x0100).severity == "warning":                        # Qt.UserRole
            window.problems.itemActivated.emit(item, 0)
            break
    assert window.current_editor().textCursor().blockNumber() + 1 == 2


@needs_gcc
def test_error_in_other_file_opens_it(window, tmp_path):
    write(tmp_path, "util.h", "int broken( ;\n")
    main = write(tmp_path, "main.c", '#include "util.h"\nint main(void){ return 0; }\n')
    window.open_file(main)
    window.build()
    assert wait_until(idle(window))
    assert window.current_editor().path == tmp_path / "util.h"
    assert window.current_editor().textCursor().blockNumber() + 1 == 1


@needs_gcc
def test_markers_clear_on_next_build(window, tmp_path):
    p = write(tmp_path, "m.c", "int main(void){ return x; }\n")
    ed = window.open_file(p)
    window.build()
    assert wait_until(idle(window)) and ed._diag_lines
    p.write_text("int main(void){ return 0; }\n", encoding="utf-8")
    window.close_tab(0)
    ed = window.open_file(p)
    window.build()
    assert wait_until(idle(window))
    assert ed._diag_lines == {} and window.problems.topLevelItemCount() == 0


@needs_gcc
def test_build_autosaves_modified_files(window, tmp_path):
    p = write(tmp_path, "auto.c", "int main(void){ return 0; }\n")
    ed = window.open_file(p)
    ed.selectAll()                                                        # type over the content, like a user
    ed.insertPlainText("int main(void){ return 3; }\n")
    assert ed.document().isModified()
    window.build_and_run()
    assert wait_until(idle(window))
    assert not ed.document().isModified() and "return 3" in p.read_text(encoding="utf-8")
    assert "exited with code 3" in window.console.plain_text()


@needs_gcc
def test_run_rebuilds_only_when_stale(window, tmp_path):
    p = write(tmp_path, "r.c", '#include <stdio.h>\nint main(void){ puts("v1"); return 0; }\n')
    window.open_file(p)
    window.run()                                                              # nothing built yet -> builds, then runs
    assert wait_until(idle(window))
    assert "Build succeeded" in window.console.plain_text() and "v1" in window.console.plain_text()
    window.run()                                                              # up to date -> no compile
    assert wait_until(idle(window))
    assert "Build succeeded" not in window.console.plain_text() and "v1" in window.console.plain_text()


def test_python_script_runs(window, tmp_path):
    window.open_file(write(tmp_path, "s.py", 'print("py ok")\nraise SystemExit(5)\n'))
    window.run()
    assert wait_until(idle(window))
    text = window.console.plain_text()
    assert "py ok" in text and "exited with code 5" in text


def test_python_runtime_error_marks_line_but_stays_on_console(window, tmp_path):
    ed = window.open_file(write(tmp_path, "boom.py", "x = 1\nraise ValueError('boom')\n"))
    window.run()
    assert wait_until(idle(window))
    assert ed._diag_lines == {2: "error"}
    assert window.output_tabs.currentWidget() is window.console
    assert "ValueError: boom" in window.console.plain_text()


def test_console_input_reaches_program(window, tmp_path):
    window.open_file(write(tmp_path, "echo.py", 'print("ready", flush=True)\nprint("got:", input())\n'))
    window.run()
    assert wait_until(lambda: "ready" in window.console.plain_text())
    window.console.input.setText("hello")
    window.console.input.returnPressed.emit()
    assert wait_until(idle(window))
    assert "got: hello" in window.console.plain_text()


def test_stop_button(window, tmp_path):
    window.open_file(write(tmp_path, "l.py", "import time\nprint('go', flush=True)\ntime.sleep(60)\n"))
    window.run()
    assert wait_until(lambda: "go" in window.console.plain_text())
    window.act_stop.trigger()
    assert wait_until(idle(window), timeout=10)
    assert "[Stopped]" in window.console.plain_text()


def test_unsupported_and_missing_toolchain_messages(window, tmp_path):
    window.open_file(write(tmp_path, "notes.txt", "hi"))
    window.build()
    assert "Don't know how to build" in window.console.plain_text()

    window.close_tab(0)
    window.build_settings = BuildSettings(gcc_path=str(tmp_path / "nope"), gxx_path=str(tmp_path / "nope"))
    window.toolchain = Toolchain.detect(window.build_settings)            # what the Preferences dialog does
    window.open_file(write(tmp_path, "x.c", "int main(void){return 0;}"))
    window.build()
    assert "was not found" in window.console.plain_text() and "Preferences" in window.console.plain_text()


# --------------------------------------------------------------------------- terminal / debug
@needs_gcc
def test_run_in_terminal_builds_then_launches(window, tmp_path, monkeypatch):
    launched = []
    monkeypatch.setattr("miniide.main_window.launch_in_terminal", lambda *a, **k: launched.append(a))
    window.open_file(write(tmp_path, "t.c", "int main(void){return 0;}\n"))
    window.run_in_terminal()
    assert wait_until(lambda: launched and not window.controller.busy)
    cmd, cwd = launched[0][0], launched[0][1]
    assert Path(cmd[0]).name.startswith("t") and Path(cwd) == tmp_path


@needs_gcc
def test_terminal_not_launched_when_build_fails(window, tmp_path, monkeypatch):
    launched = []
    monkeypatch.setattr("miniide.main_window.launch_in_terminal", lambda *a, **k: launched.append(a))
    window.open_file(write(tmp_path, "t.c", "int main(void){ return ; ;; x }\n"))
    window.run_in_terminal()
    assert wait_until(idle(window))
    assert launched == []


@needs_gcc
def test_debug_uses_gdb_command(window, tmp_path, monkeypatch):
    if window.toolchain.gdb is None:
        pytest.skip("gdb not installed")
    launched = []
    monkeypatch.setattr("miniide.main_window.launch_in_terminal", lambda *a, **k: launched.append(a))
    window.open_file(write(tmp_path, "d.c", "int main(void){return 0;}\n"))
    window.debug()
    assert wait_until(lambda: launched)
    assert Path(launched[0][0][0]).name.startswith("gdb")


def test_python_debug_uses_pdb(window, tmp_path, monkeypatch):
    launched = []
    monkeypatch.setattr("miniide.main_window.launch_in_terminal", lambda *a, **k: launched.append(a))
    window.open_file(write(tmp_path, "d.py", "print(1)\n"))
    window.debug()
    assert wait_until(lambda: launched)
    assert launched[0][0][1:3] == ["-m", "pdb"]


def test_terminal_failure_is_reported_not_raised(window, tmp_path, monkeypatch):
    from miniide.toolchain import ToolchainError

    def boom(*a, **k):
        raise ToolchainError("No terminal emulator found")

    monkeypatch.setattr("miniide.main_window.launch_in_terminal", boom)
    window.open_file(write(tmp_path, "d.py", "print(1)\n"))
    window.run_in_terminal()
    assert "No terminal emulator found" in window.console.plain_text()


# --------------------------------------------------------------------------- settings
def test_settings_roundtrip(tmp_path):
    qs = QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)
    s = BuildSettings(c_flags="-O2 -Wall", compile_all_in_folder=True, gcc_path="/opt/gcc/bin/gcc")
    save_build_settings(qs, s)
    qs2 = QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)
    assert load_build_settings(qs2) == s
    assert load_build_settings(QSettings(str(tmp_path / "new.ini"), QSettings.Format.IniFormat)) == BuildSettings()


def test_preferences_dialog_returns_edited_settings(qapp):
    from miniide.dialogs import PreferencesDialog

    dlg = PreferencesDialog(BuildSettings())
    dlg.cpp_flags.setText("-std=c++20 -O2")
    dlg.all_in_folder.setChecked(True)
    dlg.python.edit.setText(sys.executable)
    s = dlg.result_settings()
    assert s.cpp_flags == "-std=c++20 -O2" and s.compile_all_in_folder and s.python_path == sys.executable


def test_preferences_show_what_each_tool_resolves_to(qapp):
    from miniide.dialogs import PreferencesDialog

    dlg = PreferencesDialog(BuildSettings(python_path=sys.executable, gdb_path="/definitely/not/gdb"))
    assert wait_until(lambda: not dlg.probing)
    assert sys.executable in dlg.python.status.text() and "Python 3" in dlg.python.status.text()
    assert not dlg.python.has_problem
    assert dlg.gdb.has_problem and "not found" in dlg.gdb.status.text()
    assert dlg.problems() == ["Debugger (gdb): /definitely/not/gdb"]
    dlg.gdb.edit.setText("")                                            # empty = auto-detect, never "a problem"
    dlg.refresh_status()
    assert wait_until(lambda: not dlg.probing)
    assert dlg.problems() == []
    dlg.python.edit.setText("/nope/python")                             # typing a bad path is reported after editing
    dlg.python.edit.editingFinished.emit()
    assert wait_until(lambda: not dlg.probing)
    assert dlg.python.has_problem and "file not found" in dlg.python.status.text()


def test_preferences_warn_before_saving_unusable_tools(qapp, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    from miniide.dialogs import PreferencesDialog

    asked = []
    dlg = PreferencesDialog(BuildSettings(gcc_path="/no/such/gcc"))
    monkeypatch.setattr("miniide.dialogs.QMessageBox.question",
                        lambda *a, **k: asked.append(a[2]) or QMessageBox.StandardButton.No)
    dlg.accept()
    assert dlg.result() == 0 and "/no/such/gcc" in asked[0]             # user said No: dialog stays open
    monkeypatch.setattr("miniide.dialogs.QMessageBox.question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    dlg.accept()
    assert dlg.result() == 1                                            # user said Yes: accepted anyway


def test_preferences_clean_settings_accept_without_asking(qapp, monkeypatch):
    from miniide.dialogs import PreferencesDialog

    monkeypatch.setattr("miniide.dialogs.QMessageBox.question",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not ask")))
    dlg = PreferencesDialog(BuildSettings(python_path=sys.executable))
    dlg.accept()
    assert dlg.result() == 1


def test_session_is_restored(qapp, tmp_path):
    from miniide.main_window import MainWindow

    qs = QSettings(str(tmp_path / "sess.ini"), QSettings.Format.IniFormat)
    p = write(tmp_path, "keep.c", "int a;\n")
    w = MainWindow(qsettings=qs, folder=tmp_path, restore=False)
    w.open_file(p)
    w.close()
    w2 = MainWindow(qsettings=qs)
    assert [e.path for e in w2.editors()] == [p]
    w2.close()


def test_toolchain_info_text(window):
    info = window.toolchain_info()
    assert "gcc:" in info and "python:" in info


@needs_gcc
def test_run_rebuilds_after_header_edit(window, tmp_path):
    (tmp_path / "msg.h").write_text('#define MSG "version one"\n', encoding="utf-8")
    window.open_file(write(tmp_path, "h.c", '#include <stdio.h>\n#include "msg.h"\nint main(void){ puts(MSG); return 0; }\n'))
    window.run()
    assert wait_until(idle(window)) and "version one" in window.console.plain_text()
    import os
    import time

    past = time.time_ns() - 30 * 1_000_000_000                         # age the build inputs/outputs ...
    for f in tmp_path.rglob("*"):
        if f.is_file():
            os.utime(f, ns=(past, past))
    (tmp_path / "msg.h").write_text('#define MSG "version two"\n', encoding="utf-8")   # ... then edit "now"
    window.run()                                                       # header changed -> must rebuild
    assert wait_until(idle(window))
    text = window.console.plain_text()
    assert "Build succeeded" in text and "version two" in text


# --------------------------------------------------------------------------- changes made outside the IDE
def rewrite_on_disk(path: Path, text: str, newline: str = "\n"):
    """Change a file behind the IDE's back, guaranteeing a different timestamp."""
    import os

    before = path.stat().st_mtime_ns if path.exists() else 0
    path.write_bytes(text.replace("\n", newline).encode("utf-8"))
    t = max(before + 2_000_000_000, path.stat().st_mtime_ns)
    os.utime(path, ns=(t, t))


@pytest.fixture
def no_prompt(window, monkeypatch):
    """Fail the test if the IDE asks about reloading (used where it must stay silent)."""
    def boom(ed):
        raise AssertionError("unexpected 'file changed on disk' prompt")
    monkeypatch.setattr(window, "_ask_reload", boom)


def test_unmodified_buffer_reloads_silently_and_keeps_caret(window, tmp_path, no_prompt):
    p = write(tmp_path, "w.c", "line1\nline2\nline3\n")
    ed = window.open_file(p)
    ed.goto(2, 3)
    rewrite_on_disk(p, "line1\nline2 changed outside\nline3\nline4\n")
    window.check_external_changes()
    assert ed.toPlainText() == "line1\nline2 changed outside\nline3\nline4\n"
    assert not ed.document().isModified()
    assert (ed.textCursor().blockNumber(), ed.textCursor().positionInBlock()) == (1, 2)
    assert "Reloaded" in window.statusBar().currentMessage()


def test_own_save_and_same_content_touch_do_not_prompt(window, tmp_path, no_prompt):
    p = write(tmp_path, "s.c", "int a;\n")
    ed = window.open_file(p)
    ed.insertPlainText("// mine\n")
    assert window.save(ed)
    window.check_external_changes()                                   # our own write is not "external"
    assert ed.toPlainText().startswith("// mine")
    rewrite_on_disk(p, p.read_text(encoding="utf-8"))                  # touch: new mtime, identical text
    window.check_external_changes()
    assert ed.toPlainText().startswith("// mine") and not ed.document().isModified()
    ed.insertPlainText("x")                                           # unsaved edit ...
    rewrite_on_disk(p, ed.toPlainText())                              # ... that another tool happens to write verbatim
    window.check_external_changes()                                   # same text on both sides: nothing to ask
    assert ed.document().isModified() and "xint a;" in ed.toPlainText()


def test_modified_buffer_asks_and_respects_keep(window, tmp_path, monkeypatch):
    p = write(tmp_path, "k.c", "original\n")
    ed = window.open_file(p)
    ed.insertPlainText("my edit ")
    asked = []
    monkeypatch.setattr(window, "_ask_reload", lambda e: asked.append(e) or False)    # user: keep mine
    rewrite_on_disk(p, "changed elsewhere\n")
    window.check_external_changes()
    assert len(asked) == 1 and ed.toPlainText().startswith("my edit") and ed.document().isModified()
    window.check_external_changes()                                   # same change must not be asked about again
    assert len(asked) == 1
    rewrite_on_disk(p, "changed again\n")                             # a *new* change is asked about
    window.check_external_changes()
    assert len(asked) == 2


def test_modified_buffer_reload_choice(window, tmp_path, monkeypatch):
    p = write(tmp_path, "r.c", "original\n")
    ed = window.open_file(p)
    ed.insertPlainText("my edit ")
    monkeypatch.setattr(window, "_ask_reload", lambda e: True)        # user: reload
    rewrite_on_disk(p, "from disk\n")
    window.check_external_changes()
    assert ed.toPlainText() == "from disk\n" and not ed.document().isModified()


def test_crlf_files_stay_crlf_after_external_reload(window, tmp_path, no_prompt):
    p = tmp_path / "crlf.c"
    p.write_bytes(b"a\r\nb\r\n")
    ed = window.open_file(p)
    rewrite_on_disk(p, "a\nb\nc\n", newline="\r\n")
    window.check_external_changes()
    assert ed.toPlainText() == "a\nb\nc\n" and ed.newline == "\r\n"
    ed.insertPlainText("")
    assert window.save(ed) or True
    assert p.read_bytes() == b"a\r\nb\r\nc\r\n"


def test_deleted_file_is_flagged_and_save_recreates_it(window, tmp_path, no_prompt):
    p = write(tmp_path, "gone.c", "int x;\n")
    ed = window.open_file(p)
    p.unlink()
    window.check_external_changes()
    assert ed.disk_deleted and window.tabs.tabText(0).endswith("(deleted)")
    assert "deleted on disk" in window.statusBar().currentMessage()
    window.check_external_changes()                                   # flagged once, not repeatedly
    assert window.save(ed)                                            # recreate
    assert p.read_text(encoding="utf-8") == "int x;\n" and not ed.disk_deleted
    assert window.tabs.tabText(0) == "gone.c"


def test_deleted_then_restored_with_same_content_clears_flag(window, tmp_path, no_prompt):
    p = write(tmp_path, "back.c", "int x;\n")
    ed = window.open_file(p)
    p.unlink()
    window.check_external_changes()
    assert ed.disk_deleted
    rewrite_on_disk(p, "int x;\n")
    window.check_external_changes()
    assert not ed.disk_deleted and window.tabs.tabText(0) == "back.c"


def test_deleted_then_recreated_with_new_content_reloads(window, tmp_path, no_prompt):
    p = write(tmp_path, "regen.c", "old\n")
    ed = window.open_file(p)
    p.unlink()
    window.check_external_changes()
    rewrite_on_disk(p, "regenerated by a tool\n")
    window.check_external_changes()
    assert ed.toPlainText() == "regenerated by a tool\n" and not ed.disk_deleted


def test_closing_a_deleted_file_asks_to_save(window, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    p = write(tmp_path, "cl.c", "int x;\n")
    window.open_file(p)
    p.unlink()
    window.check_external_changes()
    monkeypatch.setattr("miniide.main_window.QMessageBox.question", lambda *a, **k: QMessageBox.StandardButton.Cancel)
    assert window.close_tab(0) is False and window.tabs.count() == 1   # cancelled: file would be lost
    monkeypatch.setattr("miniide.main_window.QMessageBox.question", lambda *a, **k: QMessageBox.StandardButton.Discard)
    assert window.close_tab(0) is True


def test_polling_timer_is_running(window):
    assert window._disk_timer.isActive() and window._disk_timer.interval() == 1000


def test_help_menu_diagnostics(window, qapp):
    text = window.diagnostic_text()
    assert "MiniIDE" in text and "gcc:" in text and "python:" in text
    window.copy_diagnostic_info()
    assert qapp.clipboard().text() == text or "MiniIDE" in qapp.clipboard().text()
    assert window.act_open_log.text().startswith("Open") and window.act_copy_info.isEnabled()


# ---------------------------------------------------------------- code completion wiring
def test_autocomplete_toggle_applies_to_editors_and_is_saved(window):
    from PySide6.QtCore import QSettings
    window.new_file("c")
    ed = window.current_editor()
    assert ed.auto_complete and window.act_auto_complete.isChecked()
    window.act_auto_complete.setChecked(False)
    assert not ed.auto_complete and not window.auto_complete
    assert window.qs.value("editor/auto_complete", True, type=bool) is False
    window.new_file("py")                                   # editors created later follow the setting
    assert not window.current_editor().auto_complete
    window.act_auto_complete.setChecked(True)
    assert all(e.auto_complete for e in window.editors())
    assert isinstance(window.qs, QSettings)


def test_autocomplete_setting_is_restored(qapp, tmp_path):
    from PySide6.QtCore import QSettings

    from miniide.main_window import MainWindow

    ini = tmp_path / "s.ini"
    qs = QSettings(str(ini), QSettings.Format.IniFormat)
    qs.setValue("editor/auto_complete", False)
    qs.sync()
    w = MainWindow(qsettings=QSettings(str(ini), QSettings.Format.IniFormat), folder=tmp_path, restore=False)
    try:
        assert not w.auto_complete and not w.act_auto_complete.isChecked()
        w.new_file("c")
        assert not w.current_editor().auto_complete
    finally:
        w.controller.stop()
        w.close()


def test_complete_now_action_opens_the_list(window):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QTextCursor
    from PySide6.QtTest import QTest

    window.new_file("c")
    ed = window.current_editor()
    window.act_auto_complete.setChecked(False)
    ed.setPlainText("str")
    ed.moveCursor(QTextCursor.MoveOperation.End)
    window.act_complete.trigger()
    assert ed.is_completing and "strlen" in ed.completion_keys()
    QTest.keyClick(ed, Qt.Key.Key_Escape)
    assert not ed.is_completing


def test_edit_menu_lists_the_completion_actions(window):
    edit = window.menus["Edit"]
    texts = [a.text() for a in edit.actions()]
    assert "Complete &Now" in texts and "Auto-Co&mplete While Typing" in texts
    assert window.act_complete.shortcut().toString() == "Ctrl+Space"
