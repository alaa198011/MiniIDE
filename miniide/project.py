"""The MiniIDE project model: a small JSON file that describes a C / C++ program (no Qt).

A project lives in a folder next to its ``<name>.miniide`` file::

    {
      "version": 1,
      "name": "Demo",
      "sources": ["src/**/*.cpp", "src/**/*.c"],
      "include_dirs": ["include"],
      "libraries": ["m"],
      "configurations": {
        "Debug":   {"flags": ["-g", "-O0"], "cpp_flags": ["-std=c++17", "-Wall"]},
        "Release": {"flags": ["-O2"], "defines": ["NDEBUG"]}
      },
      "default_configuration": "Debug"
    }

See ``docs/PROJECTS.md`` for every setting.
"""
from __future__ import annotations

import copy
import glob
import hashlib
import json
import logging
import os
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from .fileio import atomic_write_text
from .toolchain import C_EXTENSIONS, CPP_EXTENSIONS, IS_WINDOWS

log = logging.getLogger("miniide.project")

PROJECT_SUFFIX = ".miniide"
FORMAT_VERSION = 1
SOURCE_EXTENSIONS = C_EXTENSIONS | CPP_EXTENSIONS

DEFAULT_SOURCES = [
    "*.c", "*.cpp", "*.cc", "*.cxx",
    "src/**/*.c", "src/**/*.cpp", "src/**/*.cc", "src/**/*.cxx",
]

_NAME_FORBIDDEN = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_CONFIG_NAME = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.+\- ]*$")


class ProjectError(Exception):
    """A project file cannot be loaded or used.  The message is meant to be shown to the user."""


@dataclass
class Configuration:
    name: str
    flags: list[str] = field(default_factory=list)        # compile *and* link (e.g. -g, -O2, -pthread)
    c_flags: list[str] = field(default_factory=list)      # compile C files only
    cpp_flags: list[str] = field(default_factory=list)    # compile C++ files only
    link_flags: list[str] = field(default_factory=list)   # link only
    defines: list[str] = field(default_factory=list)      # NAME or NAME=VALUE  (-D)
    env: dict[str, str] = field(default_factory=dict)     # environment for running the program
    extra: dict[str, Any] = field(default_factory=dict)   # unknown keys, preserved when saving


def default_configurations() -> dict[str, Configuration]:
    return {
        "Debug": Configuration("Debug", flags=["-g", "-O0"], c_flags=["-Wall", "-Wextra"],
                               cpp_flags=["-std=c++17", "-Wall", "-Wextra"]),
        "Release": Configuration("Release", flags=["-O2"], defines=["NDEBUG"], c_flags=["-Wall"],
                                 cpp_flags=["-std=c++17", "-Wall"]),
    }


@dataclass
class Project:
    path: Path                                             # the .miniide file
    name: str
    sources: list[str] = field(default_factory=lambda: list(DEFAULT_SOURCES))
    exclude: list[str] = field(default_factory=list)
    include_dirs: list[str] = field(default_factory=list)
    library_dirs: list[str] = field(default_factory=list)
    libraries: list[str] = field(default_factory=list)
    defines: list[str] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)
    c_flags: list[str] = field(default_factory=list)
    cpp_flags: list[str] = field(default_factory=list)
    link_flags: list[str] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)
    output_name: str = ""
    build_dir: str = "build"
    run_args: list[str] = field(default_factory=list)
    run_cwd: str = "."
    configurations: dict[str, Configuration] = field(default_factory=default_configurations)
    default_configuration: str = "Debug"
    extra: dict[str, Any] = field(default_factory=dict)

    # ------------------------------------------------------------------ basics
    @property
    def root(self) -> Path:
        return self.path.parent

    @property
    def config_names(self) -> list[str]:
        return list(self.configurations)

    def config(self, name: Optional[str] = None) -> Configuration:
        name = name or self.default_configuration
        try:
            return self.configurations[name]
        except KeyError:
            raise ProjectError(f"{self.path.name}: there is no configuration called '{name}' "
                               f"(available: {', '.join(self.configurations)})") from None

    # ------------------------------------------------------------------ merged settings
    def compile_flags(self, config: str, language: str) -> list[str]:
        """Flags for compiling one file; ``language`` is ``"c"`` or ``"c++"``."""
        cfg = self.config(config)
        specific = (self.c_flags + cfg.c_flags) if language == "c" else (self.cpp_flags + cfg.cpp_flags)
        return self.flags + cfg.flags + specific

    def link_flags_for(self, config: str) -> list[str]:
        cfg = self.config(config)
        return self.flags + cfg.flags + self.link_flags + cfg.link_flags

    def defines_for(self, config: str) -> list[str]:
        return self.defines + self.config(config).defines

    def env_for(self, config: str) -> dict[str, str]:
        return {**self.env, **self.config(config).env}

    # ------------------------------------------------------------------ paths
    def resolve(self, relative: str) -> Path:
        """A path from the project file: relative to the project folder unless absolute."""
        p = Path(relative)
        return Path(os.path.normpath(p if p.is_absolute() else self.root / p))

    def build_root(self, config: str) -> Path:
        return self.root / self.build_dir / config

    def exe_path(self, config: str, windows: bool = IS_WINDOWS) -> Path:
        return self.build_root(config) / (self.output_name + (".exe" if windows else ""))

    def object_path(self, source: Path, config: str) -> Path:
        """Where the object file of ``source`` goes.

        The source's path inside the project is mirrored, and the original extension is kept
        (``main.c.o`` / ``main.cpp.o``), so equally named files in different folders or languages never collide.
        """
        obj_root = self.build_root(config) / "obj"
        try:
            rel = Path(os.path.normpath(source)).relative_to(self.root)
            if ".." in rel.parts:
                raise ValueError
            return obj_root / (str(rel) + ".o")
        except ValueError:                                   # a source outside the project folder
            digest = hashlib.sha1(str(Path(os.path.normpath(source)).parent).encode("utf-8", "replace")).hexdigest()[:8]
            return obj_root / "_external" / digest / (Path(source).name + ".o")

    # ------------------------------------------------------------------ sources
    def resolved_sources(self) -> list[Path]:
        """Absolute paths of all C / C++ files selected by ``sources`` minus ``exclude`` (sorted, unique)."""
        build = Path(os.path.normpath(self.root / self.build_dir))
        excluded = {os.path.normcase(str(p)) for p in _expand(self.root, self.exclude)}
        chosen: list[Path] = []
        seen: set[str] = set()
        for p in _expand(self.root, self.sources):
            key = os.path.normcase(str(p))
            if p.suffix.lower() not in SOURCE_EXTENSIONS or key in seen or key in excluded:
                continue
            if _is_inside(p, build):                          # never compile generated files
                continue
            seen.add(key)
            chosen.append(p)
        if not chosen:
            raise ProjectError(
                f"{self.path.name}: no source files found. 'sources' is {self.sources}"
                + (f" (with 'exclude' {self.exclude})" if self.exclude else "")
                + f", relative to {self.root}"
            )
        return sorted(chosen, key=lambda p: str(p))

    # ------------------------------------------------------------------ cleaning
    def clean(self, config: Optional[str] = None) -> list[Path]:
        """Delete the build output of one configuration (or of all, when ``config`` is None).

        Returns what was removed.  Refuses to touch anything outside ``<project>/<build_dir>``."""
        build = Path(os.path.normpath(self.root / self.build_dir))
        if not _is_inside(build, self.root) or build == Path(os.path.normpath(self.root)):
            raise ProjectError(f"refusing to clean '{build}': it is not a sub-folder of the project")
        target = build if config is None else Path(os.path.normpath(build / config))
        if not _is_inside(target, build) and target != build:
            raise ProjectError(f"refusing to clean '{target}': it is outside the build folder")
        removed: list[Path] = []
        if target.is_dir() and not target.is_symlink():
            shutil.rmtree(target)
            removed.append(target)
        elif target.exists():
            target.unlink()
            removed.append(target)
        if config is None:                                    # keep the project tidy: drop an empty build folder
            try:
                build.rmdir()
            except OSError:
                pass
        return removed

    # ------------------------------------------------------------------ persistence
    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "version": FORMAT_VERSION,
            "name": self.name,
            "sources": self.sources,
            "exclude": self.exclude,
            "include_dirs": self.include_dirs,
            "library_dirs": self.library_dirs,
            "libraries": self.libraries,
            "defines": self.defines,
            "flags": self.flags,
            "c_flags": self.c_flags,
            "cpp_flags": self.cpp_flags,
            "link_flags": self.link_flags,
            "env": self.env,
            "output_name": self.output_name,
            "build_dir": self.build_dir,
            "run": {"args": self.run_args, "cwd": self.run_cwd},
            "configurations": {name: _config_to_dict(c) for name, c in self.configurations.items()},
            "default_configuration": self.default_configuration,
        }
        for key, value in self.extra.items():
            d.setdefault(key, copy.deepcopy(value))
        return d

    def save(self) -> None:
        atomic_write_text(self.path, json.dumps(self.to_dict(), indent=2, ensure_ascii=False) + "\n")

    @classmethod
    def load(cls, path: os.PathLike | str) -> "Project":
        path = Path(path)
        try:
            text = path.read_text(encoding="utf-8-sig")
        except OSError as e:
            raise ProjectError(f"cannot read {path}: {e}") from e
        except UnicodeDecodeError as e:
            raise ProjectError(f"{path.name} is not valid UTF-8 text: {e}") from e
        try:
            data = json.loads(text)
        except json.JSONDecodeError as e:
            raise ProjectError(f"{path.name}: invalid JSON at line {e.lineno}, column {e.colno}: {e.msg}") from e
        return cls.from_dict(data, path)

    @classmethod
    def from_dict(cls, data: Any, path: Path) -> "Project":
        label = path.name
        if not isinstance(data, dict):
            raise ProjectError(f"{label}: the top level must be a JSON object ({{...}})")
        known = {
            "version", "name", "sources", "exclude", "include_dirs", "library_dirs", "libraries", "defines",
            "flags", "c_flags", "cpp_flags", "link_flags", "env", "output_name", "build_dir", "run",
            "configurations", "default_configuration",
        }
        version = data.get("version", FORMAT_VERSION)
        if not isinstance(version, int) or isinstance(version, bool):
            raise ProjectError(f'{label}: "version" must be a whole number')
        if version > FORMAT_VERSION:
            raise ProjectError(f"{label} uses project format {version}, but this MiniIDE only understands "
                               f"format {FORMAT_VERSION}. Please update MiniIDE.")

        name = _string(data, "name", label, default=path.stem)
        if not name.strip():
            raise ProjectError(f'{label}: "name" must not be empty')
        output_name = _string(data, "output_name", label, default=_default_output_name(name))
        _check_output_name(output_name, label)
        build_dir = _string(data, "build_dir", label, default="build")

        run = data.get("run", {})
        if not isinstance(run, dict):
            raise ProjectError(f'{label}: "run" must be an object like {{"args": [], "cwd": "."}}')
        for key in run:
            if key not in ("args", "cwd"):
                log.info("%s: ignoring unknown key run.%s", label, key)

        configs_raw = data.get("configurations")
        if configs_raw is None:
            configurations = default_configurations()
        else:
            if not isinstance(configs_raw, dict) or not configs_raw:
                raise ProjectError(f'{label}: "configurations" must be an object with at least one configuration')
            configurations = {n: _parse_config(n, c, label) for n, c in configs_raw.items()}
        default_cfg = _string(data, "default_configuration", label, default=next(iter(configurations)))
        if default_cfg not in configurations:
            raise ProjectError(f'{label}: "default_configuration" is "{default_cfg}", but the configurations are: '
                               + ", ".join(configurations))

        project = cls(
            path=path,
            name=name,
            sources=_string_list(data, "sources", label, default=list(DEFAULT_SOURCES)),
            exclude=_string_list(data, "exclude", label),
            include_dirs=_string_list(data, "include_dirs", label),
            library_dirs=_string_list(data, "library_dirs", label),
            libraries=_string_list(data, "libraries", label),
            defines=_string_list(data, "defines", label),
            flags=_string_list(data, "flags", label),
            c_flags=_string_list(data, "c_flags", label),
            cpp_flags=_string_list(data, "cpp_flags", label),
            link_flags=_string_list(data, "link_flags", label),
            env=_string_dict(data, "env", label),
            output_name=output_name,
            build_dir=build_dir,
            run_args=_string_list(run, "args", label, what='"run.args"'),
            run_cwd=_string(run, "cwd", label, default=".", what='"run.cwd"'),
            configurations=configurations,
            default_configuration=default_cfg,
            extra={k: v for k, v in data.items() if k not in known},
        )
        project._check_build_dir()
        return project

    def _check_build_dir(self) -> None:
        label = self.path.name
        if os.path.isabs(self.build_dir) or re.match(r"^[A-Za-z]:", self.build_dir):
            raise ProjectError(f'{label}: "build_dir" must be a relative folder name, not "{self.build_dir}"')
        build = Path(os.path.normpath(self.root / self.build_dir))
        if build == Path(os.path.normpath(self.root)) or not _is_inside(build, self.root):
            raise ProjectError(f'{label}: "build_dir" ("{self.build_dir}") must be a sub-folder of the project '
                               "folder, so that Clean can never delete anything else")


# ---------------------------------------------------------------------- helpers
def _is_inside(path: Path, folder: Path) -> bool:
    """Is ``path`` equal to or below ``folder`` (lexically, case-insensitively on Windows)?"""
    try:
        Path(os.path.normpath(path)).relative_to(Path(os.path.normpath(folder)))
        return True
    except ValueError:
        return False


def _expand(root: Path, patterns: list[str]) -> list[Path]:
    """Expand glob patterns (``**`` is recursive) relative to ``root``; directories mean "everything below"."""
    found: list[Path] = []
    base = glob.escape(str(root))                             # the project folder may itself contain [ ] * ?
    for pattern in patterns:
        pattern = pattern.replace("\\", "/")
        absolute = os.path.isabs(pattern) or re.match(r"^[A-Za-z]:", pattern)
        full = pattern if absolute else base + "/" + pattern
        for match in glob.glob(full, recursive=True):
            if os.path.isdir(match):
                for sub in glob.glob(os.path.join(glob.escape(match), "**", "*"), recursive=True):
                    if os.path.isfile(sub):
                        found.append(Path(os.path.normpath(sub)))
            elif os.path.isfile(match):
                found.append(Path(os.path.normpath(match)))
    return found


def _describe(value: Any) -> str:
    return type(value).__name__


def _string(data: dict, key: str, label: str, default: Optional[str] = None, what: Optional[str] = None) -> str:
    what = what or f'"{key}"'
    if key not in data:
        if default is None:
            raise ProjectError(f"{label}: {what} is required")
        return default
    if not isinstance(data[key], str):
        raise ProjectError(f"{label}: {what} must be a string, not {_describe(data[key])}")
    return data[key]


def _string_list(data: dict, key: str, label: str, default: Optional[list[str]] = None, what: Optional[str] = None) -> list[str]:
    what = what or f'"{key}"'
    if key not in data:
        return list(default) if default is not None else []
    value = data[key]
    if not isinstance(value, list) or not all(isinstance(x, str) for x in value):
        raise ProjectError(f"{label}: {what} must be a list of strings, for example [\"a\", \"b\"]")
    return list(value)


def _string_dict(data: dict, key: str, label: str) -> dict[str, str]:
    value = data.get(key, {})
    if not isinstance(value, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in value.items()):
        raise ProjectError(f'{label}: "{key}" must be an object whose keys and values are strings')
    return dict(value)


def _parse_config(name: str, raw: Any, label: str) -> Configuration:
    if not _CONFIG_NAME.match(name) or name.endswith((" ", ".")):
        raise ProjectError(f'{label}: configuration name "{name}" is not allowed (use letters, digits, _ - . + and spaces)')
    if not isinstance(raw, dict):
        raise ProjectError(f'{label}: configuration "{name}" must be an object')
    where = f'configuration "{name}"'
    known = {"flags", "c_flags", "cpp_flags", "link_flags", "defines", "env"}
    return Configuration(
        name=name,
        flags=_string_list(raw, "flags", label, what=f'{where}: "flags"'),
        c_flags=_string_list(raw, "c_flags", label, what=f'{where}: "c_flags"'),
        cpp_flags=_string_list(raw, "cpp_flags", label, what=f'{where}: "cpp_flags"'),
        link_flags=_string_list(raw, "link_flags", label, what=f'{where}: "link_flags"'),
        defines=_string_list(raw, "defines", label, what=f'{where}: "defines"'),
        env=_string_dict(raw, "env", f"{label} ({where})"),
        extra={k: v for k, v in raw.items() if k not in known},
    )


def _config_to_dict(c: Configuration) -> dict[str, Any]:
    d: dict[str, Any] = {k: v for k, v in (
        ("flags", c.flags), ("c_flags", c.c_flags), ("cpp_flags", c.cpp_flags),
        ("link_flags", c.link_flags), ("defines", c.defines), ("env", c.env),
    ) if v}
    for key, value in c.extra.items():
        d.setdefault(key, copy.deepcopy(value))
    return d


def _default_output_name(name: str) -> str:
    cleaned = re.sub(r"\s+", "_", _NAME_FORBIDDEN.sub("", name).strip().rstrip("."))
    return cleaned or "program"


def _check_output_name(name: str, label: str) -> None:
    if not name or name in (".", "..") or _NAME_FORBIDDEN.search(name) or name.endswith((" ", ".")):
        raise ProjectError(f'{label}: "output_name" must be a plain file name (no folders or special characters), '
                           f'not "{name}"')


# ---------------------------------------------------------------------- finding / creating projects
def find_project_file(folder: os.PathLike | str) -> Optional[Path]:
    """The ``*.miniide`` file in ``folder`` (the first one alphabetically if there are several)."""
    try:
        candidates = sorted(p for p in Path(folder).iterdir() if p.is_file() and p.suffix == PROJECT_SUFFIX)
    except OSError:
        return None
    return candidates[0] if candidates else None


_TEMPLATES = {
    "c": ("main.c", '#include <stdio.h>\n\nint main(void) {\n    printf("Hello from {name}!\\n");\n    return 0;\n}\n',
          ["src/**/*.c"]),
    "c++": ("main.cpp", '#include <iostream>\n\nint main() {\n    std::cout << "Hello from {name}!" << std::endl;\n    return 0;\n}\n',
            ["src/**/*.cpp", "src/**/*.cc", "src/**/*.cxx"]),
}


def check_project_name(name: str) -> str:
    """Return the cleaned project name or raise ``ProjectError``."""
    name = name.strip()
    if not name:
        raise ProjectError("Please enter a project name.")
    if _NAME_FORBIDDEN.search(name) or name.endswith(".") or name in (".", ".."):
        raise ProjectError('The project name must not contain any of  < > : " / \\ | ? *  and must not end with a dot.')
    if len(name) > 100:
        raise ProjectError("The project name is too long (100 characters at most).")
    return name


def create_project(parent_dir: os.PathLike | str, name: str, language: str = "c++") -> Path:
    """Create ``<parent_dir>/<name>/`` with a project file, ``src/main.*`` and ``include/``.

    Returns the path of the new ``.miniide`` file."""
    name = check_project_name(name)
    if language not in _TEMPLATES:
        raise ProjectError(f"unknown language '{language}' (use 'c' or 'c++')")
    folder = Path(parent_dir) / name
    if folder.exists() and any(folder.iterdir()):
        raise ProjectError(f"The folder '{folder}' already exists and is not empty.")
    main_name, main_text, source_globs = _TEMPLATES[language]
    try:
        (folder / "src").mkdir(parents=True, exist_ok=True)
        (folder / "include").mkdir(exist_ok=True)
        (folder / "src" / main_name).write_text(main_text.replace("{name}", name), encoding="utf-8", newline="\n")
        (folder / ".gitignore").write_text("build/\ncompile_commands.json\n", encoding="utf-8", newline="\n")
        configs = default_configurations()
        if language == "c":                                   # C++-only flags are pointless in a C project
            for c in configs.values():
                c.cpp_flags = []
        project = Project(
            path=folder / (name + PROJECT_SUFFIX), name=name, sources=source_globs,
            include_dirs=["include"], output_name=_default_output_name(name),
            configurations=configs,
        )
        project.save()
    except OSError as e:
        raise ProjectError(f"Could not create the project in '{folder}': {e}") from e
    return project.path
