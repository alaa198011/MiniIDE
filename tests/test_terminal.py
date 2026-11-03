import json
import subprocess
import sys
from pathlib import Path

import pytest

from miniide import runwrap
from miniide.exitcodes import describe_exit
from miniide.terminal import linux_terminal_argv, wrapped_command, wrapper_command
from miniide.toolchain import ToolchainError

from conftest import IS_WINDOWS

RUNWRAP = str(Path(runwrap.__file__).resolve())


def _which(*available):
    return lambda name: f"/usr/bin/{name}" if name in available else None


# --------------------------------------------------------------------------- command construction
def test_wrapper_command_variants():
    assert wrapper_command(windows=False, python="/usr/bin/python3", frozen=False) == ["/usr/bin/python3", RUNWRAP]
    assert wrapper_command(windows=False, python="/opt/miniide", frozen=True) == ["/opt/miniide", "--runwrap"]
    # pythonw.exe has no console; the console interpreter must be used for a terminal window
    assert wrapper_command(windows=True, python=r"C:\Py\pythonw.exe", frozen=False)[0] == r"C:\Py\python.exe"
    assert wrapper_command(windows=True, python=r"C:\Py\python.exe", frozen=False)[0] == r"C:\Py\python.exe"


def test_wrapped_command_passes_everything_as_separate_arguments():
    argv = wrapped_command(
        ["C:\\my dir\\a.exe", "100%", "a&b"], "C:\\proj x",
        env_extra={"B": "2", "A": "1=1"}, path_prepend=["C:\\mingw\\bin"],
        windows=True, python="py.exe", frozen=False,
    )
    assert argv[0] == "py.exe"
    assert argv[argv.index("--cwd") + 1] == "C:\\proj x"
    assert ["--env", "A=1=1", "--env", "B=2"] == argv[argv.index("--env"):argv.index("--env") + 4]   # sorted, '=' kept
    assert argv[argv.index("--path-prepend") + 1] == "C:\\mingw\\bin"
    assert argv[argv.index("--") + 1:] == ["C:\\my dir\\a.exe", "100%", "a&b"]       # untouched, no quoting


def test_prefers_gnome_terminal():
    argv = linux_terminal_argv(["py", "wrap", "--", "./a"], which=_which("xterm", "gnome-terminal"))
    assert argv == ["/usr/bin/gnome-terminal", "--", "py", "wrap", "--", "./a"]


def test_falls_back_to_xterm_with_dash_e():
    assert linux_terminal_argv(["w"], which=_which("xterm"))[:2] == ["/usr/bin/xterm", "-e"]


def test_no_terminal_raises_helpful_error():
    with pytest.raises(ToolchainError, match="terminal"):
        linux_terminal_argv(["w"], which=_which())


# --------------------------------------------------------------------------- the real wrapper, end to end
NASTY_ARGS = [
    "plain", "with space", 'quo"te', 'both "q" and space', "100%", "%PATH%", "amp&ersand", "pipe|redirect>out",
    "caret^", "bang!", "paren(s)", "$HOME", "`tick`", "'single'", "--flag", "",
    "unicode-ü-文字-مرحبا", "trailing\\", "C:\\dir with space\\", "back\\slash\\\\", "semi;colon",
]
DUMP_ARGV = "import json, sys; json.dump(sys.argv[2:], open(sys.argv[1], 'w', encoding='utf-8'), ensure_ascii=False)"


def run_wrapper(extra, cmd, **kw):
    return subprocess.run(
        [sys.executable, RUNWRAP, *extra, "--", *cmd],
        input="\n", capture_output=True, encoding="utf-8", errors="replace", timeout=60, **kw,
    )


def test_wrapper_delivers_awkward_arguments_unchanged(tmp_path):
    out = tmp_path / "argv.json"
    r = run_wrapper([], [sys.executable, "-c", DUMP_ARGV, str(out), *NASTY_ARGS])
    assert r.returncode == 0, r.stderr
    assert json.loads(out.read_text(encoding="utf-8")) == NASTY_ARGS
    assert "[Process exited with code 0]" in r.stdout and "Press Enter" in r.stdout


def test_wrapper_runs_in_directory_with_awkward_name(tmp_path):
    weird = tmp_path / "my proj & 100% ünï (x)"
    weird.mkdir()
    out = tmp_path / "cwd.json"
    code = "import json, os, sys; json.dump(os.getcwd(), open(sys.argv[1], 'w', encoding='utf-8'))"
    r = run_wrapper(["--cwd", str(weird)], [sys.executable, "-c", code, str(out)])
    assert r.returncode == 0, r.stderr
    assert Path(json.loads(out.read_text(encoding="utf-8"))).samefile(weird)


def test_wrapper_sets_env_and_path_prepend(tmp_path):
    out = tmp_path / "env.json"
    code = ("import json, os, sys; json.dump({'v': os.environ.get('MINIIDE_T'), 'p': os.environ['PATH']}, "
            "open(sys.argv[1], 'w', encoding='utf-8'))")
    r = run_wrapper(["--env", "MINIIDE_T=a=b c", "--path-prepend", str(tmp_path)], [sys.executable, "-c", code, str(out)])
    assert r.returncode == 0, r.stderr
    got = json.loads(out.read_text(encoding="utf-8"))
    assert got["v"] == "a=b c" and got["p"].startswith(str(tmp_path))


def test_wrapper_reports_exit_code_and_pauses(tmp_path):
    r = run_wrapper([], [sys.executable, "-c", "raise SystemExit(3)"])
    assert r.returncode == 3 and "[Process exited with code 3]" in r.stdout and "Press Enter" in r.stdout


def test_wrapper_no_pause_option():
    r = run_wrapper(["--no-pause"], [sys.executable, "-c", "pass"])
    assert "Press Enter" not in r.stdout


def test_wrapper_reports_missing_program():
    r = run_wrapper(["--no-pause"], ["definitely-not-a-program-xyz"])
    assert "Failed to start" in r.stdout and r.returncode == 127   # shell convention: command not found


def test_wrapper_survives_closed_stdin():
    r = subprocess.run([sys.executable, RUNWRAP, "--", sys.executable, "-c", "pass"],
                       stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0


def test_wrapper_usage_errors():
    assert subprocess.run([sys.executable, RUNWRAP, "no-separator"], capture_output=True, text=True).returncode != 0
    assert subprocess.run([sys.executable, RUNWRAP, "--"], capture_output=True, text=True).returncode != 0
    assert subprocess.run([sys.executable, RUNWRAP, "--bogus", "--", "x"], capture_output=True, text=True).returncode != 0


@pytest.mark.skipif(IS_WINDOWS, reason="POSIX signals")
def test_wrapper_names_the_signal_that_killed_the_program():
    r = run_wrapper(["--no-pause"], [sys.executable, "-c", "import os, signal; os.kill(os.getpid(), signal.SIGSEGV)"])
    assert "SIGSEGV" in r.stdout


# --------------------------------------------------------------------------- exit-code descriptions
def test_describe_exit_windows_statuses():
    assert "DLL" in describe_exit(0xC0000135, windows=True)
    assert "DLL" in describe_exit(-1073741515, windows=True)               # same status as a signed int
    assert "access violation" in describe_exit(0xC0000005, crashed=True, windows=True)
    assert describe_exit(1, windows=True) is None and describe_exit(0, windows=True) is None


def test_describe_exit_posix_signals():
    assert describe_exit(11, crashed=True, windows=False).startswith("SIGSEGV")
    assert describe_exit(-9, windows=False).startswith("SIGKILL")           # subprocess convention
    assert describe_exit(1, windows=False) is None
    assert describe_exit(9999, crashed=True, windows=False) is None


@pytest.mark.skipif(IS_WINDOWS, reason="needs a POSIX pseudo-terminal")
def test_ctrl_c_stops_the_program_but_not_the_wrapper():
    """In a real terminal Ctrl+C must interrupt the child; the wrapper then still shows the exit code.

    The pseudo-terminal experiment runs in its own single-threaded process: forking inside this
    (Qt, multi-threaded) test process would be unsafe.
    """
    script = Path(__file__).with_name("pty_ctrl_c_check.py")
    r = subprocess.run([sys.executable, str(script), RUNWRAP], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr


# --------------------------------------------------------------------------- launching, end to end
@pytest.mark.skipif(IS_WINDOWS, reason="uses a fake POSIX terminal emulator")
def test_launch_in_terminal_end_to_end_with_a_fake_terminal(tmp_path, monkeypatch):
    """Everything except the real terminal window: terminal lookup -> wrapper -> program, with cwd and env."""
    import time

    from miniide.terminal import launch_in_terminal

    fakebin = tmp_path / "bin"
    fakebin.mkdir()
    fake = fakebin / "xterm"                                          # behaves like `xterm -e prog args...`
    fake.write_text('#!/bin/sh\nshift\nexec "$@" < /dev/null\n', encoding="utf-8")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", str(fakebin))                          # only the fake terminal is "installed"

    work = tmp_path / "work dir & more"
    work.mkdir()
    out = tmp_path / "result.json"
    code = ("import json, os, sys; json.dump({'cwd': os.getcwd(), 'env': os.environ.get('MINIIDE_T'), "
            "'path': os.environ['PATH'], 'args': sys.argv[2:]}, open(sys.argv[1], 'w', encoding='utf-8'))")
    launch_in_terminal([sys.executable, "-c", code, str(out), "a b", "100%"], work,
                       env_extra={"MINIIDE_T": "hello"}, path_prepend=[str(tmp_path)], windows=False)

    deadline = time.monotonic() + 20
    while not out.exists() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert out.exists(), "the program never ran"
    time.sleep(0.2)
    got = json.loads(out.read_text(encoding="utf-8"))
    assert Path(got["cwd"]).samefile(work) and got["env"] == "hello"
    assert got["path"].startswith(str(tmp_path)) and got["args"] == ["a b", "100%"]


def test_launch_without_any_terminal_raises_a_helpful_error(tmp_path, monkeypatch):
    from miniide.terminal import launch_in_terminal

    monkeypatch.setenv("PATH", str(tmp_path))                         # empty directory: no terminal emulator
    if IS_WINDOWS:
        pytest.skip("Windows opens a new console instead of looking for a terminal emulator")
    with pytest.raises(ToolchainError, match="terminal"):
        launch_in_terminal(["x"], tmp_path, windows=False)


def test_packaged_app_can_act_as_the_wrapper():
    """In a frozen build the IDE executable is the launcher: `miniide --runwrap ...` must work."""
    r = subprocess.run(
        [sys.executable, "-m", "miniide", "--runwrap", "--no-pause", "--", sys.executable, "-c", "print('from child')"],
        capture_output=True, text=True, timeout=60, env={**__import__("os").environ, "QT_QPA_PLATFORM": "offscreen"},
    )
    assert r.returncode == 0, r.stderr
    assert "from child" in r.stdout and "[Process exited with code 0]" in r.stdout
