import sys
from pathlib import Path

import pytest

from miniide import toolchain as toolchain_mod

from miniide.toolchain import (
    BuildSettings, Language, Toolchain, ToolchainError, collect_sources, find_tool,
    language_for, make_plan, missing_tool_message, split_flags, unbuffered,
)

TC = Toolchain(gcc="/usr/bin/gcc", gxx="/usr/bin/g++", gdb="/usr/bin/gdb", python="/usr/bin/python3")
WIN_TC = Toolchain(
    gcc=r"C:\msys64\ucrt64\bin\gcc.exe", gxx=r"C:\msys64\ucrt64\bin\g++.exe",
    gdb=r"C:\msys64\ucrt64\bin\gdb.exe", python=r"C:\Python312\python.exe",
)


@pytest.mark.parametrize("name,lang", [
    ("a.c", Language.C), ("a.C", Language.C), ("a.cpp", Language.CPP), ("a.cc", Language.CPP),
    ("a.cxx", Language.CPP), ("a.py", Language.PYTHON), ("a.h", Language.HEADER),
    ("a.hpp", Language.HEADER), ("a.txt", Language.UNKNOWN), ("Makefile", Language.UNKNOWN),
])
def test_language_for(name, lang):
    assert language_for(name) is lang


def test_c_plan_linux(tmp_path):
    src = tmp_path / "hello.c"
    src.write_text("int main(void){return 0;}", encoding="utf-8")
    plan = make_plan(src, TC, BuildSettings(), windows=False)
    assert plan.language is Language.C
    assert plan.compile_cmd[0] == "/usr/bin/gcc"
    assert "-g" in plan.compile_cmd and "-lm" == plan.compile_cmd[-1]
    assert plan.compile_cmd[plan.compile_cmd.index("-o") + 1] == str(tmp_path / "build" / "hello")
    assert plan.run_cmd == [str(tmp_path / "build" / "hello")]
    assert plan.debug_cmd == ["/usr/bin/gdb", "-q", str(tmp_path / "build" / "hello")]
    assert plan.cwd == tmp_path and plan.path_prepend == []


def test_cpp_plan_uses_gxx_and_std(tmp_path):
    src = tmp_path / "m.cpp"
    plan = make_plan(src, TC, windows=False)
    assert plan.compile_cmd[0] == "/usr/bin/g++" and "-std=c++17" in plan.compile_cmd


def test_windows_plan_adds_exe_and_compiler_dir_to_path(tmp_path):
    # Paths are built from tmp_path so the test is valid on any host OS
    # (pathlib cannot parse "C:\..." on Linux).
    bindir = tmp_path / "mingw" / "bin"
    tc = Toolchain(gcc=str(bindir / "gcc.exe"), gxx=str(bindir / "g++.exe"), gdb=str(bindir / "gdb.exe"))
    plan = make_plan(tmp_path / "hello.c", tc, windows=True)
    assert plan.output.name == "hello.exe"
    assert plan.run_cmd == [str(tmp_path / "build" / "hello.exe")]
    assert plan.path_prepend == [str(bindir)]
    plan = make_plan(tmp_path / "hello.c", tc, windows=False)
    assert plan.output.name == "hello" and plan.path_prepend == []


def test_python_plan(tmp_path):
    plan = make_plan(tmp_path / "s.py", TC, windows=False)
    assert plan.compile_cmd is None and not plan.needs_compile
    assert plan.run_cmd[:2] == ["/usr/bin/python3", "-u"]
    assert plan.debug_cmd[1:3] == ["-m", "pdb"]
    assert plan.run_env["PYTHONIOENCODING"] == "utf-8"


def test_missing_compiler_gives_helpful_message(tmp_path):
    with pytest.raises(ToolchainError, match="build-essential"):
        make_plan(tmp_path / "a.c", Toolchain(), windows=False)
    with pytest.raises(ToolchainError, match="MSYS2"):
        make_plan(tmp_path / "a.cpp", Toolchain(), windows=True)
    with pytest.raises(ToolchainError, match="Python"):
        make_plan(tmp_path / "a.py", Toolchain())


def test_header_and_unknown_files_rejected(tmp_path):
    with pytest.raises(ToolchainError, match="Header"):
        make_plan(tmp_path / "a.h", TC)
    with pytest.raises(ToolchainError, match="Supported"):
        make_plan(tmp_path / "a.txt", TC)


def test_compile_all_in_folder(tmp_path):
    for n in ("main.c", "util.c", "other.cpp", "util.h"):
        (tmp_path / n).write_text("", encoding="utf-8")
    assert [p.name for p in collect_sources(tmp_path / "main.c", Language.C)] == ["main.c", "util.c"]
    plan = make_plan(tmp_path / "main.c", TC, BuildSettings(compile_all_in_folder=True), windows=False)
    assert str(tmp_path / "util.c") in plan.compile_cmd
    plan = make_plan(tmp_path / "main.c", TC, BuildSettings(), windows=False)
    assert str(tmp_path / "util.c") not in plan.compile_cmd


def test_paths_with_spaces_stay_one_argument(tmp_path):
    d = tmp_path / "my project"
    d.mkdir()
    plan = make_plan(d / "hello world.c", TC, windows=False)
    assert str(d / "hello world.c") in plan.compile_cmd


def test_split_flags():
    assert split_flags('-Wall -I"my dir" -DX=1', windows=False) == ["-Wall", "-Imy dir", "-DX=1"]
    assert split_flags('-Wall "-Ic:\\my dir"', windows=True) == ["-Wall", "-Ic:\\my dir"]
    assert split_flags('-Wall "unterminated', windows=False) == ["-Wall", '"unterminated']
    assert split_flags("", windows=False) == []


def test_find_tool_override_and_path(tmp_path):
    exe = tmp_path / "mygcc"
    exe.write_text("#!/bin/sh\n", encoding="utf-8")
    exe.chmod(0o755)
    assert find_tool(["gcc"], override=str(exe)) == str(exe)
    assert find_tool(["gcc"], override=str(tmp_path / "missing")) is None  # no silent fallback
    assert find_tool(["definitely-not-a-real-tool-xyz"]) is None
    assert find_tool(["mygcc"], extra_dirs=[str(tmp_path)]) == str(exe)


def test_detect_respects_python_override(tmp_path):
    exe = tmp_path / "py"
    exe.write_text("", encoding="utf-8")
    tc = Toolchain.detect(BuildSettings(python_path=str(exe)), windows=False)
    assert tc.python == str(exe)


def test_unbuffered_wrapper(monkeypatch):
    monkeypatch.setattr("miniide.toolchain.shutil.which", lambda n: "/usr/bin/stdbuf")
    assert unbuffered(["./a"], windows=False) == ["/usr/bin/stdbuf", "-o0", "-e0", "./a"]
    assert unbuffered(["a.exe"], windows=True) == ["a.exe"]
    monkeypatch.setattr("miniide.toolchain.shutil.which", lambda n: None)
    assert unbuffered(["./a"], windows=False) == ["./a"]


def test_missing_tool_message_mentions_settings():
    assert "Preferences" in missing_tool_message("gcc", windows=False)
    assert "Preferences" in missing_tool_message("gcc", windows=True)


# --------------------------------------------------------------------------- gcc -MM parsing
def test_parse_make_deps_continuations_spaces_and_drive_letters():
    from miniide.toolchain import parse_make_deps

    text = "a.o: a.c h1.h \\\n  my\\ dir/h2.h C:/x/h3.h\nb.o: b.c h1.h\n"
    assert parse_make_deps(text) == ["a.c", "h1.h", "my dir/h2.h", "C:/x/h3.h", "b.c"]
    assert parse_make_deps("C:/p/build/a.o: C:/p/a.c C:/p/my\\ h.h\r\n") == ["C:/p/a.c", "C:/p/my h.h"]
    assert parse_make_deps("") == [] and parse_make_deps("garbage without colon") == []
    assert parse_make_deps("a.o: $$HOME/x.h") == ["$HOME/x.h"]
    # exactly what gcc prints for a directory called  hash#dollar$sign  holding "my header.h"
    gcc_output = "main.o: /tmp/esc/hash\\#dollar$$sign/main.c \\\n /tmp/esc/hash\\#dollar$$sign/my\\ header.h\n"
    assert parse_make_deps(gcc_output) == ["/tmp/esc/hash#dollar$sign/main.c", "/tmp/esc/hash#dollar$sign/my header.h"]


# --------------------------------------------------------------------------- tool_version
def test_tool_version(tmp_path):
    import sys

    from miniide.toolchain import tool_version

    assert tool_version(sys.executable).startswith("Python 3")
    assert tool_version(None) is None and tool_version("") is None
    assert tool_version(str(tmp_path / "missing")) is None
    not_executable = tmp_path / "plain.txt"
    not_executable.write_text("hello", encoding="utf-8")
    assert tool_version(str(not_executable)) is None


def test_tool_version_nonzero_exit_is_not_a_version(tmp_path):
    import sys

    from miniide.toolchain import tool_version

    if sys.platform.startswith("win"):
        pytest.skip("needs a POSIX shell script")
    script = tmp_path / "fail.sh"
    script.write_text("#!/bin/sh\necho 'not a version'\nexit 3\n", encoding="utf-8")
    script.chmod(0o755)
    assert tool_version(str(script)) is None


# --------------------------------------------------------------------------- tools installed by winget / python.org
def _fake_exe(path, name):
    f = path / name
    path.mkdir(parents=True, exist_ok=True)
    f.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    f.chmod(0o755)
    return f


def test_winget_install_locations_are_searched(tmp_path, monkeypatch):
    from miniide.toolchain import _windows_search_dirs, winget_tool_dirs

    local = tmp_path / "Local"
    pkg = local / "Microsoft" / "WinGet" / "Packages"
    nested = pkg / "BrechtSanders.WinLibs.POSIX.UCRT_Microsoft.Winget.Source_8wekyb3d8bbwe" / "mingw64" / "bin"
    flat = pkg / "BrechtSanders.WinLibs.MCF.UCRT_Microsoft.Winget.Source_8wekyb3d8bbwe" / "bin"
    other = pkg / "Some.OtherPackage_x" / "bin"
    for d in (nested, flat, other):
        d.mkdir(parents=True)
    dirs = winget_tool_dirs(str(local))
    assert str(nested) in dirs and str(flat) in dirs and str(other) not in dirs
    assert dirs[-1] == str(local / "Microsoft" / "WinGet" / "Links")
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    assert str(nested) in _windows_search_dirs()
    monkeypatch.delenv("LOCALAPPDATA")
    assert not any("WinGet" in d for d in _windows_search_dirs())


def test_compiler_installed_by_winget_is_found_even_though_path_was_not_refreshed(tmp_path, monkeypatch):
    local = tmp_path / "Local"
    bindir = local / "Microsoft" / "WinGet" / "Packages" / "BrechtSanders.WinLibs.POSIX.UCRT_Microsoft.Winget.Source_8wekyb3d8bbwe" / "mingw64" / "bin"
    for tool in ("gcc", "g++", "gdb"):
        _fake_exe(bindir, tool)
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    empty = tmp_path / "empty-path"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))                                # nothing on PATH, like right after the install
    tc = Toolchain.detect(BuildSettings(), windows=True)
    assert tc.gcc == str(bindir / "gcc") and tc.gxx == str(bindir / "g++") and tc.gdb == str(bindir / "gdb")
    assert Toolchain.detect(BuildSettings(), windows=False).gcc is None   # the Windows-only search is not used elsewhere


def test_python_installed_per_user_is_found_by_a_packaged_app(tmp_path, monkeypatch):
    from miniide.toolchain import windows_python_candidates

    local = tmp_path / "Local"
    for ver in ("Python39", "Python313", "Python310"):
        _fake_exe(local / "Programs" / "Python" / ver, "python.exe")
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    monkeypatch.setenv("ProgramFiles", str(tmp_path / "nope"))
    names = [Path(p).parent.name for p in windows_python_candidates()]
    assert names[:3] == ["Python313", "Python310", "Python39"]            # numeric, newest first (3.13 > 3.10 > 3.9)

    monkeypatch.setattr(sys, "frozen", True, raising=False)               # a PyInstaller build has no usable sys.executable
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    assert toolchain_mod._find_python("", windows=True) == str(local / "Programs" / "Python" / "Python313" / "python.exe")


def test_microsoft_store_python_stub_is_ignored(tmp_path, monkeypatch):
    stub_dir = tmp_path / "Local" / "Microsoft" / "WindowsApps"
    _fake_exe(stub_dir, "python")                                          # the alias that only opens the Store
    real = _fake_exe(tmp_path / "Local" / "Programs" / "Python" / "Python312", "python.exe")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    monkeypatch.setenv("PATH", str(stub_dir))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert toolchain_mod._find_python("", windows=True) == str(real)
    assert toolchain_mod._is_store_stub(r"C:\Users\me\AppData\Local\Microsoft\WindowsApps\python.exe")
    assert toolchain_mod._is_store_stub("C:/Users/me/AppData/Local/Microsoft/WindowsApps/python3.exe")
    assert not toolchain_mod._is_store_stub(r"C:\Python312\python.exe")


def test_no_python_anywhere_gives_none(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "none"))
    monkeypatch.setenv("ProgramFiles", str(tmp_path / "none"))
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    # (a real C:\Python3x on a Windows test machine would legitimately be found, so only check the POSIX result here)
    assert toolchain_mod._find_python("", windows=False) is None
