"""Project builds: command construction, incremental rebuilds and mixed C/C++ - with the real gcc/g++."""
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from miniide.project import Project, ProjectError
from miniide.projectbuild import COMPILE_COMMANDS, make_project_plan
from miniide.runner import BuildController
from miniide.toolchain import BuildSettings, Toolchain, ToolchainError

from conftest import IS_WINDOWS, Recorder, needs_gcc, wait_until

from helpers_projects import GREET_CPP, GREET_H, make_demo, write


@pytest.fixture
def tc():
    return Toolchain.detect(BuildSettings())


@pytest.fixture
def ctrl(qapp):
    c = BuildController()
    yield c
    c.stop()


def build(ctrl, plan, force=False, run_after=False):
    rec = Recorder(ctrl)
    ctrl.build(plan, run_after=run_after, force=force)
    assert wait_until(lambda: not ctrl.busy)
    return rec


def compiled(rec) -> list[str]:
    """File names that were compiled in this build, from the console lines '[n/N] Compiling x'."""
    return [m.group(1) for m in re.finditer(r"^\[\d+/\d+\] Compiling (\S+)$", rec.text, re.MULTILINE)]


def linked(rec) -> bool:
    return bool(re.search(r"^\[\d+/\d+\] Linking ", rec.text, re.MULTILINE))


def newer(path: Path, seconds: int = 30):
    """Mark ``path`` as modified 'now' after backdating everything else in its project (coarse timestamps)."""
    os.utime(path, None)


def backdate_tree(root: Path, seconds: int = 60):
    past = time.time_ns() - seconds * 1_000_000_000
    for f in root.rglob("*"):
        if f.is_file():
            os.utime(f, ns=(past, past))


# =========================================================================== command construction
def fake_toolchain(tmp_path: Path, windows: bool = False) -> Toolchain:
    ext = ".exe" if windows else ""
    bindir = tmp_path / "toolchain" / "bin"
    return Toolchain(gcc=str(bindir / f"gcc{ext}"), gxx=str(bindir / f"g++{ext}"), gdb=str(bindir / f"gdb{ext}"),
                     python="python")


def test_commands_for_a_mixed_project(tmp_path):
    project = make_demo(tmp_path / "p", defines=["TOP=1"], libraries=["m", "-pthread"], library_dirs=["lib"],
                        flags=["-pthread"], link_flags=["-s"])
    plan = make_project_plan(project, "Debug", fake_toolchain(tmp_path), windows=False)
    steps = {s.source.name: s for s in plan.compile_steps}
    assert set(steps) == {"main.cpp", "greet.cpp", "util.c"}

    cpp = steps["main.cpp"].cmd
    assert Path(cpp[0]).name == "g++" and "-std=c++17" in cpp and "-pthread" in cpp and "-g" in cpp
    assert f"-I{tmp_path / 'p' / 'include'}" in cpp and "-DTOP=1" in cpp
    assert cpp[cpp.index("-MF") + 1].endswith("main.cpp.o.d") and "-MMD" in cpp
    assert cpp[-4:-2] == ["-c", str(tmp_path / "p" / "src" / "main.cpp")]
    assert cpp[-2:] == ["-o", str(project.object_path(steps["main.cpp"].source, "Debug"))]

    c = steps["util.c"].cmd
    assert Path(c[0]).name == "gcc" and "-std=c++17" not in c and "-Wall" in c       # C gets C flags only

    db = steps["main.cpp"].db_cmd
    assert "-MMD" not in db and "-MF" not in db and db[-4] == "-c"                    # clean command for tools

    link = plan.link_step.cmd
    assert Path(link[0]).name == "g++"                                                 # C++ present -> g++ links
    assert link.index("-s") < link.index(str(steps["main.cpp"].output))                # flags before objects
    objs = [i for i, a in enumerate(link) if a.endswith(".o")]
    assert len(objs) == 3
    assert link[link.index("-o") + 1] == str(project.exe_path("Debug", False))
    assert link.index(f"-L{tmp_path / 'p' / 'lib'}") > max(objs)                       # libraries come after objects
    assert link[-2:] == ["-lm", "-pthread"]                                           # "m" -> -lm, "-x" passes through
    assert plan.run_cmd == [str(project.exe_path("Debug", False)), "Ada"]
    assert plan.debug_cmd[:4] == [fake_toolchain(tmp_path).gdb, "-q", "--args", plan.run_cmd[0]] and plan.debug_cmd[-1] == "Ada"
    assert plan.run_env["DEMO_ENV"] == "on" and plan.run_directory == tmp_path / "p"
    assert set(plan.run_env) <= {"DEMO_ENV", "LD_LIBRARY_PATH"}               # (the latter because library_dirs is set)
    assert plan.incremental and not plan.show_commands and plan.needs_compile


def test_c_only_project_links_with_gcc(tmp_path):
    root = tmp_path / "c"
    write(root / "main.c", "int main(void){return 0;}\n")
    project = Project.load(write(root / "c.miniide", json.dumps({"sources": ["*.c"]})))
    plan = make_project_plan(project, None, fake_toolchain(tmp_path), windows=False)
    assert Path(plan.link_step.cmd[0]).name == "gcc" and plan.config == "Debug"
    assert plan.language.value == "c"


def test_configurations_get_separate_outputs_and_flags(tmp_path):
    project = make_demo(tmp_path / "p")
    debug = make_project_plan(project, "Debug", fake_toolchain(tmp_path), windows=False)
    release = make_project_plan(project, "Release", fake_toolchain(tmp_path), windows=False)
    assert "-O0" in debug.compile_steps[0].cmd and "-O2" in release.compile_steps[0].cmd
    assert "-DNDEBUG" in release.compile_steps[0].cmd and "-DNDEBUG" not in debug.compile_steps[0].cmd
    assert debug.output != release.output and debug.output.parent.name == "Debug"
    assert {s.output for s in debug.compile_steps}.isdisjoint({s.output for s in release.compile_steps})
    assert debug._record_file != release._record_file
    with pytest.raises(ProjectError, match="no configuration called 'Nope'"):
        make_project_plan(project, "Nope", fake_toolchain(tmp_path))


def test_windows_plan(tmp_path):
    project = make_demo(tmp_path / "p", library_dirs=["dlls"])
    tc_win = fake_toolchain(tmp_path, windows=True)
    plan = make_project_plan(project, "Debug", tc_win, windows=True)
    assert plan.output.name == "demo.exe" and plan.run_cmd[0].endswith("demo.exe")
    assert plan.path_prepend == [str(Path(tc_win.gxx).parent), str(tmp_path / "p" / "dlls")]   # MinGW DLLs + project DLLs


@pytest.mark.skipif(IS_WINDOWS, reason="LD_LIBRARY_PATH is a POSIX mechanism")
def test_shared_library_folders_are_made_findable_when_running(tmp_path, monkeypatch):
    monkeypatch.setenv("LD_LIBRARY_PATH", "/already/there")
    project = make_demo(tmp_path / "p", library_dirs=["lib", "/abs/lib"])
    plan = make_project_plan(project, "Debug", fake_toolchain(tmp_path), windows=False)
    assert plan.run_env["LD_LIBRARY_PATH"] == os.pathsep.join([str(tmp_path / "p" / "lib"), "/abs/lib", "/already/there"])
    assert plan.path_prepend == []


def test_missing_compilers_are_reported_helpfully(tmp_path):
    project = make_demo(tmp_path / "p")
    with pytest.raises(ToolchainError, match="g\\+\\+"):
        make_project_plan(project, None, Toolchain(gcc="/usr/bin/gcc", gxx=None), windows=False)
    with pytest.raises(ToolchainError, match="gcc"):
        make_project_plan(project, None, Toolchain(gcc=None, gxx="/usr/bin/g++"), windows=False)
    c_only = make_demo(tmp_path / "q", sources=["src/**/*.c"])
    make_project_plan(c_only, None, Toolchain(gcc="/usr/bin/gcc", gxx=None), windows=False)    # g++ not needed


def test_missing_run_folder_and_no_sources_are_project_errors(tmp_path):
    project = make_demo(tmp_path / "p", run={"cwd": "does-not-exist"})
    with pytest.raises(ProjectError, match="run.cwd"):
        make_project_plan(project, None, fake_toolchain(tmp_path))
    empty = Project.load(write(tmp_path / "e" / "e.miniide", json.dumps({"sources": ["nope/*.c"]})))
    with pytest.raises(ProjectError, match="no source files found"):
        make_project_plan(empty, None, fake_toolchain(tmp_path))


def test_compile_commands_json(tmp_path):
    project = make_demo(tmp_path / "p")
    plan = make_project_plan(project, "Debug", fake_toolchain(tmp_path), windows=False)
    path = plan.write_compile_commands()
    assert path == tmp_path / "p" / COMPILE_COMMANDS
    entries = json.loads(path.read_text(encoding="utf-8"))
    assert [Path(e["file"]).name for e in entries] == ["greet.cpp", "main.cpp", "util.c"]
    for e in entries:
        assert e["directory"] == str(tmp_path / "p") and Path(e["file"]).is_absolute()
        assert e["arguments"][-4] == "-c" and e["arguments"][-3] == e["file"] and e["arguments"][-1] == e["output"]
        assert "-MMD" not in e["arguments"] and f"-I{tmp_path / 'p' / 'include'}" in e["arguments"]
    before = path.stat().st_mtime_ns
    time.sleep(0.02)
    plan.write_compile_commands()                                                    # unchanged -> not rewritten
    assert path.stat().st_mtime_ns == before
    release = make_project_plan(project, "Release", fake_toolchain(tmp_path), windows=False)
    release.write_compile_commands()
    assert json.loads(path.read_text(encoding="utf-8"))[0]["arguments"] != entries[0]["arguments"]


# =========================================================================== real builds
pytestmark_real = needs_gcc


@needs_gcc
def test_build_and_run_a_mixed_project(ctrl, tc, tmp_path):
    project = make_demo(tmp_path / "p")
    plan = make_project_plan(project, "Debug", tc)
    rec = build(ctrl, plan, run_after=True)
    assert rec.build_ok and rec.exit_code == 0, rec.text
    assert "Hello, Ada! (42) 2+3=5" in rec.text and "env=on" in rec.text
    assert sorted(compiled(rec)) == ["src/greet.cpp", "src/main.cpp", "src/util.c"] and linked(rec)
    assert plan.output.exists() and all(s.output.exists() and s.depfile.exists() for s in plan.compile_steps)
    assert "Build succeeded" in rec.text and rec.busy_events == [True, False]


@needs_gcc
def test_second_build_does_nothing_and_run_still_works(ctrl, tc, tmp_path):
    plan = make_project_plan(make_demo(tmp_path / "p"), None, tc)
    assert build(ctrl, plan).build_ok
    assert plan.is_up_to_date()
    rec = build(ctrl, plan, run_after=True)
    assert "Everything is up to date." in rec.text and compiled(rec) == [] and not linked(rec)
    assert "Hello, Ada!" in rec.text and rec.exit_code == 0


@needs_gcc
def test_only_what_changed_is_rebuilt(ctrl, tc, tmp_path):
    project = make_demo(tmp_path / "p")
    root = tmp_path / "p"
    plan = lambda: make_project_plan(project, "Debug", tc)               # noqa: E731  (fresh plan = fresh disk state)
    assert build(ctrl, plan()).build_ok
    backdate_tree(root)

    def pending_names(p):
        return [Path(s.source).name if s.source else "<link>" for s in p.pending_steps(False)]

    assert pending_names(plan()) == []

    os.utime(root / "include" / "greet.h", None)                         # header used by main.cpp and greet.cpp only
    assert sorted(pending_names(plan())) == ["<link>", "greet.cpp", "main.cpp"]
    rec = build(ctrl, plan())
    assert sorted(compiled(rec)) == ["src/greet.cpp", "src/main.cpp"] and linked(rec)
    backdate_tree(root)

    os.utime(root / "src" / "util.c", None)                              # one source
    assert sorted(pending_names(plan())) == ["<link>", "util.c"]
    rec = build(ctrl, plan())
    assert compiled(rec) == ["src/util.c"] and linked(rec)
    backdate_tree(root)

    os.utime(root / "include" / "common.h", None)                        # header used by all three
    assert len(pending_names(plan())) == 4
    assert build(ctrl, plan()).build_ok
    backdate_tree(root)

    plan().output.unlink()                                               # lost executable: link only
    assert pending_names(plan()) == ["<link>"]
    rec = build(ctrl, plan())
    assert compiled(rec) == [] and linked(rec) and plan().output.exists()

    victim = project.object_path(root / "src" / "greet.cpp", "Debug")   # lost object: that file + link
    victim.unlink()
    assert sorted(pending_names(plan())) == ["<link>", "greet.cpp"]
    assert build(ctrl, plan()).build_ok and plan().is_up_to_date()


@needs_gcc
def test_untouched_objects_are_really_left_alone(ctrl, tc, tmp_path):
    project = make_demo(tmp_path / "p")
    plan = make_project_plan(project, "Debug", tc)
    assert build(ctrl, plan).build_ok
    backdate_tree(tmp_path / "p")                                          # sources, headers *and* objects
    before = {s.output: s.output.stat().st_mtime_ns for s in plan.compile_steps}
    os.utime(tmp_path / "p" / "src" / "util.c", None)                      # edit exactly one source
    assert build(ctrl, make_project_plan(project, "Debug", tc)).build_ok
    after = {s.output: s.output.stat().st_mtime_ns for s in plan.compile_steps}
    assert sorted(p.name for p in before if before[p] != after[p]) == ["util.c.o"]


@needs_gcc
def test_changed_settings_rebuild_what_they_affect(ctrl, tc, tmp_path):
    project = make_demo(tmp_path / "p")
    assert build(ctrl, make_project_plan(project, "Debug", tc)).build_ok
    project.defines.append("EXTRA=1")                                    # a new -D changes every compile command
    plan = make_project_plan(project, "Debug", tc)
    assert len([s for s in plan.pending_steps(False) if s.kind == "compile"]) == 3
    assert build(ctrl, plan).build_ok and plan.is_up_to_date()
    project.libraries.append("m")                                        # only the link command changes
    plan = make_project_plan(project, "Debug", tc)
    assert [s.kind for s in plan.pending_steps(False)] == ["link"]
    assert build(ctrl, plan).build_ok
    assert make_project_plan(project, "Debug", tc).is_up_to_date()
    assert not make_project_plan(project, "Release", tc).is_up_to_date()    # never built in Release


@needs_gcc
def test_force_rebuilds_everything_and_clean_removes_outputs(ctrl, tc, tmp_path):
    project = make_demo(tmp_path / "p")
    plan = make_project_plan(project, "Debug", tc)
    assert build(ctrl, plan).build_ok
    rec = build(ctrl, plan, force=True)
    assert len(compiled(rec)) == 3 and linked(rec)
    project.clean("Debug")
    assert not plan.output.exists() and len(make_project_plan(project, "Debug", tc).pending_steps(False)) == 4
    assert (tmp_path / "p" / "src" / "main.cpp").exists()


@needs_gcc
def test_configurations_build_side_by_side(ctrl, tc, tmp_path):
    project = make_demo(tmp_path / "p")
    debug = make_project_plan(project, "Debug", tc)
    release = make_project_plan(project, "Release", tc)
    assert build(ctrl, debug).build_ok and build(ctrl, release).build_ok
    assert debug.output.exists() and release.output.exists() and debug.is_up_to_date() and release.is_up_to_date()
    project.clean("Release")
    assert debug.is_up_to_date() and not release.output.exists()


@needs_gcc
def test_a_compile_error_still_compiles_the_other_files_and_skips_the_link(ctrl, tc, tmp_path):
    project = make_demo(tmp_path / "p")
    root = tmp_path / "p"
    write(root / "src" / "greet.cpp", GREET_CPP.replace("return", "retrun"))        # the typo is on line 3
    plan = make_project_plan(project, "Debug", tc)
    rec = build(ctrl, plan)
    assert rec.build_ok is False and not plan.output.exists()
    assert sorted(compiled(rec)) == ["src/greet.cpp", "src/main.cpp", "src/util.c"] and not linked(rec)
    errors = [d for d in rec.diags if d.severity == "error"]
    assert errors and Path(errors[0].file) == root / "src" / "greet.cpp" and errors[0].line == 3
    assert "Build failed" in rec.text
    # the files that compiled fine were recorded, so fixing the typo recompiles only greet.cpp
    write(root / "src" / "greet.cpp", GREET_CPP)
    plan2 = make_project_plan(project, "Debug", tc)
    assert sorted(Path(s.source).name if s.source else "<link>" for s in plan2.pending_steps(False)) == ["<link>", "greet.cpp"]
    rec = build(ctrl, plan2, run_after=True)
    assert rec.build_ok and compiled(rec) == ["src/greet.cpp"] and "Hello, Ada!" in rec.text


@needs_gcc
def test_error_in_a_header_is_attributed_to_the_header(ctrl, tc, tmp_path):
    project = make_demo(tmp_path / "p")
    write(tmp_path / "p" / "include" / "greet.h", GREET_H + "int broken( ;\n")
    rec = build(ctrl, make_project_plan(project, "Debug", tc))
    assert not rec.build_ok
    assert any(Path(d.file).name == "greet.h" and d.severity == "error" for d in rec.diags)


@needs_gcc
def test_link_errors_are_reported(ctrl, tc, tmp_path):
    project = make_demo(tmp_path / "p", libraries=["definitely_not_a_library"])
    rec = build(ctrl, make_project_plan(project, "Debug", tc))
    assert rec.build_ok is False and "definitely_not_a_library" in rec.text
    assert any(d.severity == "error" for d in rec.diags)                                # "collect2: error: ld returned 1"


@needs_gcc
def test_same_file_names_in_different_folders(ctrl, tc, tmp_path):
    root = tmp_path / "p"
    write(root / "src" / "a" / "util.c", "int from_a(void){ return 1; }\n")
    write(root / "src" / "b" / "util.c", "int from_b(void){ return 2; }\n")
    write(root / "src" / "main.c", '#include <stdio.h>\nint from_a(void);\nint from_b(void);\n'
                                   'int main(void){ printf("%d\\n", from_a() * 10 + from_b()); return 0; }\n')
    write(root / "src" / "main.cpp.txt", "not a source")
    project = Project.load(write(root / "p.miniide", json.dumps({"sources": ["src/**/*.c"]})))
    rec = build(ctrl, make_project_plan(project, "Debug", tc), run_after=True)
    assert rec.build_ok and "12" in rec.text, rec.text


@needs_gcc
def test_main_c_and_main_cpp_do_not_collide(ctrl, tc, tmp_path):
    root = tmp_path / "p"
    write(root / "c_part" / "main.c", "int helper(void){ return 5; }\n")
    write(root / "main.cpp", '#include <iostream>\nextern "C" int helper(void);\n'
                             'int main(){ std::cout << "helper=" << helper() << std::endl; }\n')
    project = Project.load(write(root / "p.miniide", json.dumps({"sources": ["main.cpp", "c_part/main.c"]})))
    rec = build(ctrl, make_project_plan(project, "Debug", tc), run_after=True)
    assert rec.build_ok and "helper=5" in rec.text, rec.text


@needs_gcc
def test_source_outside_the_project_folder(ctrl, tc, tmp_path):
    write(tmp_path / "shared" / "lib.c", "int shared_value(void){ return 77; }\n")
    root = tmp_path / "proj"
    write(root / "main.c", '#include <stdio.h>\nint shared_value(void);\nint main(void){ printf("v=%d\\n", shared_value()); return 0; }\n')
    project = Project.load(write(root / "p.miniide", json.dumps({"sources": ["main.c", "../shared/lib.c"]})))
    plan = make_project_plan(project, "Debug", tc)
    rec = build(ctrl, plan, run_after=True)
    assert rec.build_ok and "v=77" in rec.text
    assert all(s.output.is_relative_to(root / "build") for s in plan.compile_steps)     # nothing written outside the project


@needs_gcc
@pytest.mark.skipif(not shutil.which("ar"), reason="needs ar")
def test_static_library_with_library_dirs_and_libraries(ctrl, tc, tmp_path):
    root = tmp_path / "proj"
    write(root / "libsrc" / "mylib.c", "int mylib_answer(void){ return 41 + 1; }\n")
    (root / "lib").mkdir(parents=True)
    subprocess.run([tc.gcc, "-c", str(root / "libsrc" / "mylib.c"), "-o", str(root / "libsrc" / "mylib.o")], check=True)
    subprocess.run(["ar", "rcs", str(root / "lib" / "libmylib.a"), str(root / "libsrc" / "mylib.o")], check=True)
    write(root / "main.c", '#include <stdio.h>\nint mylib_answer(void);\nint main(void){ printf("answer=%d\\n", mylib_answer()); return 0; }\n')
    project = Project.load(write(root / "p.miniide", json.dumps(
        {"sources": ["main.c"], "library_dirs": ["lib"], "libraries": ["mylib"]})))
    rec = build(ctrl, make_project_plan(project, "Debug", tc), run_after=True)
    assert rec.build_ok and "answer=42" in rec.text, rec.text


@needs_gcc
def test_run_arguments_environment_and_working_directory(ctrl, tc, tmp_path):
    root = tmp_path / "proj"
    write(root / "data" / "input.txt", "from data folder\n")
    write(root / "main.c", r"""#include <stdio.h>
#include <stdlib.h>
int main(int argc, char **argv) {
    for (int i = 1; i < argc; i++) printf("arg%d=[%s]\n", i, argv[i]);
    const char *e = getenv("MY_SETTING");
    printf("env=%s\n", e ? e : "(unset)");
    char line[64] = "(no file)";
    FILE *f = fopen("input.txt", "r");
    if (f) { fgets(line, sizeof line, f); fclose(f); }
    printf("file=%s", line);
    return 3;
}
""")
    project = Project.load(write(root / "p.miniide", json.dumps({
        "sources": ["main.c"], "env": {"MY_SETTING": "top"},
        "run": {"args": ["plain", "with space", "100%", 'q"uote'], "cwd": "data"},
        "configurations": {"Debug": {"flags": ["-g"], "env": {"MY_SETTING": "debug-wins"}}},
    })))
    rec = build(ctrl, make_project_plan(project, "Debug", tc), run_after=True)
    assert rec.build_ok, rec.text
    for line in ("arg1=[plain]", "arg2=[with space]", "arg3=[100%]", 'arg4=[q"uote]', "env=debug-wins", "file=from data folder"):
        assert line in rec.text, rec.text
    assert rec.exit_code == 3 and "[Process exited with code 3]" in rec.text


@needs_gcc
@pytest.mark.parametrize("dirname", ["with space", "amp & 100% (x)", "ünï文字", "hash#dollar$sign"])
def test_projects_in_awkward_folders(ctrl, tc, tmp_path, dirname):
    root = tmp_path / dirname
    try:
        project = make_demo(root)
    except OSError:
        pytest.skip("filesystem cannot create this folder name")
    if IS_WINDOWS and not dirname.isascii():
        pytest.xfail("GCC on Windows may not accept non-ANSI paths")
    plan = make_project_plan(project, "Debug", tc)
    rec = build(ctrl, plan, run_after=True)
    assert rec.build_ok and "Hello, Ada! (42)" in rec.text, rec.text
    assert plan.is_up_to_date()                                                         # incl. headers found via escaped paths
    backdate_tree(root)
    os.utime(root / "include" / "common.h", None)
    assert not make_project_plan(project, "Debug", tc).is_up_to_date()


@needs_gcc
def test_stop_cancels_the_remaining_steps(ctrl, tc, tmp_path):
    project = make_demo(tmp_path / "p")
    plan = make_project_plan(project, "Debug", tc)
    rec = Recorder(ctrl)
    ctrl.build(plan)
    ctrl.stop()                                                                          # kills the first compiler
    assert wait_until(lambda: not ctrl.busy)
    assert rec.build_ok is False and "[Build stopped]" in rec.text
    assert not plan.output.exists() and len(compiled(rec)) == 1


@needs_gcc
def test_single_file_builds_are_unchanged(ctrl, tc, tmp_path):
    """The old one-command mode still prints the command and always recompiles."""
    from miniide.toolchain import make_plan

    src = write(tmp_path / "one.c", "int main(void){ return 0; }\n")
    plan = make_plan(src, tc)
    rec = build(ctrl, plan, force=True)
    assert rec.text.startswith("$ ") and "Build succeeded" in rec.text and plan.show_commands and not plan.incremental
    rec = build(ctrl, plan, force=False)                                                 # single-file: no incremental Build
    assert rec.text.startswith("$ ")
