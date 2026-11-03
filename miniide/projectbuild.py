"""Turn a :class:`~miniide.project.Project` into build steps: one compile per source file, then a link.

Every source is compiled to its own object file with ``-MMD``, so gcc writes the list of headers it
used next to the object.  A step is skipped when its object is newer than the source and all those
headers *and* it was built with exactly the same command line - so editing one file recompiles only that
file (plus the link), while changing a flag, a define or an include path rebuilds what it affects.
Mixed C / C++ projects work because each file is compiled with the right compiler.

No Qt in this module; the steps are executed by :class:`miniide.runner.BuildController`.
"""
from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from .fileio import atomic_write_text
from .project import Project, ProjectError
from .toolchain import (
    IS_WINDOWS, BuildPlan, BuildStep, Language, Toolchain, ToolchainError, language_for,
    missing_tool_message, parse_make_deps,
)

log = logging.getLogger("miniide.projectbuild")

RECORD_NAME = ".miniide-build.json"
COMPILE_COMMANDS = "compile_commands.json"


@dataclass
class ProjectBuildPlan(BuildPlan):
    project: Optional[Project] = None
    config: str = ""
    compile_steps: list[BuildStep] = field(default_factory=list)
    link_step: Optional[BuildStep] = None

    show_commands = False
    incremental = True

    # -- the plan API used by BuildController ----------------------------------
    @property
    def needs_compile(self) -> bool:
        return True

    @property
    def record_path(self) -> Optional[Path]:                 # type: ignore[override]
        return self._record_file

    @property
    def _record_file(self) -> Path:
        assert self.project is not None
        return self.project.build_root(self.config) / RECORD_NAME

    def build_steps(self) -> list[BuildStep]:
        assert self.link_step is not None
        return [*self.compile_steps, self.link_step]

    def pending_steps(self, force: bool = True) -> list[BuildStep]:
        if force:
            return self.build_steps()
        commands = self._read_record()
        stale = [s for s in self.compile_steps if not self._compile_is_fresh(s, commands)]
        if stale or not self._link_is_fresh(commands):
            return [*stale, self.link_step]                   # type: ignore[list-item]
        return []

    def is_up_to_date(self) -> bool:
        return not self.pending_steps(force=False)

    def record_step(self, step: BuildStep) -> None:
        """Remember the exact command that produced ``step.output``."""
        assert step.output is not None
        commands = self._read_record()
        commands[str(step.output)] = step.cmd
        self._record_file.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(self._record_file, json.dumps({"version": 1, "commands": commands}))

    def record_build(self) -> None:                           # everything is recorded per step
        return None

    # -- freshness ---------------------------------------------------------------
    def _read_record(self) -> dict[str, list[str]]:
        try:
            data = json.loads(self._record_file.read_text(encoding="utf-8"))
            commands = data["commands"]
            return commands if isinstance(commands, dict) else {}
        except (OSError, ValueError, KeyError, TypeError):
            return {}

    def _compile_is_fresh(self, step: BuildStep, commands: dict[str, list[str]]) -> bool:
        assert step.output is not None and step.source is not None and step.depfile is not None
        try:
            if commands.get(str(step.output)) != step.cmd:
                return False                                  # never built, or built with other settings
            built = step.output.stat().st_mtime_ns
            deps = [step.source, *self._headers_of(step.depfile)]
            return all(Path(d).stat().st_mtime_ns <= built for d in deps)
        except OSError:
            return False                                      # object, source, depfile or a header is missing

    def _headers_of(self, depfile: Path) -> list[Path]:
        assert self.project is not None
        text = depfile.read_text(encoding="utf-8", errors="replace")
        return [Path(d) if os.path.isabs(d) else self.project.root / d for d in parse_make_deps(text)]

    def _link_is_fresh(self, commands: dict[str, list[str]]) -> bool:
        assert self.link_step is not None and self.link_step.output is not None
        try:
            if commands.get(str(self.link_step.output)) != self.link_step.cmd:
                return False
            built = self.link_step.output.stat().st_mtime_ns
            return all(s.output.stat().st_mtime_ns <= built for s in self.compile_steps)  # type: ignore[union-attr]
        except OSError:
            return False

    # -- compile_commands.json -------------------------------------------------------
    def compile_commands(self) -> list[dict]:
        """Entries in the format clangd and other tools read (one per source file)."""
        assert self.project is not None
        return [
            {
                "directory": str(self.project.root),
                "file": str(s.source),
                "output": str(s.output),
                "arguments": s.db_cmd or s.cmd,
            }
            for s in self.compile_steps
        ]

    def write_compile_commands(self, path: Optional[Path] = None) -> Path:
        """Write ``compile_commands.json`` (next to the project file by default); skip if unchanged."""
        assert self.project is not None
        path = path or self.project.root / COMPILE_COMMANDS
        text = json.dumps(self.compile_commands(), indent=2, ensure_ascii=False) + "\n"
        try:
            if path.read_text(encoding="utf-8") == text:
                return path
        except OSError:
            pass
        atomic_write_text(path, text)
        return path


def _library_args(libraries: list[str]) -> list[str]:
    """``"m"`` -> ``-lm``; entries that already start with ``-`` are passed through unchanged."""
    return [lib if lib.startswith("-") else f"-l{lib}" for lib in libraries]


def make_project_plan(
    project: Project,
    config: Optional[str],
    toolchain: Toolchain,
    windows: bool = IS_WINDOWS,
) -> ProjectBuildPlan:
    """Plan building ``project`` in configuration ``config`` (``None`` = the project's default)."""
    config = config or project.default_configuration
    project.config(config)                                    # validates the name
    sources = project.resolved_sources()                      # raises ProjectError if nothing matches

    languages = {s: language_for(s) for s in sources}
    uses_cpp = any(lang is Language.CPP for lang in languages.values())
    uses_c = any(lang is Language.C for lang in languages.values())
    if uses_c and not toolchain.gcc:
        raise ToolchainError(missing_tool_message("gcc", windows))
    if uses_cpp and not toolchain.gxx:
        raise ToolchainError(missing_tool_message("g++", windows))
    linker = toolchain.gxx if uses_cpp else toolchain.gcc     # C++ runtime libraries come with the g++ driver
    assert linker is not None

    run_dir = project.resolve(project.run_cwd)
    if not run_dir.is_dir():
        raise ProjectError(f'{project.path.name}: "run.cwd" ({project.run_cwd}) is not an existing folder: {run_dir}')

    defines = [f"-D{d}" for d in project.defines_for(config)]
    includes = [f"-I{project.resolve(d)}" for d in project.include_dirs]

    compile_steps: list[BuildStep] = []
    for source in sources:
        is_cpp = languages[source] is Language.CPP
        compiler = toolchain.gxx if is_cpp else toolchain.gcc
        assert compiler is not None
        obj = project.object_path(source, config)
        dep = obj.with_name(obj.name + ".d")
        base = [compiler, "-fdiagnostics-color=never", *project.compile_flags(config, "c++" if is_cpp else "c"),
                *defines, *includes]
        tail = ["-c", str(source), "-o", str(obj)]
        rel = _display_path(source, project.root)
        compile_steps.append(BuildStep(
            cmd=[*base, "-MMD", "-MF", str(dep), *tail],
            description=f"Compiling {rel}",
            output=obj, kind="compile", source=source, depfile=dep,
            db_cmd=[*base, *tail],
        ))

    exe = project.exe_path(config, windows)
    library_dirs = [project.resolve(d) for d in project.library_dirs]
    link_cmd = [
        linker, "-fdiagnostics-color=never", *project.link_flags_for(config),
        *[str(s.output) for s in compile_steps], "-o", str(exe),
        *[f"-L{d}" for d in library_dirs], *_library_args(project.libraries),
    ]
    link_step = BuildStep(link_cmd, f"Linking {exe.name}", exe, "link")

    # Running: the user's arguments, folder and environment; shared libraries must be findable.
    run_env = dict(project.env_for(config))
    path_prepend: list[str] = []
    if windows:
        path_prepend = [str(Path(linker).parent), *map(str, library_dirs)]   # MinGW runtime DLLs + the project's DLLs
    elif library_dirs:
        existing = os.environ.get("LD_LIBRARY_PATH", "")
        run_env["LD_LIBRARY_PATH"] = os.pathsep.join([*map(str, library_dirs), *([existing] if existing else [])])
    debug_cmd = [toolchain.gdb, "-q", "--args", str(exe), *project.run_args] if toolchain.gdb else None

    return ProjectBuildPlan(
        language=Language.CPP if uses_cpp else Language.C,
        source=project.path,
        cwd=project.root,
        compile_cmd=None,
        run_cmd=[str(exe), *project.run_args],
        debug_cmd=debug_cmd,
        output=exe,
        path_prepend=path_prepend,
        run_env=run_env,
        sources=sources,
        run_cwd=run_dir,
        project=project,
        config=config,
        compile_steps=compile_steps,
        link_step=link_step,
    )


def _display_path(path: Path, root: Path) -> str:
    try:
        return str(path.relative_to(root)).replace("\\", "/")
    except ValueError:
        return str(path)
