import pytest
from PySide6.QtGui import QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtCore import Qt

from miniide.editor import CodeEditor
from miniide.toolchain import Language


def formats_of(ed: CodeEditor, line: int):
    """[(start, length, hex foreground)] for a line - what the highlighter produced."""
    ed.highlighter.rehighlight()
    block = ed.document().findBlockByNumber(line)
    return [(f.start, f.length, f.format.foreground().color().name()) for f in block.layout().formats()]


def color_at(ed, line, col):
    for start, length, color in formats_of(ed, line):
        if start <= col < start + length:
            return color
    return None


@pytest.fixture
def editor(qapp):
    ed = CodeEditor()
    ed.resize(600, 400)
    ed.show()
    yield ed
    ed.deleteLater()


# --------------------------------------------------------------------------- highlighting
def test_c_highlighting(editor):
    t = editor._theme
    editor.set_language(Language.C)
    editor.setPlainText('#include <stdio.h>\nint main(void) { return 0; } // done\nchar *s = "a // b";\n')
    assert color_at(editor, 0, 0) == t.preproc.name()
    assert color_at(editor, 0, 10) == t.string.name()          # <stdio.h>
    assert color_at(editor, 1, 0) == t.type_.name()            # int
    assert color_at(editor, 1, 4) == t.function.name()         # main(
    assert color_at(editor, 1, 18) == t.keyword.name()         # return
    assert color_at(editor, 1, 31) == t.comment.name()         # // done
    assert color_at(editor, 2, 12) == t.string.name()          # "//" inside string is not a comment


def test_c_block_comment_spans_lines(editor):
    t = editor._theme
    editor.set_language(Language.C)
    editor.setPlainText("int a; /* start\nstill comment int\nend */ int b;\n")
    assert color_at(editor, 0, 8) == t.comment.name()
    assert color_at(editor, 1, 3) == t.comment.name()
    assert color_at(editor, 2, 1) == t.comment.name()
    assert color_at(editor, 2, 7) == t.type_.name()            # code resumes after */


def test_python_highlighting_and_triple_quotes(editor):
    t = editor._theme
    editor.set_language(Language.PYTHON)
    editor.setPlainText('def f(x):  # c\n    s = """doc\n    more"""\n    return len("#")\n')
    assert color_at(editor, 0, 0) == t.keyword.name()
    assert color_at(editor, 0, 11) == t.comment.name()
    assert color_at(editor, 1, 10) == t.string.name()
    assert color_at(editor, 2, 6) == t.string.name()           # continuation line of the docstring
    assert color_at(editor, 3, 4) == t.keyword.name()          # return
    assert color_at(editor, 3, 12) == t.builtin.name()         # len
    assert color_at(editor, 3, 17) == t.string.name()          # "#" is a string, not a comment


def test_unknown_language_is_not_highlighted(editor):
    editor.setPlainText("int x; // hi\n")
    assert formats_of(editor, 0) == []


# --------------------------------------------------------------------------- file I/O
def test_load_save_roundtrip_preserves_crlf(editor, tmp_path):
    p = tmp_path / "a.c"
    p.write_bytes(b"int a;\r\nint b;\r\n")
    editor.load_file(p)
    assert editor.newline == "\r\n" and editor.language is Language.C
    assert editor.toPlainText() == "int a;\nint b;\n"
    editor.moveCursor(QTextCursor.MoveOperation.End)
    editor.insertPlainText("int c;")
    editor.save_file()
    assert p.read_bytes() == b"int a;\r\nint b;\r\nint c;"
    assert not editor.document().isModified()


def test_load_non_utf8_roundtrips(editor, tmp_path):
    p = tmp_path / "l.c"
    p.write_bytes("// caf\xe9\n".encode("latin-1"))
    editor.load_file(p)
    assert editor.encoding == "latin-1" and "caf\xe9" in editor.toPlainText()
    editor.save_file()
    assert p.read_bytes() == "// caf\xe9\n".encode("latin-1")


def test_binary_file_rejected(editor, tmp_path):
    p = tmp_path / "bin.dat"
    p.write_bytes(b"\x7fELF\x00\x01\x02")
    with pytest.raises(ValueError, match="binary"):
        editor.load_file(p)


def test_save_as_changes_language(editor, tmp_path):
    editor.setPlainText("print(1)\n")
    editor.save_file(tmp_path / "x.py")
    assert editor.language is Language.PYTHON and editor.path == tmp_path / "x.py"


# --------------------------------------------------------------------------- editing
def type_text(ed, text):
    for ch in text:
        if ch == "\n":
            QTest.keyClick(ed, Qt.Key.Key_Return)
        else:
            QTest.keyClicks(ed, ch)


def test_auto_indent_after_brace_and_closing_pair(editor):
    editor.set_language(Language.C)
    type_text(editor, "if (x) {\nfoo();")
    assert editor.toPlainText() == "if (x) {\n    foo();"
    editor.setPlainText("void f() {}")
    cur = editor.textCursor()
    cur.setPosition(len("void f() {"))
    editor.setTextCursor(cur)
    QTest.keyClick(editor, Qt.Key.Key_Return)
    assert editor.toPlainText() == "void f() {\n    \n}"
    assert editor.textCursor().positionInBlock() == 4          # cursor on the indented middle line


def test_auto_indent_python_colon(editor):
    editor.set_language(Language.PYTHON)
    type_text(editor, "if x:\npass\n")
    assert editor.toPlainText() == "if x:\n    pass\n    "


def test_tab_inserts_spaces_to_next_stop_and_shift_tab_unindents(editor):
    QTest.keyClick(editor, Qt.Key.Key_Tab)
    assert editor.toPlainText() == "    "
    QTest.keyClicks(editor, "ab")
    QTest.keyClick(editor, Qt.Key.Key_Tab)
    assert editor.toPlainText() == "    ab  "
    editor.setPlainText("    a\n    b")
    editor.selectAll()
    QTest.keyClick(editor, Qt.Key.Key_Backtab)
    assert editor.toPlainText() == "a\nb"
    QTest.keyClick(editor, Qt.Key.Key_Tab)                      # selection still active -> indent both lines
    assert editor.toPlainText() == "    a\n    b"


def test_toggle_comment(editor):
    editor.set_language(Language.C)
    editor.setPlainText("int a;\n\n    int b;\n")
    editor.selectAll()
    editor.toggle_comment()
    assert editor.toPlainText() == "// int a;\n\n    // int b;\n"
    editor.toggle_comment()
    assert editor.toPlainText() == "int a;\n\n    int b;\n"
    editor.set_language(Language.PYTHON)
    editor.setPlainText("x = 1")
    editor.toggle_comment()
    assert editor.toPlainText() == "# x = 1"


def test_find_replace(editor):
    editor.setPlainText("Foo foo FOO bar")
    assert editor.find_text("foo") and editor.textCursor().selectedText() == "Foo"
    assert editor.find_text("foo") and editor.textCursor().selectionStart() == 4
    assert editor.find_text("foo", case_sensitive=True) and editor.textCursor().selectionStart() == 4
    assert editor.find_text("foo", forward=False, case_sensitive=True) and editor.textCursor().selectionStart() == 4
    assert not editor.find_text("zzz")
    editor.setPlainText("a b a b a")
    editor.moveCursor(QTextCursor.MoveOperation.Start)
    assert editor.replace_all("a", "xy") == 3
    assert editor.toPlainText() == "xy b xy b xy"
    editor.undo()
    assert editor.toPlainText() == "a b a b a"                    # replace-all is one undo step


def test_incremental_find_does_not_skip_match(editor):
    editor.setPlainText("xx abc")
    editor.find_text("a", incremental=True)
    editor.find_text("ab", incremental=True)
    assert editor.textCursor().selectedText() == "ab"


def test_goto_and_diagnostic_markers(editor):
    editor.setPlainText("a\nb\nc\nd\n")
    editor.goto(3, 1)
    assert editor.textCursor().blockNumber() == 2
    editor.set_diagnostic_lines({2: "error", 4: "warning"})
    assert len(editor.extraSelections()) == 3                     # current line + 2 markers
    editor.goto(999)
    assert editor.textCursor().blockNumber() == editor.blockCount() - 1
