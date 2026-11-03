"""Fonts and zoom: settings, the actions and shortcuts, Ctrl + mouse wheel, console and editors staying in step."""
import pytest
from PySide6.QtCore import QPoint, QPointF, QSettings, Qt
from PySide6.QtGui import QFont, QFontDatabase, QKeySequence, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from miniide.fonts import DEFAULT_FONT_SIZE, MAX_FONT_SIZE, MIN_FONT_SIZE, clamp_size, make_font
from miniide.main_window import MainWindow
from miniide.settings import Appearance, load_appearance, save_appearance


def ini(tmp_path, name="s.ini"):
    return QSettings(str(tmp_path / name), QSettings.Format.IniFormat)


def wheel(widget, delta, modifiers=Qt.KeyboardModifier.ControlModifier):
    event = QWheelEvent(QPointF(10, 10), QPointF(10, 10), QPoint(0, 0), QPoint(0, delta), Qt.MouseButton.NoButton,
                        modifiers, Qt.ScrollPhase.NoScrollPhase, False)
    QApplication.sendEvent(widget, event)
    return event


@pytest.fixture
def two_editors(window, tmp_path):
    (tmp_path / "a.c").write_text("int a;\n")
    (tmp_path / "b.py").write_text("b = 1\n")
    return window.open_file(tmp_path / "a.c"), window.open_file(tmp_path / "b.py")


def other_family():
    families = QFontDatabase.families()
    assert families, "this machine has no fonts at all"
    return next((f for f in families if f != QFont().family()), families[0])


# ---------------------------------------------------------------- helpers and stored settings
class TestFontHelpers:
    def test_clamp(self):
        assert [clamp_size(n) for n in (-5, 0, 5, 6, 11, 40, 41, 999)] == [6, 6, 6, 6, 11, 40, 40, 40]
        assert (MIN_FONT_SIZE, MAX_FONT_SIZE, DEFAULT_FONT_SIZE) == (6, 40, 11)

    def test_default_family_is_the_system_fixed_font(self, qapp):
        font = make_font("", 13)
        assert font.pointSize() == 13 and font.styleHint() == QFont.StyleHint.Monospace
        assert font.family() == QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont).family()

    def test_a_named_family_and_clamped_size(self, qapp):
        family = other_family()
        font = make_font(family, 99)
        assert font.family() == family and font.pointSize() == MAX_FONT_SIZE


class TestStoredAppearance:
    def test_defaults(self, tmp_path):
        a = load_appearance(ini(tmp_path))
        assert a == Appearance("", DEFAULT_FONT_SIZE, 0) and a.console_size == DEFAULT_FONT_SIZE

    def test_round_trip(self, tmp_path):
        qs = ini(tmp_path)
        save_appearance(qs, Appearance("Some Mono", 15, 9))
        qs.sync()
        again = load_appearance(ini(tmp_path))
        assert again == Appearance("Some Mono", 15, 9) and again.console_size == 9

    def test_console_follows_the_editor_when_zero(self):
        assert Appearance("", 17, 0).console_size == 17 and Appearance("", 17, 8).console_size == 8

    @pytest.mark.parametrize("raw, editor, console", [
        ("abc", DEFAULT_FONT_SIZE, 0), ("", DEFAULT_FONT_SIZE, 0), (None, DEFAULT_FONT_SIZE, 0),
        ("1e3", DEFAULT_FONT_SIZE, 0), ("12.5", DEFAULT_FONT_SIZE, 0), ("-3", MIN_FONT_SIZE, 0),
        ("999", MAX_FONT_SIZE, MAX_FONT_SIZE), ("0", MIN_FONT_SIZE, 0), ([], DEFAULT_FONT_SIZE, 0),
    ])
    def test_garbage_sizes_are_repaired(self, tmp_path, raw, editor, console):
        qs = ini(tmp_path)
        qs.setValue("editor/font_size", raw)
        qs.setValue("console/font_size", raw)
        a = load_appearance(qs)
        assert (a.font_size, a.console_font_size) == (editor, console)

    def test_a_string_size_from_the_ini_file_is_understood(self, tmp_path):
        qs = ini(tmp_path)
        qs.setValue("editor/font_size", "14")
        assert load_appearance(qs).font_size == 14

    def test_non_text_family_is_ignored(self, tmp_path):
        qs = ini(tmp_path)
        qs.setValue("editor/font_family", 42)
        assert load_appearance(qs).font_family == ""

    def test_normalised(self):
        assert Appearance("  Mono  ", 3, 99).normalised() == Appearance("Mono", 6, 40)
        assert Appearance("", 11, 0).normalised().console_font_size == 0


# ---------------------------------------------------------------- zoom in the window
class TestZoom:
    def test_zoom_changes_editors_and_console(self, window, two_editors):
        a, b = two_editors
        before = a.font().pointSize()
        window.zoom(+3)
        assert window.font_size == before + 3
        assert a.font().pointSize() == b.font().pointSize() == window.font_size
        assert window.console.view.font().pointSize() == window.font_size

    def test_limits(self, window):
        window.zoom(+100)
        assert window.font_size == MAX_FONT_SIZE
        window.zoom(-100)
        assert window.font_size == MIN_FONT_SIZE
        assert "6 pt" in window.statusBar().currentMessage()

    def test_reset(self, window, two_editors):
        window.zoom(+8)
        window.reset_zoom()
        assert window.font_size == DEFAULT_FONT_SIZE
        assert all(e.font().pointSize() == DEFAULT_FONT_SIZE for e in two_editors)
        assert window.console.view.font().pointSize() == DEFAULT_FONT_SIZE

    def test_zoom_is_remembered_at_once_not_only_on_exit(self, window):
        window.zoom(+4)
        window.qs.sync()
        assert int(window.qs.value("editor/font_size")) == DEFAULT_FONT_SIZE + 4

    def test_the_next_start_uses_the_remembered_size(self, qapp, tmp_path):
        first = MainWindow(qsettings=ini(tmp_path), folder=tmp_path, restore=False)
        first.zoom(+5)
        first.qs.sync()
        first.controller.stop()
        first.close()
        second = MainWindow(qsettings=ini(tmp_path), folder=tmp_path, restore=False)
        try:
            assert second.font_size == DEFAULT_FONT_SIZE + 5
            assert second.console.view.font().pointSize() == DEFAULT_FONT_SIZE + 5
            second.new_file("c")
            assert second.current_editor().font().pointSize() == DEFAULT_FONT_SIZE + 5
        finally:
            second.controller.stop()
            second.close()

    def test_new_editors_start_at_the_current_size(self, window):
        window.zoom(+2)
        window.new_file("c")
        assert window.current_editor().font().pointSize() == DEFAULT_FONT_SIZE + 2

    def test_the_completion_list_follows(self, window):
        window.new_file("c")
        ed = window.current_editor()
        window.zoom(+6)
        assert ed._popup.font().pointSize() == ed.font().pointSize() == DEFAULT_FONT_SIZE + 6

    def test_gutter_width_follows_the_font(self, window):
        window.new_file("c")
        ed = window.current_editor()
        before = ed.line_number_width()
        window.zoom(+10)
        assert ed.line_number_width() > before

    def test_message_in_the_status_bar(self, window):
        window.zoom(+1)
        assert window.statusBar().currentMessage() == f"Font size: {DEFAULT_FONT_SIZE + 1} pt"
        window.reset_zoom()
        assert window.statusBar().currentMessage() == f"Font size: {DEFAULT_FONT_SIZE} pt (default)"


class TestShortcuts:
    def keys(self, action):
        return {s.toString() for s in action.shortcuts()}

    def test_ctrl_equals_zooms_in_as_well_as_ctrl_plus(self, window):
        assert {"Ctrl++", "Ctrl+="} <= self.keys(window.act_zoom_in)
        assert "Ctrl+-" in self.keys(window.act_zoom_out)
        assert self.keys(window.act_zoom_reset) == {"Ctrl+0"}

    def test_no_other_action_uses_those_keys(self, window):
        wanted = {QKeySequence("Ctrl+="), QKeySequence("Ctrl+0"), QKeySequence("Ctrl+-")}
        for action in window.findChildren(type(window.act_zoom_in)):
            if action in (window.act_zoom_in, window.act_zoom_out, window.act_zoom_reset):
                continue
            assert not wanted & set(action.shortcuts()), action.text()

    def test_the_menu_lists_all_three(self, window):
        view = window.menus["View"]
        assert [window.act_zoom_in, window.act_zoom_out, window.act_zoom_reset] == [
            a for a in view.actions() if a in (window.act_zoom_in, window.act_zoom_out, window.act_zoom_reset)]

    def test_real_key_presses_reach_the_actions(self, window):
        window.new_file("c")
        window.show()
        window.activateWindow()
        QTest.qWaitForWindowActive(window, 2000)
        ed = window.current_editor()
        ed.setFocus()
        start = window.font_size
        QTest.keyClick(ed, Qt.Key.Key_Equal, Qt.KeyboardModifier.ControlModifier)
        assert window.font_size == start + 1
        QTest.keyClick(ed, Qt.Key.Key_Minus, Qt.KeyboardModifier.ControlModifier)
        assert window.font_size == start
        QTest.keyClick(ed, Qt.Key.Key_Plus, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
        QTest.keyClick(ed, Qt.Key.Key_0, Qt.KeyboardModifier.ControlModifier)
        assert window.font_size == DEFAULT_FONT_SIZE


class TestMouseWheel:
    def test_ctrl_wheel_zooms_every_editor(self, window, two_editors):
        a, b = two_editors
        before = window.font_size
        event = wheel(a.viewport(), +120)
        assert event.isAccepted()
        assert window.font_size == before + 1 and b.font().pointSize() == before + 1
        wheel(a.viewport(), -120)
        wheel(a.viewport(), -120)
        assert window.font_size == before - 1

    def test_the_wheel_zoom_is_remembered(self, window, two_editors):
        wheel(two_editors[0].viewport(), +240)
        window.qs.sync()
        assert int(window.qs.value("editor/font_size")) == DEFAULT_FONT_SIZE + 2

    def test_touchpad_sized_steps_add_up(self, window, two_editors):
        ed = two_editors[0]
        before = window.font_size
        for _ in range(3):
            wheel(ed.viewport(), +40)
        assert window.font_size == before + 1                                  # 3 x 40 = one notch
        wheel(ed.viewport(), -40)
        wheel(ed.viewport(), +40)
        assert window.font_size == before + 1                                  # back and forth does not drift

    def test_a_plain_wheel_scrolls_and_does_not_zoom(self, window, tmp_path):
        ed = window.open_file(_long_file(tmp_path))
        window.show()
        ed.resize(500, 200)
        QApplication.processEvents()
        before, scroll = window.font_size, ed.verticalScrollBar().value()
        wheel(ed.viewport(), -240, Qt.KeyboardModifier.NoModifier)
        assert window.font_size == before and ed.verticalScrollBar().value() > scroll

    def test_ctrl_wheel_does_not_use_qts_own_zoom(self, window, two_editors):
        a = two_editors[0]
        before = a.font().pointSize()
        wheel(a.viewport(), +120)
        assert a.font().pointSize() == before + 1                              # once, not twice (Qt's zoom would add another)

    def test_wheel_zoom_closes_a_completion_list(self, window):
        window.new_file("c")
        ed = window.current_editor()
        window.show()
        ed.setFocus()
        QTest.keyClicks(ed, "str")
        assert ed.is_completing
        wheel(ed.viewport(), +120)
        assert not ed.is_completing


def _long_file(tmp_path):
    path = tmp_path / "long.c"
    path.write_text("".join(f"int v{i};\n" for i in range(400)))
    return path


# ---------------------------------------------------------------- applying other fonts
class TestSetAppearance:
    def test_family_reaches_editors_console_and_the_popup(self, window, two_editors):
        family = other_family()
        window.set_appearance(Appearance(family, 14, 0))
        for ed in two_editors:
            assert ed.font().family() == family and ed.font().pointSize() == 14
            assert ed._popup.font().family() == family
        assert window.console.view.font().family() == family and window.console.view.font().pointSize() == 14

    def test_a_separate_console_size_does_not_follow_the_zoom(self, window, two_editors):
        window.set_appearance(Appearance("", 12, 9))
        window.zoom(+4)
        assert window.font_size == 16 and window.console.view.font().pointSize() == 9
        assert all(e.font().pointSize() == 16 for e in two_editors)

    def test_back_to_following(self, window):
        window.set_appearance(Appearance("", 12, 9))
        window.set_appearance(Appearance("", 12, 0))
        assert window.console.view.font().pointSize() == 12

    def test_values_are_repaired_before_use(self, window):
        window.set_appearance(Appearance("  ", 500, -4))
        assert window.appearance == Appearance("", MAX_FONT_SIZE, 0)

    def test_new_editors_get_the_family(self, window):
        family = other_family()
        window.set_appearance(Appearance(family, 13, 0))
        window.new_file("py")
        assert window.current_editor().font().family() == family

    def test_everything_is_remembered(self, qapp, tmp_path):
        family = other_family()
        w = MainWindow(qsettings=ini(tmp_path), folder=tmp_path, restore=False)
        w.set_appearance(Appearance(family, 16, 10))
        w.qs.sync()
        w.controller.stop()
        w.close()
        again = MainWindow(qsettings=ini(tmp_path), folder=tmp_path, restore=False)
        try:
            assert again.appearance == Appearance(family, 16, 10)
            assert again.console.view.font().family() == family and again.console.view.font().pointSize() == 10
        finally:
            again.controller.stop()
            again.close()

    def test_the_editor_font_is_a_real_font_change_not_just_a_size(self, window, two_editors):
        a = two_editors[0]
        w_before = a.fontMetrics().horizontalAdvance("M")
        window.set_appearance(Appearance("", 30, 0))
        assert a.fontMetrics().horizontalAdvance("M") > w_before
        assert a.tabStopDistance() == pytest.approx(4 * a.fontMetrics().horizontalAdvance(" "))
