"""The setup dialog and its installer runner, driven with harmless fake 'installers' (python -c ...)."""
import sys
import time


from miniide.setup_dialog import InstallRunner, ToolSetupDialog
from miniide.setup_tools import COMPILER, DEBUGGER, PYTHON, InstallPlan, InstallStep
from miniide.toolchain import Toolchain

from conftest import wait_until

NOTHING = Toolchain(gcc=None, gxx=None, gdb=None, python=None)
EVERYTHING = Toolchain(gcc="/x/gcc", gxx="/x/g++", gdb="/x/gdb", python="/x/python")


def py(code: str, component: str = COMPILER, title: str = "fake step") -> InstallStep:
    return InstallStep(title, [sys.executable, "-c", code], component)


class Fake:
    """A pretend machine: the 'installer' steps create marker files, the detector looks for them."""

    def __init__(self, tmp_path, steps=None, blocker=None, manual=None):
        self.tmp = tmp_path
        self.steps = steps
        self.blocker = blocker
        self.manual = manual or []
        self.planner_calls = []

    def marker(self, name):
        return self.tmp / name

    def planner(self, components):
        self.planner_calls.append(list(components))
        steps = [s for s in (self.steps or []) if s.component in components]
        return InstallPlan(steps=steps, manual=list(self.manual), notes=["A note."], blocker=self.blocker)

    def detector(self):
        return Toolchain(
            gcc="/x/gcc" if self.marker("compiler.done").exists() else None,
            gxx="/x/g++" if self.marker("compiler.done").exists() else None,
            gdb="/x/gdb" if self.marker("compiler.done").exists() else None,
            python="/x/python" if self.marker("python.done").exists() else None,
        )

    def dialog(self):
        return ToolSetupDialog(planner=self.planner, detector=self.detector, windows=False)


def touch_step(marker, component, text="installing...", title=None):
    return py(f"print({text!r}); open({str(marker)!r}, 'w').close()", component, title or f"install {component}")


def finish(dlg):
    assert wait_until(lambda: not dlg.running, timeout=60)


# --------------------------------------------------------------------------- what the dialog shows
def test_dialog_lists_whats_missing_and_preselects_it(qapp, tmp_path):
    fake = Fake(tmp_path, steps=[touch_step(tmp_path / "compiler.done", COMPILER)])
    dlg = fake.dialog()
    assert dlg.boxes[COMPILER].isChecked() and dlg.boxes[COMPILER].isEnabled()
    assert dlg.boxes[PYTHON].isChecked() and not dlg.boxes[DEBUGGER].isChecked() and dlg.boxes[DEBUGGER].isEnabled()   # gdb: opt-in
    assert "not found" in dlg.status_labels[COMPILER].text() and "optional" in dlg.boxes[DEBUGGER].text()
    assert dlg.install_button.isEnabled() and dlg.plan.can_install
    assert not dlg.log_view.isVisibleTo(dlg) and not dlg.progress.isVisibleTo(dlg)
    assert not dlg.cancel_button.isVisibleTo(dlg) and not dlg.result_label.isVisibleTo(dlg)    # nothing is running yet


def test_found_tools_are_not_offered_again(qapp):
    dlg = ToolSetupDialog(planner=lambda c: InstallPlan(), detector=lambda: EVERYTHING, windows=False)
    for component in (COMPILER, PYTHON, DEBUGGER):
        assert not dlg.boxes[component].isChecked() and not dlg.boxes[component].isEnabled()
        assert "found: /x/" in dlg.status_labels[component].text()
    assert not dlg.install_button.isEnabled() and "Everything MiniIDE needs was found" in dlg.details.text()


def test_g_plus_plus_alone_does_not_count_as_a_compiler(qapp):
    dlg = ToolSetupDialog(planner=lambda c: InstallPlan(), detector=lambda: Toolchain(gcc="/x/gcc", gxx=None, gdb=None, python="p"),
                          windows=False)
    assert dlg.boxes[COMPILER].isEnabled() and dlg.boxes[COMPILER].isChecked()


def test_toggling_a_box_replans_with_exactly_the_ticked_components(qapp, tmp_path):
    fake = Fake(tmp_path, steps=[py("pass", COMPILER), py("pass", PYTHON)])
    dlg = fake.dialog()
    dlg.boxes[PYTHON].setChecked(False)
    assert fake.planner_calls[-1] == [COMPILER] and [s.component for s in dlg.plan.steps] == [COMPILER]
    dlg.boxes[COMPILER].setChecked(False)
    assert not dlg.install_button.isEnabled() and "Tick what you want" in dlg.details.text()
    dlg.boxes[DEBUGGER].setChecked(True)
    assert fake.planner_calls[-1] == [DEBUGGER]


def test_blocked_plan_disables_install_and_offers_the_manual_commands(qapp, tmp_path):
    fake = Fake(tmp_path, steps=[], blocker="winget was not found <b>here</b>", manual=["step one", "step two"])
    dlg = fake.dialog()
    assert not dlg.install_button.isEnabled() and "winget was not found" in dlg.details.text()
    assert "&lt;b&gt;" in dlg.details.text()                                   # text is escaped, never interpreted as markup
    assert "step one" in dlg.manual_view.toPlainText() and dlg.copy_button.isEnabled()
    dlg.copy_commands()
    assert qapp.clipboard().text() == "step one\nstep two"


def test_copy_commands_falls_back_to_the_planned_commands(qapp, tmp_path):
    step = InstallStep("t", ["tool", "with space"], COMPILER)
    dlg = Fake(tmp_path, steps=[step]).dialog()
    dlg.copy_commands()
    assert qapp.clipboard().text() == "tool 'with space'"


def test_commands_that_will_run_are_shown_before_anything_runs(qapp, tmp_path):
    step = InstallStep("t", ["winget", "install", "--id", "X"], COMPILER)
    dlg = Fake(tmp_path, steps=[step]).dialog()
    assert "winget install --id X" in dlg.details.text() and not dlg.running


# --------------------------------------------------------------------------- running
def test_successful_install_updates_everything(qapp, tmp_path):
    fake = Fake(tmp_path, steps=[touch_step(tmp_path / "compiler.done", COMPILER, "compiler installed ok"),
                                 touch_step(tmp_path / "python.done", PYTHON, "python installed ok")])
    dlg = fake.dialog()
    changes = []
    dlg.toolchainChanged.connect(changes.append)
    dlg.install()
    assert dlg.running and dlg.log_view.isVisibleTo(dlg) and not dlg.install_button.isEnabled()
    assert not any(b.isEnabled() for b in dlg.boxes.values())                  # nothing can be changed mid-install
    finish(dlg)
    log_text = dlg.log_view.toPlainText()
    assert "[1/2] install compiler" in log_text and "[2/2] install python" in log_text
    assert log_text.index("compiler installed ok") < log_text.index("python installed ok")      # in order
    assert dlg.last_result == (True, "all steps finished")
    assert "Done" in dlg.result_label.text() and not dlg.progress.isVisibleTo(dlg) and not dlg.cancel_button.isVisibleTo(dlg)
    assert len(changes) == 1 and changes[0].gcc == "/x/gcc" and changes[0].python == "/x/python"
    assert "found: /x/gcc" in dlg.status_labels[COMPILER].text() and not dlg.boxes[COMPILER].isEnabled()


def test_failing_step_does_not_stop_the_next_one_and_detection_decides_success(qapp, tmp_path):
    fake = Fake(tmp_path, steps=[
        py("import sys; print('already installed'); sys.exit(7)", COMPILER, "compiler (reports an error)"),
        touch_step(tmp_path / "python.done", PYTHON),
    ])
    (tmp_path / "compiler.done").touch()                                         # ... but the compiler IS there
    dlg = fake.dialog()
    dlg.boxes[COMPILER].setEnabled(True)
    dlg.boxes[COMPILER].setChecked(True)
    dlg._refresh_plan()
    dlg.install()
    finish(dlg)
    assert "exited with code 7" in dlg.log_view.toPlainText() and "install python" in dlg.log_view.toPlainText()
    assert dlg.last_result[0] is False and "exited with code 7" in dlg.last_result[1]
    assert "Done" in dlg.result_label.text()                                    # tools were found -> success


def test_install_that_leaves_tools_missing_explains_what_to_do(qapp, tmp_path):
    fake = Fake(tmp_path, steps=[py("print('pretended to work')", COMPILER)])    # exits 0 but installs nothing
    dlg = fake.dialog()
    dlg.boxes[PYTHON].setChecked(False)
    dlg.install()
    finish(dlg)
    text = dlg.result_label.text()
    assert "Not everything could be found" in text and "restart MiniIDE" in text
    assert dlg.boxes[COMPILER].isEnabled() and dlg.install_button.isEnabled()    # the user can try again


def test_program_that_cannot_start_is_reported_and_the_next_step_still_runs(qapp, tmp_path):
    fake = Fake(tmp_path, steps=[InstallStep("missing installer", ["/definitely/not/a/program"], COMPILER),
                                 touch_step(tmp_path / "python.done", PYTHON)])
    dlg = fake.dialog()
    dlg.install()
    finish(dlg)
    assert "Could not start the program" in dlg.log_view.toPlainText() and (tmp_path / "python.done").exists()
    assert "could not be started" in dlg.last_result[1]


def test_progress_bars_and_spinners_are_collapsed_in_the_log(qapp, tmp_path):
    script = tmp_path / "fake_winget.py"                                        # a script, so the echoed command stays short
    script.write_text(
        "import sys\n"
        "for frame in '-\\\\|/-':\n"
        "    sys.stdout.write('  ' + frame + '\\r'); sys.stdout.flush()\n"
        "sys.stdout.write('10%\\r50%\\r100%\\n'); sys.stdout.write('finished downloading\\n'); sys.stdout.flush()\n",
        encoding="utf-8")
    dlg = Fake(tmp_path, steps=[InstallStep("fake winget", [sys.executable, str(script)], COMPILER)]).dialog()
    dlg.boxes[PYTHON].setChecked(False)
    dlg.install()
    finish(dlg)
    text = dlg.log_view.toPlainText()
    assert "finished downloading" in text and "100%" in text and "50%" not in text and "10%" not in text and "\r" not in text
    assert not any(line.strip() and set(line.strip()) <= set("-\\|/") for line in text.splitlines())    # no spinner frames


def test_cancel_stops_a_running_installer(qapp, tmp_path):
    marker = tmp_path / "late.txt"
    code = f"import time; print('started', flush=True); time.sleep(30); open({str(marker)!r}, 'w').close()"
    dlg = Fake(tmp_path, steps=[py(code, COMPILER), touch_step(tmp_path / "python.done", PYTHON)]).dialog()
    dlg.install()
    assert wait_until(lambda: "started" in dlg.log_view.toPlainText())
    t0 = time.monotonic()
    dlg.cancel()
    finish(dlg)
    assert time.monotonic() - t0 < 10 and dlg.last_result == (False, "cancelled")
    assert "[cancelled]" in dlg.log_view.toPlainText() and "Installation cancelled." == dlg.result_label.text()
    assert not marker.exists() and not (tmp_path / "python.done").exists()      # the remaining steps never ran


def test_closing_the_dialog_stops_the_installation(qapp, tmp_path):
    code = "import time; print('started', flush=True); time.sleep(30)"
    dlg = Fake(tmp_path, steps=[py(code, COMPILER)]).dialog()
    dlg.boxes[PYTHON].setChecked(False)
    dlg.install()
    assert wait_until(lambda: "started" in dlg.log_view.toPlainText())
    dlg.reject()
    finish(dlg)
    assert dlg.last_result == (False, "cancelled")


def test_install_does_nothing_when_nothing_is_installable(qapp, tmp_path):
    dlg = Fake(tmp_path, steps=[], blocker="no way").dialog()
    dlg.install()
    assert not dlg.running and not dlg.log_view.isVisibleTo(dlg)


def test_second_install_while_running_is_ignored(qapp, tmp_path):
    code = "import time; print('started', flush=True); time.sleep(30)"
    dlg = Fake(tmp_path, steps=[py(code, COMPILER)]).dialog()
    dlg.boxes[PYTHON].setChecked(False)
    dlg.install()
    assert wait_until(lambda: "started" in dlg.log_view.toPlainText())
    dlg.install()                                                               # must not start another process
    assert dlg.log_view.toPlainText().count("=== [1/1]") == 1
    dlg.cancel()
    finish(dlg)


# --------------------------------------------------------------------------- the runner on its own
def test_runner_reports_steps_and_big_output(qapp):
    runner = InstallRunner(windows=False)
    steps, logs, done = [], [], []
    runner.step_started.connect(lambda i, n, t: steps.append((i, n, t)))
    runner.log_changed.connect(logs.append)
    runner.finished.connect(lambda ok, msg: done.append((ok, msg)))
    runner.start([py("print('x' * 100000)", COMPILER, "one"), py("print('two')", PYTHON, "two")])
    assert wait_until(lambda: done)
    assert steps == [(1, 2, "one"), (2, 2, "two")] and done == [(True, "all steps finished")]
    assert logs[-1].count("x") >= 100000 and "two" in logs[-1] and not runner.running


def test_runner_can_be_reused_and_ignores_empty_input(qapp):
    runner = InstallRunner(windows=False)
    done = []
    runner.finished.connect(lambda ok, msg: done.append(ok))
    runner.start([])
    assert done == [] and not runner.running
    for _ in range(2):
        runner.start([py("pass")])
        assert wait_until(lambda: len(done) > 0 and not runner.running)
        done.clear()
