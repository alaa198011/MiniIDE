"""The IDE with a project open: menus, configurations, Clean/Rebuild, editing the project file, sessions."""
import json
import os
import re
import sys
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QSettings

from helpers_projects import GREET_H, make_demo, write
from miniide.dialogs import NewProjectDialog
from miniide.project import Project

from conftest import needs_gcc, wait_until


def idle(w):
    return lambda: not w.controller.busy


def console(w) -> str:
    return w.console.plain_text()


def compiled(w) -> list[str]:
    return re.findall(r"^\[\d+/\d+\] Compiling (\S+)$", console(w), re.MULTILINE)


def backdate(root: Path, seconds: int = 60):
    past = time.time_ns() - seconds * 1_000_000_000
    for f in root.rglob("*"):
        if f.is_file():
            os.utime(f, ns=(past, past))


@pytest.fixture
def demo(tmp_path):
    return make_demo(tmp_path / "proj")


@pytest.fixture
def warnings(monkeypatch):
    """Collect (instead of showing) message boxes."""
    shown = []
    monkeypatch.setattr("miniide.main_window.QMessageBox.warning", lambda *a, **k: shown.append(a[2]))
    return shown


# =========================================================================== opening and closing
def test_open_project_updates_the_whole_ui(window, demo):
    assert window.project is None and "No project" in window.project_label.text() and not window.config_combo.isEnabled()
    assert window.open_project(demo.path)
    assert window.project.name == "demo" and window.config_name == "Debug"
    assert window.folder == demo.root.resolve() and "demo" in window.explorer_dock.windowTitle()
    assert [window.config_combo.itemText(i) for i in range(window.config_combo.count())] == ["Debug", "Release"]
    assert window.config_combo.isEnabled() and window.config_combo.currentText() == "Debug"
    assert "demo [Debug]" in window.project_label.text() and "demo [Debug]" in window.windowTitle()
    assert [a.text() for a in window.config_menu.actions()] == ["Debug", "Release"] and window.config_menu.isEnabled()
    assert window.act_close_project.isEnabled() and window.act_compile_db.isEnabled()


def test_close_project(window, demo):
    window.open_project(demo.path)
    window.close_project()
    assert window.project is None and "No project" in window.project_label.text()
    assert not window.config_combo.isEnabled() and window.config_combo.count() == 0 and not window.act_close_project.isEnabled()
    assert window.windowTitle() == "MiniIDE"
    window.close_project()                                               # closing twice is harmless


def test_opening_a_folder_with_a_project_file_opens_the_project(window, demo, tmp_path):
    window.open_folder(demo.root)
    assert window.project is not None and window.project.path == demo.path


def test_opening_another_folder_closes_the_project_but_a_subfolder_keeps_it(window, demo, tmp_path):
    window.open_project(demo.path)
    window.open_folder(demo.root / "src")
    assert window.project is not None and window.folder == (demo.root / "src").resolve()
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    window.open_folder(elsewhere)
    assert window.project is None and window.folder == elsewhere.resolve()


def test_switching_between_two_projects(window, tmp_path):
    a, b = make_demo(tmp_path / "a", name="alpha"), make_demo(tmp_path / "b", name="beta")
    window.open_project(a.path)
    window.open_project(b.path)
    assert window.project.name == "beta" and window.folder == b.root.resolve()


def test_invalid_project_file_is_reported_and_the_old_project_stays(window, demo, tmp_path, warnings):
    window.open_project(demo.path)
    bad = write(tmp_path / "bad" / "bad.miniide", "{ nope")
    assert window.open_project(bad) is False
    assert window.project.path == demo.path                              # still the previous project
    assert warnings and "invalid JSON" in warnings[0] and "invalid JSON" in console(window)


def test_opening_a_folder_with_a_broken_project_file_still_lets_you_browse(window, tmp_path):
    write(tmp_path / "broken" / "x.miniide", '{"build_dir": ".."}')
    window.open_folder(tmp_path / "broken")
    assert window.project is None and window.folder == (tmp_path / "broken").resolve()
    assert "sub-folder of the project" in console(window)


# =========================================================================== building
@needs_gcc
def test_run_builds_and_runs_the_project(window, demo):
    window.open_project(demo.path)
    window.run()
    assert wait_until(idle(window))
    text = console(window)
    assert text.startswith("Project demo [Debug]")
    assert "Hello, Ada! (42) 2+3=5" in text and "env=on" in text and "Build succeeded" in text
    assert sorted(compiled(window)) == ["src/greet.cpp", "src/main.cpp", "src/util.c"]
    assert (demo.root / "compile_commands.json").is_file()               # written for clangd
    entries = json.loads((demo.root / "compile_commands.json").read_text(encoding="utf-8"))
    assert len(entries) == 3


@needs_gcc
def test_second_run_does_not_rebuild_but_a_header_edit_rebuilds_dependents_only(window, demo):
    window.open_project(demo.path)
    window.run()
    assert wait_until(idle(window))
    window.run()
    assert wait_until(idle(window))
    assert compiled(window) == [] and "Hello, Ada!" in console(window) and "Build succeeded" not in console(window)

    backdate(demo.root)
    os.utime(demo.root / "include" / "greet.h", None)
    window.run()
    assert wait_until(idle(window))
    assert sorted(compiled(window)) == ["src/greet.cpp", "src/main.cpp"] and "Hello, Ada!" in console(window)


@needs_gcc
def test_build_uses_project_even_when_a_header_is_the_current_file_or_nothing_is_open(window, demo):
    window.open_project(demo.path)
    window.open_file(demo.root / "include" / "common.h")                 # single-file mode would refuse a header
    window.build()
    assert wait_until(idle(window))
    assert "Build succeeded" in console(window) and "Project demo" in console(window)
    window.close_tab(0)
    assert window.current_editor() is None
    window.build_and_run()
    assert wait_until(idle(window))
    assert "Hello, Ada!" in console(window)


@needs_gcc
def test_files_outside_the_project_and_python_scripts_build_on_their_own(window, demo, tmp_path):
    window.open_project(demo.path)
    outside = write(tmp_path / "scratch" / "one.c", '#include <stdio.h>\nint main(void){ puts("single file"); return 0; }\n')
    window.open_file(outside)
    window.run()
    assert wait_until(idle(window))
    assert "single file" in console(window) and "Project demo" not in console(window) and console(window).startswith("$ ")
    script = write(demo.root / "tools" / "helper.py", 'print("python inside the project folder")\n')
    window.open_file(script)
    window.run()
    assert wait_until(idle(window))
    assert "python inside the project folder" in console(window) and "Project demo" not in console(window)


@needs_gcc
def test_configurations_build_into_separate_folders(window, demo):
    window.open_project(demo.path)
    window.build()
    assert wait_until(idle(window))
    assert (demo.root / "build" / "Debug").is_dir() and not (demo.root / "build" / "Release").exists()
    window.config_combo.setCurrentText("Release")                        # what a user click does
    assert window.config_name == "Release" and "demo [Release]" in window.project_label.text()
    assert [a.isChecked() for a in window.config_menu.actions()] == [False, True]
    window.run()
    assert wait_until(idle(window))
    assert "Project demo [Release]" in console(window) and len(compiled(window)) == 3     # nothing shared with Debug
    assert (demo.root / "build" / "Release").is_dir() and (demo.root / "build" / "Debug").is_dir()
    window.config_menu.actions()[0].trigger()                            # the menu works too
    assert window.config_name == "Debug" and window.config_combo.currentText() == "Debug"
    window.run()
    assert wait_until(idle(window))
    assert compiled(window) == []                                        # Debug was still up to date


@needs_gcc
def test_compile_errors_in_a_project(window, demo):
    window.open_project(demo.path)
    ed = window.open_file(demo.root / "src" / "greet.cpp")
    ed.selectAll()
    ed.insertPlainText('#include "greet.h"\nstd::string greeting(const std::string& who) { retrun who; }\n')
    window.build()                                                       # saves, builds
    assert wait_until(idle(window))
    assert window.output_tabs.currentWidget() is window.problems and window.problems.topLevelItemCount() >= 1
    assert window.current_editor().path == demo.root / "src" / "greet.cpp"
    assert ed._diag_lines and ed.textCursor().blockNumber() + 1 == 2     # jumped to the error line
    assert "Build failed" in console(window) and not (demo.root / "build" / "Debug" / "demo").exists()


@needs_gcc
def test_build_controls_are_disabled_while_busy(window, demo):
    window.open_project(demo.path)
    window.build()
    assert not window.config_combo.isEnabled() and not window.act_clean.isEnabled() and not window.act_rebuild.isEnabled()
    assert wait_until(idle(window))
    assert window.config_combo.isEnabled() and window.act_clean.isEnabled() and window.act_rebuild.isEnabled()


# =========================================================================== clean / rebuild
@needs_gcc
def test_clean_and_clean_all(window, demo):
    window.open_project(demo.path)
    for cfg in ("Debug", "Release"):
        window.set_configuration(cfg)
        window.build()
        assert wait_until(idle(window))
    window.set_configuration("Debug")
    window.clean()
    assert not (demo.root / "build" / "Debug").exists() and (demo.root / "build" / "Release").is_dir()
    assert "Cleaned" in console(window)
    window.clean(all_configs=True)
    assert not (demo.root / "build").exists()
    assert (demo.root / "src" / "main.cpp").is_file() and demo.path.is_file()          # sources untouched
    window.clean()
    assert "Nothing to clean." in console(window)


@needs_gcc
def test_rebuild_recompiles_everything(window, demo):
    window.open_project(demo.path)
    window.build()
    assert wait_until(idle(window))
    window.build()
    assert wait_until(idle(window)) and compiled(window) == []
    window.rebuild()
    assert wait_until(idle(window))
    assert len(compiled(window)) == 3 and "Cleaned" in console(window) and "Build succeeded" in console(window)


@needs_gcc
def test_clean_and_rebuild_for_single_files(window, tmp_path):
    src = write(tmp_path / "solo.c", '#include <stdio.h>\nint main(void){ puts("solo"); return 0; }\n')
    window.open_file(src)
    window.run()
    assert wait_until(idle(window))
    exe = tmp_path / "build" / "solo"
    assert exe.exists() and (tmp_path / "build" / "solo.buildinfo.json").exists()
    window.clean()
    assert not (tmp_path / "build").exists() and src.exists()
    window.rebuild()
    assert wait_until(idle(window)) and exe.exists() and "Build succeeded" in console(window)


def test_clean_without_anything_open_says_so(window):
    window.clean()
    assert "Nothing to clean" in window.statusBar().currentMessage()


# =========================================================================== the project file
def test_edit_project_file_opens_it_and_saving_reloads_it(window, demo):
    window.open_project(demo.path)
    window.edit_project_file()
    ed = window.current_editor()
    assert ed.path == demo.path
    data = json.loads(ed.toPlainText())
    data["name"] = "Renamed"
    data["configurations"] = {"Debug": {"flags": ["-g"]}, "Fast": {"flags": ["-O3"]}}
    ed.selectAll()
    ed.insertPlainText(json.dumps(data, indent=2))
    assert window.save(ed)
    assert window.project.name == "Renamed" and "Fast" in window.project.config_names
    assert window.config_combo.findText("Fast") >= 0 and window.config_name == "Debug"   # selection kept
    assert "Renamed" in window.project_label.text()


def test_saving_a_broken_project_file_keeps_the_old_settings_and_explains(window, demo):
    window.open_project(demo.path)
    window.edit_project_file()
    ed = window.current_editor()
    ed.selectAll()
    ed.insertPlainText('{ "name": "oops", ')
    window.save(ed)
    assert window.project.name == "demo"                                 # unchanged
    assert "invalid JSON" in console(window) and "errors" in window.statusBar().currentMessage()


@needs_gcc
def test_edits_to_the_project_file_outside_the_ide_are_picked_up_by_the_next_build(window, demo):
    window.open_project(demo.path)
    window.build()
    assert wait_until(idle(window))
    data = json.loads(demo.path.read_text(encoding="utf-8"))
    data["run"] = {"args": ["Grace"]}
    data["name"] = "demo2"
    demo.path.write_text(json.dumps(data), encoding="utf-8")
    t = demo.path.stat().st_mtime_ns + 3_000_000_000
    os.utime(demo.path, ns=(t, t))
    window.run()
    assert wait_until(idle(window))
    assert window.project.name == "demo2" and "Hello, Grace!" in console(window)


def test_a_configuration_removed_from_the_file_falls_back_to_the_default(window, demo):
    window.open_project(demo.path)
    window.set_configuration("Release")
    data = json.loads(demo.path.read_text(encoding="utf-8"))
    data["configurations"] = {"OnlyOne": {"flags": ["-g"]}}
    data["default_configuration"] = "OnlyOne"
    demo.path.write_text(json.dumps(data), encoding="utf-8")
    assert window.reload_project()
    assert window.config_name == "OnlyOne" and window.config_combo.count() == 1


def test_generate_compile_commands_action(window, demo):
    window.open_project(demo.path)
    window.generate_compile_commands()
    assert (demo.root / "compile_commands.json").is_file() and "Wrote" in console(window)
    window.close_project()
    window.generate_compile_commands()                                   # no project: a polite message, no crash
    assert "No project" in window.statusBar().currentMessage()


# =========================================================================== terminal / debug
@needs_gcc
def test_run_in_terminal_and_debug_use_the_project_run_settings(window, demo, monkeypatch):
    launched = []
    monkeypatch.setattr("miniide.main_window.launch_in_terminal", lambda *a, **k: launched.append(a))
    write(demo.root / "work" / "keep.txt", "x")
    data = json.loads(demo.path.read_text(encoding="utf-8"))
    data["run"] = {"args": ["Ada", "two words"], "cwd": "work"}
    demo.path.write_text(json.dumps(data), encoding="utf-8")
    window.open_project(demo.path)
    window.run_in_terminal()
    assert wait_until(lambda: launched and idle(window)())
    cmd, cwd = launched[0][0], launched[0][1]
    assert cmd[-2:] == ["Ada", "two words"] and Path(cwd) == demo.root / "work" and Path(cmd[0]).name == "demo"
    launched.clear()
    if window.toolchain.gdb:
        window.debug()
        assert wait_until(lambda: launched)
        assert launched[0][0][:3][1:] == ["-q", "--args"] and launched[0][0][-1] == "two words"


# =========================================================================== new project
@needs_gcc
@pytest.mark.parametrize("language,expected", [("c", "Hello from Fresh Start!"), ("c++", "Hello from Fresh Start!")])
def test_create_new_project_then_build_and_run_it(window, tmp_path, language, expected):
    path = window.create_and_open_project(tmp_path / "ws" if (tmp_path / "ws").mkdir() is None else tmp_path, "Fresh Start", language)
    assert path is not None and window.project.name == "Fresh Start"
    assert window.current_editor().path.name == ("main.c" if language == "c" else "main.cpp")     # the first file is opened
    window.run()
    assert wait_until(idle(window))
    assert expected in console(window) and "Build succeeded" in console(window)
    assert (tmp_path / "ws" / "Fresh Start" / "build" / "Debug" / "Fresh_Start").exists()


def test_creating_a_project_in_an_occupied_folder_is_refused(window, tmp_path, warnings):
    window.create_and_open_project(tmp_path, "twice", "c")
    assert window.create_and_open_project(tmp_path, "twice", "c") is None
    assert warnings and "already exists" in warnings[0]


def test_new_project_dialog_validates_input(qapp, tmp_path):
    dlg = NewProjectDialog(str(tmp_path))
    dlg.accept()
    assert dlg.result() == 0 and "enter a project name" in dlg.error_label.text()
    dlg.name_edit.setText('bad/name')
    dlg.accept()
    assert dlg.result() == 0 and "must not contain" in dlg.error_label.text()
    dlg.name_edit.setText("good")
    dlg.location_edit.setText(str(tmp_path / "does-not-exist"))
    dlg.accept()
    assert dlg.result() == 0 and "existing folder" in dlg.error_label.text()
    (tmp_path / "taken").mkdir()
    write(tmp_path / "taken" / "x.txt", "x")
    dlg.name_edit.setText("taken")
    dlg.location_edit.setText(str(tmp_path))
    dlg.accept()
    assert dlg.result() == 0 and "not empty" in dlg.error_label.text()
    dlg.name_edit.setText("fresh")
    assert dlg.error_label.text() == ""                                  # the message clears while typing
    assert str(tmp_path / "fresh") in dlg.preview.text()
    dlg.language.setCurrentIndex(1)
    dlg.accept()
    assert dlg.result() == 1 and dlg.values() == (tmp_path, "fresh", "c")


# =========================================================================== sessions
def test_project_and_configuration_are_restored_on_the_next_start(qapp, demo, tmp_path):
    from miniide.main_window import MainWindow

    qs = QSettings(str(tmp_path / "session.ini"), QSettings.Format.IniFormat)
    w = MainWindow(qsettings=qs, restore=False)
    w.open_project(demo.path)
    w.set_configuration("Release")
    w.close()
    w2 = MainWindow(qsettings=qs)
    assert w2.project is not None and w2.project.path == demo.path and w2.config_name == "Release"
    assert w2.folder == demo.root.resolve()
    w2.close_project()
    w2.close()
    w3 = MainWindow(qsettings=qs)                                         # a closed project is not resurrected
    assert w3.project is None
    w3.close()


def test_a_vanished_project_file_does_not_break_start_up(qapp, tmp_path):
    from miniide.main_window import MainWindow

    qs = QSettings(str(tmp_path / "s2.ini"), QSettings.Format.IniFormat)
    gone = make_demo(tmp_path / "gone")
    w = MainWindow(qsettings=qs, restore=False)
    w.open_project(gone.path)
    w.close()
    gone.path.unlink()
    w2 = MainWindow(qsettings=qs)
    assert w2.project is None
    w2.close()


def test_a_corrupt_project_file_does_not_break_start_up(qapp, tmp_path):
    from miniide.main_window import MainWindow

    qs = QSettings(str(tmp_path / "s3.ini"), QSettings.Format.IniFormat)
    proj = make_demo(tmp_path / "corrupt")
    w = MainWindow(qsettings=qs, restore=False)
    w.open_project(proj.path)
    w.close()
    proj.path.write_text("{ not json", encoding="utf-8")
    w2 = MainWindow(qsettings=qs)
    assert w2.project is None
    w2.close()


def test_project_header_constant_is_used(demo):
    assert Project.load(demo.path).name == "demo" and GREET_H.startswith("#pragma once") and sys.platform
