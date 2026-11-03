"""Run a command in an external terminal window (Linux and Windows).

Interactive console programs (``scanf``, ``input()``, GDB sessions) behave best in a real
terminal, which is also what Code::Blocks does.  The program is started through
:mod:`miniide.runwrap`, which keeps the window open after the program ends and avoids all
shell quoting problems.  The command builders are pure functions so they can be unit-tested
on any platform.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path
from typing import Callable, Mapping, Optional, Sequence

from . import runwrap
from .toolchain import IS_WINDOWS, ToolchainError

# (executable, arguments that precede the command to run)
LINUX_TERMINALS: list[tuple[str, list[str]]] = [
    ("gnome-terminal", ["--"]),
    ("konsole", ["-e"]),
    ("xfce4-terminal", ["-x"]),
    ("mate-terminal", ["-x"]),
    ("lxterminal", ["-e"]),
    ("alacritty", ["-e"]),
    ("kitty", []),
    ("xterm", ["-e"]),
    ("x-terminal-emulator", ["-e"]),
]


def wrapper_command(
    windows: bool = IS_WINDOWS,
    python: Optional[str] = None,
    frozen: Optional[bool] = None,
) -> list[str]:
    """Command prefix that starts the run-wrapper with the right interpreter."""
    exe = python or sys.executable
    if frozen if frozen is not None else getattr(sys, "frozen", False):
        return [exe, "--runwrap"]            # packaged app: the IDE executable doubles as the wrapper
    if windows and exe.lower().endswith("pythonw.exe"):
        exe = exe[: -len("pythonw.exe")] + "python.exe"   # a console window needs the console interpreter
    return [exe, str(Path(runwrap.__file__).resolve())]


def wrapped_command(
    cmd: Sequence[str],
    cwd: str | Path,
    env_extra: Optional[Mapping[str, str]] = None,
    path_prepend: Sequence[str] = (),
    **wrapper_kwargs,
) -> list[str]:
    argv = [*wrapper_command(**wrapper_kwargs), "--cwd", str(cwd)]
    for key, value in sorted((env_extra or {}).items()):
        argv += ["--env", f"{key}={value}"]
    for directory in path_prepend:
        argv += ["--path-prepend", str(directory)]
    return [*argv, "--", *cmd]


def linux_terminal_argv(
    wrapped: Sequence[str],
    which: Callable[[str], Optional[str]] = shutil.which,
) -> list[str]:
    for term, prefix in LINUX_TERMINALS:
        path = which(term)
        if path:
            return [path, *prefix, *wrapped]
    raise ToolchainError(
        "No terminal emulator found (tried gnome-terminal, konsole, xfce4-terminal, xterm, ...). "
        "Use the embedded console (Run) instead."
    )


def launch_in_terminal(
    cmd: Sequence[str],
    cwd: str | Path,
    env_extra: Optional[Mapping[str, str]] = None,
    path_prepend: Sequence[str] = (),
    windows: bool = IS_WINDOWS,
) -> None:
    wrapped = wrapped_command(cmd, cwd, env_extra, path_prepend, windows=windows)
    if windows:
        flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0x00000010)
        subprocess.Popen(wrapped, cwd=str(cwd), creationflags=flags)
    else:
        subprocess.Popen(linux_terminal_argv(wrapped), cwd=str(cwd), start_new_session=True)
