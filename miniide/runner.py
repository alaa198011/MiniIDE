"""Runs compiler and program processes without blocking the GUI."""
from __future__ import annotations

import codecs
import logging
import os
import shlex
import subprocess
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, Signal

from .diagnostics import parse_output, summarize
from .exitcodes import describe_exit
from .toolchain import COMPILE_ENV, IS_WINDOWS, BuildPlan, BuildStep, unbuffered

log = logging.getLogger("miniide.runner")

MAX_LOG_CHARS = 400_000  # keep memory bounded for chatty programs


def format_command(cmd: list[str], windows: bool = IS_WINDOWS) -> str:
    return subprocess.list2cmdline(cmd) if windows else shlex.join(cmd)


class BuildController(QObject):
    """Compile and/or run a :class:`BuildPlan` in the background.

    Signals
    -------
    output(text, kind)       text for the console; kind is "out", "status" or "error"
    diagnostics_ready(list, phase)  parsed diagnostics; phase is "build" or "run"
    build_finished(bool)     True when the compiler exited cleanly
    run_finished(int)        exit code of the program (-1 if it could not start)
    busy_changed(bool)
    """

    output = Signal(str, str)
    diagnostics_ready = Signal(list, str)
    build_finished = Signal(bool)
    run_finished = Signal(int)
    busy_changed = Signal(bool)

    def __init__(self, parent: Optional[QObject] = None, windows: bool = IS_WINDOWS):
        super().__init__(parent)
        self._windows = windows
        self._proc: Optional[QProcess] = None
        self._plan: Optional[BuildPlan] = None
        self._phase = ""
        self._run_after = False
        self._stopped = False
        self._busy = False
        self._log: list[str] = []
        self._log_size = 0
        self._steps: list[BuildStep] = []        # build steps still to do / done in this build
        self._step_index = 0
        self._failed_steps = 0
        self._build_output: list[str] = []       # captured output of all steps (for diagnostics)
        self._decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")

    # -- public API ----------------------------------------------------------
    @property
    def busy(self) -> bool:
        return self._busy

    @property
    def plan(self) -> Optional[BuildPlan]:
        return self._plan

    def build(self, plan: BuildPlan, run_after: bool = False, force: bool = True) -> None:
        """Run the build steps of ``plan``; with ``force=False`` only the out-of-date ones.

        Compile steps that fail do not stop the remaining compile steps (so all errors are listed),
        but the link step is skipped."""
        if self._busy:
            return
        self._plan = plan
        self._run_after = run_after
        self._stopped = False
        self._steps = plan.pending_steps(force)
        self._step_index = 0
        self._failed_steps = 0
        self._build_output = []
        if not self._steps:
            if plan.build_steps():                # a compiled program that is already up to date
                self.output.emit("Everything is up to date.\n", "status")
            self.build_finished.emit(True)
            if run_after:
                self._start_run(plan)
            return
        self._run_step()

    def _run_step(self) -> None:
        plan = self._plan
        assert plan is not None
        step = self._steps[self._step_index]
        if step.output is not None:
            try:
                step.output.parent.mkdir(parents=True, exist_ok=True)
            except OSError as e:
                self.output.emit(f"Cannot create output folder: {e}\n", "error")
                self._set_busy(False)
                self.build_finished.emit(False)
                return
        if plan.show_commands:
            self.output.emit(f"$ {format_command(step.cmd, self._windows)}\n", "status")
        else:
            self.output.emit(f"[{self._step_index + 1}/{len(self._steps)}] {step.description}\n", "status")
        self._start(step.cmd, "build", COMPILE_ENV, [], plan.cwd)

    def run(self, plan: BuildPlan) -> None:
        if self._busy:
            return
        self._plan = plan
        self._stopped = False
        self._start_run(plan)

    def _start_run(self, plan: BuildPlan) -> None:
        if plan.output is not None and not plan.output.exists():
            self.output.emit("Executable not found - build first.\n", "error")
            self._set_busy(False)
            self.run_finished.emit(-1)
            return
        self.output.emit(f"$ {format_command(plan.run_cmd, self._windows)}\n", "status")
        cmd = unbuffered(plan.run_cmd, self._windows) if plan.output is not None else plan.run_cmd
        self._start(cmd, "run", plan.run_env, plan.path_prepend, plan.run_directory)

    def send_input(self, text: str) -> bool:
        if self._proc is None or self._phase != "run":
            return False
        self._proc.write((text + "\n").encode("utf-8"))
        self.output.emit(text + "\n", "input")
        return True

    def close_stdin(self) -> None:
        if self._proc is not None and self._phase == "run":
            self._proc.closeWriteChannel()
            self.output.emit("[stdin closed]\n", "status")

    def stop(self) -> None:
        if self._proc is not None:
            self._stopped = True
            self._proc.kill()

    # -- process plumbing ----------------------------------------------------
    def _set_busy(self, busy: bool) -> None:
        if busy != self._busy:
            self._busy = busy
            self.busy_changed.emit(busy)

    def _start(self, cmd: list[str], phase: str, env_extra: dict[str, str], path_prepend: list[str],
               cwd: Path) -> None:
        assert self._plan is not None
        proc = QProcess(self)
        proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        proc.setWorkingDirectory(str(cwd))
        env = QProcessEnvironment.systemEnvironment()
        for key, value in env_extra.items():
            env.insert(key, value)
        if path_prepend:
            env.insert("PATH", os.pathsep.join([*path_prepend, env.value("PATH", "")]))
        proc.setProcessEnvironment(env)
        proc.readyReadStandardOutput.connect(self._on_ready_read)
        proc.finished.connect(self._on_finished)
        proc.errorOccurred.connect(self._on_error)
        self._decoder.reset()
        self._log, self._log_size = [], 0
        log.info("%s: %s (cwd=%s)", phase, format_command(cmd, self._windows), cwd)
        self._proc, self._phase = proc, phase
        self._set_busy(True)
        proc.start(cmd[0], cmd[1:])

    def _drain(self) -> None:
        if self._proc is None:
            return
        data = bytes(self._proc.readAllStandardOutput().data())
        if not data:
            return
        text = self._decoder.decode(data).replace("\r\n", "\n")
        if self._log_size < MAX_LOG_CHARS:
            self._log.append(text)
            self._log_size += len(text)
        self.output.emit(text, "out")

    def _on_ready_read(self) -> None:
        self._drain()

    def _release(self) -> None:
        if self._proc is not None:
            self._proc.deleteLater()
        self._proc = None

    def _on_error(self, error: QProcess.ProcessError) -> None:
        if error != QProcess.ProcessError.FailedToStart or self._proc is None:
            return
        msg = self._proc.errorString()
        phase = self._phase
        log.error("%s failed to start: %s", phase, msg)
        self._release()
        self.output.emit(f"Failed to start process: {msg}\n", "error")
        self._set_busy(False)
        if phase == "build":
            self.build_finished.emit(False)
        else:
            self.run_finished.emit(-1)

    def _on_build_step_finished(self, plan: BuildPlan, captured: str, exit_code: int, crashed: bool) -> None:
        self._build_output.append(captured)
        step = self._steps[self._step_index]
        if exit_code == 0 and not crashed and not self._stopped:
            try:
                plan.record_step(step)
            except OSError as e:                     # not fatal: that step simply runs again next time
                self.output.emit(f"(could not write build record: {e})\n", "status")
        else:
            self._failed_steps += 1

        if not self._stopped:
            self._step_index += 1
            while self._step_index < len(self._steps):
                nxt = self._steps[self._step_index]
                if nxt.kind == "link" and self._failed_steps:
                    break                            # cannot link with a failed compile; still report all errors
                self._run_step()
                return

        diags = parse_output("".join(self._build_output), plan.language, str(plan.cwd))
        errors, warnings = summarize(diags)
        ok = self._failed_steps == 0 and not self._stopped
        self.diagnostics_ready.emit(diags, "build")
        plural_w = "s" if warnings != 1 else ""
        if self._stopped:
            self.output.emit("\n[Build stopped]\n", "status")
        elif ok:
            self.output.emit(f"\nBuild succeeded ({warnings} warning{plural_w}).\n", "status")
        else:
            self.output.emit(f"\nBuild failed ({errors} error{'s' if errors != 1 else ''}, {warnings} warning{plural_w}).\n", "error")
        if ok:
            try:
                plan.record_build()
            except OSError as e:                     # not fatal: the next Run will simply rebuild
                self.output.emit(f"(could not write build record: {e})\n", "status")
        chain = ok and self._run_after
        if not chain:
            self._set_busy(False)
        self.build_finished.emit(ok)
        if chain:                                    # stay "busy" across the build -> run hand-over
            self._start_run(plan)

    def _on_finished(self, exit_code: int, status: QProcess.ExitStatus) -> None:
        self._drain()
        tail = self._decoder.decode(b"", final=True)
        if tail:
            self.output.emit(tail, "out")
        plan = self._plan
        assert plan is not None
        phase = self._phase
        captured = "".join(self._log)
        crashed = status == QProcess.ExitStatus.CrashExit
        log.info("%s finished: exit code %s%s", phase, exit_code, " (crashed)" if crashed else "")
        self._release()

        if phase == "build":
            self._on_build_step_finished(plan, captured, exit_code, crashed)
            return

        diags = parse_output(captured, plan.language, str(plan.run_directory))
        # run phase
        if diags:
            self.diagnostics_ready.emit(diags, "run")
        hint = describe_exit(exit_code, crashed, self._windows)
        if self._stopped:
            self.output.emit("\n[Stopped]\n", "status")
        elif crashed:
            self.output.emit(f"\n[Process crashed: {hint or f'code {exit_code}'}]\n", "error")
        else:
            suffix = f" - {hint}" if hint else ""
            self.output.emit(f"\n[Process exited with code {exit_code}]{suffix}\n", "status" if exit_code == 0 else "error")
        self._set_busy(False)
        self.run_finished.emit(-1 if crashed else exit_code)
