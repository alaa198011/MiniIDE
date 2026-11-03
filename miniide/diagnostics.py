"""Parse compiler / interpreter output into clickable diagnostics (no Qt)."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from .toolchain import Language


@dataclass(frozen=True)
class Diagnostic:
    file: str          # may be "" when the tool names no file (e.g. linker errors)
    line: int          # 1-based, 0 if unknown
    column: int        # 1-based, 0 if unknown
    severity: str      # "error" | "warning" | "note"
    message: str

    @property
    def navigable(self) -> bool:
        return bool(self.file) and self.line > 0


# "<file>:<line>[:<col>]: error|warning|note: <msg>".  The optional drive-letter
# group requires a slash after the colon so "C:\x.c:3:1:" parses correctly but a
# Unix file called "a" in "a:3:5: error" does not.
_FILE = r"(?P<file>(?:[A-Za-z]:(?=[\\/]))?[^:\n]+?)"
GCC_RE = re.compile(
    rf"^{_FILE}:(?P<line>\d+):(?:(?P<col>\d+):)?\s*"
    r"(?P<sev>fatal error|error|warning|note):\s*(?P<msg>.*?)\s*$"
)
# Linker errors.  Real GNU ld output looks like
#   "main.c:12:(.text+0xe): undefined reference to `foo'"   (built with -g)
#   "main.c:(.text+0xe): undefined reference to `foo'"        (no line info)
LINK_RE = re.compile(
    rf"^{_FILE}:(?:(?P<line>\d+):)?\s*(?:\([^)]*\):\s*)?"
    r"(?P<msg>(?:undefined reference|multiple definition) .*?)\s*$"
)
# "gcc: error: nofile.c: No such file or directory" / "collect2: error: ld returned 1 exit status"
TOOL_RE = re.compile(r"^(?P<tool>[\w+.\-]+): (?P<sev>fatal error|error|warning): (?P<msg>.*?)\s*$")

PY_FRAME_RE = re.compile(r'^\s*File "(?P<file>[^"]+)", line (?P<line>\d+)', re.MULTILINE)


def _severity(word: str) -> str:
    return "error" if word == "fatal error" else word


def parse_gcc(text: str) -> list[Diagnostic]:
    out: list[Diagnostic] = []
    for raw in text.splitlines():
        line = raw.rstrip("\r")
        m = GCC_RE.match(line)
        if m:
            out.append(Diagnostic(
                m["file"], int(m["line"]), int(m["col"] or 0), _severity(m["sev"]), m["msg"]
            ))
            continue
        m = LINK_RE.match(line)
        if m:
            out.append(Diagnostic(m["file"], int(m["line"] or 0), 0, "error", m["msg"]))
            continue
        m = TOOL_RE.match(line)
        if m:
            out.append(Diagnostic("", 0, 0, _severity(m["sev"]), f'{m["tool"]}: {m["msg"]}'))
    return out


def _is_within(path: str, directory: str) -> bool:
    try:
        return Path(path).absolute().is_relative_to(Path(directory).absolute())
    except (ValueError, OSError):
        return False


def parse_python_traceback(text: str, prefer_dir: Optional[str] = None) -> list[Diagnostic]:
    """Turn the last traceback in ``text`` into one diagnostic.

    It points at the innermost frame inside ``prefer_dir`` (the user's own
    code) when given, otherwise at the innermost frame overall.  SyntaxErrors,
    which have a single ``File`` line and no "Traceback" header, work too.
    """
    start = text.rfind("Traceback (most recent call last)")
    block = text[start:] if start >= 0 else text
    frames = [
        (m["file"], int(m["line"]))
        for m in PY_FRAME_RE.finditer(block)
        if not m["file"].startswith("<")
    ]
    if not frames:
        return []
    chosen = frames[-1]
    if prefer_dir:
        inside = [f for f in frames if _is_within(f[0], prefer_dir)]
        if inside:
            chosen = inside[-1]
    lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
    message = lines[-1] if lines else "error"
    return [Diagnostic(chosen[0], chosen[1], 0, "error", message)]


def parse_output(text: str, language: Language, prefer_dir: Optional[str] = None) -> list[Diagnostic]:
    if language in (Language.C, Language.CPP):
        return parse_gcc(text)
    if language is Language.PYTHON:
        return parse_python_traceback(text, prefer_dir)
    return []


def resolve_path(diag_file: str, cwd: os.PathLike | str) -> Path:
    p = Path(diag_file)
    return p if p.is_absolute() else Path(cwd) / p


def summarize(diags: list[Diagnostic]) -> tuple[int, int]:
    """(errors, warnings)"""
    errors = sum(1 for d in diags if d.severity == "error")
    warnings = sum(1 for d in diags if d.severity == "warning")
    return errors, warnings
