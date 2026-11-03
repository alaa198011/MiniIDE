"""Code completion in the editor widget: typing, keys, snippets, headers, comments, Ctrl+Space."""
import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QTextCursor
from PySide6.QtTest import QTest

from miniide.editor import CodeEditor
from miniide.theme import DARK
from miniide.toolchain import Language

K = Qt.Key
CTRL = Qt.KeyboardModifier.ControlModifier


def make(qapp, language=Language.C, text="", size=(700, 420)):
    ed = CodeEditor()
    ed.resize(*size)
    ed.set_language(language)
    ed.setPlainText(text)
    ed.moveCursor(QTextCursor.MoveOperation.End)
    ed.show()
    ed.setFocus()
    qapp.processEvents()
    return ed


@pytest.fixture
def c_editor(qapp):
    ed = make(qapp)
    yield ed
    ed.close()


@pytest.fixture
def cpp_editor(qapp):
    ed = make(qapp, Language.CPP)
    yield ed
    ed.close()


@pytest.fixture
def py_editor(qapp):
    ed = make(qapp, Language.PYTHON)
    yield ed
    ed.close()


def type_(ed, text):
    QTest.keyClicks(ed, text)


def press(ed, key, mods=Qt.KeyboardModifier.NoModifier):
    QTest.keyClick(ed, key, mods)


# ---------------------------------------------------------------- opening and closing
def test_popup_opens_after_two_letters(c_editor):
    type_(c_editor, "p")
    assert not c_editor.is_completing
    type_(c_editor, "r")
    assert c_editor.is_completing
    assert "printf" in c_editor.completion_keys()


def test_enter_accepts_and_does_not_insert_a_newline(c_editor):
    type_(c_editor, "prin")
    assert c_editor.completion_keys()[0] == "printf"
    press(c_editor, K.Key_Return)
    assert c_editor.toPlainText() == "printf"
    assert not c_editor.is_completing


def test_tab_accepts_too(c_editor):
    type_(c_editor, "strle")
    press(c_editor, K.Key_Tab)
    assert c_editor.toPlainText() == "strlen"


def test_keypad_enter_accepts(c_editor):
    type_(c_editor, "strle")
    press(c_editor, K.Key_Enter, Qt.KeyboardModifier.KeypadModifier)
    assert c_editor.toPlainText() == "strlen"


def test_escape_closes_and_keeps_the_text(c_editor):
    type_(c_editor, "pri")
    press(c_editor, K.Key_Escape)
    assert not c_editor.is_completing and c_editor.toPlainText() == "pri"


def test_navigation_with_arrows_wraps(c_editor):
    type_(c_editor, "str")
    keys = c_editor.completion_keys()
    assert len(keys) > 3
    press(c_editor, K.Key_Down)
    press(c_editor, K.Key_Down)
    assert c_editor._popup.current_row() == 2
    press(c_editor, K.Key_Up)
    assert c_editor._popup.current_row() == 1
    press(c_editor, K.Key_Up)
    press(c_editor, K.Key_Up)
    assert c_editor._popup.current_row() == len(keys) - 1
    press(c_editor, K.Key_Return)
    assert c_editor.toPlainText().startswith(keys[-1])


def test_page_keys_move_by_a_page_and_clamp(c_editor):
    type_(c_editor, "s")
    type_(c_editor, "t")
    n = len(c_editor.completion_keys())
    assert n > 10
    press(c_editor, K.Key_PageDown)
    assert c_editor._popup.current_row() == c_editor._popup.page_size()
    for _ in range(n):
        press(c_editor, K.Key_PageDown)
    assert c_editor._popup.current_row() == n - 1
    press(c_editor, K.Key_PageUp)
    assert c_editor._popup.current_row() < n - 1


@pytest.mark.parametrize("char", [" ", "(", ";", ")", ",", "\t"])
def test_non_word_characters_close_the_popup_and_type_normally(c_editor, char):
    type_(c_editor, "pri")
    assert c_editor.is_completing
    if char == "\t":
        return                                    # Tab accepts - covered above
    type_(c_editor, char)
    assert not c_editor.is_completing
    assert c_editor.toPlainText() == "pri" + char


def test_typing_narrows_the_list(c_editor):
    type_(c_editor, "str")
    before = len(c_editor.completion_keys())
    type_(c_editor, "n")
    after = c_editor.completion_keys()
    assert 0 < len(after) < before and all(k.lower().startswith("strn") for k in after)


def test_closes_when_nothing_matches(c_editor):
    type_(c_editor, "pri")
    type_(c_editor, "qzx")
    assert not c_editor.is_completing


def test_backspace_keeps_the_list_until_the_word_is_gone(c_editor):
    type_(c_editor, "pri")
    press(c_editor, K.Key_Backspace)
    assert c_editor.is_completing and "printf" in c_editor.completion_keys()
    press(c_editor, K.Key_Backspace)
    press(c_editor, K.Key_Backspace)
    assert not c_editor.is_completing and c_editor.toPlainText() == ""


def test_arrow_left_right_close_the_popup(c_editor):
    type_(c_editor, "pri")
    press(c_editor, K.Key_Left)
    assert not c_editor.is_completing


def test_click_in_the_editor_closes_the_popup(c_editor):
    type_(c_editor, "pri")
    QTest.mouseClick(c_editor.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(300, 300))
    assert not c_editor.is_completing


def test_prefix_case_is_replaced(c_editor):
    type_(c_editor, "PRIN")
    assert c_editor.is_completing
    press(c_editor, K.Key_Return)
    assert c_editor.toPlainText() == "printf"


def test_accept_is_one_undo_step(c_editor):
    type_(c_editor, "prin")
    press(c_editor, K.Key_Return)
    c_editor.undo()
    assert c_editor.toPlainText() == "prin"


def test_accepting_in_the_middle_of_a_line(c_editor):
    c_editor.setPlainText("x = ;")
    cur = c_editor.textCursor()
    cur.setPosition(4)
    c_editor.setTextCursor(cur)
    type_(c_editor, "strl")
    press(c_editor, K.Key_Return)
    assert c_editor.toPlainText() == "x = strlen;"


def test_click_on_an_entry_inserts_it(c_editor):
    type_(c_editor, "strle")
    lst = c_editor._popup._list
    item = lst.item(0)
    QTest.mouseClick(lst.viewport(), Qt.MouseButton.LeftButton, pos=lst.visualItemRect(item).center())
    assert c_editor.toPlainText() == "strlen"
    assert not c_editor.is_completing
    assert c_editor.hasFocus()


# ---------------------------------------------------------------- snippets
def test_snippet_expands_with_caret_inside(c_editor):
    type_(c_editor, "main")
    assert c_editor.completion_keys() == ["main"]
    press(c_editor, K.Key_Return)
    text = c_editor.toPlainText()
    assert text.startswith("int main(void) {") and text.rstrip().endswith("}")
    cur = c_editor.textCursor()
    assert cur.blockNumber() == 1 and cur.block().text().strip() == ""


def test_snippet_keeps_the_indentation(c_editor):
    c_editor.setPlainText("void f(void) {\n    ")
    c_editor.moveCursor(QTextCursor.MoveOperation.End)
    type_(c_editor, "whil")
    press(c_editor, K.Key_Return)
    lines = c_editor.toPlainText().split("\n")
    assert lines[1] == "    while () {"
    assert lines[2].startswith("        ") and lines[3] == "    }"
    assert c_editor.textCursor().blockNumber() == 1                      # caret is inside the parentheses
    assert c_editor.textCursor().positionInBlock() == len("    while (")


def test_the_plain_keyword_is_one_key_down_from_the_snippet(c_editor):
    type_(c_editor, "whil")
    kinds = [c.kind for c in c_editor._popup.candidates if c.key == "while"]
    assert kinds == ["snippet", "keyword"]
    press(c_editor, K.Key_Down)
    press(c_editor, K.Key_Return)
    assert c_editor.toPlainText() == "while"


def test_python_snippet(py_editor):
    type_(py_editor, "def")
    keys = py_editor.completion_keys()
    assert "def" in keys
    press(py_editor, K.Key_Return)
    assert py_editor.toPlainText().startswith("def ")
    assert py_editor.textCursor().position() > 0


# ---------------------------------------------------------------- headers, directives, scopes
def test_include_list_opens_on_the_bracket(c_editor):
    type_(c_editor, "#include <")
    keys = c_editor.completion_keys()
    assert "stdio.h" in keys and "stdlib.h" in keys


def test_include_completion_adds_the_closing_bracket(c_editor):
    type_(c_editor, "#include <stdi")
    assert "stdio.h" in c_editor.completion_keys()
    while c_editor.completion_keys()[c_editor._popup.current_row()] != "stdio.h":
        press(c_editor, K.Key_Down)
    press(c_editor, K.Key_Return)
    assert c_editor.toPlainText() == "#include <stdio.h>"
    assert c_editor.textCursor().atBlockEnd()


def test_include_with_quotes(c_editor):
    type_(c_editor, '#include "std')
    assert "stdio.h" in c_editor.completion_keys()


def test_include_with_an_existing_closing_bracket(c_editor):
    c_editor.setPlainText("#include <>")
    cur = c_editor.textCursor()
    cur.setPosition(len("#include <"))
    c_editor.setTextCursor(cur)
    type_(c_editor, "math")
    press(c_editor, K.Key_Return)
    assert c_editor.toPlainText() == "#include <math.h>"
    assert c_editor.textCursor().atBlockEnd()


def test_cpp_headers(cpp_editor):
    type_(cpp_editor, "#include <iostr")
    assert cpp_editor.completion_keys() == ["iostream"]


def test_directive_completion(c_editor):
    type_(c_editor, "#")
    assert "include" in c_editor.completion_keys()
    type_(c_editor, "ifn")
    press(c_editor, K.Key_Return)
    assert c_editor.toPlainText() == "#ifndef"


def test_std_scope(cpp_editor):
    type_(cpp_editor, "std::co")
    assert "cout" in cpp_editor.completion_keys()
    chosen = cpp_editor._popup.current_candidate().key
    press(cpp_editor, K.Key_Return)
    assert cpp_editor.toPlainText() == "std::" + chosen


def test_std_scope_opens_on_the_second_colon(cpp_editor):
    type_(cpp_editor, "std::")
    assert cpp_editor.is_completing
    assert {"cout", "vector", "string"} <= set(cpp_editor.completion_keys())


def test_python_import(py_editor):
    from miniide.languages import PY_MODULES

    type_(py_editor, "import su")
    expected = [m for m in PY_MODULES if m.startswith("su")]
    assert expected
    assert sorted(py_editor.completion_keys()) == sorted(expected)
    press(py_editor, K.Key_Return)
    assert py_editor.toPlainText() == "import " + sorted(expected, key=str.lower)[0]


# ---------------------------------------------------------------- words from the file
def test_words_from_the_same_file(c_editor):
    c_editor.setPlainText("int counter_value = 1;\n")
    c_editor.moveCursor(QTextCursor.MoveOperation.End)
    type_(c_editor, "coun")
    assert "counter_value" in c_editor.completion_keys()
    press(c_editor, K.Key_Return)
    assert c_editor.toPlainText().endswith("counter_value")


def test_the_half_typed_word_is_not_offered(c_editor):
    type_(c_editor, "zzqword")
    type_(c_editor, " ")
    type_(c_editor, "zzq")
    assert c_editor.completion_keys() == ["zzqword"]


def test_words_follow_the_file_when_it_changes(c_editor):
    c_editor.setPlainText("alpha_one = 1\n")
    c_editor.moveCursor(QTextCursor.MoveOperation.End)
    type_(c_editor, "alp")
    assert c_editor.completion_keys() == ["alpha_one"]
    press(c_editor, K.Key_Escape)
    c_editor.setPlainText("beta_two = 1\nalp")
    c_editor.moveCursor(QTextCursor.MoveOperation.End)
    type_(c_editor, "h")
    assert not c_editor.is_completing                                     # old word is gone, no stale cache


# ---------------------------------------------------------------- where it must stay quiet
@pytest.mark.parametrize("text", ["// pri", "int x; // pri", 'puts("pri', "char c = 'pri", "/* pri"])
def test_quiet_in_comments_and_strings(c_editor, text):
    type_(c_editor, text)
    assert not c_editor.is_completing


def test_quiet_inside_a_multiline_block_comment(c_editor):
    c_editor.setPlainText("/* start of a comment\n")
    c_editor.moveCursor(QTextCursor.MoveOperation.End)
    type_(c_editor, "pri")
    assert not c_editor.is_completing
    c_editor.setPlainText("/* done */\n")
    c_editor.moveCursor(QTextCursor.MoveOperation.End)
    type_(c_editor, "pri")
    assert c_editor.is_completing


def test_quiet_inside_a_python_docstring(py_editor):
    py_editor.setPlainText('def f():\n    """doc\n')
    py_editor.moveCursor(QTextCursor.MoveOperation.End)
    type_(py_editor, "pri")
    assert not py_editor.is_completing
    py_editor.setPlainText("def f():\n    '''doc\n")
    py_editor.moveCursor(QTextCursor.MoveOperation.End)
    type_(py_editor, "pri")
    assert not py_editor.is_completing


def test_quiet_in_python_comment(py_editor):
    type_(py_editor, "x = 1  # pri")
    assert not py_editor.is_completing


def test_quiet_while_typing_a_number(c_editor):
    type_(c_editor, "x = 12")
    assert not c_editor.is_completing


def test_quiet_with_a_selection(c_editor):
    c_editor.setPlainText("print")
    c_editor.selectAll()
    assert not c_editor.show_completions(manual=True)
    assert not c_editor.is_completing


def test_quiet_when_read_only(c_editor):
    c_editor.setReadOnly(True)
    assert not c_editor.show_completions(manual=True)


def test_quiet_for_unknown_file_types_while_typing(qapp):
    ed = make(qapp, Language.UNKNOWN)
    type_(ed, "print")
    assert not ed.is_completing
    ed.close()


def test_switching_language_closes_the_popup(c_editor):
    type_(c_editor, "pri")
    c_editor.set_language(Language.PYTHON)
    assert not c_editor.is_completing


# ---------------------------------------------------------------- manual completion and the toggle
def test_ctrl_space_opens_the_list(c_editor):
    c_editor.set_auto_complete(False)
    type_(c_editor, "str")
    assert not c_editor.is_completing
    press(c_editor, K.Key_Space, CTRL)
    assert c_editor.is_completing and "strlen" in c_editor.completion_keys()
    assert c_editor.toPlainText() == "str"


def test_ctrl_space_inserts_a_single_match_immediately(c_editor):
    type_(c_editor, "uint8")
    press(c_editor, K.Key_Space, CTRL)
    assert c_editor.toPlainText() == "uint8_t"
    assert not c_editor.is_completing


def test_ctrl_space_on_an_empty_line_offers_keywords_and_snippets(c_editor):
    press(c_editor, K.Key_Space, CTRL)
    assert c_editor.is_completing
    assert "while" in c_editor.completion_keys() and "main" in c_editor.completion_keys()


def test_ctrl_space_with_nothing_to_offer(c_editor):
    type_(c_editor, "qzxqzx")
    press(c_editor, K.Key_Space, CTRL)
    assert not c_editor.is_completing and c_editor.toPlainText() == "qzxqzx"


def test_plain_space_still_types_a_space(c_editor):
    press(c_editor, K.Key_Space)
    assert c_editor.toPlainText() == " "


def test_toggle_off_stops_the_popup_and_closes_an_open_one(c_editor):
    type_(c_editor, "pri")
    assert c_editor.is_completing
    c_editor.set_auto_complete(False)
    assert not c_editor.is_completing and not c_editor.auto_complete
    type_(c_editor, "n")
    assert not c_editor.is_completing
    c_editor.set_auto_complete(True)
    type_(c_editor, "t")
    assert c_editor.is_completing


def test_enter_and_tab_behave_normally_without_a_popup(c_editor):
    type_(c_editor, "if (x) {")
    press(c_editor, K.Key_Return)
    assert c_editor.toPlainText() == "if (x) {\n    "
    press(c_editor, K.Key_Tab)
    assert c_editor.toPlainText() == "if (x) {\n" + " " * 8


# ---------------------------------------------------------------- the popup widget
def test_popup_is_placed_inside_the_viewport(c_editor):
    type_(c_editor, "str")
    pop = c_editor._popup
    assert c_editor.viewport().rect().contains(pop.geometry())


def test_popup_flips_above_near_the_bottom(qapp):
    ed = make(qapp, text="\n" * 30, size=(700, 260))
    ed.moveCursor(QTextCursor.MoveOperation.End)
    type_(ed, "str")
    pop = ed._popup
    cursor_rect = ed.cursorRect()
    assert pop.isVisible()
    assert pop.geometry().bottom() <= cursor_rect.top() + 2
    assert ed.viewport().rect().contains(pop.geometry())
    ed.close()


def test_popup_shrinks_when_the_editor_is_short(qapp):
    ed = make(qapp, text="\n" * 30, size=(700, 150))
    ed.moveCursor(QTextCursor.MoveOperation.End)
    type_(ed, "str")
    pop = ed._popup
    assert pop.isVisible() and len(pop.candidates) > 9
    assert ed.viewport().rect().contains(pop.geometry())
    assert pop.geometry().bottom() <= ed.cursorRect().top()
    assert pop.height() < 9 * (pop.fontMetrics().height() + 6)
    ed.close()


def test_popup_below_the_cursor_when_there_is_room(qapp):
    ed = make(qapp, size=(700, 420))
    type_(ed, "str")
    assert ed._popup.geometry().top() > ed.cursorRect().bottom()
    ed.close()


def test_popup_shows_the_signature_of_the_selected_entry(c_editor):
    type_(c_editor, "strle")
    assert "strlen" in c_editor._popup._detail.text()
    assert not c_editor._popup._detail.isHidden()


def test_popup_follows_the_theme(c_editor):
    type_(c_editor, "str")
    pop = c_editor._popup
    assert pop.theme.name == "light"
    c_editor.apply_theme(DARK)
    assert pop.theme is DARK
    img = pop.grab().toImage()
    # the selected first row is painted with the theme's selection colour
    assert img.pixelColor(4, 6).name() == DARK.selection.name()
    # an unselected row uses the background
    assert img.pixelColor(4, 6 + 2 * (pop.fontMetrics().height() + 6)).name() == DARK.background.name()


def test_popup_never_takes_focus(c_editor):
    type_(c_editor, "pri")
    assert c_editor.hasFocus()
    assert not c_editor._popup.hasFocus()
    type_(c_editor, "n")
    assert c_editor.toPlainText() == "prin"


def test_font_size_change_updates_the_popup(c_editor):
    c_editor.set_font_size(18)
    assert c_editor._popup.font().pointSize() == 18


def test_popup_is_wide_enough_for_the_longest_signature(cpp_editor):
    type_(cpp_editor, "std::co")
    pop = cpp_editor._popup
    text = pop._detail.text()
    assert text == "std::ostream cout - standard output" or text.endswith("standard output")
    assert not text.endswith("\u2026")                                           # nothing was cut off
    assert pop._detail.fontMetrics().horizontalAdvance(text) <= pop.width()


def test_a_very_long_detail_is_elided_with_the_full_text_in_the_tooltip(c_editor):
    from miniide.completion import Candidate

    pop = c_editor._popup
    long_text = "int very_long(" + ", ".join(f"int argument_number_{i}" for i in range(40)) + ")"
    pop.set_candidates([Candidate("very_long", "very_long", "very_long", "function", long_text)])
    assert pop._detail.text().endswith("\u2026") and len(pop._detail.text()) < len(long_text)
    assert pop._detail.toolTip() == long_text
    assert pop.width() <= 560                                                    # capped, not as wide as the text


def test_popup_without_any_detail_has_no_strip(c_editor):
    from miniide.completion import Candidate

    pop = c_editor._popup
    pop.set_candidates([Candidate("alpha", "alpha", "alpha", "word", "")])
    assert pop._detail.isHidden()
