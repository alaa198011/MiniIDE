"""Compiler / interpreter discovery and build-plan construction.

Everything in this module is plain Python (no Qt) so it can be unit-tested on
any platform.  Functions that behave differently on Windows take a
``windows`` argument so both code paths can be tested from one machine.
"""
from __future__ import annotations

import glob
import json
import logging
import os
import re
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Iterable, Optional, Sequence

IS_WINDOWS = sys.platform.startswith("win")
log = logging.getLogger("miniide.toolchain")
# A GUI process has no console: stop child console programs from flashing a window on Windows.
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if IS_WINDOWS else 0

# GCC translates its messages according to the locale.  Forcing the C locale
# keeps "error:" / "warning:" in English so the problem parser keeps working
# on a German, Arabic, ... system.
COMPILE_ENV = {"LC_ALL": "C", "LANG": "C"}


class Language(Enum):
    C = "c"
    CPP = "c++"
    PYTHON = "python"
    HEADER = "header"
    UNKNOWN = "unknown"


C_EXTENSIONS = frozenset({".c"})
CPP_EXTENSIONS = frozenset({".cpp", ".cc", ".cxx", ".c++"})
HEADER_EXTENSIONS = frozenset({".h", ".hpp", ".hh", ".hxx"})
PYTHON_EXTENSIONS = frozenset({".py", ".pyw"})


def language_for(path: os.PathLike | str) -> Language:
    ext = Path(path).suffix.lower()
    if ext in C_EXTENSIONS:
        return Language.C
    if ext in CPP_EXTENSIONS:
        return Language.CPP
    if ext in PYTHON_EXTENSIONS:
        return Language.PYTHON
    if ext in HEADER_EXTENSIONS:
        return Language.HEADER
    return Language.UNKNOWN


class ToolchainError(Exception):
    """Raised when a build cannot be planned (missing compiler, bad file type)."""


# Typical Windows locations of MinGW-w64 distributions.  Only used when the
# tool is not already on PATH.
def _windows_search_dirs() -> list[str]:
    dirs = [
        r"C:\msys64\ucrt64\bin",
        r"C:\msys64\mingw64\bin",
        r"C:\mingw64\bin",
        r"C:\MinGW\bin",
        r"C:\TDM-GCC-64\bin",
        r"C:\ProgramData\mingw64\mingw64\bin",
    ]
    profile = os.environ.get("USERPROFILE")
    if profile:
        dirs.append(os.path.join(profile, "scoop", "apps", "gcc", "current", "bin"))
        dirs.append(os.path.join(profile, "scoop", "apps", "mingw", "current", "bin"))
    dirs.append(r"C:\ProgramData\chocolatey\lib\mingw\tools\install\mingw64\bin")
    local = os.environ.get("LOCALAPPDATA")
    if local:
        dirs.extend(winget_tool_dirs(local))
    return dirs


def winget_tool_dirs(local_appdata: str) -> list[str]:
    """Where ``winget install BrechtSanders.WinLibs...`` leaves the compiler (its ``bin`` folders).

    The package folder is ``Packages\\BrechtSanders.WinLibs.<variant>_<source id>`` and the archive's own top-level
    folder (``mingw64``) sits inside it; both layouts are covered.  ``WinGet\\Links`` holds the command aliases
    winget creates for portable packages.
    """
    base = os.path.join(local_appdata, "Microsoft", "WinGet")
    packages = os.path.join(glob.escape(base), "Packages", "BrechtSanders.WinLibs*")
    found: list[str] = []
    for pattern in (os.path.join(packages, "*", "bin"), os.path.join(packages, "bin")):
        found.extend(sorted(glob.glob(pattern), reverse=True))        # newest-looking folder name first
    found.append(os.path.join(base, "Links"))
    return found


def find_tool(
    names: Sequence[str],
    override: str = "",
    extra_dirs: Iterable[str] = (),
) -> Optional[str]:
    """Locate an executable.

    ``override`` (from the user's settings) wins; if it is set but invalid we
    return ``None`` rather than silently using something else.
    """
    override = override.strip().strip('"')
    if override:
        if os.path.isfile(override):
            return override
        return shutil.which(override)
    for name in names:
        found = shutil.which(name)
        if found:
            return found
    dirs = [d for d in extra_dirs if os.path.isdir(d)]
    if dirs:
        search = os.pathsep.join(dirs)
        for name in names:
            found = shutil.which(name, path=search)
            if found:
                return found
    return None


@dataclass
class BuildSettings:
    c_flags: str = "-Wall -Wextra -g"
    cpp_flags: str = "-std=c++17 -Wall -Wextra -g"
    link_flags: str = "-lm"
    compile_all_in_folder: bool = False
    gcc_path: str = ""
    gxx_path: str = ""
    gdb_path: str = ""
    python_path: str = ""


@dataclass
class Toolchain:
    gcc: Optional[str] = None
    gxx: Optional[str] = None
    gdb: Optional[str] = None
    python: Optional[str] = None

    @classmethod
    def detect(cls, settings: Optional[BuildSettings] = None, windows: bool = IS_WINDOWS) -> "Toolchain":
        s = settings or BuildSettings()
        extra = _windows_search_dirs() if windows else ()
        tc = cls(
            gcc=find_tool(["gcc"], s.gcc_path, extra),
            gxx=find_tool(["g++"], s.gxx_path, extra),
            gdb=find_tool(["gdb"], s.gdb_path, extra),
            python=_find_python(s.python_path, windows),
        )
        log.info("toolchain detected: gcc=%s g++=%s gdb=%s python=%s", tc.gcc, tc.gxx, tc.gdb, tc.python)
        return tc


def _find_python(override: str, windows: bool) -> Optional[str]:
    """Interpreter used to run the user's scripts.

    Like Thonny, default to the interpreter that runs the IDE itself (when
    running from source).  A frozen build has no usable ``sys.executable``, so
    fall back to PATH.
    """
    if override.strip():
        return find_tool([], override)
    if not getattr(sys, "frozen", False) and sys.executable:
        return sys.executable
    names = ["python", "py"] if windows else ["python3", "python"]
    found = find_tool(names)
    if windows:
        if found and _is_store_stub(found):                # "python.exe" that only opens the Microsoft Store
            found = None
        if found is None:                                  # e.g. just installed by winget: PATH is not refreshed yet
            for candidate in windows_python_candidates():
                if os.path.isfile(candidate):
                    return candidate
    return found


def _is_store_stub(path: str) -> bool:
    return "\\windowsapps\\" in path.lower().replace("/", "\\")


def windows_python_candidates() -> list[str]:
    """``python.exe`` files of per-user and system installs from python.org / winget, newest version first."""
    patterns = []
    local, program_files = os.environ.get("LOCALAPPDATA"), os.environ.get("ProgramFiles")
    if local:
        patterns.append(os.path.join(glob.escape(local), "Programs", "Python", "Python3*", "python.exe"))
    if program_files:
        patterns.append(os.path.join(glob.escape(program_files), "Python3*", "python.exe"))
    patterns.append(r"C:\Python3*\python.exe")

    def version_key(path: str) -> int:
        digits = "".join(ch for ch in os.path.basename(os.path.dirname(path)) if ch.isdigit())
        return int(digits) if digits else 0               # Python313 -> 313 > Python39 -> 39

    found = [p for pattern in patterns for p in glob.glob(pattern)]
    return sorted(found, key=version_key, reverse=True)


def tool_version(path: Optional[str], timeout: float = 5.0) -> Optional[str]:
    """First line printed by ``<tool> --version``, or ``None`` if the tool cannot be run."""
    if not path:
        return None
    try:
        r = subprocess.run(
            [path, "--version"], capture_output=True, timeout=timeout,
            encoding="utf-8", errors="replace", creationflags=NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    lines = (r.stdout or r.stderr).strip().splitlines()
    return lines[0].strip() if lines and r.returncode == 0 else None


_VERSION_CACHE: dict[tuple[str, int, int], str] = {}


def tool_version_cached(path: Optional[str], timeout: float = 5.0) -> Optional[str]:
    """Like :func:`tool_version`, but remembers successful answers per (path, mtime, size).

    Safe to call from worker threads.  Failures are not cached, so a tool that was merely slow
    gets another chance the next time.
    """
    if not path:
        return None
    try:
        st = os.stat(path)
    except OSError:
        return None
    key = (path, st.st_mtime_ns, st.st_size)
    version = _VERSION_CACHE.get(key)
    if version is None:
        version = tool_version(path, timeout)
        if version is not None:
            _VERSION_CACHE[key] = version
    return version


def missing_tool_message(tool: str, windows: bool = IS_WINDOWS) -> str:
    if windows:
        return (
            f"'{tool}' was not found. Let MiniIDE install it (Help > Set Up Compiler & Python...), or install "
            "MinGW-w64 yourself, for example with MSYS2 (https://www.msys2.org): run "
            "'pacman -S mingw-w64-ucrt-x86_64-gcc' and add C:\\msys64\\ucrt64\\bin to PATH - or set the "
            "tool's location in Settings > Preferences."
        )
    return (
        f"'{tool}' was not found. Let MiniIDE install it (Help > Set Up Compiler & Python...), or install it "
        "yourself (Debian/Ubuntu: 'sudo apt install build-essential', Fedora: 'sudo dnf install gcc gcc-c++', "
        "Arch: 'sudo pacman -S gcc') - or set the tool's location in Settings > Preferences."
    )


def split_flags(text: str, windows: bool = IS_WINDOWS) -> list[str]:
    """Split a flags string such as ``-Wall -I"my dir"`` into arguments."""
    try:
        parts = shlex.split(text, posix=not windows)
    except ValueError:
        parts = text.split()
    if windows:  # non-posix mode keeps the quotes around tokens
        parts = [p[1:-1] if len(p) >= 2 and p[0] == p[-1] and p[0] in "\"'" else p for p in parts]
    return parts


def collect_sources(main: Path, language: Language) -> list[Path]:
    """All sources of the same language next to ``main`` (``main`` first)."""
    exts = C_EXTENSIONS if language is Language.C else CPP_EXTENSIONS
    others = sorted(
        p for p in main.parent.iterdir()
        if p.is_file() and p.suffix.lower() in exts and p != main
    )
    return [main, *others]


def parse_make_deps(text: str) -> list[str]:
    """Prerequisites listed in ``gcc -MM`` output (Makefile rules), in order, de-duplicated.

    Handles ``\\`` line continuations, ``\\ `` / ``\\#`` escapes, ``$$`` and Windows drive letters
    (the target/prerequisite separator is the first ``:`` followed by whitespace).
    """
    joined = text.replace("\\\r\n", " ").replace("\\\n", " ")
    deps: list[str] = []
    for line in joined.splitlines():
        m = re.search(r":(?=\s|$)", line)
        if not m:
            continue
        token, i, rest = [], 0, line[m.end():]
        while i <= len(rest):
            ch = rest[i] if i < len(rest) else " "
            if ch == "\\" and i + 1 < len(rest) and rest[i + 1] in " #":   # Make escapes: "\\ " and "\\#"
                token.append(rest[i + 1])
                i += 2
                continue
            if ch.isspace():
                if token:
                    path = "".join(token).replace("$$", "$")
                    if path not in deps:
                        deps.append(path)
                    token = []
            else:
                token.append(ch)
            i += 1
    return deps


@dataclass
class BuildStep:
    """One external command of a build: compiling a file, or linking."""

    cmd: list[str]
    description: str                                    # "Compiling src/main.c" - shown in the console
    output: Optional[Path] = None                       # file it produces (its folder is created first)
    kind: str = "compile"                               # "compile" | "link"
    source: Optional[Path] = None                       # compile steps: the file being compiled
    depfile: Optional[Path] = None                      # compile steps: gcc -MMD output (headers it used)
    db_cmd: Optional[list[str]] = None                  # compile steps: command for compile_commands.json


@dataclass
class BuildPlan:
    language: Language
    source: Path
    cwd: Path
    compile_cmd: Optional[list[str]]
    run_cmd: list[str]
    debug_cmd: Optional[list[str]]
    output: Optional[Path]
    path_prepend: list[str] = field(default_factory=list)
    run_env: dict[str, str] = field(default_factory=dict)
    sources: list[Path] = field(default_factory=list)
    deps_cmd: Optional[list[str]] = None
    run_cwd: Optional[Path] = None                      # where the program runs (default: ``cwd``)

    # -- what a build consists of -------------------------------------------
    # A single-file plan is one compile command that always runs.  ``ProjectBuildPlan`` overrides these
    # to provide many steps of which only the out-of-date ones run.
    show_commands = True                                # console shows "$ command" rather than "[n/N] ..."
    incremental = False                                 # does *Build* skip up-to-date work?

    @property
    def run_directory(self) -> Path:
        return self.run_cwd or self.cwd

    @property
    def needs_compile(self) -> bool:
        return self.compile_cmd is not None

    def build_steps(self) -> list[BuildStep]:
        if self.compile_cmd is None:
            return []
        return [BuildStep(self.compile_cmd, f"Compiling {self.source.name}", self.output, "compile", self.source)]

    def pending_steps(self, force: bool = True) -> list[BuildStep]:
        return self.build_steps()

    def record_step(self, step: BuildStep) -> None:
        """Called after a step succeeded (single-file builds record once, after the whole build)."""

    # -- incremental-build bookkeeping --------------------------------------
    @property
    def record_path(self) -> Optional[Path]:
        return None if self.output is None else self.output.with_name(self.output.name + ".buildinfo.json")

    def record_build(self) -> None:
        """Remember how and from which files the executable was just built.

        Called after a successful compile.  The header list comes from a separate
        ``gcc -MM`` run because ``-MMD`` cannot report dependencies for several
        sources compiled in one command (each overwrites the same .d file).
        """
        if self.record_path is None or self.compile_cmd is None:
            return
        deps: list[str] = []
        if self.deps_cmd:
            try:
                r = subprocess.run(
                    self.deps_cmd, cwd=self.cwd, capture_output=True, timeout=30,
                    env={**os.environ, **COMPILE_ENV}, encoding="utf-8", errors="replace",
                    creationflags=NO_WINDOW,
                )
                if r.returncode == 0:
                    deps = [str(self.cwd / d) if not os.path.isabs(d) else d for d in parse_make_deps(r.stdout)]
            except (OSError, subprocess.SubprocessError):
                pass  # no header info: only the sources are tracked
        self.record_path.write_text(
            json.dumps({"version": 1, "command": self.compile_cmd, "deps": deps}), encoding="utf-8"
        )

    def is_up_to_date(self) -> bool:
        """True if the executable is newer than every source *and header* it was built from,
        and was built with the same command line (flags, compiler, sources).

        Without a build record (built elsewhere / by an older MiniIDE) we assume stale.
        """
        if self.output is None:
            return True
        try:
            built = self.output.stat().st_mtime_ns
            record = json.loads(self.record_path.read_text(encoding="utf-8"))  # type: ignore[union-attr]
            if record.get("command") != self.compile_cmd:
                return False
            files = [*self.sources, *(Path(d) for d in record.get("deps", []))]
            return all(f.stat().st_mtime_ns <= built for f in files)
        except (OSError, ValueError):
            return False  # missing exe / record / header, or unreadable record


def make_plan(
    source: os.PathLike | str,
    toolchain: Toolchain,
    settings: Optional[BuildSettings] = None,
    windows: bool = IS_WINDOWS,
) -> BuildPlan:
    settings = settings or BuildSettings()
    source = Path(source).absolute()
    lang = language_for(source)
    cwd = source.parent

    if lang is Language.PYTHON:
        if not toolchain.python:
            raise ToolchainError("No Python interpreter found. Set one in Settings > Preferences.")
        return BuildPlan(
            language=lang,
            source=source,
            cwd=cwd,
            compile_cmd=None,
            run_cmd=[toolchain.python, "-u", str(source)],
            debug_cmd=[toolchain.python, "-m", "pdb", str(source)],
            output=None,
            run_env={"PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"},
        )

    if lang in (Language.C, Language.CPP):
        compiler = toolchain.gcc if lang is Language.C else toolchain.gxx
        if not compiler:
            raise ToolchainError(missing_tool_message("gcc" if lang is Language.C else "g++", windows))
        out = cwd / "build" / (source.stem + (".exe" if windows else ""))
        sources = collect_sources(source, lang) if settings.compile_all_in_folder else [source]
        flags = split_flags(settings.c_flags if lang is Language.C else settings.cpp_flags, windows)
        link = split_flags(settings.link_flags, windows)
        compile_cmd = [
            compiler, "-fdiagnostics-color=never", *flags,
            *[str(s) for s in sources], "-o", str(out), *link,
        ]
        # MinGW executables need libstdc++-6.dll & friends from the compiler's
        # bin directory; make sure that directory is on PATH when running.
        prepend = [str(Path(compiler).parent)] if windows else []
        deps_cmd = [compiler, "-MM", "-fdiagnostics-color=never", *flags, *[str(s) for s in sources]]
        debug = [toolchain.gdb, "-q", str(out)] if toolchain.gdb else None
        return BuildPlan(
            language=lang,
            source=source,
            cwd=cwd,
            compile_cmd=compile_cmd,
            run_cmd=[str(out)],
            debug_cmd=debug,
            output=out,
            path_prepend=prepend,
            sources=list(sources),
            deps_cmd=deps_cmd,
        )

    if lang is Language.HEADER:
        raise ToolchainError("Header files cannot be built on their own - select a .c or .cpp file.")
    raise ToolchainError(
        f"Don't know how to build '{source.name}'. Supported: .c, .cpp/.cc/.cxx and .py files."
    )


def clean_single_file(source: os.PathLike | str, windows: bool = IS_WINDOWS) -> list[Path]:
    """Delete what a single-file build of ``source`` produced (executable + build record).

    Returns the files that were removed; the ``build`` folder is removed too when it ends up empty."""
    source = Path(source).absolute()
    exe = source.parent / "build" / (source.stem + (".exe" if windows else ""))
    removed: list[Path] = []
    for f in (exe, exe.with_name(exe.name + ".buildinfo.json")):
        try:
            f.unlink()
            removed.append(f)
        except FileNotFoundError:
            pass
    try:
        exe.parent.rmdir()
    except OSError:
        pass
    return removed


def unbuffered(cmd: list[str], windows: bool = IS_WINDOWS) -> list[str]:
    """Wrap a command so C stdio does not block-buffer when stdout is a pipe.

    Without this, ``printf("Name? "); scanf(...)`` shows its prompt only after
    the program ends.  ``stdbuf`` exists on Linux; on Windows use the external
    terminal instead (there is no equivalent for pipes).
    """
    if windows:
        return cmd
    stdbuf = shutil.which("stdbuf")
    return [stdbuf, "-o0", "-e0", *cmd] if stdbuf else cmd
