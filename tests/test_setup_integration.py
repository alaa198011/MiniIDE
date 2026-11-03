"""The compiler / Python setup offered from the main window."""
import pytest
from PySide6.QtCore import QObject, QSettings, Signal
from PySide6.QtWidgets import QMessageBox

from miniide.toolchain import BuildSettings, Toolchain
from helpers_projects import make_demo, write

NOTHING = Toolchain(gcc=None, gxx=None, gdb=None, python=None)
INSTALLED = Toolchain(gcc="/new/gcc", gxx="/new/g++", gdb="/new/gdb", python="/new/python")


class FakeDialog(QObject):
    """Stands in for the real ToolSetupDialog: 'installs' the tools when exec() is called."""

    toolchainChanged = Signal(object)
    created = []

    def __init__(self, settings=None, parent=None):
        super().__init__()
        FakeDialog.created.append(settings)

    def exec(self):
        self.toolchainChanged.emit(INSTALLED)
        return 1


@pytest.fixture
def asked(window, monkeypatch):
    """Record what the user would be asked; the answer can be changed via the returned dict."""
    state = {"answer": "later", "reasons": []}
    monkeypatch.setattr(window, "_ask_setup", lambda reason: (state["reasons"].append(reason), state["answer"])[1])
    return state


def test_help_menu_has_the_setup_entry(window):
    help_menu = window.menus["Help"]
    assert window.act_setup_tools in help_menu.actions()
    assert "Set Up" in window.act_setup_tools.text()
    assert window.act_setup_tools.isEnabled()


def test_open_tool_setup_refreshes_the_toolchain(window, monkeypatch):
    """The dialog's own result is applied, and afterwards the tools are detected once more (covers manual installs)."""
    FakeDialog.created.clear()
    after = Toolchain(gcc="/later/gcc", gxx="/later/g++", gdb=None, python="/later/python")
    monkeypatch.setattr("miniide.main_window.ToolSetupDialog", FakeDialog)
    monkeypatch.setattr(Toolchain, "detect", classmethod(lambda cls, settings=None, windows=False: after))
    seen = []
    original = window._on_toolchain_changed
    monkeypatch.setattr(window, "_on_toolchain_changed", lambda tc: (seen.append(tc), original(tc))[1])
    window.toolchain = NOTHING
    window.open_tool_setup()
    assert seen == [INSTALLED, after] and window.toolchain == after
    assert len(FakeDialog.created) == 1 and isinstance(FakeDialog.created[0], BuildSettings)


def test_offers_are_off_unless_the_real_app_turns_them_on(window, monkeypatch):
    assert window.offer_setup_enabled is False
    monkeypatch.setattr(window, "_ask_setup", lambda reason: pytest.fail("must not ask in this mode"))
    window.toolchain = NOTHING
    assert window.offer_tool_setup_if_needed() is False
    assert window.offer_tool_setup("whatever") is False


def test_startup_offer_names_what_is_missing_and_opens_the_setup(window, asked, monkeypatch):
    window.offer_setup_enabled = True
    opened = []
    monkeypatch.setattr(window, "open_tool_setup", lambda: opened.append(True))
    window.toolchain = NOTHING
    asked["answer"] = "now"
    assert window.offer_tool_setup_if_needed() is True and opened == [True]
    assert "C / C++ compiler" in asked["reasons"][0] and "Python interpreter" in asked["reasons"][0]
    window.toolchain = Toolchain(gcc="/x/gcc", gxx=None, gdb="/x/gdb", python="/x/python")
    asked["reasons"].clear()
    window.offer_tool_setup_if_needed()
    assert "C / C++ compiler" in asked["reasons"][0] and "Python" not in asked["reasons"][0]


def test_no_offer_when_only_the_optional_debugger_is_missing(window, asked):
    window.offer_setup_enabled = True
    window.toolchain = Toolchain(gcc="/x/gcc", gxx="/x/g++", gdb=None, python="/x/python")
    assert window.offer_tool_setup_if_needed() is False and asked["reasons"] == []


def test_not_now_asks_again_next_time_but_dont_ask_again_is_remembered(window, asked, tmp_path):
    window.offer_setup_enabled = True
    window.toolchain = NOTHING
    asked["answer"] = "later"
    assert window.offer_tool_setup_if_needed() is False and len(asked["reasons"]) == 1
    window.offer_tool_setup_if_needed()
    assert len(asked["reasons"]) == 2                                            # "Not now" does not silence it

    asked["answer"] = "never"
    window.offer_tool_setup_if_needed()
    assert window.qs.value("setup/dont_ask", False, type=bool) is True
    assert "Help > Set Up Compiler" in window.statusBar().currentMessage()
    before = len(asked["reasons"])
    window.offer_tool_setup_if_needed()
    assert len(asked["reasons"]) == before                                       # silenced
    from miniide.main_window import MainWindow

    other = MainWindow(qsettings=QSettings(window.qs.fileName(), QSettings.Format.IniFormat), restore=False, offer_setup=True)
    other.toolchain = NOTHING
    other._ask_setup = lambda reason: pytest.fail("a new session must remember 'don't ask again'")
    assert other.offer_tool_setup_if_needed() is False
    other.close()


@pytest.mark.parametrize("button,expected", [("Set Up Now...", "now"), ("Not Now", "later"), ("Don't Ask Again", "never")])
def test_the_real_question_box_maps_buttons_to_answers(window, monkeypatch, button, expected):
    monkeypatch.setattr(QMessageBox, "exec", lambda self: 0)
    monkeypatch.setattr(QMessageBox, "clickedButton", lambda self: next(b for b in self.buttons() if b.text() == button))
    assert window._ask_setup("The tool was not found.") == expected


# --------------------------------------------------------------------------- when a build needs a missing compiler
def test_build_with_a_missing_compiler_explains_and_offers_the_setup(window, asked, tmp_path):
    window.offer_setup_enabled = True
    window.build_settings = BuildSettings(gcc_path=str(tmp_path / "nope"), gxx_path=str(tmp_path / "nope"))
    window.toolchain = Toolchain.detect(window.build_settings)
    window.open_file(write(tmp_path / "x.c", "int main(void){return 0;}\n"))
    window.build()
    text = window.console.plain_text()
    assert "was not found" in text and "Set Up Compiler & Python" in text
    assert asked["reasons"] == ["The tool needed for this build was not found."]


def test_project_build_with_a_missing_compiler_offers_the_setup_too(window, asked, tmp_path):
    window.offer_setup_enabled = True
    window.build_settings = BuildSettings(gcc_path=str(tmp_path / "nope"), gxx_path=str(tmp_path / "nope"))
    window.toolchain = Toolchain.detect(window.build_settings)
    window.open_project(make_demo(tmp_path / "p").path)
    window.build()
    assert "was not found" in window.console.plain_text() and len(asked["reasons"]) == 1


def test_other_toolchain_errors_do_not_trigger_the_offer(window, asked, tmp_path):
    window.offer_setup_enabled = True
    window.open_file(write(tmp_path / "x.h", "int x;\n"))                          # "Header files cannot be built on their own"
    window.build()
    assert "Header files cannot be built" in window.console.plain_text() and asked["reasons"] == []


def test_after_a_successful_setup_the_next_build_finds_the_compiler(window, asked, monkeypatch, tmp_path):
    """The build-time retry re-detects tools, so a compiler installed meanwhile is used without restarting."""
    window.build_settings = BuildSettings()
    window.toolchain = NOTHING                                                     # stale: pretend start-up found nothing
    window.open_file(write(tmp_path / "ok.py", "print('hi')\n"))
    window.build()                                                                 # python plan: the retry re-detects
    assert window.toolchain.python is not None


def test_missing_tool_messages_point_to_the_setup_entry():
    from miniide.toolchain import missing_tool_message

    for windows in (True, False):
        msg = missing_tool_message("gcc", windows)
        assert "Help > Set Up Compiler & Python" in msg and "Preferences" in msg
