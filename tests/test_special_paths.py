"""Build and run programs that live in directories with awkward names.

Covers the spaces / shell metacharacters / non-ASCII cases that commonly break IDEs on Windows
(``C:\\Users\\<name with space>\\...``, localized user-folder names, ``&`` and ``%`` in folder names).
"""
import os
import time
from pathlib import Path

import pytest

from miniide.runner import BuildController
from miniide.toolchain import BuildSettings, Toolchain, make_plan

from conftest import IS_WINDOWS, needs_gcc, wait_until

pytestmark = needs_gcc

NON_ASCII_ON_WINDOWS = pytest.mark.xfail(
    IS_WINDOWS, strict=False,
    reason="GCC on Windows may not accept paths outside the ANSI code page (XPASS = it works on this setup)",
)

DIR_NAMES = [
    pytest.param("with space", id="space"),
    pytest.param("it's here", id="apostrophe"),
    pytest.param("amp & percent 100% (x) ^! ;", id="cmd-metacharacters"),
    pytest.param("hash#dollar$sign", id="hash-dollar"),
    pytest.param("dots.and..more", id="dots"),
    pytest.param("ünïcödé-áé", id="latin-accents", marks=NON_ASCII_ON_WINDOWS),
    pytest.param("مشروع-عربي", id="arabic", marks=NON_ASCII_ON_WINDOWS),
    pytest.param("中文目录", id="chinese", marks=NON_ASCII_ON_WINDOWS),
]

PROGRAMS = {
    "hello.c": ('#include <stdio.h>\nint main(void){ char b[64] = ""; FILE *f = fopen("data.txt", "r");\n'
                '  if (f) { fgets(b, sizeof b, f); fclose(f); } printf("C read: %s\\n", b); return 0; }\n'),
    "hello.cpp": ('#include <fstream>\n#include <iostream>\n#include <string>\n'
                  'int main(){ std::ifstream f("data.txt"); std::string s; std::getline(f, s);\n'
                  '  std::cout << "C++ read: " << s << std::endl; }\n'),
    "hello.py": 'print("Python read:", open("data.txt", encoding="utf-8").read().strip())\n',
}


@pytest.fixture
def ctrl(qapp):
    c = BuildController()
    yield c
    c.stop()


def run_to_completion(ctrl, plan):
    out, codes = [], []
    ctrl.output.connect(lambda t, k: out.append(t))
    ctrl.run_finished.connect(codes.append)
    ctrl.build(plan, run_after=True)
    assert wait_until(lambda: not ctrl.busy)
    return "".join(out), codes


@pytest.mark.parametrize("dirname", DIR_NAMES)
@pytest.mark.parametrize("program", list(PROGRAMS))
def test_build_and_run_in_awkward_directory(ctrl, tmp_path, dirname, program):
    work = tmp_path / dirname
    try:
        work.mkdir()
    except OSError as e:
        pytest.skip(f"this filesystem cannot create {dirname!r}: {e}")
    (work / program).write_text(PROGRAMS[program], encoding="utf-8")
    (work / "data.txt").write_text("payload-123\n", encoding="utf-8")

    plan = make_plan(work / program, Toolchain.detect(BuildSettings()))
    out, codes = run_to_completion(ctrl, plan)

    assert codes == [0], out
    assert "payload-123" in out                  # the program ran with the source folder as working directory
    if program != "hello.py":
        assert plan.output.exists() and plan.output.parent == work / "build"


@pytest.mark.parametrize("dirname", ["with space", "hash#dollar$sign", "amp & percent 100% (x) ^! ;"])
def test_header_tracking_survives_awkward_directory_names(ctrl, tmp_path, dirname):
    """gcc -MM escapes spaces, '#' and '$' in the paths it prints; they must map back to real files."""
    work = tmp_path / dirname
    work.mkdir()
    (work / "my header.h").write_text("#define VALUE 1\n", encoding="utf-8")
    src = work / "main.c"
    src.write_text('#include <stdio.h>\n#include "my header.h"\nint main(void){ printf("%d\\n", VALUE); return 0; }\n',
                   encoding="utf-8")
    plan = make_plan(src, Toolchain.detect(BuildSettings()))
    ctrl.build(plan)
    assert wait_until(lambda: not ctrl.busy) and plan.output.exists()
    assert plan.is_up_to_date()

    past = time.time_ns() - 30 * 1_000_000_000
    for f in work.rglob("*"):
        if f.is_file():
            os.utime(f, ns=(past, past))
    assert plan.is_up_to_date()
    os.utime(work / "my header.h", None)                               # edit the header
    assert not plan.is_up_to_date()                                    # ... so the build is stale, i.e. the path resolved


def test_dependency_paths_are_real_files(ctrl, tmp_path):
    work = tmp_path / "dir with space"
    work.mkdir()
    (work / "a b.h").write_text("", encoding="utf-8")
    src = work / "m.c"
    src.write_text('#include "a b.h"\nint main(void){ return 0; }\n', encoding="utf-8")
    plan = make_plan(src, Toolchain.detect(BuildSettings()))
    ctrl.build(plan)
    assert wait_until(lambda: not ctrl.busy)
    import json

    deps = json.loads(plan.record_path.read_text(encoding="utf-8"))["deps"]
    assert deps and all(Path(d).is_file() for d in deps), deps
