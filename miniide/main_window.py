"""The IDE main window."""
from __future__ import annotations

import dataclasses
import logging
import os
from pathlib import Path
from typing import Callable, Optional

from PySide6.QtCore import QSettings, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QActionGroup, QDesktopServices, QGuiApplication, QKeySequence, QPalette
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QDockWidget, QFileDialog, QFileSystemModel, QInputDialog, QLabel, QMainWindow,
    QMenu, QMessageBox, QStyle, QTabWidget, QToolBar, QToolButton, QTreeView, QVBoxLayout, QWidget,
)

from . import __version__
from .dialogs import FindBar, NewProjectDialog, PreferencesDialog
from .diagnostics import resolve_path
from .editor import CodeEditor, file_stamp
from .log import LOG_FILE_NAME, diagnostic_info, log_dir
from .panels import ConsolePanel, ProblemsPanel
from .project import PROJECT_SUFFIX, Project, ProjectError, create_project, find_project_file
from .projectbuild import make_project_plan
from .runner import BuildController
from .setup_dialog import ToolSetupDialog
from .setup_tools import COMPILER, PYTHON, required_missing
from .appearance_dialog import TAB_COLORS, TAB_FONTS, AppearanceDialog
from .fonts import DEFAULT_FONT_SIZE
from .settings import Appearance, load_appearance, load_build_settings, save_appearance, save_build_settings
from .terminal import launch_in_terminal
from .theme import (
    CUSTOM, SYSTEM, THEMES, AppTheming, Theme, app_icon, theme_by_name, theme_from_json, theme_to_json, tinted_icon,
    toggle_icon, toggle_partner,
)
from .toolchain import (
    BuildPlan, Language, Toolchain, ToolchainError, clean_single_file, language_for, make_plan, missing_tool_message,
    tool_version_cached,
)

TEMPLATES = {
    "c": ("untitled.c", '#include <stdio.h>\n\nint main(void) {\n    printf("Hello, World!\\n");\n    return 0;\n}\n'),
    "cpp": ("untitled.cpp", '#include <iostream>\n\nint main() {\n    std::cout << "Hello, World!" << std::endl;\n    return 0;\n}\n'),
    "py": ("untitled.py", 'def main():\n    print("Hello, World!")\n\n\nif __name__ == "__main__":\n    main()\n'),
}
FILE_FILTER = (
    "Source files (*.c *.cpp *.cc *.cxx *.h *.hpp *.hh *.py *.miniide);;"
    "C / C++ (*.c *.cpp *.cc *.cxx *.h *.hpp *.hh);;Python (*.py);;All files (*)"
)
_SEVERITY_RANK = {"error": 3, "warning": 2}
log = logging.getLogger("miniide.window")


def _norm(path: os.PathLike | str) -> str:
    return os.path.normcase(os.path.abspath(str(path)))


def _is_inside(path: os.PathLike | str, folder: os.PathLike | str) -> bool:
    p, f = _norm(path), _norm(folder)
    return p == f or p.startswith(f.rstrip(os.sep) + os.sep)


class MainWindow(QMainWindow):
    def __init__(self, qsettings: Optional[QSettings] = None, folder: Optional[Path] = None, restore: bool = True,
                 offer_setup: bool = False):
        super().__init__()
        self.offer_setup_enabled = offer_setup       # ask to install a missing compiler (the real app turns this on)
        self.qs = qsettings or QSettings()
        self.build_settings = load_build_settings(self.qs)
        self.toolchain = Toolchain.detect(self.build_settings)
        self.theming = AppTheming()
        self.custom_theme: Optional[Theme] = theme_from_json(self.qs.value("ui/custom_theme", ""))
        choice = str(self.qs.value("ui/theme", SYSTEM))
        self.theme_choice = choice if self._valid_choice(choice) else SYSTEM   # "system", "custom" or a theme name
        self.theme = self._resolve_theme(self.theme_choice)
        self.appearance = load_appearance(self.qs)
        self.auto_complete = self.qs.value("editor/auto_complete", True, type=bool)
        self.folder = Path.home()
        self._pending: Optional[str] = None          # "terminal" | "debug" after a build
        self._pending_plan: Optional[BuildPlan] = None
        self._markers: dict[str, dict[int, str]] = {}
        self._asking_reload = False                  # a "file changed on disk" dialog is open
        self.project: Optional[Project] = None       # the open project (None = single-file mode)
        self.config_name = ""                        # its selected configuration, e.g. "Debug"
        self._project_stamp: Optional[tuple[int, int]] = None   # state of the .miniide file when loaded

        self.controller = BuildController(self)
        self._build_ui()
        self._build_actions()
        self._build_menus_and_toolbar()
        self._refresh_theme_widgets(announce=False)
        self.console.set_console_font(self.appearance.font_family, self.appearance.console_size)
        hints = QGuiApplication.styleHints()
        if hasattr(hints, "colorSchemeChanged"):                  # Qt >= 6.5: follow the OS when "System" is chosen
            hints.colorSchemeChanged.connect(self._on_system_scheme_changed)
        self._connect_controller()
        self._start_disk_watch()
        saved_project = str(self.qs.value("project", "")) if restore and folder is None else ""
        if saved_project and Path(saved_project).is_file():
            try:
                self._load_project(Path(saved_project), str(self.qs.value("project_config", "")))
            except ProjectError as e:
                log.warning("could not restore the last project: %s", e)
                saved_project = ""
        if not saved_project:
            if folder is not None:
                self.open_folder(folder)
            else:                                          # restoring: a project the user closed stays closed
                self.open_folder(Path(self.qs.value("folder", str(Path.home()))), detect_project=False)

        if restore:
            geometry = self.qs.value("geometry")
            if geometry is not None:
                self.restoreGeometry(geometry)
            state = self.qs.value("windowState")
            if state is not None:
                self.restoreState(state)
            if folder is None:
                files = self.qs.value("files", [], type=list)
                for f in [files] if isinstance(files, str) else files:
                    if Path(f).is_file():
                        self.open_file(Path(f))
        else:
            self.resize(1200, 800)
        self._update_status()

    # ======================================================================
    # UI construction
    # ======================================================================
    def _build_ui(self) -> None:
        self.setWindowTitle("MiniIDE")
        self.setWindowIcon(app_icon())
        self.resize(1200, 800)

        self.tabs = QTabWidget()
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(True)
        self.tabs.setDocumentMode(True)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        self.tabs.currentChanged.connect(lambda _i: self._update_status())

        self.find_bar = FindBar()
        self.find_bar.findRequested.connect(self._on_find)
        self.find_bar.replaceRequested.connect(self._on_replace)
        self.find_bar.replaceAllRequested.connect(self._on_replace_all)
        self.find_bar.closed.connect(lambda: (self.current_editor() or self).setFocus())

        central = QWidget()
        lay = QVBoxLayout(central)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.tabs, 1)
        lay.addWidget(self.find_bar)
        self.setCentralWidget(central)

        # File explorer
        self.fs_model = QFileSystemModel(self)
        self.fs_view = QTreeView()
        self.fs_view.setModel(self.fs_model)
        for col in (1, 2, 3):
            self.fs_view.hideColumn(col)
        self.fs_view.setHeaderHidden(True)
        self.fs_view.doubleClicked.connect(self._on_tree_activated)
        self.explorer_dock = QDockWidget("Files", self)
        self.explorer_dock.setObjectName("explorerDock")
        self.explorer_dock.setWidget(self.fs_view)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self.explorer_dock)

        # Output (console + problems)
        self.console = ConsolePanel()
        self.problems = ProblemsPanel()
        self.problems.navigate.connect(self.goto_location)
        self.output_tabs = QTabWidget()
        self.output_tabs.addTab(self.console, "Console")
        self.output_tabs.addTab(self.problems, "Problems")
        self.output_dock = QDockWidget("Output", self)
        self.output_dock.setObjectName("outputDock")
        self.output_dock.setWidget(self.output_tabs)
        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, self.output_dock)

        self.project_label = QLabel()
        self.lang_label = QLabel()
        self.pos_label = QLabel()
        self.statusBar().addPermanentWidget(self.project_label)
        self.statusBar().addPermanentWidget(self.lang_label)
        self.statusBar().addPermanentWidget(self.pos_label)

    def _action(self, text: str, slot: Callable[[], None], shortcut=None,
                icon: Optional[QStyle.StandardPixmap] = None, tip: str = "") -> QAction:
        action = QAction(text, self)
        if shortcut is not None:
            action.setShortcut(QKeySequence(shortcut))
        if icon is not None:
            action.setIcon(self.style().standardIcon(icon))
        if tip:
            action.setStatusTip(tip)
        action.triggered.connect(lambda _checked=False, s=slot: s())
        return action

    def _build_actions(self) -> None:
        SP = QStyle.StandardPixmap
        a = self._action
        self.act_new = a("&New File", lambda: self.new_file(None), QKeySequence.StandardKey.New, SP.SP_FileIcon)
        self.act_new_c = a("New &C Program", lambda: self.new_file("c"))
        self.act_new_cpp = a("New C&++ Program", lambda: self.new_file("cpp"))
        self.act_new_py = a("New &Python Script", lambda: self.new_file("py"))
        self.act_open = a("&Open File...", self.open_file_dialog, QKeySequence.StandardKey.Open, SP.SP_DialogOpenButton)
        self.act_open_folder = a("Open &Folder...", self.open_folder_dialog, "Ctrl+Shift+O")
        self.act_save = a("&Save", lambda: self.save(self.current_editor()), QKeySequence.StandardKey.Save, SP.SP_DialogSaveButton)
        self.act_save_as = a("Save &As...", lambda: self.save_as(self.current_editor()), "Ctrl+Shift+S")
        self.act_save_all = a("Save A&ll", self.save_all)
        self.act_close_tab = a("&Close Tab", lambda: self.close_tab(self.tabs.currentIndex()), "Ctrl+W")
        self.act_quit = a("&Quit", self.close, "Ctrl+Q")

        self.act_undo = a("&Undo", lambda: self._ed("undo"), QKeySequence.StandardKey.Undo)
        self.act_redo = a("&Redo", lambda: self._ed("redo"), QKeySequence.StandardKey.Redo)
        self.act_cut = a("Cu&t", lambda: self._ed("cut"), QKeySequence.StandardKey.Cut)
        self.act_copy = a("&Copy", lambda: self._ed("copy"), QKeySequence.StandardKey.Copy)
        self.act_paste = a("&Paste", lambda: self._ed("paste"), QKeySequence.StandardKey.Paste)
        self.act_select_all = a("Select &All", lambda: self._ed("selectAll"), QKeySequence.StandardKey.SelectAll)
        self.act_find = a("&Find...", lambda: self.show_find(False), QKeySequence.StandardKey.Find)
        self.act_replace = a("&Replace...", lambda: self.show_find(True), "Ctrl+H")
        self.act_find_next = a("Find &Next", lambda: self._find_again(True), "F3")
        self.act_find_prev = a("Find Pre&vious", lambda: self._find_again(False), "Shift+F3")
        self.act_goto = a("&Go to Line...", self.goto_line_dialog, "Ctrl+G")
        self.act_comment = a("Toggle &Comment", lambda: self._ed("toggle_comment"), "Ctrl+/")
        self.act_complete = a("Complete &Now", self.complete_now, "Ctrl+Space",
                              tip="Show suggestions for the word at the cursor (keywords, functions, snippets, words of this file)")
        self.act_toggle_theme = a("Toggle &Light / Dark Theme", self.toggle_theme, "Ctrl+Shift+T",
                                  tip="Switch between a light and a dark theme (more themes: View > Theme)")
        self.theme_group = QActionGroup(self)
        self.theme_group.setExclusive(True)
        self.theme_actions: dict[str, QAction] = {}
        for key, title in [(SYSTEM, "System (follow the OS)")] + [(t.name, t.title) for t in THEMES] + [(CUSTOM, "Custom")]:
            act = QAction(title, self, checkable=True)
            act.setData(key)
            act.setChecked(key == self.theme_choice)
            act.setStatusTip("Colour theme: " + title)
            act.triggered.connect(lambda _checked=False, k=key: self._on_theme_action(k))
            self.theme_group.addAction(act)
            self.theme_actions[key] = act
        self.act_edit_custom = a("&Edit Custom Theme...", lambda: self.open_appearance(TAB_COLORS, CUSTOM),
                                 tip="Choose your own editor, syntax and window colours")
        self.act_appearance = a("&Appearance...", self.open_appearance,
                                tip="Fonts, font sizes, themes and your own colours, with a live preview")
        self.act_auto_complete = QAction("Auto-Co&mplete While Typing", self)
        self.act_auto_complete.setCheckable(True)
        self.act_auto_complete.setChecked(self.auto_complete)
        self.act_auto_complete.setStatusTip("Open the suggestion list by itself while you type; Ctrl+Space always works")
        self.act_auto_complete.toggled.connect(self.set_auto_complete)

        self.act_build = a("&Build", self.build, "Ctrl+F9", SP.SP_FileDialogDetailedView, "Compile the current file")
        self.act_run = a("&Run", self.run, "Ctrl+F10", SP.SP_MediaPlay, "Run (builds first if out of date)")
        self.act_build_run = a("Build && Ru&n", self.build_and_run, "F9", SP.SP_MediaSeekForward)
        self.act_run_term = a("Run in &Terminal", self.run_in_terminal, "F10", SP.SP_ComputerIcon,
                              "Run in an external terminal window (best for interactive programs)")
        self.act_debug = a("&Debug in Terminal (gdb / pdb)", self.debug, "F8", SP.SP_FileDialogInfoView)
        self.act_stop = a("&Stop", self.stop, "Shift+F5", SP.SP_MediaStop)
        self.act_stop.setEnabled(False)

        self.act_rebuild = a("Re&build", self.rebuild, "Ctrl+Shift+F9", tip="Clean, then build everything")
        self.act_clean = a("&Clean", self.clean, tip="Delete the build output of this project / file")
        self.act_clean_all = a("Clean &All Configurations", lambda: self.clean(all_configs=True))
        self.act_new_project = a("&New Project...", self.new_project, "Ctrl+Shift+N")
        self.act_open_project = a("&Open Project...", self.open_project_dialog)
        self.act_close_project = a("C&lose Project", self.close_project)
        self.act_edit_project = a("&Edit Project File", self.edit_project_file)
        self.act_reload_project = a("&Reload Project", self.reload_project)
        self.act_compile_db = a("&Generate compile_commands.json", self.generate_compile_commands,
                                tip="For language servers such as clangd")
        self.config_group = QActionGroup(self)
        self.config_group.setExclusive(True)
        self.config_combo = QComboBox()
        self.config_combo.setToolTip("Build configuration of the open project")
        self.config_combo.setMinimumWidth(110)
        self.config_combo.currentTextChanged.connect(self._on_config_chosen)

        self.act_zoom_in = a("Zoom &In", lambda: self.zoom(+1), tip="Larger text (Ctrl++, Ctrl+= or Ctrl + mouse wheel)")
        self.act_zoom_out = a("Zoom &Out", lambda: self.zoom(-1), tip="Smaller text (Ctrl+-)")
        self.act_zoom_reset = a("&Reset Zoom", self.reset_zoom, "Ctrl+0", tip=f"Back to the default size ({DEFAULT_FONT_SIZE} pt)")
        # "Ctrl++" needs Shift on most keyboards, so Ctrl+= works as well (Ctrl+- is one key already)
        self.act_zoom_in.setShortcuts([*QKeySequence.keyBindings(QKeySequence.StandardKey.ZoomIn), QKeySequence("Ctrl+=")])
        self.act_zoom_out.setShortcuts(QKeySequence.keyBindings(QKeySequence.StandardKey.ZoomOut))
        self.act_prefs = a("&Preferences...", self.preferences, "Ctrl+,")
        self.act_toolchain = a("&Toolchain Info", self.show_toolchain_info)
        self.act_about = a("&About MiniIDE", self.about)
        self.act_setup_tools = a("Set Up &Compiler && Python...", self.open_tool_setup,
                                 tip="Install GCC / G++ and Python automatically")
        self.act_open_log = a("Open &Log Folder", self.open_log_folder)
        self.act_copy_info = a("&Copy Diagnostic Info", self.copy_diagnostic_info, tip="Copy version and toolchain details for a bug report")

        self._busy_disabled = [self.act_build, self.act_run, self.act_build_run, self.act_run_term, self.act_debug,
                               self.act_rebuild, self.act_clean, self.act_clean_all, self.config_combo]

    def _build_menus_and_toolbar(self) -> None:
        self.menus: dict[str, QMenu] = {}            # kept so tests (and code) can reach a menu without QAction.menu()
        mb = self.menuBar()
        m = self.menus["File"] = mb.addMenu("&File")
        new_menu = m.addMenu("&New")
        new_menu.addActions([self.act_new, self.act_new_c, self.act_new_cpp, self.act_new_py])
        m.addActions([self.act_open, self.act_open_folder])
        m.addSeparator()
        m.addActions([self.act_save, self.act_save_as, self.act_save_all])
        m.addSeparator()
        m.addActions([self.act_close_tab, self.act_quit])

        m = self.menus["Edit"] = mb.addMenu("&Edit")
        m.addActions([self.act_undo, self.act_redo])
        m.addSeparator()
        m.addActions([self.act_cut, self.act_copy, self.act_paste, self.act_select_all])
        m.addSeparator()
        m.addActions([self.act_find, self.act_replace, self.act_find_next, self.act_find_prev, self.act_goto])
        m.addSeparator()
        m.addAction(self.act_comment)
        m.addSeparator()
        m.addActions([self.act_complete, self.act_auto_complete])

        m = self.menus["Project"] = mb.addMenu("&Project")
        m.addActions([self.act_new_project, self.act_open_project, self.act_close_project])
        m.addSeparator()
        self.config_menu = m.addMenu("&Configuration")
        m.addSeparator()
        m.addActions([self.act_edit_project, self.act_reload_project, self.act_compile_db])

        m = self.menus["Build"] = mb.addMenu("&Build")
        m.addActions([self.act_build, self.act_run, self.act_build_run])
        m.addSeparator()
        m.addActions([self.act_rebuild, self.act_clean, self.act_clean_all])
        m.addSeparator()
        m.addActions([self.act_run_term, self.act_debug])
        m.addSeparator()
        m.addAction(self.act_stop)

        m = self.menus["View"] = mb.addMenu("&View")
        self.output_dock.toggleViewAction().setShortcut(QKeySequence("Ctrl+J"))
        m.addAction(self.explorer_dock.toggleViewAction())
        m.addAction(self.output_dock.toggleViewAction())
        m.addSeparator()
        m.addActions([self.act_zoom_in, self.act_zoom_out, self.act_zoom_reset])
        m.addSeparator()
        theme_menu = self.menus["Theme"] = m.addMenu("&Theme")
        theme_menu.addActions(list(self.theme_actions.values()))
        theme_menu.addSeparator()
        theme_menu.addAction(self.act_edit_custom)
        m.addAction(self.act_toggle_theme)

        m = self.menus["Settings"] = mb.addMenu("&Settings")
        m.addActions([self.act_appearance, self.act_prefs])
        m = self.menus["Help"] = mb.addMenu("&Help")
        m.addActions([self.act_setup_tools, self.act_toolchain, self.act_copy_info, self.act_open_log])
        m.addSeparator()
        m.addAction(self.act_about)

        tb = QToolBar("Main")
        tb.setObjectName("mainToolbar")
        tb.setMovable(False)
        tb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        tb.addActions([self.act_new, self.act_open, self.act_save])
        tb.addSeparator()
        tb.addActions([self.act_build, self.act_run, self.act_build_run, self.act_stop])
        tb.addSeparator()
        tb.addActions([self.act_run_term, self.act_debug])
        tb.addSeparator()
        tb.addWidget(QLabel(" Config: "))
        tb.addWidget(self.config_combo)
        self.addToolBar(tb)
        # the Light/Dark button lives in the menu bar's corner: the toolbar overflows on narrower windows
        self.theme_button = QToolButton()
        self.theme_button.setDefaultAction(self.act_toggle_theme)
        self.theme_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.theme_button.setAutoRaise(True)
        mb.setCornerWidget(self.theme_button, Qt.Corner.TopRightCorner)
        self._refresh_project_ui()

    def _connect_controller(self) -> None:
        c = self.controller
        c.output.connect(self.console.append_text)
        c.diagnostics_ready.connect(self._on_diagnostics)
        c.build_finished.connect(self._on_build_finished)
        c.run_finished.connect(self._on_run_finished)
        c.busy_changed.connect(self._on_busy_changed)
        self.console.inputSubmitted.connect(self._on_console_input)
        self.console.eofRequested.connect(c.close_stdin)

    # ======================================================================
    # Editors / tabs
    # ======================================================================
    def current_editor(self) -> Optional[CodeEditor]:
        w = self.tabs.currentWidget()
        return w if isinstance(w, CodeEditor) else None

    def editors(self) -> list[CodeEditor]:
        return [w for i in range(self.tabs.count()) if isinstance(w := self.tabs.widget(i), CodeEditor)]

    def _ed(self, method: str, *args) -> None:
        ed = self.current_editor()
        if ed is not None:
            getattr(ed, method)(*args)

    def _make_editor(self, path: Optional[Path]) -> CodeEditor:
        ed = CodeEditor(path, self.theme)
        ed.set_editor_font(self.appearance.font_family, self.appearance.font_size)
        ed.zoomRequested.connect(self.zoom)
        ed.set_auto_complete(self.auto_complete)
        ed.cursorInfo.connect(lambda _l, _c: self._update_status())
        ed.document().modificationChanged.connect(lambda _m, e=ed: self._update_tab_title(e))
        return ed

    def _add_editor(self, ed: CodeEditor) -> None:
        self.tabs.addTab(ed, ed.display_name)
        self.tabs.setCurrentWidget(ed)
        self._update_tab_title(ed)
        if ed.path is not None:
            ed.set_diagnostic_lines(self._markers.get(_norm(ed.path), {}))
        ed.setFocus()

    def _update_tab_title(self, ed: CodeEditor) -> None:
        i = self.tabs.indexOf(ed)
        if i < 0:
            return
        label = ed.display_name + ("*" if ed.document().isModified() else "") + (" (deleted)" if ed.disk_deleted else "")
        self.tabs.setTabText(i, label)
        self.tabs.setTabToolTip(i, str(ed.path) if ed.path else "unsaved file")
        self._update_status()

    def _update_status(self) -> None:
        ed = self.current_editor()
        proj = f"{self.project.name} [{self.config_name}] - " if self.project else ""
        if ed is None:
            self.setWindowTitle(f"{proj}MiniIDE")
            self.lang_label.setText("")
            self.pos_label.setText("")
            return
        mod = "*" if ed.document().isModified() else ""
        self.setWindowTitle(f"{ed.display_name}{mod} - {ed.path.parent if ed.path else 'unsaved'} - {proj}MiniIDE")
        names = {Language.C: "C", Language.CPP: "C++", Language.PYTHON: "Python", Language.HEADER: "C/C++ header"}
        self.lang_label.setText(f"  {names.get(ed.language, 'Plain text')}  ")
        cur = ed.textCursor()
        self.pos_label.setText(f"  Ln {cur.blockNumber() + 1}, Col {cur.positionInBlock() + 1}  ")

    def new_file(self, kind: Optional[str]) -> CodeEditor:
        ed = self._make_editor(None)
        if kind:
            name, text = TEMPLATES[kind]
            ed.suggested_name = name
            ed.setPlainText(text)
            ed.set_language(language_for(name))
            ed.document().setModified(False)
        self._add_editor(ed)
        return ed

    def open_file(self, path: Path) -> Optional[CodeEditor]:
        path = Path(path)
        for ed in self.editors():
            if ed.path is not None and _norm(ed.path) == _norm(path):
                self.tabs.setCurrentWidget(ed)
                return ed
        ed = self._make_editor(path)
        try:
            ed.load_file(path)
        except (OSError, ValueError) as e:
            log.warning("cannot open %s: %s", path, e)
            QMessageBox.warning(self, "Cannot open file", str(e))
            ed.deleteLater()
            return None
        self._add_editor(ed)
        return ed

    def open_file_dialog(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "Open file", str(self.folder), FILE_FILTER)
        for p in paths:
            self.open_file(Path(p))

    def open_folder_dialog(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Open folder", str(self.folder))
        if d:
            self.open_folder(Path(d))

    def open_folder(self, folder: Path, detect_project: bool = True) -> None:
        """Browse ``folder``.  A folder that contains a ``.miniide`` file opens as a project
        (unless ``detect_project`` is false - used when restoring a session in which the project was closed)."""
        folder = Path(folder)
        if not folder.is_dir():
            folder = Path.home()
        project_file = find_project_file(folder) if detect_project else None
        if project_file is not None:
            if self.project is not None and _norm(self.project.path) == _norm(project_file):
                self._set_explorer_root(folder)
                return
            try:
                self._load_project(project_file)
                return
            except ProjectError as e:                    # show the problem, but still let the user browse the folder
                self._console_error(str(e))
        elif self.project is not None and not _is_inside(folder, self.project.root):
            self.close_project()                         # a different workspace: the old project no longer applies
        self._set_explorer_root(folder)

    def _set_explorer_root(self, folder: Path) -> None:
        self.folder = Path(folder).resolve()
        self.fs_model.setRootPath(str(self.folder))
        self.fs_view.setRootIndex(self.fs_model.index(str(self.folder)))
        self.explorer_dock.setWindowTitle(self.folder.name or str(self.folder))

    def _on_tree_activated(self, index) -> None:
        if not self.fs_model.isDir(index):
            self.open_file(Path(self.fs_model.filePath(index)))

    def goto_location(self, path: str, line: int, column: int = 0) -> None:
        p = Path(path)
        if not p.is_file():
            self.statusBar().showMessage(f"File not found: {path}", 4000)
            return
        ed = self.open_file(p)
        if ed is not None:
            ed.goto(line, column)

    def goto_line_dialog(self) -> None:
        ed = self.current_editor()
        if ed is None:
            return
        line, ok = QInputDialog.getInt(self, "Go to line", "Line number:", ed.textCursor().blockNumber() + 1,
                                       1, max(ed.blockCount(), 1))
        if ok:
            ed.goto(line)

    # -- changes made outside the IDE ---------------------------------------
    def _start_disk_watch(self) -> None:
        """Poll open files once a second and whenever the window is activated.

        Polling (a ``stat`` per open file) is deliberately simpler and more robust than
        inotify / ReadDirectoryChangesW: it copes with editors that replace files atomically,
        with network drives, and it never locks a folder on Windows.
        """
        self._disk_timer = QTimer(self)
        self._disk_timer.setInterval(1000)
        self._disk_timer.timeout.connect(self.check_external_changes)
        self._disk_timer.start()
        app = QApplication.instance()
        if app is not None:
            app.applicationStateChanged.connect(
                lambda state: self.check_external_changes() if state == Qt.ApplicationState.ApplicationActive else None
            )

    def _ask_reload(self, ed: CodeEditor) -> bool:
        """The file changed on disk while the editor holds unsaved edits: reload (lose edits)?"""
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("File changed on disk")
        box.setText(f"'{ed.display_name}' was changed outside MiniIDE, and you have unsaved edits here.")
        reload_btn = box.addButton("Reload from disk (discard my edits)", QMessageBox.ButtonRole.DestructiveRole)
        keep_btn = box.addButton("Keep my version", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(keep_btn)
        box.exec()
        return box.clickedButton() is reload_btn

    def check_external_changes(self) -> None:
        if self._asking_reload:
            return
        for ed in self.editors():
            if ed.path is None:
                continue
            stamp = file_stamp(ed.path)
            if stamp == ed.disk_stamp:
                continue
            if stamp is None:                              # deleted (or the drive went away)
                ed.disk_stamp = None
                if not ed.disk_deleted:
                    ed.disk_deleted = True                  # keep the buffer; "Save" will recreate the file
                    self._update_tab_title(ed)
                    self.statusBar().showMessage(
                        f"'{ed.display_name}' was deleted on disk - Save to recreate it", 10000)
                continue
            try:
                differs = ed.disk_text_differs()
            except (OSError, ValueError):
                differs = False
            if not differs:                                # same text (touch, formatter no-op, restored file)
                ed.disk_stamp = stamp
                if ed.disk_deleted:
                    ed.disk_deleted = False
                    self._update_tab_title(ed)
                continue
            if not ed.document().isModified():
                log.info("reloading %s (changed on disk)", ed.path)
                ed.reload_from_disk()
                self._update_tab_title(ed)
                self.statusBar().showMessage(f"Reloaded '{ed.display_name}' (changed on disk)", 6000)
                continue
            self._asking_reload = True
            try:
                reload = self._ask_reload(ed)
            finally:
                self._asking_reload = False
            if reload:
                ed.reload_from_disk()
            else:
                ed.disk_stamp = stamp                      # don't ask again about this same change
                ed.disk_deleted = False
            self._update_tab_title(ed)

    # -- saving / closing ----------------------------------------------------
    def save(self, ed: Optional[CodeEditor]) -> bool:
        if ed is None:
            return False
        if ed.path is None:
            return self.save_as(ed)
        try:
            ed.save_file()
        except OSError as e:
            log.error("save failed for %s: %s", ed.path, e)
            QMessageBox.critical(self, "Save failed", f"Could not save '{ed.path}':\n{e}")
            return False
        self._update_tab_title(ed)
        if self.project is not None and _norm(ed.path) == _norm(self.project.path):
            self.reload_project()                        # settings edited in the IDE take effect immediately
        return True

    def save_as(self, ed: Optional[CodeEditor]) -> bool:
        if ed is None:
            return False
        start = str((ed.path or self.folder / ed.suggested_name))
        path, _ = QFileDialog.getSaveFileName(self, "Save as", start, FILE_FILTER)
        if not path:
            return False
        try:
            ed.save_file(Path(path))
        except OSError as e:
            QMessageBox.critical(self, "Save failed", f"Could not save '{path}':\n{e}")
            return False
        self._update_tab_title(ed)
        return True

    def save_all(self) -> bool:
        ok = True
        for ed in self.editors():
            if ed.path is not None and ed.document().isModified():
                ok = self.save(ed) and ok
        return ok

    def _maybe_save(self, ed: CodeEditor) -> bool:
        if not ed.document().isModified() and not ed.disk_deleted:
            return True
        self.tabs.setCurrentWidget(ed)
        B = QMessageBox.StandardButton
        answer = QMessageBox.question(
            self, "Unsaved changes", f"Save changes to '{ed.display_name}'?",
            B.Save | B.Discard | B.Cancel, B.Save,
        )
        if answer == B.Save:
            return self.save(ed)
        return answer == B.Discard

    def close_tab(self, index: int) -> bool:
        ed = self.tabs.widget(index)
        if not isinstance(ed, CodeEditor):
            return True
        if not self._maybe_save(ed):
            return False
        self.tabs.removeTab(index)
        ed.deleteLater()
        self._update_status()
        return True

    def closeEvent(self, event) -> None:
        for ed in self.editors():
            if not self._maybe_save(ed):
                event.ignore()
                return
        self.controller.stop()
        self.qs.setValue("geometry", self.saveGeometry())
        self.qs.setValue("windowState", self.saveState())
        self.qs.setValue("folder", str(self.folder))
        self.qs.setValue("project", str(self.project.path) if self.project else "")
        self.qs.setValue("project_config", self.config_name)
        self.qs.setValue("files", [str(e.path) for e in self.editors() if e.path])
        self.qs.sync()
        event.accept()

    # -- find / replace / zoom ----------------------------------------------
    def show_find(self, replace: bool) -> None:
        ed = self.current_editor()
        prefill = ed.textCursor().selectedText() if ed else ""
        self.find_bar.open_bar(prefill, replace)

    def _on_find(self, text: str, forward: bool, case: bool, incremental: bool) -> None:
        ed = self.current_editor()
        if ed is None or not text:
            return
        if not ed.find_text(text, forward, case, incremental):
            self.statusBar().showMessage(f"'{text}' not found", 3000)

    def _find_again(self, forward: bool) -> None:
        self._on_find(self.find_bar.find_edit.text(), forward, self.find_bar.case.isChecked(), False)

    def _on_replace(self, find: str, repl: str, case: bool) -> None:
        ed = self.current_editor()
        if ed is not None and find:
            ed.replace_current(find, repl, case)

    def _on_replace_all(self, find: str, repl: str, case: bool) -> None:
        ed = self.current_editor()
        if ed is not None and find:
            n = ed.replace_all(find, repl, case)
            self.statusBar().showMessage(f"Replaced {n} occurrence{'s' if n != 1 else ''}", 4000)

    # -- themes --------------------------------------------------------------
    def _valid_choice(self, choice: str) -> bool:
        return choice == SYSTEM or theme_by_name(choice) is not None or (choice == CUSTOM and self.custom_theme is not None)

    def _resolve_theme(self, choice: str) -> Theme:
        """Apply ``choice`` to the application and return the theme the editors should use."""
        return self.theming.apply(self.custom_theme if choice == CUSTOM else theme_by_name(choice))

    def set_theme(self, choice: str, persist: bool = True) -> None:
        """Switch to a theme by name, to ``"custom"`` (your own colours) or to ``"system"`` (follow the OS)."""
        if not self._valid_choice(choice):
            choice = SYSTEM
        self.theme_choice = choice
        self.theme = self._resolve_theme(choice)
        if persist:
            self.qs.setValue("ui/theme", choice)
        self._refresh_theme_widgets()

    def toggle_theme(self) -> None:
        self.set_theme(toggle_partner(self.theme).name)

    def set_custom_theme(self, theme: Theme) -> None:
        """Remember ``theme`` as the Custom theme (select it with ``set_theme("custom")``)."""
        self.custom_theme = theme
        self.qs.setValue("ui/custom_theme", theme_to_json(theme))

    def _on_theme_action(self, choice: str) -> None:
        if choice == CUSTOM and self.custom_theme is None:       # nothing to switch to yet: let the user make one
            self.open_appearance(TAB_COLORS, CUSTOM)
        else:
            self.set_theme(choice)

    def open_appearance(self, tab: str = TAB_FONTS, theme_choice: Optional[str] = None) -> None:
        """Settings > Appearance: fonts, theme and custom colours.  Nothing changes unless the dialog is accepted."""
        dialog = AppearanceDialog(self.appearance, theme_choice or self.theme_choice, self.custom_theme,
                                  self.theming.system_theme(), self.theme, self, tab)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.set_appearance(dialog.appearance())
            if dialog.custom_theme() is not None:
                self.set_custom_theme(dialog.custom_theme())
            self.set_theme(dialog.theme_choice())
        else:
            self._refresh_theme_widgets(announce=False)           # puts the check mark back if a menu entry was clicked

    def _refresh_theme_widgets(self, announce: bool = True) -> None:
        for ed in self.editors():
            ed.apply_theme(self.theme)
        self.console.apply_theme(self.theme)
        window_text = QApplication.palette().color(QPalette.ColorRole.WindowText)
        self.act_toggle_theme.setIcon(toggle_icon(window_text))
        SP = QStyle.StandardPixmap
        for act, standard in ((self.act_run, SP.SP_MediaPlay), (self.act_build_run, SP.SP_MediaSeekForward),
                              (self.act_stop, SP.SP_MediaStop)):     # fixed dark glyphs: redraw them in the text colour
            act.setIcon(tinted_icon(self.style().standardIcon(standard), window_text))
        act = self.theme_actions.get(self.theme_choice)
        if act is not None and not act.isChecked():
            act.setChecked(True)
        if announce:
            self.statusBar().showMessage("Theme: " + self.theme_actions[self.theme_choice].text(), 3000)

    def _on_system_scheme_changed(self, *_args) -> None:
        if self.theme_choice == SYSTEM:                          # the OS switched light <-> dark
            QTimer.singleShot(50, lambda: self.set_theme(SYSTEM, persist=False))

    def complete_now(self) -> None:
        ed = self.current_editor()
        if ed is not None:
            ed.setFocus()
            ed.show_completions(manual=True)

    def set_auto_complete(self, enabled: bool) -> None:
        self.auto_complete = bool(enabled)
        if self.act_auto_complete.isChecked() != self.auto_complete:
            self.act_auto_complete.setChecked(self.auto_complete)
        self.qs.setValue("editor/auto_complete", self.auto_complete)
        for ed in self.editors():
            ed.set_auto_complete(self.auto_complete)

    @property
    def font_size(self) -> int:
        return self.appearance.font_size

    def set_appearance(self, appearance: Appearance) -> None:
        """Use these fonts in every editor and in the console, and remember them."""
        self.appearance = appearance.normalised()
        save_appearance(self.qs, self.appearance)
        for ed in self.editors():
            ed.set_editor_font(self.appearance.font_family, self.appearance.font_size)
        self.console.set_console_font(self.appearance.font_family, self.appearance.console_size)

    def zoom(self, delta: int) -> None:
        """Make the text larger / smaller by ``delta`` points (the console follows unless it has its own size)."""
        self.set_appearance(dataclasses.replace(self.appearance, font_size=self.appearance.font_size + delta))
        self.statusBar().showMessage(f"Font size: {self.appearance.font_size} pt", 2500)

    def reset_zoom(self) -> None:
        self.set_appearance(dataclasses.replace(self.appearance, font_size=DEFAULT_FONT_SIZE))
        self.statusBar().showMessage(f"Font size: {DEFAULT_FONT_SIZE} pt (default)", 2500)

    # ======================================================================
    # Build / run / debug
    # ======================================================================
    def _show_console(self) -> None:
        self.output_dock.show()
        self.output_tabs.setCurrentWidget(self.console)

    def _console_error(self, message: str) -> None:
        self._show_console()
        self.console.append_text(message.rstrip("\n") + "\n", "error")

    def _uses_project(self, ed: Optional[CodeEditor]) -> bool:
        """Build the project (rather than a single file) for the current editor?

        Yes when a project is open and the file is part of its folder - except Python scripts,
        which are always run on their own."""
        if self.project is None:
            return False
        if ed is None:
            return True
        return ed.path is not None and _is_inside(ed.path, self.project.root) and language_for(ed.path) is not Language.PYTHON

    def _make_project_plan(self) -> Optional[BuildPlan]:
        assert self.project is not None
        if not self.save_all() or not self._ensure_project_current():
            return None
        for attempt in (0, 1):
            try:
                plan = make_project_plan(self.project, self.config_name, self.toolchain)
            except ToolchainError as e:
                if attempt == 0:                         # the user may have installed a compiler since start-up
                    self.toolchain = Toolchain.detect(self.build_settings)
                    continue
                self._report_toolchain_error(e)
                return None
            except ProjectError as e:
                self._console_error(str(e))
                return None
            try:
                plan.write_compile_commands()            # keeps clangd & friends in sync; never blocks a build
            except OSError as e:
                log.warning("could not write compile_commands.json: %s", e)
            return plan
        return None

    def _make_plan(self) -> Optional[BuildPlan]:
        ed = self.current_editor()
        if self._uses_project(ed):
            return self._make_project_plan()
        if ed is None:
            self.statusBar().showMessage("Open a file first", 3000)
            return None
        if ed.path is None:
            if not self.save_as(ed):
                return None
        elif not self.save_all():
            return None
        for attempt in (0, 1):
            try:
                return make_plan(ed.path, self.toolchain, self.build_settings)
            except ToolchainError as e:
                if attempt == 0:  # the user may have installed a compiler since start-up
                    self.toolchain = Toolchain.detect(self.build_settings)
                    continue
                self._report_toolchain_error(e)
        return None

    def _report_toolchain_error(self, error: ToolchainError) -> None:
        self._console_error(str(error))
        if "was not found" in str(error):
            self.offer_tool_setup("The tool needed for this build was not found.")

    def _begin(self, plan: Optional[BuildPlan] = None) -> None:
        self.console.clear()
        self.problems.set_diagnostics([], self.folder)
        self.output_tabs.setTabText(1, "Problems")
        self._apply_markers({})
        self._show_console()
        project = getattr(plan, "project", None)
        if project is not None:
            self.console.append_text(f"Project {project.name} [{plan.config}]\n", "status")  # type: ignore[union-attr]

    def build(self) -> None:
        plan = self._make_plan()
        if plan is None:
            return
        self._begin(plan)
        self.controller.build(plan, force=not plan.incremental)

    def build_and_run(self) -> None:
        plan = self._make_plan()
        if plan is None:
            return
        self._begin(plan)
        self.controller.build(plan, run_after=True, force=not plan.incremental)

    def rebuild(self) -> None:
        """Clean, then build everything from scratch."""
        plan = self._make_plan()
        if plan is None:
            return
        removed: list[Path] = []
        try:
            if self.project is not None and getattr(plan, "project", None) is not None:
                removed = self.project.clean(self.config_name)
            elif plan.source is not None and not getattr(plan, "project", None):
                removed = clean_single_file(plan.source)
        except (ProjectError, OSError) as e:
            self._console_error(f"Clean failed: {e}")
            return
        self._begin(plan)
        if removed:
            self.console.append_text("Cleaned " + ", ".join(str(r) for r in removed) + "\n", "status")
        self.controller.build(plan, force=True)

    def clean(self, all_configs: bool = False) -> None:
        ed = self.current_editor()
        try:
            if self._uses_project(ed):
                assert self.project is not None
                removed = self.project.clean(None if all_configs else self.config_name)
            elif ed is not None and ed.path is not None:
                removed = clean_single_file(ed.path)
            else:
                self.statusBar().showMessage("Nothing to clean - open a file or a project first", 4000)
                return
        except (ProjectError, OSError) as e:
            self._console_error(f"Clean failed: {e}")
            return
        self._show_console()
        message = ("Cleaned: " + ", ".join(str(r) for r in removed)) if removed else "Nothing to clean."
        self.console.append_text(message + "\n", "status")
        self.statusBar().showMessage(message, 5000)

    def run(self) -> None:
        plan = self._make_plan()
        if plan is None:
            return
        self._begin(plan)
        if plan.needs_compile and not plan.is_up_to_date():
            self.controller.build(plan, run_after=True, force=not plan.incremental)
        else:
            self.controller.run(plan)

    def run_in_terminal(self) -> None:
        self._external(debug=False)

    def debug(self) -> None:
        self._external(debug=True)

    def _external(self, debug: bool) -> None:
        plan = self._make_plan()
        if plan is None:
            return
        if debug and plan.debug_cmd is None:
            self._console_error(missing_tool_message("gdb"))
            return
        if plan.needs_compile and not plan.is_up_to_date():
            self._begin(plan)
            self._pending, self._pending_plan = ("debug" if debug else "terminal"), plan
            self.controller.build(plan, force=not plan.incremental)
        else:
            self._launch_external(plan, debug)

    def _launch_external(self, plan: BuildPlan, debug: bool) -> None:
        cmd = plan.debug_cmd if debug else plan.run_cmd
        assert cmd is not None
        try:
            launch_in_terminal(cmd, plan.run_directory, plan.run_env, plan.path_prepend)
        except (ToolchainError, OSError) as e:
            log.error("external terminal failed: %s", e)
            self._console_error(str(e))
            return
        log.info("launched in terminal: %s", cmd)
        self.statusBar().showMessage("Launched in an external terminal", 4000)

    def stop(self) -> None:
        self.controller.stop()

    def _on_console_input(self, text: str) -> None:
        if not self.controller.send_input(text):
            self.statusBar().showMessage("No program is waiting for input", 3000)

    def _on_busy_changed(self, busy: bool) -> None:
        for a in self._busy_disabled:
            a.setEnabled(not busy)
        self.act_stop.setEnabled(busy)
        if busy:
            self.console.input.setFocus()

    def _on_build_finished(self, ok: bool) -> None:
        pending, plan = self._pending, self._pending_plan
        self._pending, self._pending_plan = None, None
        if ok and pending and plan is not None:
            self._launch_external(plan, pending == "debug")

    def _on_run_finished(self, code: int) -> None:
        self.statusBar().showMessage(f"Program exited with code {code}", 5000)

    # -- diagnostics ----------------------------------------------------------
    def _on_diagnostics(self, diags: list, phase: str) -> None:
        plan = self.controller.plan
        cwd = plan.cwd if plan else self.folder
        self.problems.set_diagnostics(diags, cwd)
        self.output_tabs.setTabText(1, f"Problems ({len(diags)})" if diags else "Problems")
        by_file: dict[str, dict[int, str]] = {}
        for d in diags:
            if not d.navigable or d.severity not in _SEVERITY_RANK:
                continue
            lines = by_file.setdefault(_norm(resolve_path(d.file, cwd)), {})
            if _SEVERITY_RANK[d.severity] > _SEVERITY_RANK.get(lines.get(d.line, ""), 0):
                lines[d.line] = d.severity
        self._apply_markers(by_file)
        if phase == "build":
            first = self.problems.first_error()
            if first is not None:
                self.output_tabs.setCurrentWidget(self.problems)
                self.problems.navigate_to(first)

    def _apply_markers(self, by_file: dict[str, dict[int, str]]) -> None:
        self._markers = by_file
        for ed in self.editors():
            ed.set_diagnostic_lines(by_file.get(_norm(ed.path), {}) if ed.path else {})

    # ======================================================================
    # Installing the compiler / Python
    # ======================================================================
    def open_tool_setup(self) -> None:
        dlg = ToolSetupDialog(self.build_settings, self)
        dlg.toolchainChanged.connect(self._on_toolchain_changed)
        dlg.exec()
        self._on_toolchain_changed(Toolchain.detect(self.build_settings))     # also covers tools installed by hand meanwhile

    def _on_toolchain_changed(self, toolchain: Toolchain) -> None:
        self.toolchain = toolchain
        log.info("toolchain refreshed: gcc=%s g++=%s gdb=%s python=%s", toolchain.gcc, toolchain.gxx, toolchain.gdb, toolchain.python)

    def _ask_setup(self, reason: str) -> str:
        """Ask whether to set up the tools now.  Returns ``"now"``, ``"later"`` or ``"never"``."""
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("Compiler needed")
        box.setText(reason)
        box.setInformativeText("MiniIDE can install the missing tools for you. You will see exactly what is run "
                               "and nothing happens until you click Install.")
        now = box.addButton("Set Up Now...", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Not Now", QMessageBox.ButtonRole.RejectRole)
        never = box.addButton("Don't Ask Again", QMessageBox.ButtonRole.DestructiveRole)
        box.setDefaultButton(now)
        box.exec()
        clicked = box.clickedButton()
        return "now" if clicked is now else ("never" if clicked is never else "later")

    def offer_tool_setup(self, reason: str) -> bool:
        """Offer to install missing tools (only in the real app, and unless the user said "don't ask again")."""
        if not self.offer_setup_enabled or self.qs.value("setup/dont_ask", False, type=bool):
            return False
        answer = self._ask_setup(reason)
        if answer == "never":
            self.qs.setValue("setup/dont_ask", True)
            self.statusBar().showMessage("You can always install the tools later: Help > Set Up Compiler & Python...", 8000)
        elif answer == "now":
            self.open_tool_setup()
        return answer == "now"

    def offer_tool_setup_if_needed(self) -> bool:
        """At start-up: offer setup when the compiler or the Python interpreter is missing."""
        missing = required_missing(self.toolchain)
        if not missing:
            return False
        names = {COMPILER: "a C / C++ compiler (gcc, g++)", PYTHON: "a Python interpreter"}
        return self.offer_tool_setup("MiniIDE could not find " + " and ".join(names[m] for m in missing) + ".")

    # ======================================================================
    # Projects
    # ======================================================================
    def _load_project(self, path: Path, config: Optional[str] = None) -> None:
        """Open ``path`` as the current project.  Raises ``ProjectError`` if it cannot be loaded."""
        project = Project.load(path)
        self.project = project
        self._project_stamp = file_stamp(project.path)
        self.config_name = config if config in project.config_names else project.default_configuration
        self._set_explorer_root(project.root)
        self._refresh_project_ui()
        log.info("project opened: %s (configuration %s)", project.path, self.config_name)
        self.statusBar().showMessage(f"Project '{project.name}' opened", 5000)

    def open_project(self, path: Path) -> bool:
        try:
            self._load_project(Path(path))
        except ProjectError as e:
            log.warning("cannot open project %s: %s", path, e)
            self._console_error(str(e))
            QMessageBox.warning(self, "Cannot open project", str(e))
            return False
        return True

    def open_project_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Open project", str(self.folder),
                                              f"MiniIDE projects (*{PROJECT_SUFFIX});;All files (*)")
        if path:
            self.open_project(Path(path))

    def new_project(self) -> None:
        default_parent = str(self.qs.value("new_project/parent", str(Path.home())))
        dlg = NewProjectDialog(default_parent, self)
        if dlg.exec():
            parent, name, language = dlg.values()
            self.qs.setValue("new_project/parent", str(parent))
            self.create_and_open_project(parent, name, language)

    def create_and_open_project(self, parent: Path, name: str, language: str) -> Optional[Path]:
        try:
            path = create_project(parent, name, language)
        except ProjectError as e:
            QMessageBox.warning(self, "Cannot create project", str(e))
            return None
        if not self.open_project(path):
            return None
        try:
            first = self.project.resolved_sources()[0] if self.project else None
        except ProjectError:
            first = None
        if first is not None:
            self.open_file(first)
        return path

    def close_project(self) -> None:
        if self.project is None:
            return
        log.info("project closed: %s", self.project.path)
        self.project = None
        self._project_stamp = None
        self.config_name = ""
        self._refresh_project_ui()

    def reload_project(self) -> bool:
        """Re-read the project file (keeps the selected configuration if it still exists)."""
        if self.project is None:
            return False
        try:
            self._load_project(self.project.path, self.config_name)
        except ProjectError as e:                        # keep working with the old settings until the file is fixed
            log.warning("project reload failed: %s", e)
            self._console_error(str(e))
            self.statusBar().showMessage("The project file has errors - see the console", 8000)
            return False
        self.statusBar().showMessage(f"Project '{self.project.name}' reloaded", 4000)
        return True

    def _ensure_project_current(self) -> bool:
        """Before building: pick up edits made to the .miniide file outside the IDE."""
        assert self.project is not None
        if file_stamp(self.project.path) == self._project_stamp:
            return True
        return self.reload_project()

    def edit_project_file(self) -> None:
        if self.project is None:
            self.statusBar().showMessage("No project is open", 3000)
            return
        self.open_file(self.project.path)

    def generate_compile_commands(self) -> None:
        if self.project is None:
            self.statusBar().showMessage("No project is open", 3000)
            return
        try:
            plan = make_project_plan(self.project, self.config_name, self.toolchain)
            path = plan.write_compile_commands()
        except (ToolchainError, ProjectError, OSError) as e:
            self._console_error(str(e))
            return
        self._show_console()
        self.console.append_text(f"Wrote {path}\n", "status")

    def set_configuration(self, name: str) -> None:
        if self.project is None or name not in self.project.config_names or name == self.config_name:
            return
        self.config_name = name
        self._refresh_project_ui()
        log.info("configuration: %s", name)

    def _on_config_chosen(self, name: str) -> None:
        if name:
            self.set_configuration(name)

    def _refresh_project_ui(self) -> None:
        """Bring the toolbar combo, menu, status bar and title in line with the open project."""
        has = self.project is not None
        names = self.project.config_names if self.project else []
        self.config_combo.blockSignals(True)
        self.config_combo.clear()
        self.config_combo.addItems(names)
        if has:
            self.config_combo.setCurrentText(self.config_name)
        self.config_combo.blockSignals(False)
        self.config_combo.setEnabled(has and not self.controller.busy)

        self.config_menu.clear()
        for action in list(self.config_group.actions()):
            self.config_group.removeAction(action)
        for name in names:
            action = QAction(name, self, checkable=True)
            action.setChecked(name == self.config_name)
            action.triggered.connect(lambda _c=False, n=name: self.set_configuration(n))
            self.config_group.addAction(action)
            self.config_menu.addAction(action)
        self.config_menu.setEnabled(has)

        for action in (self.act_close_project, self.act_edit_project, self.act_reload_project, self.act_compile_db):
            action.setEnabled(has)
        self.project_label.setText(f"  Project: {self.project.name} [{self.config_name}]  " if has else "  No project  ")
        self.explorer_dock.setWindowTitle(self.project.name if self.project else (self.folder.name or str(self.folder)))
        self._update_status()

    # ======================================================================
    # Settings / info dialogs
    # ======================================================================
    def preferences(self) -> None:
        dlg = PreferencesDialog(self.build_settings, self.toolchain, self)
        if dlg.exec():
            self.build_settings = dlg.result_settings()
            log.info("preferences changed: %s", self.build_settings)
            save_build_settings(self.qs, self.build_settings)
            self.toolchain = Toolchain.detect(self.build_settings)

    @staticmethod
    def _version_line(exe: Optional[str]) -> str:
        if not exe:
            return "not found"
        version = tool_version_cached(exe)
        return f"{exe}  ({version})" if version else f"{exe}  (could not query version)"

    def toolchain_info(self) -> str:
        self.toolchain = Toolchain.detect(self.build_settings)
        t = self.toolchain
        return "\n".join([
            f"gcc:     {self._version_line(t.gcc)}",
            f"g++:     {self._version_line(t.gxx)}",
            f"gdb:     {self._version_line(t.gdb)}",
            f"python:  {self._version_line(t.python)}",
        ])

    def diagnostic_text(self) -> str:
        return diagnostic_info(self.toolchain_info())

    def copy_diagnostic_info(self) -> None:
        QApplication.clipboard().setText(self.diagnostic_text())
        self.statusBar().showMessage("Diagnostic info copied to the clipboard", 5000)

    def open_log_folder(self) -> None:
        folder = log_dir()
        folder.mkdir(parents=True, exist_ok=True)
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))):
            QMessageBox.information(self, "Log file", f"Log file: {folder / LOG_FILE_NAME}")

    def show_toolchain_info(self) -> None:
        QMessageBox.information(self, "Toolchain", self.toolchain_info())

    def about(self) -> None:
        QMessageBox.about(
            self, "About MiniIDE",
            f"<b>MiniIDE {__version__}</b><br>A small cross-platform IDE for C, C++ and Python "
            "using GCC/G++, built with Python and Qt (PySide6).",
        )
