"""End-to-end tests of the build/run controller against the real gcc / g++ / python."""
import shutil
from pathlib import Path

import pytest

from miniide.runner import BuildController
from miniide.toolchain import BuildSettings, Toolchain, make_plan

from conftest import IS_WINDOWS, Recorder, needs_gcc, wait_until

pytestmark = needs_gcc


@pytest.fixture
def ctrl(qapp):
    c = BuildController()
    yield c
    c.stop()


@pytest.fixture
def toolchain():
    return Toolchain.detect(BuildSettings())


def write(tmp_path: Path, name: str, text: str) -> Path:
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return p


def finished(ctrl):
    return lambda: not ctrl.busy


def test_c_build_and_run(qapp, ctrl, toolchain, tmp_path):
    src = write(tmp_path, "hello.c", '#include <stdio.h>\n#include <math.h>\n'
                'int main(void){ printf("Hello C %.3f\\n", pow(2.0, 0.5)); return 0; }\n')
    rec = Recorder(ctrl)
    ctrl.build(make_plan(src, toolchain), run_after=True)
    assert wait_until(finished(ctrl))
    assert rec.build_ok is True and rec.exit_code == 0
    assert "Hello C 1.414" in rec.text
    assert "Build succeeded" in rec.text and "[Process exited with code 0]" in rec.text
    assert (tmp_path / "build" / ("hello.exe" if IS_WINDOWS else "hello")).exists()
    assert rec.busy_events == [True, False]          # no flicker between build and run


def test_cpp_build_and_run_with_warning(qapp, ctrl, toolchain, tmp_path):
    src = write(tmp_path, "m.cpp", '#include <iostream>\nint main(){ int unused; std::cout << "Hello C++" << std::endl; }\n')
    rec = Recorder(ctrl)
    ctrl.build(make_plan(src, toolchain), run_after=True)
    assert wait_until(finished(ctrl))
    assert rec.build_ok and "Hello C++" in rec.text
    warnings = [d for d in rec.diags if d.severity == "warning"]
    assert warnings and warnings[0].line == 2 and "unused" in warnings[0].message
    assert rec.phases[0] == "build"


def test_compile_error_reports_diagnostics_and_does_not_run(qapp, ctrl, toolchain, tmp_path):
    src = write(tmp_path, "bad.c", 'int main(void){\n    int x = ;\n    return 0;\n}\n')
    rec = Recorder(ctrl)
    ctrl.build(make_plan(src, toolchain), run_after=True)
    assert wait_until(finished(ctrl))
    assert rec.build_ok is False and rec.exit_code is None
    errors = [d for d in rec.diags if d.severity == "error"]
    assert errors and errors[0].line == 2 and Path(errors[0].file) == src
    assert "Build failed" in rec.text and "1 error" in rec.text


def test_error_messages_stay_english_under_foreign_locale(qapp, ctrl, toolchain, tmp_path, monkeypatch):
    monkeypatch.setenv("LANG", "de_DE.UTF-8")
    monkeypatch.setenv("LANGUAGE", "de")
    src = write(tmp_path, "bad.c", "int main(void){ return }\n")
    rec = Recorder(ctrl)
    ctrl.build(make_plan(src, toolchain))
    assert wait_until(finished(ctrl))
    assert any(d.severity == "error" for d in rec.diags)


def test_linker_error_is_parsed(qapp, ctrl, toolchain, tmp_path):
    src = write(tmp_path, "l.c", "int foo(void);\nint main(void){ return foo(); }\n")
    rec = Recorder(ctrl)
    ctrl.build(make_plan(src, toolchain))
    assert wait_until(finished(ctrl))
    assert rec.build_ok is False
    assert any("undefined reference" in d.message and d.line == 2 for d in rec.diags)


def test_multi_file_project(qapp, ctrl, toolchain, tmp_path):
    main = write(tmp_path, "main.c", '#include <stdio.h>\nint twice(int);\nint main(void){ printf("%d\\n", twice(21)); return 0; }\n')
    write(tmp_path, "util.c", "int twice(int x){ return 2*x; }\n")
    rec = Recorder(ctrl)
    ctrl.build(make_plan(main, toolchain, BuildSettings()))        # single-file mode: link fails
    assert wait_until(finished(ctrl)) and rec.build_ok is False
    rec = Recorder(ctrl)
    ctrl.build(make_plan(main, toolchain, BuildSettings(compile_all_in_folder=True)), run_after=True)
    assert wait_until(finished(ctrl))
    assert rec.build_ok and "42" in rec.text


def test_exit_code_is_reported(qapp, ctrl, toolchain, tmp_path):
    src = write(tmp_path, "e.c", "int main(void){ return 7; }\n")
    rec = Recorder(ctrl)
    ctrl.build(make_plan(src, toolchain), run_after=True)
    assert wait_until(finished(ctrl))
    assert rec.exit_code == 7 and "[Process exited with code 7]" in rec.text


def test_python_run_and_unicode(qapp, ctrl, toolchain, tmp_path):
    src = write(tmp_path, "p.py", 'print("héllo ✓ π")\n')
    rec = Recorder(ctrl)
    ctrl.build(make_plan(src, toolchain), run_after=True)
    assert wait_until(finished(ctrl))
    assert rec.build_ok and rec.exit_code == 0 and "héllo ✓ π" in rec.text


def test_python_traceback_becomes_run_diagnostic(qapp, ctrl, toolchain, tmp_path):
    src = write(tmp_path, "t.py", "def f():\n    return 1 / 0\n\nf()\n")
    rec = Recorder(ctrl)
    ctrl.build(make_plan(src, toolchain), run_after=True)
    assert wait_until(finished(ctrl))
    assert rec.exit_code == 1
    assert rec.phases == ["run"]
    d = rec.diags[0]
    assert Path(d.file) == src and d.line == 2 and "ZeroDivisionError" in d.message


def test_python_syntax_error(qapp, ctrl, toolchain, tmp_path):
    src = write(tmp_path, "s.py", 'print("hi"\n')
    rec = Recorder(ctrl)
    ctrl.build(make_plan(src, toolchain), run_after=True)
    assert wait_until(finished(ctrl))
    assert rec.exit_code != 0 and rec.diags and "SyntaxError" in rec.diags[0].message


@pytest.mark.parametrize("lang", ["c", "py"])
def test_interactive_stdin(qapp, ctrl, toolchain, tmp_path, lang):
    if lang == "c":
        src = write(tmp_path, "in.c", '#include <stdio.h>\nint main(void){ char n[64]; printf("Name? ");\n'
                    '  if (scanf("%63s", n) == 1) printf("Hello, %s!\\n", n); return 0; }\n')
    else:
        src = write(tmp_path, "in.py", 'n = input("Name? ")\nprint(f"Hello, {n}!")\n')
    rec = Recorder(ctrl)
    ctrl.build(make_plan(src, toolchain), run_after=True)
    # The prompt (no newline, no fflush) must be visible *before* we answer it.
    # Linux achieves this with stdbuf; on Windows the external terminal is recommended instead.
    prompt_visible_early = lang == "py" or (not IS_WINDOWS and shutil.which("stdbuf") is not None)
    if prompt_visible_early:
        assert wait_until(lambda: "Name?" in rec.text)
    else:
        assert wait_until(lambda: ctrl.busy and ctrl._phase == "run")
    assert ctrl.send_input("Ada")
    assert wait_until(finished(ctrl))
    assert "Hello, Ada!" in rec.text and rec.exit_code == 0
    assert "input" in rec.kinds                      # typed text is echoed to the console


def test_close_stdin_ends_program(qapp, ctrl, toolchain, tmp_path):
    src = write(tmp_path, "eof.py", "import sys\nprint(len(sys.stdin.read()))\n")
    rec = Recorder(ctrl)
    ctrl.build(make_plan(src, toolchain), run_after=True)
    assert wait_until(lambda: ctrl.busy)
    ctrl.send_input("abc")
    ctrl.close_stdin()
    assert wait_until(finished(ctrl))
    assert "4" in rec.text


def test_stop_kills_runaway_program(qapp, ctrl, toolchain, tmp_path):
    src = write(tmp_path, "loop.py", "import time\nprint('started', flush=True)\nwhile True: time.sleep(0.05)\n")
    rec = Recorder(ctrl)
    ctrl.build(make_plan(src, toolchain), run_after=True)
    assert wait_until(lambda: "started" in rec.text)
    ctrl.stop()
    assert wait_until(finished(ctrl))
    assert "[Stopped]" in rec.text and rec.exit_code == -1


def test_run_without_executable(qapp, ctrl, toolchain, tmp_path):
    src = write(tmp_path, "never_built.c", "int main(void){return 0;}\n")
    rec = Recorder(ctrl)
    ctrl.run(make_plan(src, toolchain))
    assert wait_until(lambda: rec.exit_code is not None, timeout=5)
    assert "build first" in rec.text and not ctrl.busy


def test_failed_to_start(qapp, ctrl, tmp_path):
    src = write(tmp_path, "x.py", "print(1)\n")
    plan = make_plan(src, Toolchain(python=str(tmp_path / "no-such-python")))
    rec = Recorder(ctrl)
    ctrl.build(plan, run_after=True)
    assert wait_until(lambda: rec.exit_code is not None, timeout=10)
    assert "Failed to start" in rec.text and not ctrl.busy


def test_busy_controller_ignores_second_job(qapp, ctrl, toolchain, tmp_path):
    src = write(tmp_path, "w.py", "import time; time.sleep(0.5)\n")
    rec = Recorder(ctrl)
    plan = make_plan(src, toolchain)
    ctrl.build(plan, run_after=True)
    assert ctrl.busy
    ctrl.run(plan)                                   # ignored while busy
    assert wait_until(finished(ctrl))
    assert rec.text.count("$ ") == 1


def test_output_with_ansi_and_crlf_is_cleaned_by_console(qapp):
    from miniide.panels import ConsolePanel

    c = ConsolePanel()
    c.append_text("\x1b[31mred\x1b[0m text\n")
    assert c.plain_text() == "red text\n"


# --------------------------------------------------------------------------- incremental builds
def _build(ctrl, plan, run_after=False):
    rec = Recorder(ctrl)
    ctrl.build(plan, run_after=run_after)
    assert wait_until(finished(ctrl))
    return rec


def _backdate_all(folder: Path, seconds: int = 30):
    """Age every file so that a later edit is unambiguously newer than the build output
    (filesystem timestamps can be coarse, and tests run faster than the clock ticks)."""
    import os
    import time

    t = time.time_ns() - seconds * 1_000_000_000
    for f in folder.rglob("*"):
        if f.is_file():
            os.utime(f, ns=(t, t))


def _edit(path: Path):
    import os

    os.utime(path, None)                                               # "now": newer than everything backdated


def test_header_change_makes_build_stale(qapp, ctrl, toolchain, tmp_path):
    (tmp_path / "h1.h").write_text("#define H1 1\n", encoding="utf-8")
    (tmp_path / "h2.h").write_text("#define H2 2\n", encoding="utf-8")
    main = write(tmp_path, "a.c", '#include <stdio.h>\n#include "h1.h"\nint helper(void);\n'
                 'int main(void){ printf("%d %d\\n", H1, helper()); return 0; }\n')
    write(tmp_path, "b.c", '#include "h2.h"\nint helper(void){ return H2; }\n')
    settings = BuildSettings(compile_all_in_folder=True)
    plan = make_plan(main, toolchain, settings)
    assert not plan.is_up_to_date()                                    # never built
    assert _build(ctrl, plan).build_ok
    plan = make_plan(main, toolchain, settings)
    assert plan.is_up_to_date()
    info = plan.record_path.read_text(encoding="utf-8")
    assert "h1.h" in info and "h2.h" in info                           # headers of *both* sources are recorded

    _backdate_all(tmp_path)
    assert plan.is_up_to_date()                                        # ageing everything changes nothing
    _edit(tmp_path / "h1.h")                                           # header of the first source
    assert not plan.is_up_to_date()
    assert _build(ctrl, plan).build_ok and plan.is_up_to_date()
    _backdate_all(tmp_path)
    _edit(tmp_path / "h2.h")                                           # header of the second source
    assert not plan.is_up_to_date()
    assert _build(ctrl, plan).build_ok and plan.is_up_to_date()

    (tmp_path / "h2.h").unlink()                                       # deleted header -> rebuild (and see the error)
    assert not plan.is_up_to_date()


def test_flag_or_source_set_change_makes_build_stale(qapp, ctrl, toolchain, tmp_path):
    main = write(tmp_path, "f.c", "int main(void){ return 0; }\n")
    write(tmp_path, "g.c", "int g(void){ return 1; }\n")
    base = BuildSettings()
    assert _build(ctrl, make_plan(main, toolchain, base)).build_ok
    assert make_plan(main, toolchain, base).is_up_to_date()
    assert not make_plan(main, toolchain, BuildSettings(c_flags="-O2")).is_up_to_date()
    assert not make_plan(main, toolchain, BuildSettings(compile_all_in_folder=True)).is_up_to_date()


def test_missing_or_corrupt_record_means_stale(qapp, ctrl, toolchain, tmp_path):
    main = write(tmp_path, "r.c", "int main(void){ return 0; }\n")
    plan = make_plan(main, toolchain)
    assert _build(ctrl, plan).build_ok and plan.is_up_to_date()
    plan.record_path.write_text("{ not json", encoding="utf-8")
    assert not plan.is_up_to_date()
    plan.record_path.unlink()
    assert not plan.is_up_to_date()


def test_failed_build_leaves_no_record(qapp, ctrl, toolchain, tmp_path):
    main = write(tmp_path, "bad.c", "int main(void){ return }\n")
    plan = make_plan(main, toolchain)
    assert not _build(ctrl, plan).build_ok
    assert not plan.record_path.exists() and not plan.is_up_to_date()


def test_python_plan_is_always_up_to_date(toolchain, tmp_path):
    assert make_plan(write(tmp_path, "p.py", "print(1)\n"), toolchain).is_up_to_date()


def test_crash_is_explained(qapp, ctrl, toolchain, tmp_path):
    src = write(tmp_path, "crash.c", "int main(void){ volatile int *p = 0; *p = 1; return 0; }\n")
    rec = Recorder(ctrl)
    ctrl.build(make_plan(src, toolchain), run_after=True)
    assert wait_until(finished(ctrl))
    assert rec.exit_code == -1
    assert ("access violation" if IS_WINDOWS else "SIGSEGV") in rec.text
