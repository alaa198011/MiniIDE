"""Preferences dialog and the find / replace bar."""
from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QEventLoop, QObject, QRunnable, Qt, QThread, QThreadPool, Signal, Slot
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel,
    QLineEdit, QMessageBox, QPushButton, QToolButton, QVBoxLayout, QWidget,
)

from .project import ProjectError, check_project_name
from .theme import message_color
from .toolchain import BuildSettings, Toolchain, tool_version_cached


class _ProbeSignals(QObject):
    """Carries results from worker threads to the GUI thread.

    One instance lives for the whole process, so a worker that finishes after its dialog was closed
    never emits on a deleted object."""

    finished = Signal(int, str, object)       # generation, tool key, version string or None


_signals: Optional[_ProbeSignals] = None


def probe_signals() -> _ProbeSignals:
    global _signals
    if _signals is None:                       # first use happens on the GUI thread (dialog construction)
        _signals = _ProbeSignals()
    return _signals


class _ProbeJob(QRunnable):
    def __init__(self, generation: int, key: str, path: str, signals: _ProbeSignals):
        super().__init__()
        self._generation, self._key, self._path, self._signals = generation, key, path, signals

    def run(self) -> None:
        try:
            version = tool_version_cached(self._path)
        except Exception:                      # never let a worker thread die noisily
            version = None
        self._signals.finished.emit(self._generation, self._key, version)


class PathField(QWidget):
    """Line edit + Browse button + a status line saying what the setting resolves to."""

    changed = Signal()

    def __init__(self, value: str, parent=None):
        super().__init__(parent)
        self.edit = QLineEdit(value)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        browse = QPushButton("Browse...")
        browse.clicked.connect(self._browse)
        self.edit.editingFinished.connect(self.changed.emit)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.edit, 1)
        row.addWidget(browse)
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 4)
        col.setSpacing(1)
        col.addLayout(row)
        col.addWidget(self.status)

    def _browse(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Select executable", self.edit.text())
        if path:
            self.edit.setText(path)
            self.changed.emit()

    def text(self) -> str:
        return self.edit.text().strip()

    def show_checking(self, path: str) -> None:
        self.status.setText(f"\u2026 checking {path}")
        self.status.setStyleSheet("")

    def show_status(self, found: Optional[str], version: Optional[str], auto_hint: str) -> None:
        """Describe the outcome: found + runs, found but broken, or not found."""
        if found and version:
            self.status.setText(f"\u2713 {version}   [{found}]")
            self.status.setStyleSheet("")
            self.edit.setPlaceholderText(f"auto-detect  (found: {found})")
        elif found:
            self.status.setText(f"\u2717 found but could not be run: {found}")
            self.status.setStyleSheet(f"color: {message_color('error', self.palette())};")
        else:
            why = "file not found or not executable" if self.text() else auto_hint
            self.status.setText(f"\u2717 not found - {why}")
            self.status.setStyleSheet(f"color: {message_color('error', self.palette())};")
            self.edit.setPlaceholderText("auto-detect  (not found)")

    @property
    def has_problem(self) -> bool:
        return self.status.text().startswith("\u2717")


class PreferencesDialog(QDialog):
    TOOLS = (
        ("gcc", "C compiler (gcc):", "gcc_path"),
        ("gxx", "C++ compiler (g++):", "gxx_path"),
        ("gdb", "Debugger (gdb):", "gdb_path"),
        ("python", "Python interpreter:", "python_path"),
    )

    def __init__(self, settings: BuildSettings, toolchain: Optional[Toolchain] = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Preferences")
        self.setMinimumWidth(680)
        self._orig = settings

        self.fields = {key: PathField(getattr(settings, attr)) for key, _label, attr in self.TOOLS}
        self.gcc, self.gxx, self.gdb, self.python = (self.fields[k] for k in ("gcc", "gxx", "gdb", "python"))
        self.c_flags = QLineEdit(settings.c_flags)
        self.cpp_flags = QLineEdit(settings.cpp_flags)
        self.link_flags = QLineEdit(settings.link_flags)
        self.all_in_folder = QCheckBox("Compile all .c / .cpp files in the file's folder into one program")
        self.all_in_folder.setChecked(settings.compile_all_in_folder)

        form = QFormLayout()
        form.addRow(QLabel("<b>Tools</b> (leave empty to auto-detect from PATH)"))
        for key, label, _attr in self.TOOLS:
            form.addRow(label, self.fields[key])
        form.addRow(QLabel("<b>Build</b> (for single files; a project uses the settings in its .miniide file)"))
        form.addRow("C flags:", self.c_flags)
        form.addRow("C++ flags:", self.cpp_flags)
        form.addRow("Linker flags:", self.link_flags)
        form.addRow("", self.all_in_folder)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(buttons)

        self._generation = 0
        self._pending: set[str] = set()
        self._paths: dict[str, str] = {}
        self._hints = {
            "gcc": "not on PATH (see the README for installation)",
            "gxx": "not on PATH (see the README for installation)",
            "gdb": "not on PATH (only needed for Debug)",
            "python": "no interpreter found",
        }
        probe_signals().finished.connect(self._on_probe_result)
        for field in self.fields.values():
            field.changed.connect(self.refresh_status)
        self.refresh_status()

    @property
    def probing(self) -> bool:
        """True while ``--version`` checks are still running in the background."""
        return bool(self._pending)

    def refresh_status(self) -> None:
        """Re-detect the tools using the values currently typed in.

        Finding the files is instant; asking each tool for its version can be slow (or hang), so that
        part runs on the thread pool and fills the labels in as the answers arrive."""
        self._generation += 1
        self._pending.clear()
        tc = Toolchain.detect(self.result_settings())
        for key, _label, _attr in self.TOOLS:
            path = getattr(tc, key)
            if not path:
                self.fields[key].show_status(None, None, self._hints[key])
                continue
            self._paths[key] = path
            self._pending.add(key)
            self.fields[key].show_checking(path)
            QThreadPool.globalInstance().start(_ProbeJob(self._generation, key, path, probe_signals()))

    @Slot(int, str, object)
    def _on_probe_result(self, generation: int, key: str, version) -> None:
        if generation != self._generation or key not in self._pending:
            return                                          # answer to an older question: ignore
        self._pending.discard(key)
        self.fields[key].show_status(self._paths[key], version, self._hints[key])

    def wait_for_probes(self, timeout_ms: int = 15000) -> bool:
        """Process events until all checks are done (used before judging the settings)."""
        waited = 0
        while self._pending and waited < timeout_ms:
            QApplication.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 20)
            QThread.msleep(10)
            waited += 10
        return not self._pending

    def done(self, result: int) -> None:
        self._generation += 1                               # results arriving later are ignored
        self._pending.clear()
        super().done(result)

    def problems(self) -> list[str]:
        """Explicitly configured tools that cannot be used (empty fields are auto-detect and fine)."""
        return [
            f"{label.rstrip(':')}: {field.text()}"
            for key, label, _attr in self.TOOLS
            if (field := self.fields[key]).text() and field.has_problem
        ]

    def accept(self) -> None:
        self.refresh_status()
        self.wait_for_probes()
        bad = self.problems()
        if bad:
            answer = QMessageBox.question(
                self, "Tools not usable",
                "These settings point to programs that were not found or cannot run:\n\n  "
                + "\n  ".join(bad) + "\n\nSave anyway?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        super().accept()

    def result_settings(self) -> BuildSettings:
        return dataclasses.replace(
            self._orig,
            gcc_path=self.gcc.text(), gxx_path=self.gxx.text(), gdb_path=self.gdb.text(),
            python_path=self.python.text(),
            c_flags=self.c_flags.text().strip(), cpp_flags=self.cpp_flags.text().strip(),
            link_flags=self.link_flags.text().strip(),
            compile_all_in_folder=self.all_in_folder.isChecked(),
        )


class NewProjectDialog(QDialog):
    """Asks for a project name, a parent folder and the language; the caller creates the project."""

    LANGUAGES = (("C++", "c++"), ("C", "c"))

    def __init__(self, default_parent: str = "", parent=None):
        super().__init__(parent)
        self.setWindowTitle("New Project")
        self.setMinimumWidth(520)
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("MyProject")
        self.location_edit = QLineEdit(default_parent)
        browse = QPushButton("Browse...")
        browse.clicked.connect(self._browse)
        self.language = QComboBox()
        for label, value in self.LANGUAGES:
            self.language.addItem(label, value)
        self.error_label = QLabel()
        self.error_label.setStyleSheet(f"color: {message_color('error', self.palette())};")
        self.error_label.setWordWrap(True)
        self.preview = QLabel()
        self.preview.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        location_row = QHBoxLayout()
        location_row.setContentsMargins(0, 0, 0, 0)
        location_row.addWidget(self.location_edit, 1)
        location_row.addWidget(browse)
        form = QFormLayout()
        form.addRow("Name:", self.name_edit)
        form.addRow("Create in:", location_row)
        form.addRow("Language:", self.language)
        form.addRow("", self.preview)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.error_label)
        layout.addWidget(buttons)
        self.name_edit.textChanged.connect(self._update_preview)
        self.location_edit.textChanged.connect(self._update_preview)
        self._update_preview()

    def _browse(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Create the project in", self.location_edit.text())
        if folder:
            self.location_edit.setText(folder)

    def _update_preview(self) -> None:
        self.error_label.setText("")
        name, where = self.name_edit.text().strip(), self.location_edit.text().strip()
        self.preview.setText(f"The project will be created in:  {Path(where) / name}" if name and where else "")

    def values(self) -> tuple[Path, str, str]:
        return Path(self.location_edit.text().strip()), self.name_edit.text().strip(), self.language.currentData()

    def accept(self) -> None:
        folder, name, _lang = self.values()
        try:
            check_project_name(name)
            if not str(folder) or not folder.is_dir():
                raise ProjectError("Please choose an existing folder to create the project in.")
            if (folder / name).exists() and any((folder / name).iterdir()):
                raise ProjectError(f"The folder '{folder / name}' already exists and is not empty.")
        except ProjectError as e:
            self.error_label.setText(str(e))
            return
        super().accept()


class FindBar(QWidget):
    """Find / replace strip shown below the editor tabs."""

    findRequested = Signal(str, bool, bool, bool)  # text, forward, case_sensitive, incremental
    replaceRequested = Signal(str, str, bool)    # find, replacement, case_sensitive
    replaceAllRequested = Signal(str, str, bool)
    closed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.find_edit = QLineEdit()
        self.find_edit.setPlaceholderText("Find")
        self.replace_edit = QLineEdit()
        self.replace_edit.setPlaceholderText("Replace with")
        self.case = QCheckBox("Aa")
        self.case.setToolTip("Match case")
        prev_b, next_b = QPushButton("Prev"), QPushButton("Next")
        self.replace_b, self.replace_all_b = QPushButton("Replace"), QPushButton("Replace all")
        close = QToolButton()
        close.setText("x")
        close.setAutoRaise(True)

        row = QHBoxLayout(self)
        row.setContentsMargins(4, 2, 4, 2)
        for w in (self.find_edit, prev_b, next_b, self.replace_edit, self.replace_b, self.replace_all_b, self.case, close):
            row.addWidget(w)

        self.find_edit.returnPressed.connect(lambda: self._find(True))
        self.find_edit.textChanged.connect(lambda _t: self._find(True, incremental=True))
        next_b.clicked.connect(lambda: self._find(True))
        prev_b.clicked.connect(lambda: self._find(False))
        self.replace_b.clicked.connect(
            lambda: self.replaceRequested.emit(self.find_edit.text(), self.replace_edit.text(), self.case.isChecked()))
        self.replace_all_b.clicked.connect(
            lambda: self.replaceAllRequested.emit(self.find_edit.text(), self.replace_edit.text(), self.case.isChecked()))
        close.clicked.connect(self.close_bar)
        self.hide()

    def _find(self, forward: bool, incremental: bool = False) -> None:
        self.findRequested.emit(self.find_edit.text(), forward, self.case.isChecked(), incremental)

    def open_bar(self, prefill: str = "", replace: bool = False) -> None:
        self.show()
        if prefill and " " not in prefill and "\n" not in prefill:
            self.find_edit.setText(prefill)
        (self.replace_edit if replace else self.find_edit).setFocus()
        self.find_edit.selectAll()

    def close_bar(self) -> None:
        self.hide()
        self.closed.emit()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.close_bar()
        else:
            super().keyPressEvent(event)
