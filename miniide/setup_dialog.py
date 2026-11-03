"""Dialog that installs the compiler / Python for the user (steps are planned in :mod:`miniide.setup_tools`)."""
from __future__ import annotations

import codecs
import logging
from typing import Callable, Optional

from PySide6.QtCore import QObject, QProcess, Qt, Signal
from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QDialog, QDialogButtonBox, QLabel, QPlainTextEdit, QProgressBar, QPushButton,
    QTextEdit, QVBoxLayout, QWidget,
)

from .setup_tools import (
    COMPILER, DEBUGGER, PYTHON, TITLES, InstallPlan, InstallStep, describe_exit, plan_install, tidy_output,
)
from .theme import message_color
from .toolchain import IS_WINDOWS, BuildSettings, Toolchain

log = logging.getLogger("miniide.setup")

MAX_RAW_CHARS = 400_000


class InstallRunner(QObject):
    """Runs install steps one after another with ``QProcess``.

    A step that fails does not stop the others (for example "already installed" is reported as an error
    by some installers); the caller decides what succeeded by looking for the tools afterwards."""

    log_changed = Signal(str)               # the whole (tidied) log so far
    step_started = Signal(int, int, str)    # 1-based index, total, title
    finished = Signal(bool, str)            # every step exited with 0?, summary

    def __init__(self, parent: Optional[QObject] = None, windows: bool = IS_WINDOWS):
        super().__init__(parent)
        self._windows = windows
        self._steps: list[InstallStep] = []
        self._index = 0
        self._proc: Optional[QProcess] = None
        self._raw: list[str] = []
        self._failures: list[str] = []
        self._cancelled = False
        self._active = False
        self._decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")

    @property
    def running(self) -> bool:
        return self._active

    def start(self, steps: list[InstallStep]) -> None:
        if self._active or not steps:
            return
        self._steps, self._index, self._raw, self._failures = list(steps), 0, [], []
        self._cancelled = False
        self._active = True
        self._next()

    def cancel(self) -> None:
        if not self._active:
            return
        self._cancelled = True
        if self._proc is not None:
            self._proc.kill()
        else:
            self._finish()

    # -- internals ----------------------------------------------------------
    def _append(self, text: str) -> None:
        self._raw.append(text)
        joined = "".join(self._raw)
        if len(joined) > MAX_RAW_CHARS:
            joined = joined[-MAX_RAW_CHARS:]
            self._raw = [joined]
        self.log_changed.emit(tidy_output(joined))

    def _next(self) -> None:
        if self._cancelled or self._index >= len(self._steps):
            self._finish()
            return
        step = self._steps[self._index]
        self.step_started.emit(self._index + 1, len(self._steps), step.title)
        self._append(f"\n=== [{self._index + 1}/{len(self._steps)}] {step.title} ===\n$ {step.display(self._windows)}\n")
        log.info("setup step: %s", step.display(self._windows))
        proc = QProcess(self)
        proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        proc.readyReadStandardOutput.connect(self._on_output)
        proc.finished.connect(self._on_finished)
        proc.errorOccurred.connect(self._on_error)
        self._decoder.reset()
        self._proc = proc
        proc.start(step.cmd[0], step.cmd[1:])

    def _on_output(self) -> None:
        if self._proc is None:
            return
        data = bytes(self._proc.readAllStandardOutput().data())
        if data:
            self._append(self._decoder.decode(data))

    def _release(self) -> None:
        if self._proc is not None:
            self._proc.deleteLater()
        self._proc = None

    def _on_error(self, error: QProcess.ProcessError) -> None:
        if error != QProcess.ProcessError.FailedToStart or self._proc is None:
            return
        message = self._proc.errorString()
        step = self._steps[self._index]
        self._release()
        self._append(f"Could not start the program: {message}\n")
        self._failures.append(f"{step.title}: could not be started ({message})")
        self._index += 1
        self._next()

    def _on_finished(self, code: int, status: QProcess.ExitStatus) -> None:
        self._on_output()
        tail = self._decoder.decode(b"", final=True)
        if tail:
            self._append(tail)
        step = self._steps[self._index]
        self._release()
        if self._cancelled:
            self._append("\n[cancelled]\n")
        elif code != 0 or status == QProcess.ExitStatus.CrashExit:
            what = describe_exit(code, self._windows)
            self._append(f"\n[{step.title}: {what}]\n")
            self._failures.append(f"{step.title}: {what}")
        log.info("setup step finished: code %s", code)
        self._index += 1
        self._next()

    def _finish(self) -> None:
        self._active = False
        ok = not self._failures and not self._cancelled
        summary = "cancelled" if self._cancelled else ("; ".join(self._failures) if self._failures else "all steps finished")
        self.finished.emit(ok, summary)


class ToolSetupDialog(QDialog):
    """Shows what is missing, what MiniIDE would run, and installs it on request."""

    toolchainChanged = Signal(object)            # the freshly detected Toolchain after an install attempt

    ORDER = (COMPILER, PYTHON, DEBUGGER)

    def __init__(
        self,
        settings: Optional[BuildSettings] = None,
        parent: Optional[QWidget] = None,
        planner: Callable[[list[str]], InstallPlan] = plan_install,
        detector: Optional[Callable[[], Toolchain]] = None,
        windows: bool = IS_WINDOWS,
    ):
        super().__init__(parent)
        self.setWindowTitle("Set Up Compiler and Python")
        self.setMinimumWidth(640)
        self._settings = settings or BuildSettings()
        self._planner = planner
        self._detector = detector or (lambda: Toolchain.detect(self._settings))
        self._windows = windows
        self.toolchain = self._detector()
        self.plan = InstallPlan()
        self.last_result: Optional[tuple[bool, str]] = None
        self._attempted: list[str] = []          # components the current / last run was asked to install

        self.intro = QLabel(
            "MiniIDE needs a C/C++ compiler (GCC) to build programs. It can install the missing tools for you; "
            "nothing is installed without your click on <b>Install</b>."
        )
        self.intro.setWordWrap(True)
        self.boxes: dict[str, QCheckBox] = {c: QCheckBox() for c in self.ORDER}
        self.status_labels: dict[str, QLabel] = {c: QLabel() for c in self.ORDER}
        for component in self.ORDER:
            self.boxes[component].toggled.connect(self._refresh_plan)

        self.details = QLabel()
        self.details.setWordWrap(True)
        self.details.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.manual_view = QTextEdit()
        self.manual_view.setReadOnly(True)
        self.manual_view.setMaximumHeight(110)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)               # busy indicator
        self.progress.hide()
        self.step_label = QLabel()
        self.step_label.hide()
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMinimumHeight(180)
        font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        font.setStyleHint(QFont.StyleHint.Monospace)
        self.log_view.setFont(font)
        self.log_view.hide()
        self.result_label = QLabel()
        self.result_label.setWordWrap(True)
        self.result_label.hide()

        self.install_button = QPushButton("Install")
        self.install_button.setDefault(True)
        self.copy_button = QPushButton("Copy commands")
        self.cancel_button = QPushButton("Cancel installation")
        self.cancel_button.hide()
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        self.buttons.addButton(self.install_button, QDialogButtonBox.ButtonRole.ActionRole)
        self.buttons.addButton(self.copy_button, QDialogButtonBox.ButtonRole.ActionRole)
        self.buttons.addButton(self.cancel_button, QDialogButtonBox.ButtonRole.ActionRole)
        self.cancel_button.hide()                  # (adding a button to the box shows it again)
        self.buttons.rejected.connect(self.reject)
        self.install_button.clicked.connect(self.install)
        self.copy_button.clicked.connect(self.copy_commands)
        self.cancel_button.clicked.connect(self.cancel)

        layout = QVBoxLayout(self)
        layout.addWidget(self.intro)
        for component in self.ORDER:
            row = QWidget()                        # checkbox with its status line right below it
            row_layout = QVBoxLayout(row)
            row_layout.setContentsMargins(0, 0, 0, 0)
            row_layout.setSpacing(0)
            row_layout.addWidget(self.boxes[component])
            row_layout.addWidget(self.status_labels[component])
            layout.addWidget(row)
        layout.addWidget(self.details)
        layout.addWidget(self.manual_view)
        layout.addWidget(self.step_label)
        layout.addWidget(self.progress)
        layout.addWidget(self.log_view, 1)
        layout.addWidget(self.result_label)
        layout.addWidget(self.buttons)

        self.runner = InstallRunner(self, windows)
        self.runner.log_changed.connect(self._on_log)
        self.runner.step_started.connect(self._on_step)
        self.runner.finished.connect(self._on_finished)

        self._apply_toolchain(initial=True)

    # -- state ----------------------------------------------------------------
    @property
    def running(self) -> bool:
        return self.runner.running

    def selected_components(self) -> list[str]:
        return [c for c in self.ORDER if self.boxes[c].isChecked() and self.boxes[c].isEnabled()]

    def _found_path(self, component: str) -> Optional[str]:
        tc = self.toolchain
        if component == COMPILER:
            return tc.gcc if (tc.gcc and tc.gxx) else None
        return tc.python if component == PYTHON else tc.gdb

    def _apply_toolchain(self, initial: bool = False) -> None:
        for component in self.ORDER:
            path = self._found_path(component)
            box, label = self.boxes[component], self.status_labels[component]
            box.blockSignals(True)
            box.setText(TITLES[component] + ("  (optional)" if component == DEBUGGER else ""))
            box.setEnabled(path is None and not self.running)
            if initial or path is not None:
                box.setChecked(path is None and component != DEBUGGER)    # the optional debugger is opt-in
            box.blockSignals(False)
            if path:
                label.setText(f"      ✓ found: {path}")
                label.setStyleSheet("")
            else:
                label.setText("      ✗ not found")
                label.setStyleSheet(f"color: {message_color('error', self.palette())};")
        self._refresh_plan()

    def _refresh_plan(self) -> None:
        components = self.selected_components()
        self.plan = self._planner(components) if components else InstallPlan()
        lines: list[str] = []
        if not components:
            lines.append("Everything MiniIDE needs was found." if not self._missing_required() else "Tick what you want to install.")
        if self.plan.blocker:
            lines.append(f'<span style="color:#e5484d">{self._escape(self.plan.blocker)}</span>')
        if self.plan.can_install:
            lines.append("MiniIDE will run:")
            lines += [f"&nbsp;&nbsp;<code>{self._escape(s.display(self._windows))}</code>" for s in self.plan.steps]
        lines += [self._escape(n) for n in self.plan.notes]
        self.details.setText("<br>".join(lines))
        self.manual_view.setVisible(bool(self.plan.manual))
        self.manual_view.setPlainText(
            "Or do it by hand:\n" + "\n".join(f"  {m}" for m in self.plan.manual) if self.plan.manual else "")
        self.install_button.setEnabled(self.plan.can_install and not self.running)
        self.copy_button.setEnabled(bool(self.plan.manual or self.plan.steps))

    def _missing_required(self) -> list[str]:
        return [c for c in (COMPILER, PYTHON) if self._found_path(c) is None]

    @staticmethod
    def _escape(text: str) -> str:
        return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    # -- actions ----------------------------------------------------------------
    def copy_commands(self) -> None:
        text = "\n".join(self.plan.manual) if self.plan.manual else "\n".join(s.display(self._windows) for s in self.plan.steps)
        QApplication.clipboard().setText(text)

    def install(self) -> None:
        if not self.plan.can_install or self.running:
            return
        self.result_label.hide()
        self.log_view.clear()
        self.log_view.show()
        self.progress.show()
        self.step_label.show()
        self.cancel_button.show()
        self.install_button.setEnabled(False)
        for box in self.boxes.values():
            box.setEnabled(False)
        log.info("starting tool setup: %s", [s.title for s in self.plan.steps])
        self._attempted = [s.component for s in self.plan.steps]
        self.runner.start(self.plan.steps)

    def cancel(self) -> None:
        self.runner.cancel()

    def reject(self) -> None:
        if self.running:                           # closing the window stops the installation
            self.runner.cancel()
        super().reject()

    # -- runner callbacks ----------------------------------------------------------
    def _on_log(self, text: str) -> None:
        self.log_view.setPlainText(text)
        bar = self.log_view.verticalScrollBar()
        bar.setValue(bar.maximum())

    def _on_step(self, index: int, total: int, title: str) -> None:
        self.step_label.setText(f"Step {index} of {total}: {title}")

    def _on_finished(self, ok: bool, summary: str) -> None:
        self.progress.hide()
        self.cancel_button.hide()
        self.step_label.hide()
        self.last_result = (ok, summary)
        self.toolchain = self._detector()                      # success is decided by finding the tools, not exit codes
        self._apply_toolchain()
        still_missing = [c for c in self._attempted if self._found_path(c) is None]
        if not still_missing and not self._missing_required():
            text = "✓ Done - the tools were found. You can close this window and build."
            self.result_label.setStyleSheet(f"color: {message_color('ok', self.palette())};")
        elif summary == "cancelled":
            text = "Installation cancelled."
            self.result_label.setStyleSheet("")
        else:
            text = ("Not everything could be found yet (" + summary + "). If the installer finished, close and "
                    "restart MiniIDE so Windows can refresh its program list; otherwise see the log above.")
            self.result_label.setStyleSheet(f"color: {message_color('error', self.palette())};")
        self.result_label.setText(text)
        self.result_label.show()
        self.toolchainChanged.emit(self.toolchain)
