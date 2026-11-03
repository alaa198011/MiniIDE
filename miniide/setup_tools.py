"""Plan the automatic installation of a C/C++ compiler and Python (no Qt).

* **Windows** uses ``winget`` (the Windows Package Manager that ships with Windows 11 and current Windows 10):
  the compiler is the WinLibs build of GCC + MinGW-w64 (it includes g++, gdb and make), Python comes from
  the ``Python.Python.3.13`` package, installed for the current user.
* **Linux** uses the distribution's package manager, started through ``pkexec`` (the graphical administrator
  prompt) unless MiniIDE already runs as root.  When that is not possible the exact command is shown instead.

Nothing here runs anything: the functions return an :class:`InstallPlan` that the GUI shows, asks consent for and
executes.  All commands are fixed argument lists - no user input is ever placed into them.
"""
from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from typing import Callable, Optional

from .toolchain import Toolchain

COMPILER = "compiler"      # gcc *and* g++
PYTHON = "python"          # an interpreter for running scripts
DEBUGGER = "debugger"      # gdb (optional)

WINLIBS_ID = "BrechtSanders.WinLibs.POSIX.UCRT"
PYTHON_WINGET_ID = "Python.Python.3.13"
WINGET_FLAGS = ["--exact", "--silent", "--accept-package-agreements", "--accept-source-agreements"]

TITLES = {COMPILER: "C / C++ compiler (gcc, g++)", PYTHON: "Python interpreter", DEBUGGER: "Debugger (gdb)"}


@dataclass(frozen=True)
class InstallStep:
    title: str
    cmd: list[str]
    component: str
    elevated: bool = False            # will ask for administrator rights (polkit prompt / UAC)

    def display(self, windows: bool = sys.platform.startswith("win")) -> str:
        return subprocess.list2cmdline(self.cmd) if windows else shlex.join(self.cmd)


@dataclass
class InstallPlan:
    steps: list[InstallStep] = field(default_factory=list)
    manual: list[str] = field(default_factory=list)      # things to do by hand (commands / links), shown to the user
    notes: list[str] = field(default_factory=list)       # what to expect (permission prompts, download size)
    blocker: Optional[str] = None                        # why nothing can be installed automatically

    @property
    def can_install(self) -> bool:
        return bool(self.steps) and self.blocker is None


# ---------------------------------------------------------------------- what is missing
def missing_components(toolchain: Toolchain) -> list[str]:
    missing = []
    if not (toolchain.gcc and toolchain.gxx):
        missing.append(COMPILER)
    if not toolchain.python:
        missing.append(PYTHON)
    if not toolchain.gdb:
        missing.append(DEBUGGER)
    return missing


def required_missing(toolchain: Toolchain) -> list[str]:
    """The missing components that stop MiniIDE from working (the debugger is optional)."""
    return [c for c in missing_components(toolchain) if c != DEBUGGER]


# ---------------------------------------------------------------------- Linux
def read_os_release(path: str = "/etc/os-release") -> dict[str, str]:
    values: dict[str, str] = {}
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                key, sep, value = line.strip().partition("=")
                if sep and key:
                    values[key] = value.strip().strip('"').strip("'")
    except OSError:
        pass
    return values


def linux_package_manager(os_release: dict[str, str]) -> Optional[str]:
    """``apt`` / ``dnf`` / ``pacman`` / ``zypper`` / ``apk`` for the distribution described by os-release."""
    ids = [os_release.get("ID", "").lower(), *os_release.get("ID_LIKE", "").lower().split()]
    for ident in ids:
        if ident in ("debian", "ubuntu", "linuxmint", "pop", "raspbian", "kali", "elementary", "zorin"):
            return "apt"
        if ident in ("fedora", "rhel", "centos", "rocky", "almalinux", "ol", "amzn"):
            return "dnf"
        if ident in ("arch", "manjaro", "endeavouros", "artix", "garuda"):
            return "pacman"
        if ident in ("opensuse", "opensuse-leap", "opensuse-tumbleweed", "suse", "sles"):
            return "zypper"
        if ident == "alpine":
            return "apk"
    return None


_LINUX_PACKAGES = {
    "apt": {COMPILER: ["build-essential"], DEBUGGER: ["gdb"], PYTHON: ["python3"]},
    "dnf": {COMPILER: ["gcc", "gcc-c++", "make"], DEBUGGER: ["gdb"], PYTHON: ["python3"]},
    "pacman": {COMPILER: ["gcc", "make"], DEBUGGER: ["gdb"], PYTHON: ["python"]},   # Arch's gcc includes g++
    "zypper": {COMPILER: ["gcc", "gcc-c++", "make"], DEBUGGER: ["gdb"], PYTHON: ["python3"]},
    "apk": {COMPILER: ["build-base"], DEBUGGER: ["gdb"], PYTHON: ["python3"]},
}


def _linux_install_argv(manager: str, packages: list[str]) -> list[str]:
    """The command (without privilege escalation) that installs ``packages``."""
    if manager == "apt":
        # `update` first: a fresh machine has no package lists and the install would fail
        return ["sh", "-c", "apt-get update && apt-get install -y " + " ".join(shlex.quote(p) for p in packages)]
    if manager == "dnf":
        return ["dnf", "install", "-y", *packages]
    if manager == "pacman":
        return ["pacman", "-S", "--needed", "--noconfirm", *packages]
    if manager == "zypper":
        return ["zypper", "--non-interactive", "install", *packages]
    return ["apk", "add", *packages]


def _manual_linux_command(manager: str, packages: list[str]) -> str:
    joined = " ".join(packages)
    return {
        "apt": f"sudo apt-get update && sudo apt-get install -y {joined}",
        "dnf": f"sudo dnf install -y {joined}",
        "pacman": f"sudo pacman -S --needed {joined}",
        "zypper": f"sudo zypper install {joined}",
        "apk": f"sudo apk add {joined}",
    }[manager]


def _plan_linux(components: list[str], os_release: dict[str, str], which: Callable[[str], Optional[str]],
                is_root: bool) -> InstallPlan:
    plan = InstallPlan()
    manager = linux_package_manager(os_release)
    if manager is None:
        name = os_release.get("PRETTY_NAME") or os_release.get("ID") or "this Linux distribution"
        plan.blocker = f"MiniIDE does not know the package manager of {name}."
        plan.manual.append("Install gcc, g++ (the C++ compiler), make and gdb with your distribution's package manager.")
        return plan
    packages: list[str] = []
    for component in (COMPILER, DEBUGGER, PYTHON):
        if component in components:
            packages += [p for p in _LINUX_PACKAGES[manager][component] if p not in packages]
    if not packages:
        return plan
    plan.manual.append(_manual_linux_command(manager, packages))
    argv = _linux_install_argv(manager, packages)
    if is_root:
        step_cmd, elevated = argv, False
    elif which("pkexec"):
        step_cmd, elevated = [which("pkexec") or "pkexec", *argv], True
        plan.notes.append("A password prompt from your desktop will appear: installing system packages needs administrator rights.")
    else:
        plan.blocker = ("Installing system packages needs administrator rights, and the graphical prompt 'pkexec' "
                        "was not found. Run the command below in a terminal.")
        return plan
    title = "Install " + ", ".join(TITLES[c] for c in (COMPILER, DEBUGGER, PYTHON) if c in components)
    plan.steps.append(InstallStep(title, step_cmd, COMPILER if COMPILER in components else components[0], elevated))
    plan.notes.append(f"Packages: {', '.join(packages)} (via {manager}).")
    return plan


# ---------------------------------------------------------------------- Windows
def _plan_windows(components: list[str], which: Callable[[str], Optional[str]]) -> InstallPlan:
    plan = InstallPlan()
    wants_compiler = COMPILER in components
    wants_python = PYTHON in components
    if DEBUGGER in components and not wants_compiler:
        plan.manual.append("gdb is part of the WinLibs and MSYS2 compilers: install one of them, or in an MSYS2 UCRT64 "
                           "shell run  pacman -S mingw-w64-ucrt-x86_64-gdb")
    plan.manual += [
        "Compiler: install MSYS2 from https://www.msys2.org, open its 'MSYS2 UCRT64' shell and run  "
        "pacman -S mingw-w64-ucrt-x86_64-gcc mingw-w64-ucrt-x86_64-gdb  - or download WinLibs from https://winlibs.com",
        "Python: download the installer from https://www.python.org/downloads/ and tick 'Add python.exe to PATH'",
    ] if (wants_compiler or wants_python) else []

    if not (wants_compiler or wants_python):
        return plan
    winget = which("winget")
    if not winget:
        plan.blocker = ("winget (Windows Package Manager) was not found. It comes with Windows 11 and recent Windows 10 "
                        "as 'App Installer' - install or update that from the Microsoft Store, or install by hand "
                        "using the steps below.")
        return plan
    if wants_compiler:
        plan.steps.append(InstallStep(
            "Install GCC / G++ / gdb / make (WinLibs, MinGW-w64)",
            [winget, "install", "--id", WINLIBS_ID, *WINGET_FLAGS], COMPILER))
        plan.notes.append("The compiler is a large download (several hundred megabytes); this can take a few minutes.")
    if wants_python:
        plan.steps.append(InstallStep(
            "Install Python 3.13 (for the current user)",
            [winget, "install", "--id", PYTHON_WINGET_ID, "--scope", "user", *WINGET_FLAGS], PYTHON))
    plan.notes.append("Windows may show a permission (UAC) or Microsoft Store agreement prompt.")
    return plan


def plan_install(
    components: list[str],
    windows: bool = sys.platform.startswith("win"),
    os_release: Optional[dict[str, str]] = None,
    which: Callable[[str], Optional[str]] = shutil.which,
    is_root: Optional[bool] = None,
    platform: str = sys.platform,
) -> InstallPlan:
    """What to run to install ``components`` (any of COMPILER, PYTHON, DEBUGGER) on this system."""
    components = [c for c in (COMPILER, PYTHON, DEBUGGER) if c in components]
    if not components:
        return InstallPlan()
    if windows:
        return _plan_windows(components, which)
    if platform.startswith("linux"):
        if is_root is None:
            is_root = hasattr(os, "geteuid") and os.geteuid() == 0
        return _plan_linux(components, os_release if os_release is not None else read_os_release(), which, is_root)
    plan = InstallPlan(blocker="Automatic installation is only available on Windows and Linux.")
    plan.manual.append("macOS: run  xcode-select --install  (gives gcc / g++ commands) or  brew install gcc  with Homebrew.")
    return plan


# ---------------------------------------------------------------------- output of the installer programs
_ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
_SPINNER_ONLY = re.compile(r"^[\s\-\\|/]*$")
_BLOCK_BAR = re.compile(r"^[\s▀-▟]+\s*\d*\s*(%|KB|MB|GB|B)?[\s/\d.KMGB]*$")


def _apply_backspaces(line: str) -> str:
    out: list[str] = []
    for ch in line:
        if ch == "\b":
            if out:
                out.pop()
        else:
            out.append(ch)
    return "".join(out)


def tidy_output(text: str) -> str:
    """Make the output of winget / package managers readable in a log view.

    Progress bars and spinners repaint the same line with ``\\r`` and backspaces; a text view would show every
    frame.  Keep only the last frame of each line and drop pure spinner / progress-bar lines."""
    cleaned: list[str] = []
    for raw in _ANSI.sub("", text).split("\n"):
        line = _apply_backspaces(raw.split("\r")[-1] if not raw.endswith("\r") else raw.rstrip("\r").split("\r")[-1])
        line = line.rstrip()
        if _SPINNER_ONLY.match(line) or _BLOCK_BAR.match(line):
            continue
        if cleaned and cleaned[-1] == line:
            continue
        cleaned.append(line)
    return "\n".join(cleaned)


def describe_exit(code: int, windows: bool = sys.platform.startswith("win")) -> str:
    """Human wording for the exit code of an installer step."""
    if code == 0:
        return "finished"
    if windows:
        return f"reported error code 0x{code & 0xFFFFFFFF:08X}"
    return f"exited with code {code}"
