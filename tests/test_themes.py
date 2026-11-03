"""Themes: contrast rules for every built-in theme, the application palette, switching in the main window."""
from collections import Counter

import pytest
from PySide6.QtGui import QColor, QIcon, QPalette, QTextCursor
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QStyleFactory

from conftest import wait_until
from miniide.theme import (
    DARK, HIGH_CONTRAST, LIGHT, SYSTEM, THEMES, AppTheming, contrast_ratio, message_color, mix, palette_for_theme,
    relative_luminance, theme_by_name, theme_for_palette, tinted_icon, toggle_icon, toggle_partner,
)

TOKENS = ("keyword", "type_", "builtin", "function", "string", "number", "preproc")
IDS = [t.name for t in THEMES]


def ratio(theme, a, b):
    return contrast_ratio(getattr(theme, a), getattr(theme, b))


# ---------------------------------------------------------------- the colour maths
class TestColourMaths:
    def test_extremes(self):
        assert contrast_ratio(QColor("#000000"), QColor("#ffffff")) == pytest.approx(21.0)
        assert contrast_ratio(QColor("#336699"), QColor("#336699")) == pytest.approx(1.0)

    def test_known_value(self):
        assert contrast_ratio(QColor("#777777"), QColor("#ffffff")) == pytest.approx(4.48, abs=0.02)

    def test_symmetric(self):
        a, b = QColor("#123456"), QColor("#fedcba")
        assert contrast_ratio(a, b) == contrast_ratio(b, a)

    def test_luminance_ordering(self):
        assert relative_luminance(QColor("#000000")) == 0
        assert relative_luminance(QColor("#ffffff")) == pytest.approx(1.0)
        assert relative_luminance(QColor("#00ff00")) > relative_luminance(QColor("#ff0000")) > relative_luminance(QColor("#0000ff"))

    def test_mix(self):
        assert mix(QColor("#000000"), QColor("#ffffff"), 0).name() == "#000000"
        assert mix(QColor("#000000"), QColor("#ffffff"), 1).name() == "#ffffff"
        assert mix(QColor("#000000"), QColor("#ffffff"), 0.5).name() == "#808080"


# ---------------------------------------------------------------- the built-in themes
class TestBuiltInThemes:
    def test_the_set(self):
        assert IDS == ["light", "dark", "sepia", "ocean", "midnight", "high-contrast"]
        assert len({t.title for t in THEMES}) == len(THEMES)
        assert all(t.name == t.name.lower() and " " not in t.name for t in THEMES)

    def test_lookup(self):
        assert theme_by_name("ocean").title == "Ocean"
        assert theme_by_name("nope") is None and theme_by_name(SYSTEM) is None

    def test_light_and_dark_flags(self):
        assert {t.name for t in THEMES if t.is_dark} == {"dark", "ocean", "midnight", "high-contrast"}

    def test_every_theme_is_different(self):
        palettes = {tuple(getattr(t, f).name() for f in ("background", "foreground", "keyword", "string", "selection")) for t in THEMES}
        assert len(palettes) == len(THEMES)

    @pytest.mark.parametrize("theme", THEMES, ids=IDS)
    def test_text_contrast(self, theme):
        high = theme is HIGH_CONTRAST
        assert ratio(theme, "foreground", "background") >= (12 if high else 7)
        assert ratio(theme, "foreground", "current_line") >= (12 if high else 6.5)
        assert ratio(theme, "foreground", "selection") >= (7 if high else 4.5)
        assert ratio(theme, "foreground", "gutter_bg") >= 7

    @pytest.mark.parametrize("theme", THEMES, ids=IDS)
    @pytest.mark.parametrize("token", TOKENS)
    def test_syntax_colours_are_readable(self, theme, token):
        high = theme is HIGH_CONTRAST
        assert ratio(theme, token, "background") >= (7 if high else 4.5), token
        assert ratio(theme, token, "current_line") >= (7 if high else 4.0), token
        assert ratio(theme, token, "selection") >= 3.0, token

    @pytest.mark.parametrize("theme", THEMES, ids=IDS)
    def test_comments_are_subdued_but_readable(self, theme):
        high = theme is HIGH_CONTRAST
        assert ratio(theme, "comment", "background") >= (7 if high else 3.0)
        assert ratio(theme, "comment", "current_line") >= 3.0
        assert ratio(theme, "comment", "background") < ratio(theme, "foreground", "background")      # still reads as a comment

    @pytest.mark.parametrize("theme", THEMES, ids=IDS)
    def test_diagnostic_colours(self, theme):
        assert ratio(theme, "error", "background") >= 4.5          # the console prints errors in this colour
        assert ratio(theme, "warning", "background") >= 3.0
        assert ratio(theme, "error", "gutter_bg") >= 3.0 and ratio(theme, "warning", "gutter_bg") >= 3.0

    @pytest.mark.parametrize("theme", THEMES, ids=IDS)
    def test_gutter_numbers(self, theme):
        assert ratio(theme, "gutter_fg", "gutter_bg") >= (4.5 if theme is HIGH_CONTRAST else 3.0)

    @pytest.mark.parametrize("theme", THEMES, ids=IDS)
    def test_selection_and_current_line_are_visible(self, theme):
        assert ratio(theme, "selection", "background") >= 1.25
        assert ratio(theme, "selection", "current_line") >= 1.2         # a selection on the current line still shows
        assert ratio(theme, "current_line", "background") > 1.0

    def test_toggle_partner(self):
        assert toggle_partner(LIGHT) is DARK and toggle_partner(DARK) is LIGHT
        for theme in THEMES:
            assert toggle_partner(theme).is_dark != theme.is_dark

    def test_theme_for_palette(self):
        assert theme_for_palette(palette_for_theme(DARK)) is DARK
        assert theme_for_palette(palette_for_theme(LIGHT)) is LIGHT
        assert theme_for_palette(palette_for_theme(theme_by_name("sepia"))) is LIGHT
        assert theme_for_palette(palette_for_theme(theme_by_name("ocean"))) is DARK


# ---------------------------------------------------------------- the application palette
class TestApplicationPalette:
    @pytest.mark.parametrize("theme", THEMES, ids=IDS)
    def test_palette_follows_the_theme(self, theme):
        pal = palette_for_theme(theme)
        R = QPalette.ColorRole
        assert pal.color(R.Base) == theme.background and pal.color(R.Text) == theme.foreground
        assert pal.color(R.Highlight) == theme.selection
        assert pal.color(R.Window).name() == theme.gutter_bg.name()

    @pytest.mark.parametrize("theme", THEMES, ids=IDS)
    def test_palette_text_is_readable(self, theme):
        pal = palette_for_theme(theme)
        R = QPalette.ColorRole
        c = pal.color
        assert contrast_ratio(c(R.WindowText), c(R.Window)) >= 7
        assert contrast_ratio(c(R.ButtonText), c(R.Button)) >= 7
        assert contrast_ratio(c(R.Text), c(R.Base)) >= 7
        assert contrast_ratio(c(R.HighlightedText), c(R.Highlight)) >= 4.5
        assert contrast_ratio(c(R.Link), c(R.Base)) >= 4.5
        assert contrast_ratio(c(R.Link), c(R.Window)) >= 4.5
        assert contrast_ratio(c(R.PlaceholderText), c(R.Base)) >= 3.0
        assert contrast_ratio(c(R.ToolTipText), c(R.ToolTipBase)) >= 7

    @pytest.mark.parametrize("theme", THEMES, ids=IDS)
    def test_disabled_text_is_dimmer_but_still_visible(self, theme):
        pal = palette_for_theme(theme)
        R, G = QPalette.ColorRole, QPalette.ColorGroup
        disabled = pal.color(G.Disabled, R.WindowText)
        window = pal.color(R.Window)
        assert 1.8 <= contrast_ratio(disabled, window) < contrast_ratio(pal.color(R.WindowText), window)

    @pytest.mark.parametrize("theme", THEMES, ids=IDS)
    @pytest.mark.parametrize("kind", ["error", "ok"])
    def test_message_colours_are_readable_on_every_theme(self, theme, kind):
        pal = palette_for_theme(theme)
        colour = QColor(message_color(kind, pal))
        assert contrast_ratio(colour, pal.color(QPalette.ColorRole.Window)) >= 4.5
        assert contrast_ratio(colour, pal.color(QPalette.ColorRole.Base)) >= 4.5

    def test_toggle_icon_draws_a_half_filled_circle(self, qapp):
        icon = toggle_icon(QColor("#ff0000"), 32)
        img = icon.pixmap(32, 32).toImage()
        assert not img.isNull()
        left = img.pixelColor(10, 16)                     # inside the filled half
        right = img.pixelColor(22, 16)                    # inside the empty half
        assert left.alpha() == 255 and left.red() == 255
        assert right.alpha() == 0
        assert img.pixelColor(0, 0).alpha() == 0

    def test_toggle_icon_uses_the_given_colour(self, qapp):
        img = toggle_icon(QColor("#00ff00")).pixmap(32, 32).toImage()
        assert img.pixelColor(10, 16).green() == 255 and img.pixelColor(10, 16).red() == 0


# ---------------------------------------------------------------- AppTheming
class TestAppTheming:
    def test_apply_changes_style_and_palette(self, qapp):
        theming = AppTheming(qapp)
        got = theming.apply(DARK)
        assert got is DARK and theming.customised
        assert qapp.style().objectName().lower() == "fusion"
        assert qapp.palette().color(QPalette.ColorRole.Base) == DARK.background
        assert qapp.palette().color(QPalette.ColorRole.Window).name() == DARK.gutter_bg.name()

    def test_switching_between_themes(self, qapp):
        theming = AppTheming(qapp)
        for theme in THEMES:
            theming.apply(theme)
            assert qapp.palette().color(QPalette.ColorRole.Highlight) == theme.selection

    def test_system_restores_the_original_look(self, qapp):
        original = QPalette(qapp.palette())
        style = qapp.style().objectName()
        theming = AppTheming(qapp)
        theming.apply(theme_by_name("sepia"))
        theming.apply(DARK)
        got = theming.apply(None)
        assert not theming.customised
        assert qapp.style().objectName() == style
        assert qapp.palette() == original
        assert got is theme_for_palette(original)

    def test_system_without_any_change_touches_nothing(self, qapp):
        original = QPalette(qapp.palette())
        theming = AppTheming(qapp)
        assert theming.apply(None) is theme_for_palette(original)
        assert qapp.palette() == original and not theming.customised
        assert qapp.property("miniideBasePalette") is None                  # nothing was even remembered

    def test_the_original_is_remembered_once_for_every_helper(self, qapp):
        original = QPalette(qapp.palette())
        AppTheming(qapp).apply(DARK)
        AppTheming(qapp).apply(LIGHT)                                       # another instance must not remember "dark"
        AppTheming(qapp).apply(None)
        assert qapp.palette() == original

    def test_a_native_style_is_replaced_and_brought_back(self, qapp):
        if "Windows" not in QStyleFactory.keys():
            pytest.skip("no second style available")
        qapp.setStyle("Windows")
        base_style = qapp.style().objectName()
        theming = AppTheming(qapp)
        theming.apply(DARK)
        assert qapp.style().objectName().lower() == "fusion"
        assert qapp.palette().color(QPalette.ColorRole.Base) == DARK.background     # palette survived the style change
        theming.apply(None)
        assert qapp.style().objectName() == base_style

    def test_os_scheme_flip_while_a_fixed_theme_was_active(self, qapp, monkeypatch):
        monkeypatch.setattr(AppTheming, "current_scheme", staticmethod(lambda: "light"))
        theming = AppTheming(qapp)
        theming.apply(DARK)                                                 # remembers: the OS was light
        monkeypatch.setattr(AppTheming, "current_scheme", staticmethod(lambda: "dark"))
        got = theming.apply(None)                                           # ... but the OS is dark now
        assert got is DARK
        assert qapp.palette().color(QPalette.ColorRole.Window).name() == DARK.gutter_bg.name()

    def test_current_scheme_is_a_known_word(self, qapp):
        assert AppTheming.current_scheme() in ("dark", "light", "unknown")


# ---------------------------------------------------------------- the main window
SAMPLE = "#include <stdio.h>\nint main(void) {\n    return 0;  // done\n}\n"


@pytest.fixture
def c_window(window):
    window.new_file("c")
    window.current_editor().setPlainText(SAMPLE)
    window.current_editor().document().setModified(False)
    return window


def test_default_is_the_system_look_and_nothing_is_changed(window, qapp):
    assert window.theme_choice == SYSTEM
    assert window.theming.customised is False
    assert qapp.palette() == qapp._test_baseline[1]
    assert window.theme is theme_for_palette(qapp.palette())
    assert not window.qs.contains("ui/theme")                        # nothing written until the user chooses


@pytest.mark.parametrize("theme", THEMES, ids=IDS)
def test_set_theme_reaches_every_part(c_window, qapp, theme):
    w = c_window
    w.set_theme(theme.name)
    assert w.theme is theme and w.theme_choice == theme.name
    ed = w.current_editor()
    assert ed._theme is theme and ed.highlighter._theme is theme
    assert ed._popup.theme is theme
    assert w.console.theme is theme
    assert qapp.palette().color(QPalette.ColorRole.Base) == theme.background
    assert ed.palette().color(QPalette.ColorRole.Base) == theme.background
    assert w.qs.value("ui/theme") == theme.name
    assert w.theme_actions[theme.name].isChecked()
    assert sum(a.isChecked() for a in w.theme_actions.values()) == 1


def test_all_open_editors_are_updated_and_keep_their_text(c_window):
    w = c_window
    w.new_file("py")
    w.current_editor().setPlainText("print('x')\n")
    w.set_theme("midnight")
    assert [e._theme.name for e in w.editors()] == ["midnight", "midnight"]
    assert [e.toPlainText() for e in w.editors()] == [SAMPLE, "print('x')\n"]
    assert w.editors()[0].document().isModified() is False             # a theme change is not an edit


def test_editors_opened_later_use_the_current_theme(c_window):
    c_window.set_theme("ocean")
    c_window.new_file("cpp")
    assert c_window.current_editor()._theme.name == "ocean"


def test_the_editor_is_really_painted_in_the_theme_colours(c_window):
    ed = c_window.current_editor()
    ed.resize(640, 240)
    for name in ("light", "ocean", "high-contrast"):
        theme = theme_by_name(name)
        c_window.set_theme(name)
        QApplication.processEvents()
        img = ed.viewport().grab().toImage()
        counts = Counter(img.pixelColor(x, y).name() for x in range(img.width()) for y in range(img.height()))
        assert counts.most_common(1)[0][0] == theme.background.name()                 # the page itself
        assert theme.current_line.name() in counts                                    # the highlighted cursor line
        assert theme.type_.name() in counts and theme.preproc.name() in counts        # `int` / `void` and `#include`


def test_toggle_switches_between_light_and_dark(c_window):
    w = c_window
    w.set_theme("light")
    w.toggle_theme()
    assert w.theme is DARK
    w.toggle_theme()
    assert w.theme is LIGHT
    w.set_theme("sepia")
    w.toggle_theme()
    assert w.theme is DARK                          # sepia is light, so the toggle goes dark
    w.set_theme("ocean")
    w.toggle_theme()
    assert w.theme is LIGHT


def test_toggle_action_has_the_shortcut_and_an_icon(window):
    assert window.act_toggle_theme.shortcut().toString() == "Ctrl+Shift+T"
    assert not window.act_toggle_theme.icon().isNull()


def test_toggle_action_triggers_a_switch_and_the_icon_follows(window):
    window.set_theme("light")
    before = window.act_toggle_theme.icon().pixmap(32, 32).toImage().pixelColor(10, 16)
    window.act_toggle_theme.trigger()
    assert window.theme is DARK
    after = window.act_toggle_theme.icon().pixmap(32, 32).toImage().pixelColor(10, 16)
    assert before.name() == LIGHT.foreground.name() and after.name() == DARK.foreground.name()   # redrawn in the text colour


def test_toggle_button_sits_in_the_menu_bar_corner_icon_only(window):
    button = window.menuBar().cornerWidget(Qt.Corner.TopRightCorner)
    assert button is window.theme_button and button.defaultAction() is window.act_toggle_theme
    assert button.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly
    window.show()
    QApplication.processEvents()
    assert button.isVisible() and window.menuBar().rect().contains(button.geometry())     # never in an overflow menu
    before = window.theme
    button.click()
    assert window.theme is not before and window.theme.is_dark != before.is_dark


@pytest.mark.parametrize("theme", THEMES, ids=IDS)
def test_toolbar_glyphs_are_visible_on_every_theme(window, theme):
    window.set_theme(theme.name)
    for act in (window.act_run, window.act_build_run, window.act_stop):
        img = act.icon().pixmap(32, 32).toImage()
        solid = {img.pixelColor(x, y).name() for x in range(32) for y in range(32) if img.pixelColor(x, y).alpha() == 255}
        assert solid == {theme.foreground.name()}                 # a flat silhouette in the text colour
        assert contrast_ratio(theme.foreground, palette_for_theme(theme).color(QPalette.ColorRole.Window)) >= 7


def test_disabled_toolbar_glyphs_are_dimmed(window):
    window.set_theme("high-contrast")
    icon = window.act_stop.icon()
    normal = icon.pixmap(32, 32, QIcon.Mode.Normal).toImage()
    disabled = icon.pixmap(32, 32, QIcon.Mode.Disabled).toImage()

    def strongest(img):
        return max(img.pixelColor(x, y).alpha() for x in range(32) for y in range(32))

    assert strongest(normal) == 255 and 0 < strongest(disabled) < 150


def test_tinted_icon_keeps_the_shape(qapp):
    from PySide6.QtWidgets import QStyle
    original = qapp.style().standardIcon(QStyle.StandardPixmap.SP_MediaPlay).pixmap(32, 32).toImage()
    tinted = tinted_icon(qapp.style().standardIcon(QStyle.StandardPixmap.SP_MediaPlay), QColor("#00ff00")).pixmap(32, 32).toImage()
    for x in range(32):
        for y in range(32):
            assert tinted.pixelColor(x, y).alpha() == original.pixelColor(x, y).alpha()
            if tinted.pixelColor(x, y).alpha() == 255:
                assert tinted.pixelColor(x, y).name() == "#00ff00"


def test_theme_menu(window):
    view, theme_menu = window.menus["View"], window.menus["Theme"]
    assert theme_menu.title() == "&Theme" and theme_menu.menuAction() in view.actions()
    choices = [a for a in theme_menu.actions() if a.isCheckable()]
    assert [a.text() for a in choices] == ["System (follow the OS)", "Light", "Dark", "Sepia", "Ocean", "Midnight",
                                           "High Contrast", "Custom"]
    assert [a.isChecked() for a in choices] == [True] + [False] * 7
    assert theme_menu.actions()[-1] is window.act_edit_custom and theme_menu.actions()[-2].isSeparator()
    choices[3].trigger()                                           # choose Sepia from the menu
    assert window.theme.name == "sepia" and choices[3].isChecked() and not choices[0].isChecked()
    assert any(a.text() == "Toggle &Light / Dark Theme" for a in view.actions())


def test_menu_follows_the_toggle(window):
    window.set_theme("light")
    window.toggle_theme()
    assert window.theme_actions["dark"].isChecked() and not window.theme_actions["light"].isChecked()


def test_unknown_theme_falls_back_to_system(window):
    window.set_theme("dark")
    window.set_theme("no-such-theme")
    assert window.theme_choice == SYSTEM and window.qs.value("ui/theme") == SYSTEM
    assert window.theme_actions[SYSTEM].isChecked()


def test_choosing_system_restores_the_native_look(c_window, qapp):
    window = c_window
    original = QPalette(qapp.palette())
    window.set_theme("midnight")
    assert qapp.palette() != original
    window.set_theme(SYSTEM)
    assert qapp.palette() == original and window.theme is theme_for_palette(original)
    assert window.current_editor()._theme is window.theme and window.console.theme is window.theme


def test_theme_is_remembered_between_runs(qapp, tmp_path):
    from PySide6.QtCore import QSettings

    from miniide.main_window import MainWindow

    ini = str(tmp_path / "s.ini")
    first = MainWindow(qsettings=QSettings(ini, QSettings.Format.IniFormat), folder=tmp_path, restore=False)
    first.set_theme("ocean")
    first.qs.sync()
    first.controller.stop()
    first.close()
    second = MainWindow(qsettings=QSettings(ini, QSettings.Format.IniFormat), folder=tmp_path, restore=False)
    try:
        assert second.theme_choice == "ocean" and second.theme.name == "ocean"
        assert second.theme_actions["ocean"].isChecked()
        assert second.console.theme.name == "ocean"
        second.new_file("c")
        assert second.current_editor()._theme.name == "ocean"
        assert qapp.palette().color(QPalette.ColorRole.Base) == theme_by_name("ocean").background
    finally:
        second.controller.stop()
        second.close()


def test_garbage_in_the_settings_file_means_system(qapp, tmp_path):
    from PySide6.QtCore import QSettings

    from miniide.main_window import MainWindow

    ini = tmp_path / "s.ini"
    qs = QSettings(str(ini), QSettings.Format.IniFormat)
    qs.setValue("ui/theme", "☃ not a theme")
    qs.sync()
    w = MainWindow(qsettings=QSettings(str(ini), QSettings.Format.IniFormat), folder=tmp_path, restore=False)
    try:
        assert w.theme_choice == SYSTEM
    finally:
        w.controller.stop()
        w.close()


def test_os_colour_scheme_change_is_followed_only_in_system_mode(window, qapp):
    window.set_theme("sepia")
    window._on_system_scheme_changed()
    QApplication.processEvents()
    assert window.theme.name == "sepia"                                  # a fixed choice is never overridden
    window.set_theme(SYSTEM)
    qapp.setPalette(palette_for_theme(DARK))                             # pretend the OS has just gone dark
    window._on_system_scheme_changed()
    assert wait_until(lambda: window.theme is DARK, timeout=3)
    assert window.qs.value("ui/theme") == SYSTEM                         # following the OS is not a new choice


# ---------------------------------------------------------------- the console
def kind_color(console, text_start):
    cur = QTextCursor(console.view.document())
    cur.setPosition(text_start + 1)
    return cur.charFormat().foreground().color()


def test_console_uses_the_theme_colours(window):
    c = window.console
    window.set_theme("ocean")
    c.append_text("plain\n", "out")
    c.append_text("oops\n", "error")
    c.append_text("note\n", "status")
    c.append_text("typed\n", "input")
    ocean = theme_by_name("ocean")
    assert kind_color(c, 0) == ocean.foreground
    assert kind_color(c, 6) == ocean.error
    assert kind_color(c, 11) == ocean.function
    assert kind_color(c, 16) == ocean.string
    assert c.view.palette().color(QPalette.ColorRole.Base) == ocean.background


def test_old_console_output_is_recoloured_when_the_theme_changes(window):
    c = window.console
    window.set_theme("light")
    c.append_text("fine\n", "out")
    c.append_text("broken\n", "error")
    c.append_text("fine again\n", "out")
    text = c.plain_text()
    window.set_theme("high-contrast")
    assert c.plain_text() == text
    assert kind_color(c, 0) == HIGH_CONTRAST.foreground
    assert kind_color(c, 5) == HIGH_CONTRAST.error
    assert kind_color(c, 12) == HIGH_CONTRAST.foreground
    window.set_theme("sepia")
    assert kind_color(c, 5) == theme_by_name("sepia").error and c.plain_text() == text


def test_console_clear_forgets_the_history(window):
    c = window.console
    c.append_text("old\n", "error")
    c.clear()
    window.set_theme("dark")
    assert c.plain_text() == ""
    c.append_text("new\n")
    window.set_theme("light")
    assert c.plain_text() == "new\n"


def history_text(console):
    return "".join("".join(parts) for _kind, parts in console._history)


def test_console_history_is_bounded_for_one_long_stream(window):
    import miniide.panels as panels

    c = window.console
    chunk = "x" * 50_000 + "\n"
    for _ in range(panels._HISTORY_CHARS // len(chunk) + 20):          # all the same kind: one growing entry
        c.append_text(chunk, "out")
    assert c._history_chars <= panels._HISTORY_CHARS
    assert c._history_chars == len(history_text(c)) > panels._HISTORY_CHARS - 2 * len(chunk)
    window.set_theme("dark")                                            # re-colouring what is left still works
    assert c.plain_text() == history_text(c) and c.plain_text().endswith(chunk)


def test_console_history_keeps_the_newest_output(window):
    import miniide.panels as panels

    c = window.console
    for i in range(20_000):
        c.append_text(f"{i:06d} " + "y" * 193 + "\n")                  # 200 chars each, about 4 million in total
    kept = history_text(c)
    assert len(kept) <= panels._HISTORY_CHARS
    assert len(kept) == panels._HISTORY_CHARS                              # exactly the newest two million characters
    lines = kept.split("\n")[1:-1]                                         # the first line may be cut in half
    numbers = [int(line[:6]) for line in lines]
    assert numbers == list(range(numbers[0], 20_000)) and numbers[0] > 9_000   # nothing missing, nothing reordered


def test_console_history_trims_a_single_giant_write(window):
    import miniide.panels as panels

    c = window.console
    big = "a" * (panels._HISTORY_CHARS + 1000) + "END"
    c.append_text(big, "error")
    kept = history_text(c)
    assert len(kept) == panels._HISTORY_CHARS and kept.endswith("END")
    c.append_text("\nmore", "out")                                          # 5 more characters: only 5 are forgotten
    kept = history_text(c)
    assert kept.endswith("END\nmore") and len(kept) == panels._HISTORY_CHARS and kept.startswith("a" * 1000)
    assert [kind for kind, _ in c._history] == ["error", "out"]


def test_console_history_trims_across_kinds(window):
    import miniide.panels as panels

    c = window.console
    piece = ("z" * 999 + "\n") * 100                                    # 100,000 characters in 100 lines
    for i in range(30):
        c.append_text(piece, "error" if i % 2 else "out")              # alternating kinds: many entries
    assert c._history_chars == panels._HISTORY_CHARS == len(history_text(c))
    assert all(parts for _kind, parts in c._history)                    # no empty entries left behind
    assert c._history[-1][0] == "error" and c._history[0][0] == "out"   # the 20 newest pieces survive
    assert len(c._history) == 20


def test_a_long_unbroken_line_does_not_freeze_the_console(window):
    """Regression: with word-wrap at word boundaries Qt took ~30 s to show 600 KB without a space or newline."""
    import time

    window.show()
    window.output_dock.show()
    QApplication.processEvents()
    started = time.perf_counter()
    for _ in range(6):
        window.console.append_text("z" * 100_000)
        QApplication.processEvents()
    assert time.perf_counter() - started < 8


def test_console_scroll_position_stays_at_the_bottom(window):
    c = window.console
    window.show()
    for i in range(400):
        c.append_text(f"line {i}\n")
    bar = c.view.verticalScrollBar()
    assert bar.value() == bar.maximum()
    window.set_theme("midnight")
    assert bar.value() >= bar.maximum() - 4


def test_ansi_escape_codes_are_still_stripped(window):
    window.console.append_text("\x1b[31mred\x1b[0m\n")
    assert window.console.plain_text() == "red\n"
    window.set_theme("dark")
    assert window.console.plain_text() == "red\n"


def test_empty_appends_are_ignored(window):
    window.console.append_text("")
    window.console.append_text("\x1b[0m")
    assert len(window.console._history) == 0
