"""Settings > Appearance: the dialog on its own, and what the main window does with its results."""
import json

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtGui import QColor, QFontDatabase, QPalette
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QColorDialog, QDialog

from miniide.appearance_dialog import TAB_COLORS, TAB_FONTS, AppearanceDialog
from miniide.fonts import DEFAULT_FONT_SIZE
from miniide.main_window import MainWindow
from miniide.settings import Appearance
from miniide.theme import (
    COLOR_FIELDS, CUSTOM, DARK, LIGHT, SYSTEM, THEMES, contrast_issues, theme_by_name, theme_from_json, theme_to_dict,
    theme_to_json, with_color,
)

OCEAN = theme_by_name("ocean")


def make(qapp, appearance=Appearance(), choice=SYSTEM, custom=None, system=LIGHT, current=None, tab=TAB_FONTS):
    dialog = AppearanceDialog(appearance, choice, custom, system, current, None, tab)
    dialog.show()
    QApplication.processEvents()
    return dialog


@pytest.fixture
def dialog(qapp):
    d = make(qapp)
    yield d
    d.close()


def choose(dialog, key):
    dialog.theme_combo.setCurrentIndex(dialog.theme_combo.findData(key))


def type_hex(row, text):
    row.hex.setFocus()
    row.hex.selectAll()
    QTest.keyClicks(row.hex, text)


def installed_family(not_this=""):
    return next(f for f in QFontDatabase.families() if f != not_this)


# ---------------------------------------------------------------- opening
class TestOpening:
    def test_shows_the_given_fonts(self, qapp):
        d = make(qapp, Appearance("", 14, 9))
        assert d.size_spin.value() == 14 and d.system_font_check.isChecked() and not d.font_combo.isEnabled()
        assert not d.follow_check.isChecked() and d.console_spin.value() == 9 and d.console_spin.isEnabled()
        d.close()

    def test_console_following_is_the_default(self, dialog):
        assert dialog.follow_check.isChecked() and not dialog.console_spin.isEnabled()
        assert dialog.console_spin.value() == dialog.size_spin.value() == DEFAULT_FONT_SIZE

    def test_a_chosen_family_is_selected(self, qapp):
        family = installed_family()
        d = make(qapp, Appearance(family, 12, 0))
        assert not d.system_font_check.isChecked() and d.font_combo.isEnabled()
        assert d.appearance().font_family == family
        d.close()

    @pytest.mark.parametrize("tab, index", [(TAB_FONTS, 0), (TAB_COLORS, 1)])
    def test_tab(self, qapp, tab, index):
        d = make(qapp, tab=tab)
        assert d.tabs.currentIndex() == index
        d.close()

    def test_the_theme_list(self, dialog):
        keys = [dialog.theme_combo.itemData(i) for i in range(dialog.theme_combo.count())]
        assert keys == [SYSTEM] + [t.name for t in THEMES] + [CUSTOM]
        assert dialog.theme_combo.itemText(0).startswith("System") and dialog.theme_combo.itemText(len(keys) - 1) == "Custom"

    @pytest.mark.parametrize("choice", [SYSTEM, "dark", "high-contrast", CUSTOM])
    def test_the_current_theme_is_preselected(self, qapp, choice):
        d = make(qapp, choice=choice, custom=OCEAN)
        assert d.theme_choice() == choice
        d.close()

    def test_an_unknown_choice_falls_back_to_the_first_entry(self, qapp):
        d = make(qapp, choice="nonsense")
        assert d.theme_choice() == SYSTEM
        d.close()

    def test_the_preview_is_a_read_only_highlighted_sample(self, dialog):
        assert dialog.preview.isReadOnly() and "count_words" in dialog.preview.toPlainText()
        assert dialog.preview._diag_lines == {18: "error", 14: "warning"}
        assert dialog.preview.textCursor().hasSelection()                      # so the selection colour is visible too
        assert not dialog.console_preview.stdin_row.isVisible()
        assert "error" in dialog.console_preview.plain_text()


# ---------------------------------------------------------------- fonts
class TestFonts:
    def test_the_size_reaches_the_preview(self, dialog):
        dialog.size_spin.setValue(20)
        assert dialog.preview.font().pointSize() == 20
        assert dialog.console_preview.view.font().pointSize() == 20          # the console follows by default
        assert dialog.appearance().font_size == 20

    def test_a_separate_console_size(self, dialog):
        dialog.follow_check.setChecked(False)
        assert dialog.console_spin.isEnabled()
        dialog.console_spin.setValue(8)
        dialog.size_spin.setValue(18)
        assert dialog.console_preview.view.font().pointSize() == 8 and dialog.preview.font().pointSize() == 18
        assert dialog.appearance() == Appearance("", 18, 8)
        dialog.follow_check.setChecked(True)
        assert dialog.appearance().console_font_size == 0 and dialog.console_preview.view.font().pointSize() == 18

    def test_a_family_can_be_chosen_and_the_system_font_restored(self, dialog):
        family = installed_family()
        dialog.system_font_check.setChecked(False)
        assert dialog.font_combo.isEnabled()
        dialog.font_combo.setCurrentFont(make_font_for(family))
        assert dialog.appearance().font_family == dialog.font_combo.currentFont().family()
        assert dialog.preview.font().family() == dialog.font_combo.currentFont().family()
        dialog.system_font_check.setChecked(True)
        assert dialog.appearance().font_family == "" and not dialog.font_combo.isEnabled()

    def test_a_family_that_is_not_installed_survives_an_untouched_dialog(self, qapp):
        d = make(qapp, Appearance("Surely Not Installed Mono", 11, 0))
        assert d.appearance().font_family == "Surely Not Installed Mono"
        d.close()

    def test_reset_fonts(self, qapp):
        d = make(qapp, Appearance(installed_family(), 30, 9))
        d._reset_fonts()
        assert d.appearance() == Appearance("", DEFAULT_FONT_SIZE, 0)
        d.close()

    def test_the_size_limits(self, dialog):
        dialog.size_spin.setValue(10_000)
        assert dialog.size_spin.value() == 40
        dialog.size_spin.setValue(-5)
        assert dialog.size_spin.value() == 6


def make_font_for(family):
    from miniide.fonts import make_font
    return make_font(family, 11)


# ---------------------------------------------------------------- colours: built-in themes
class TestShowingThemes:
    @pytest.mark.parametrize("theme", THEMES, ids=[t.name for t in THEMES])
    def test_a_built_in_theme_is_shown_read_only(self, dialog, theme):
        choose(dialog, theme.name)
        assert dialog.preview._theme is theme and dialog.console_preview.theme is theme
        for field, row in dialog.rows.items():
            assert row.color() == getattr(theme, field) and row.hex.text() == getattr(theme, field).name()
            assert not row.swatch.isEnabled() and not row.hex.isEnabled()
        assert not dialog.start_combo.isEnabled() and not dialog.copy_button.isEnabled()
        assert dialog.contrast_label.text() == "All colour pairs are easy to read." and dialog.contrast_list.isHidden()

    def test_system_shows_the_system_theme_given_by_the_window(self, qapp):
        d = make(qapp, choice=SYSTEM, system=DARK)
        assert d.preview._theme is DARK
        choose(d, "light")
        choose(d, SYSTEM)
        assert d.preview._theme is DARK
        d.close()

    def test_the_dialog_does_not_touch_the_application(self, qapp, dialog):
        before = QApplication.palette()
        for key in ("midnight", CUSTOM, "sepia"):
            choose(dialog, key)
        dialog.rows["keyword"].set_color(QColor("#ff00ff"))
        assert QApplication.palette() == before
        assert theme_by_name("sepia") is not None and theme_to_dict(theme_by_name("sepia")) == theme_to_dict(
            theme_from_json(theme_to_json(theme_by_name("sepia"))))


# ---------------------------------------------------------------- colours: the custom theme
class TestCustomTheme:
    def test_the_first_time_it_starts_as_a_copy_of_what_was_shown(self, qapp):
        d = make(qapp, choice="ocean")
        assert d.custom_theme() is None
        choose(d, CUSTOM)
        assert theme_to_dict(d.custom_theme()) == theme_to_dict(OCEAN)
        assert (d.custom_theme().name, d.custom_theme().title) == (CUSTOM, "Custom")
        assert all(row.swatch.isEnabled() and row.hex.isEnabled() for row in d.rows.values())
        assert d.start_combo.isEnabled() and d.copy_button.isEnabled()
        d.close()

    def test_editing_before_any_custom_theme_exists(self, qapp):
        """Regression: opened on Custom with nothing saved, the colour rows looked editable but ignored every edit."""
        d = make(qapp, choice=CUSTOM, custom=None, current=OCEAN, tab=TAB_COLORS)
        assert theme_to_dict(d.custom_theme()) == theme_to_dict(OCEAN)          # starts from what is on screen now
        assert all(row.swatch.isEnabled() and row.hex.isEnabled() for row in d.rows.values())
        type_hex(d.rows["keyword"], "#ff0055")
        assert d.custom_theme().keyword.name() == "#ff0055" and d.preview._theme.keyword.name() == "#ff0055"
        assert d.theme_choice() == CUSTOM
        d.close()

    def test_without_custom_the_result_is_none(self, dialog):
        choose(dialog, "dark")
        assert dialog.custom_theme() is None and dialog.theme_choice() == "dark"

    def test_a_saved_custom_theme_is_loaded(self, qapp):
        saved = with_color(theme_from_json(theme_to_json(DARK)), "keyword", QColor("#ff00aa"))
        d = make(qapp, choice=CUSTOM, custom=saved)
        assert d.rows["keyword"].color().name() == "#ff00aa" and d.preview._theme.keyword.name() == "#ff00aa"
        d.close()

    def test_typing_a_hex_value(self, qapp):
        d = make(qapp, choice=CUSTOM, custom=theme_from_json(theme_to_json(LIGHT)))
        row = d.rows["keyword"]
        type_hex(row, "#12ab34")
        assert row.color().name() == "#12ab34" and row.swatch.styleSheet().count("#12ab34") == 1
        assert d.custom_theme().keyword.name() == "#12ab34" and d.preview._theme.keyword.name() == "#12ab34"
        d.close()

    def test_half_typed_values_are_ignored_until_complete(self, qapp):
        d = make(qapp, choice=CUSTOM, custom=theme_from_json(theme_to_json(LIGHT)))
        row = d.rows["string"]
        original = row.color().name()
        type_hex(row, "#12ab")
        assert row.color().name() == original and d.custom_theme().string.name() == original
        QTest.keyClicks(row.hex, "34")
        assert d.custom_theme().string.name() == "#12ab34"
        d.close()

    def test_a_value_without_the_hash_works(self, qapp):
        d = make(qapp, choice=CUSTOM, custom=theme_from_json(theme_to_json(LIGHT)))
        type_hex(d.rows["number"], "00ff00")
        assert d.custom_theme().number.name() == "#00ff00"
        d.close()

    def test_characters_that_are_not_hex_cannot_be_typed(self, qapp):
        d = make(qapp, choice=CUSTOM, custom=theme_from_json(theme_to_json(LIGHT)))
        row = d.rows["number"]
        original = row.color().name()
        type_hex(row, "#zzzzzz")
        assert row.color().name() == original and "z" not in row.hex.text()
        d.close()

    def test_the_colour_chooser(self, qapp, monkeypatch):
        d = make(qapp, choice=CUSTOM, custom=theme_from_json(theme_to_json(LIGHT)))
        asked = {}

        def fake(initial, parent, title):
            asked.update(initial=QColor(initial).name(), title=title)
            return QColor("#abcdef")

        monkeypatch.setattr(QColorDialog, "getColor", staticmethod(fake))
        d.rows["comment"].swatch.click()
        assert asked["initial"] == LIGHT.comment.name() and "Comments" in asked["title"]
        assert d.custom_theme().comment.name() == "#abcdef" and d.rows["comment"].hex.text() == "#abcdef"
        d.close()

    def test_cancelling_the_colour_chooser_changes_nothing(self, qapp, monkeypatch):
        d = make(qapp, choice=CUSTOM, custom=theme_from_json(theme_to_json(LIGHT)))
        monkeypatch.setattr(QColorDialog, "getColor", staticmethod(lambda *a, **k: QColor()))
        d.rows["comment"].swatch.click()
        assert d.custom_theme().comment.name() == LIGHT.comment.name()
        d.close()

    def test_edits_survive_switching_away_and_back(self, qapp):
        d = make(qapp, choice=CUSTOM, custom=theme_from_json(theme_to_json(LIGHT)))
        type_hex(d.rows["keyword"], "#aa0011")
        choose(d, "dark")
        assert d.rows["keyword"].color() == DARK.keyword
        choose(d, CUSTOM)
        assert d.rows["keyword"].color().name() == "#aa0011"
        d.close()

    def test_built_in_themes_are_never_changed(self, qapp):
        before = {t.name: theme_to_dict(t) for t in THEMES}
        d = make(qapp, choice="dark")
        choose(d, CUSTOM)
        for field in COLOR_FIELDS:
            type_hex(d.rows[field], "#010203")
        assert {t.name: theme_to_dict(t) for t in THEMES} == before
        assert theme_to_dict(d.custom_theme()) == {field: "#010203" for field in COLOR_FIELDS}
        d.close()

    def test_copy_colours_from_a_built_in(self, qapp):
        d = make(qapp, choice=CUSTOM, custom=theme_from_json(theme_to_json(LIGHT)))
        d.start_combo.setCurrentIndex(d.start_combo.findData("ocean"))
        d.copy_button.click()
        assert theme_to_dict(d.custom_theme()) == theme_to_dict(OCEAN)
        assert d.rows["background"].color() == OCEAN.background and d.preview._theme.background == OCEAN.background
        d.close()

    def test_editing_a_row_while_a_built_in_is_shown_does_nothing(self, qapp):
        d = make(qapp, choice="dark")
        d._on_color_changed("keyword", QColor("#ffffff"))                    # cannot happen from the UI: rows are disabled
        assert d.custom_theme() is None and d.rows["keyword"].color() == DARK.keyword
        d.close()

    def test_every_colour_has_a_row(self, dialog):
        assert set(dialog.rows) == set(COLOR_FIELDS)


# ---------------------------------------------------------------- the contrast warnings
class TestContrastWarnings:
    def test_a_keyword_the_colour_of_the_background(self, qapp):
        d = make(qapp, choice=CUSTOM, custom=theme_from_json(theme_to_json(LIGHT)))
        type_hex(d.rows["keyword"], d.rows["background"].hex.text())
        issues = contrast_issues(d.custom_theme())
        assert issues and d.contrast_list.count() == len(issues) and not d.contrast_list.isHidden()
        assert any(d.contrast_list.item(i).text().startswith("Keywords on background") for i in range(d.contrast_list.count()))
        assert d.contrast_label.text().startswith(f"{len(issues)} colour pairs are hard to read")
        assert d.contrast_label.text().endswith("You can still use this theme.")
        d.close()

    def test_one_problem_is_worded_in_the_singular(self, qapp):
        d = make(qapp, choice=CUSTOM, custom=theme_from_json(theme_to_json(LIGHT)))
        type_hex(d.rows["gutter_fg"], d.rows["gutter_bg"].hex.text())
        assert d.contrast_list.count() == 1 and d.contrast_label.text().startswith("1 colour pair is hard to read")
        d.close()

    def test_fixing_the_colour_clears_the_warning(self, qapp):
        d = make(qapp, choice=CUSTOM, custom=theme_from_json(theme_to_json(LIGHT)))
        good = d.rows["keyword"].hex.text()
        type_hex(d.rows["keyword"], d.rows["background"].hex.text())
        assert d.contrast_list.count() > 0
        type_hex(d.rows["keyword"], good)
        assert d.contrast_list.count() == 0 and d.contrast_list.isHidden()
        assert d.contrast_label.text() == "All colour pairs are easy to read."
        d.close()

    def test_a_bad_theme_can_still_be_accepted(self, qapp):
        d = make(qapp, choice=CUSTOM, custom=theme_from_json(theme_to_json(LIGHT)))
        type_hex(d.rows["foreground"], d.rows["background"].hex.text())
        assert d.contrast_list.count() > 0
        d.accept()
        assert d.result() == QDialog.DialogCode.Accepted and d.custom_theme().foreground == d.custom_theme().background
        d.close()


# ---------------------------------------------------------------- the main window
@pytest.fixture
def scripted(monkeypatch):
    """Replace the dialog's event loop: ``scripted(edit, accept=True)`` runs ``edit(dialog)`` instead of showing it."""
    seen = []

    def install(edit=lambda d: None, accept=True):
        def fake_exec(self):
            seen.append(self)
            edit(self)
            return QDialog.DialogCode.Accepted if accept else QDialog.DialogCode.Rejected

        monkeypatch.setattr(AppearanceDialog, "exec", fake_exec)
        return seen

    return install


def new_window(tmp_path, name="s.ini"):
    return MainWindow(qsettings=QSettings(str(tmp_path / name), QSettings.Format.IniFormat), folder=tmp_path, restore=False)


def close(window):
    window.controller.stop()
    window.close()


def test_accepting_applies_fonts_theme_and_custom_colours(window, scripted, qapp):
    window.new_file("c")
    family = installed_family()

    def edit(d):
        d.system_font_check.setChecked(False)
        d.font_combo.setCurrentFont(make_font_for(family))
        d.size_spin.setValue(15)
        d.follow_check.setChecked(False)
        d.console_spin.setValue(9)
        choose(d, CUSTOM)
        type_hex(d.rows["background"], "#101820")
        type_hex(d.rows["keyword"], "#ff3366")

    scripted(edit)
    window.open_appearance()
    ed = window.current_editor()
    assert window.appearance.font_size == 15 and window.appearance.console_font_size == 9
    assert ed.font().pointSize() == 15 and window.console.view.font().pointSize() == 9
    assert window.theme_choice == CUSTOM and window.theme.background.name() == "#101820"
    assert ed._theme.keyword.name() == "#ff3366" and window.console.theme.background.name() == "#101820"
    assert qapp.palette().color(QPalette.ColorRole.Base).name() == "#101820"
    assert window.theme_actions[CUSTOM].isChecked()
    assert json.loads(window.qs.value("ui/custom_theme"))["keyword"] == "#ff3366" and window.qs.value("ui/theme") == CUSTOM


def test_cancelling_changes_nothing(window, scripted, qapp):
    window.new_file("c")
    window.set_theme("sepia")
    before_palette, before_appearance = QApplication.palette(), window.appearance

    def edit(d):
        d.size_spin.setValue(33)
        choose(d, "midnight")

    scripted(edit, accept=False)
    window.open_appearance()
    assert window.appearance == before_appearance and window.theme_choice == "sepia" and window.custom_theme is None
    assert QApplication.palette() == before_palette and window.theme_actions["sepia"].isChecked()
    assert window.current_editor().font().pointSize() == before_appearance.font_size


def test_the_settings_menu_opens_the_dialog_on_the_fonts_tab_with_the_current_values(window, scripted):
    window.set_appearance(Appearance("", 17, 10))
    window.set_theme("ocean")
    seen = scripted(lambda d: None, accept=False)
    assert window.act_appearance in window.menus["Settings"].actions()
    window.act_appearance.trigger()
    d = seen[-1]
    assert d.tabs.currentIndex() == 0 and d.size_spin.value() == 17 and d.console_spin.value() == 10
    assert d.theme_choice() == "ocean"


def test_edit_custom_theme_opens_the_colours_tab_with_custom_selected(window, scripted):
    seen = scripted(lambda d: None, accept=False)
    assert window.act_edit_custom in window.menus["Theme"].actions()
    window.act_edit_custom.trigger()
    d = seen[-1]
    assert d.tabs.currentIndex() == 1 and d.theme_choice() == CUSTOM


def test_the_custom_menu_entry_makes_one_when_there_is_none(window, scripted):
    def edit(d):
        assert d.theme_choice() == CUSTOM and d.tabs.currentIndex() == 1
        type_hex(d.rows["background"], "#223344")

    scripted(edit)
    window.theme_actions[CUSTOM].trigger()
    assert window.theme_choice == CUSTOM and window.theme.background.name() == "#223344"


def test_cancelling_the_first_custom_theme_restores_the_menu_check(window, scripted):
    scripted(lambda d: None, accept=False)
    window.set_theme("dark")
    window.theme_actions[CUSTOM].trigger()
    assert window.theme_choice == "dark" and window.custom_theme is None
    assert window.theme_actions["dark"].isChecked() and not window.theme_actions[CUSTOM].isChecked()


def test_with_a_saved_custom_theme_the_menu_entry_just_switches(window, scripted):
    seen = scripted(lambda d: None, accept=False)
    window.set_custom_theme(with_color(theme_from_json(theme_to_json(DARK)), "background", QColor("#202530")))
    window.theme_actions[CUSTOM].trigger()
    assert not seen and window.theme_choice == CUSTOM and window.theme.background.name() == "#202530"


def test_custom_cannot_be_chosen_when_there_is_none(window):
    window.set_theme(CUSTOM)
    assert window.theme_choice == SYSTEM and window.qs.value("ui/theme") == SYSTEM


def test_editing_the_active_custom_theme_updates_everything(window, scripted):
    window.new_file("c")
    window.set_custom_theme(theme_from_json(theme_to_json(LIGHT)))
    window.set_theme(CUSTOM)
    scripted(lambda d: type_hex(d.rows["string"], "#00aa55"))
    window.open_appearance(TAB_COLORS)
    assert window.current_editor()._theme.string.name() == "#00aa55" and window.theme.string.name() == "#00aa55"


def test_the_toggle_works_from_a_custom_theme(window):
    window.set_custom_theme(theme_from_json(theme_to_json(DARK)))
    window.set_theme(CUSTOM)
    window.toggle_theme()
    assert window.theme is LIGHT
    window.set_custom_theme(theme_from_json(theme_to_json(LIGHT)))
    window.set_theme(CUSTOM)
    window.toggle_theme()
    assert window.theme is DARK


def test_a_theme_with_poor_contrast_is_still_applied(window):
    bad = theme_from_json(theme_to_json(LIGHT))
    bad = with_color(bad, "foreground", bad.background)
    window.set_custom_theme(bad)
    window.set_theme(CUSTOM)
    assert window.theme_choice == CUSTOM and window.theme.foreground == window.theme.background


def test_everything_is_remembered_for_the_next_start(qapp, tmp_path, scripted):
    first = new_window(tmp_path)
    family = installed_family()

    def edit(d):
        d.system_font_check.setChecked(False)
        d.font_combo.setCurrentFont(make_font_for(family))
        d.size_spin.setValue(13)
        choose(d, CUSTOM)
        type_hex(d.rows["background"], "#0a1b2c")

    scripted(edit)
    first.open_appearance()
    first.qs.sync()
    close(first)
    second = new_window(tmp_path)
    try:
        assert second.theme_choice == CUSTOM and second.theme.background.name() == "#0a1b2c"
        assert second.appearance.font_size == 13 and second.appearance.font_family
        assert second.console.theme.background.name() == "#0a1b2c" and second.theme_actions[CUSTOM].isChecked()
        assert qapp.palette().color(QPalette.ColorRole.Base).name() == "#0a1b2c"
        second.new_file("py")
        assert second.current_editor()._theme.background.name() == "#0a1b2c"
    finally:
        close(second)


@pytest.mark.parametrize("stored", ["not json", "[]", "{", "", "42"])
def test_a_damaged_custom_theme_in_the_settings_means_system(qapp, tmp_path, stored):
    qs = QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)
    qs.setValue("ui/theme", CUSTOM)
    qs.setValue("ui/custom_theme", stored)
    qs.sync()
    w = new_window(tmp_path)
    try:
        assert w.custom_theme is None and w.theme_choice == SYSTEM
    finally:
        close(w)


def test_a_partly_damaged_custom_theme_is_repaired(qapp, tmp_path):
    qs = QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)
    qs.setValue("ui/theme", CUSTOM)
    qs.setValue("ui/custom_theme", json.dumps({"background": "#123456", "keyword": "banana", "string": 7}))
    qs.sync()
    w = new_window(tmp_path)
    try:
        assert w.theme_choice == CUSTOM and w.theme.background.name() == "#123456"
        assert w.theme.keyword == LIGHT.keyword and w.theme.string == LIGHT.string      # the base is Light
    finally:
        close(w)


def test_the_real_dialog_runs_inside_the_window(window, monkeypatch):
    """Without scripting exec(): open the dialog for real and close it with OK."""
    from PySide6.QtCore import QTimer

    def accept_soon():
        for widget in QApplication.topLevelWidgets():
            if isinstance(widget, AppearanceDialog) and widget.isVisible():
                widget.size_spin.setValue(21)
                widget.accept()

    QTimer.singleShot(150, accept_soon)
    window.open_appearance()
    assert window.appearance.font_size == 21
