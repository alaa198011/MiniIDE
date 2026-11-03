"""Human-readable explanations for abnormal process exits (stdlib only, no Qt)."""
from __future__ import annotations

import signal
import sys
from typing import Optional

IS_WINDOWS = sys.platform.startswith("win")

# NTSTATUS codes that show up as process exit codes on Windows.
WINDOWS_STATUS = {
    0xC0000005: "access violation (like a segmentation fault)",
    0xC000001D: "illegal instruction",
    0xC0000094: "integer division by zero",
    0xC00000FD: "stack overflow",
    0xC0000135: "a required DLL was not found - is the compiler's bin folder on PATH?",
    0xC0000139: "entry point not found in a DLL (mixed MinGW/UCRT runtimes?)",
    0xC000007B: "bad image: 32-bit / 64-bit mismatch between the program and a DLL",
    0xC0000409: "stack buffer overrun or abort()",
    0xC000013A: "terminated by Ctrl+C",
}


def describe_exit(code: int, crashed: bool = False, windows: bool = IS_WINDOWS) -> Optional[str]:
    """Short explanation of an exit code, or ``None`` if there is nothing useful to add.

    ``crashed`` is true when the process was killed by a signal (POSIX) / exception (Windows),
    in which case ``code`` holds the signal number on POSIX (QProcess convention) or its negative
    (``subprocess`` convention).
    """
    if windows:
        status = code & 0xFFFFFFFF
        text = WINDOWS_STATUS.get(status)
        return f"0x{status:08X}: {text}" if text else None
    if crashed or code < 0:
        number = abs(code)
        try:
            name = signal.Signals(number).name
        except ValueError:
            return None
        try:
            return f"{name} ({signal.strsignal(number)})"
        except (ValueError, AttributeError):
            return name
    return None
