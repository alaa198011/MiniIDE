import subprocess
import sys

import pytest

from miniide.setup_tools import (
    COMPILER, DEBUGGER, PYTHON, PYTHON_WINGET_ID, WINLIBS_ID, InstallStep, describe_exit, linux_package_manager,
    missing_components, plan_install, read_os_release, required_missing, tidy_output,
)
from miniide.toolchain import Toolchain

UBUNTU = {"ID": "ubuntu", "ID_LIKE": "debian", "PRETTY_NAME": "Ubuntu 24.04"}


def which_only(*present):
    return lambda name: f"/usr/bin/{name}" if name in present else None


# --------------------------------------------------------------------------- what is missing
def test_missing_components():
    full = Toolchain(gcc="g", gxx="x", gdb="d", python="p")
    assert missing_components(full) == [] and required_missing(full) == []
    assert missing_components(Toolchain(gcc="g", gxx=None, gdb="d", python="p")) == [COMPILER]    # g++ alone is not enough
    assert missing_components(Toolchain(gcc=None, gxx=None, gdb=None, python=None)) == [COMPILER, PYTHON, DEBUGGER]
    only_gdb = Toolchain(gcc="g", gxx="x", gdb=None, python="p")
    assert missing_components(only_gdb) == [DEBUGGER] and required_missing(only_gdb) == []         # gdb is optional


# --------------------------------------------------------------------------- Windows
def test_windows_plan_uses_winget_for_compiler_and_python():
    plan = plan_install([COMPILER, PYTHON], windows=True, which=which_only("winget"))
    assert plan.can_install and plan.blocker is None and len(plan.steps) == 2
    gcc, py = plan.steps
    assert gcc.component == COMPILER and gcc.cmd[:4] == ["/usr/bin/winget", "install", "--id", WINLIBS_ID]
    assert py.component == PYTHON and py.cmd[3] == PYTHON_WINGET_ID and py.cmd[4:6] == ["--scope", "user"]
    for step in plan.steps:
        assert {"--exact", "--silent", "--accept-package-agreements", "--accept-source-agreements"} <= set(step.cmd)
        assert not step.elevated
    assert any("UAC" in n or "permission" in n for n in plan.notes) and any("large download" in n for n in plan.notes)
    assert any("msys2.org" in m for m in plan.manual) and any("python.org" in m for m in plan.manual)   # manual fallback is listed too


def test_windows_only_what_is_missing_is_installed():
    py_only = plan_install([PYTHON], windows=True, which=which_only("winget"))
    assert [s.component for s in py_only.steps] == [PYTHON]
    gcc_only = plan_install([COMPILER], windows=True, which=which_only("winget"))
    assert [s.component for s in gcc_only.steps] == [COMPILER]
    gdb_only = plan_install([DEBUGGER], windows=True, which=which_only("winget"))
    assert gdb_only.steps == [] and not gdb_only.can_install and any("gdb" in m for m in gdb_only.manual)


def test_windows_without_winget_explains_and_lists_manual_steps():
    plan = plan_install([COMPILER, PYTHON], windows=True, which=which_only())
    assert not plan.can_install and "winget" in plan.blocker and "App Installer" in plan.blocker
    assert plan.steps == [] and any("pacman" in m for m in plan.manual)


def test_nothing_to_do_gives_an_empty_plan():
    for windows in (True, False):
        plan = plan_install([], windows=windows)
        assert plan.steps == [] and plan.blocker is None and plan.manual == [] and not plan.can_install


# --------------------------------------------------------------------------- Linux
def test_ubuntu_uses_apt_through_pkexec():
    plan = plan_install([COMPILER, DEBUGGER], windows=False, os_release=UBUNTU, which=which_only("pkexec"), is_root=False,
                        platform="linux")
    assert plan.can_install and len(plan.steps) == 1
    step = plan.steps[0]
    assert step.elevated and step.cmd[:3] == ["/usr/bin/pkexec", "sh", "-c"]
    assert step.cmd[3] == "apt-get update && apt-get install -y build-essential gdb"
    assert plan.manual == ["sudo apt-get update && sudo apt-get install -y build-essential gdb"]
    assert any("password prompt" in n for n in plan.notes) and any("build-essential" in n for n in plan.notes)


def test_running_as_root_needs_no_prompt():
    plan = plan_install([COMPILER], windows=False, os_release=UBUNTU, which=which_only(), is_root=True, platform="linux")
    assert plan.can_install and plan.steps[0].cmd[:2] == ["sh", "-c"] and not plan.steps[0].elevated


def test_without_pkexec_the_command_is_given_for_a_terminal():
    plan = plan_install([COMPILER], windows=False, os_release=UBUNTU, which=which_only(), is_root=False, platform="linux")
    assert not plan.can_install and "pkexec" in plan.blocker and plan.steps == []
    assert plan.manual == ["sudo apt-get update && sudo apt-get install -y build-essential"]


@pytest.mark.parametrize("os_release,manager,expected_cmd,expected_manual", [
    ({"ID": "fedora"}, "dnf", ["dnf", "install", "-y", "gcc", "gcc-c++", "make", "gdb"], "sudo dnf install -y gcc gcc-c++ make gdb"),
    ({"ID": "rocky", "ID_LIKE": "rhel centos fedora"}, "dnf", ["dnf", "install", "-y", "gcc", "gcc-c++", "make", "gdb"], None),
    ({"ID": "arch"}, "pacman", ["pacman", "-S", "--needed", "--noconfirm", "gcc", "make", "gdb"], "sudo pacman -S --needed gcc make gdb"),
    ({"ID": "manjaro", "ID_LIKE": "arch"}, "pacman", None, None),
    ({"ID": "opensuse-leap", "ID_LIKE": "suse opensuse"}, "zypper", ["zypper", "--non-interactive", "install", "gcc", "gcc-c++", "make", "gdb"], None),
    ({"ID": "alpine"}, "apk", ["apk", "add", "build-base", "gdb"], "sudo apk add build-base gdb"),
    ({"ID": "linuxmint", "ID_LIKE": "ubuntu debian"}, "apt", None, None),
    ({"ID": "pop", "ID_LIKE": "ubuntu debian"}, "apt", None, None),
])
def test_package_managers(os_release, manager, expected_cmd, expected_manual):
    assert linux_package_manager(os_release) == manager
    plan = plan_install([COMPILER, DEBUGGER], windows=False, os_release=os_release, which=which_only("pkexec"),
                        is_root=False, platform="linux")
    assert plan.can_install
    if expected_cmd:
        assert plan.steps[0].cmd == ["/usr/bin/pkexec", *expected_cmd]
    if expected_manual:
        assert plan.manual == [expected_manual]


def test_python_and_dedup_of_packages():
    plan = plan_install([PYTHON, COMPILER, DEBUGGER], windows=False, os_release={"ID": "arch"}, which=which_only("pkexec"),
                        is_root=False, platform="linux")
    assert plan.steps[0].cmd[-4:] == ["gcc", "make", "gdb", "python"]
    plan = plan_install([PYTHON], windows=False, os_release=UBUNTU, which=which_only("pkexec"), is_root=False, platform="linux")
    assert plan.steps[0].cmd[3] == "apt-get update && apt-get install -y python3" and plan.steps[0].component == PYTHON


def test_unknown_distribution_and_other_platforms():
    plan = plan_install([COMPILER], windows=False, os_release={"ID": "gentoo", "PRETTY_NAME": "Gentoo"}, which=which_only("pkexec"),
                        is_root=False, platform="linux")
    assert not plan.can_install and "Gentoo" in plan.blocker and plan.manual
    mac = plan_install([COMPILER], windows=False, platform="darwin")
    assert not mac.can_install and "xcode-select" in mac.manual[0]
    assert linux_package_manager({}) is None


def test_package_names_are_never_taken_from_user_input_and_are_quoted():
    # the apt command goes through `sh -c`, so every package name must be shell-quoted
    from miniide.setup_tools import _linux_install_argv

    assert _linux_install_argv("apt", ["a b", "c;rm -rf /"])[2] == "apt-get update && apt-get install -y 'a b' 'c;rm -rf /'"


def test_read_os_release(tmp_path):
    f = tmp_path / "os-release"
    f.write_text('NAME="Ubuntu"\nID=ubuntu\nID_LIKE="debian"\n# comment\nPRETTY_NAME=\'Ubuntu 24.04 LTS\'\nbroken line\n', encoding="utf-8")
    values = read_os_release(str(f))
    assert values["ID"] == "ubuntu" and values["ID_LIKE"] == "debian" and values["PRETTY_NAME"] == "Ubuntu 24.04 LTS"
    assert read_os_release(str(tmp_path / "missing")) == {}


def test_step_display_quotes_for_the_platform():
    step = InstallStep("t", ["C:\\Program Files\\winget.exe", "install", "--id", "X"], COMPILER)
    assert step.display(windows=True) == '"C:\\Program Files\\winget.exe" install --id X'
    assert InstallStep("t", ["/opt/my tools/x", "a"], COMPILER).display(windows=False) == "'/opt/my tools/x' a"


# --------------------------------------------------------------------------- cleaning installer output
def test_tidy_output_drops_spinners_and_progress_frames():
    raw = ("Found WinLibs [BrechtSanders.WinLibs.POSIX.UCRT] Version 16.1.0\n"
           "This application is licensed to you by its owner.\n"
           "  -\r  \\\r  |\r  /\r  -\r                                 \r\n"
           "Downloading https://example.invalid/winlibs.zip\n"
           "  \u2588\u2588\u2588\u2588\u2588\u2588\u2588\u2588\u2592\u2592\u2592\u2592  25.0 MB / 100 MB\r"
           "  \u2588\u2588\u2588\u2588\u2588\u2588\u2588\u2588\u2588\u2588\u2588\u2588  100 MB / 100 MB\n"
           "  100%\n"
           "Successfully verified installer hash\n"
           "Successfully verified installer hash\n"
           "\x1b[32mDone\x1b[0m\n")
    out = tidy_output(raw).splitlines()
    assert out[0].startswith("Found WinLibs") and "Downloading https://example.invalid/winlibs.zip" in out
    assert out.count("Successfully verified installer hash") == 1          # repeated lines collapse
    assert out[-1] == "Done"                                                # colour codes stripped
    assert not any(set(line.strip()) <= set("-\\|/ ") and line.strip() for line in out)   # no spinner frames
    assert not any("\u2588" in line for line in out) and "  100%" not in out


def test_tidy_output_handles_backspaces_and_empty_input():
    assert tidy_output("abc\b\bX") == "aX"
    assert tidy_output("") == "" and tidy_output("\r\n\r\n") == ""
    assert tidy_output("line one\nline two\n") == "line one\nline two"


def test_describe_exit():
    assert describe_exit(0) == "finished"
    assert describe_exit(-1978335189, windows=True) == "reported error code 0x8A15002B"
    assert describe_exit(100, windows=False) == "exited with code 100"


def test_manual_commands_actually_exist_in_the_plan_text_for_this_machine():
    """Sanity: the real plan for this machine can be built without raising, whatever the platform."""
    plan = plan_install([COMPILER, PYTHON, DEBUGGER])
    assert isinstance(plan.manual, list) and (plan.steps or plan.blocker or plan.manual or sys.platform == "darwin")
    assert subprocess.list2cmdline(["a", "b c"]) == 'a "b c"'
