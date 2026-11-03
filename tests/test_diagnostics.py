import shutil
import subprocess
import textwrap

import pytest

from miniide.diagnostics import (
    Diagnostic, parse_gcc, parse_output, parse_python_traceback, summarize,
)
from miniide.toolchain import Language


def test_gcc_error_and_warning_with_column():
    text = textwrap.dedent("""\
        /tmp/x.c: In function 'main':
        /tmp/x.c:4:5: warning: unused variable 'a' [-Wunused-variable]
            4 |     int a;
              |         ^
        /tmp/x.c:6:12: error: expected ';' before '}' token
    """)
    d = parse_gcc(text)
    assert d == [
        Diagnostic("/tmp/x.c", 4, 5, "warning", "unused variable 'a' [-Wunused-variable]"),
        Diagnostic("/tmp/x.c", 6, 12, "error", "expected ';' before '}' token"),
    ]
    assert summarize(d) == (1, 1)


def test_fatal_error_is_error():
    d = parse_gcc("a.c:1:10: fatal error: nope.h: No such file or directory")
    assert d[0].severity == "error" and d[0].file == "a.c" and d[0].line == 1


def test_windows_drive_letter_path():
    d = parse_gcc(r"C:\Users\me\proj\main.cpp:12:3: error: 'x' was not declared in this scope")
    assert len(d) == 1
    assert d[0].file == r"C:\Users\me\proj\main.cpp"
    assert (d[0].line, d[0].column) == (12, 3)


def test_single_letter_unix_filename_is_not_a_drive():
    d = parse_gcc("a:3:5: error: boom")
    assert d[0].file == "a" and d[0].line == 3 and d[0].column == 5


def test_line_only_no_column():
    d = parse_gcc("main.c:7: warning: something old-style")
    assert d[0].line == 7 and d[0].column == 0


def test_linker_errors():
    # exact format printed by GNU ld when the object was built with -g
    text = (
        "/usr/bin/ld: /tmp/cc.o: in function `main':\n"
        "/tmp/x.c:5:(.text+0xe): undefined reference to `foo'\n"
        "collect2: error: ld returned 1 exit status\n"
    )
    d = parse_gcc(text)
    assert d[0] == Diagnostic("/tmp/x.c", 5, 0, "error", "undefined reference to `foo'")
    assert d[1].file == "" and not d[1].navigable and "ld returned 1" in d[1].message


def test_linker_error_without_line_info():
    d = parse_gcc("/tmp/x.c:(.text+0xe): undefined reference to `foo'")
    assert d == [Diagnostic("/tmp/x.c", 0, 0, "error", "undefined reference to `foo'")]


def test_linker_error_windows_path():
    d = parse_gcc(r"C:\p\x.c:5:(.text+0x1c): undefined reference to `foo'")
    assert d[0].file == r"C:\p\x.c" and d[0].line == 5


def test_tool_error_without_file():
    d = parse_gcc("gcc: error: nofile.c: No such file or directory")
    assert d[0].message.startswith("gcc: nofile.c")


def test_ignores_noise():
    assert parse_gcc("In file included from a.c:1:\nsome random line\n") == []


def test_python_syntax_error():
    text = textwrap.dedent("""\
          File "/tmp/s.py", line 2
            print("hi"
                 ^
        SyntaxError: '(' was never closed
    """)
    d = parse_python_traceback(text)
    assert d == [Diagnostic("/tmp/s.py", 2, 0, "error", "SyntaxError: '(' was never closed")]


def test_python_traceback_prefers_user_code():
    text = textwrap.dedent("""\
        Traceback (most recent call last):
          File "/home/u/proj/main.py", line 10, in <module>
            helper()
          File "/home/u/proj/util.py", line 3, in helper
            json.loads("{")
          File "/usr/lib/python3.12/json/__init__.py", line 346, in loads
            return _default_decoder.decode(s)
        json.decoder.JSONDecodeError: Expecting property name
    """)
    inner = parse_python_traceback(text)
    assert inner[0].file.endswith("__init__.py")
    user = parse_python_traceback(text, prefer_dir="/home/u/proj")
    assert user[0].file == "/home/u/proj/util.py" and user[0].line == 3
    assert "JSONDecodeError" in user[0].message


def test_python_uses_last_traceback_and_skips_pseudo_files():
    text = (
        'Traceback (most recent call last):\n  File "a.py", line 1, in <module>\nValueError: old\n'
        'Traceback (most recent call last):\n  File "<frozen runpy>", line 5, in x\n'
        '  File "b.py", line 9, in <module>\nKeyError: new\n'
    )
    d = parse_python_traceback(text)
    assert d == [Diagnostic("b.py", 9, 0, "error", "KeyError: new")]


def test_no_traceback_no_diagnostics():
    assert parse_python_traceback("hello world\n") == []


def test_parse_output_dispatch():
    assert parse_output("a.c:1:1: error: x", Language.C)
    assert parse_output("a.c:1:1: error: x", Language.CPP)
    assert parse_output("a.c:1:1: error: x", Language.UNKNOWN) == []


@pytest.mark.skipif(not shutil.which("gcc"), reason="gcc not installed")
def test_against_real_gcc(tmp_path):
    """The regexes must match what the installed gcc really prints."""
    src = tmp_path / "bad.c"
    src.write_text("#include <stdio.h>\nint main(void){ int unused; return foo(1) }\n", encoding="utf-8")
    r = subprocess.run(
        ["gcc", "-Wall", "-g", str(src), "-o", str(tmp_path / "o")],
        capture_output=True, text=True, env={"LC_ALL": "C", "PATH": "/usr/bin:/bin"},
    )
    d = parse_gcc(r.stderr)
    assert any(x.severity == "error" and x.line == 2 for x in d), r.stderr
    assert all(x.file == str(src) for x in d if x.file and x.line)

    src.write_text("int foo(int);\nint main(void){ return foo(1); }\n", encoding="utf-8")
    r = subprocess.run(
        ["gcc", "-g", str(src), "-o", str(tmp_path / "o")],
        capture_output=True, text=True, env={"LC_ALL": "C", "PATH": "/usr/bin:/bin"},
    )
    d = parse_gcc(r.stderr)
    assert any("undefined reference to `foo'" in x.message and x.line == 2 for x in d), r.stderr
