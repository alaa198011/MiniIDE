import json
import os
import re
from pathlib import Path

import pytest

from miniide.project import (
    Configuration, Project, ProjectError, check_project_name, create_project, find_project_file,
)

from conftest import IS_WINDOWS


def write_project(folder: Path, data, name="demo.miniide") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / name
    p.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
    return p


def touch(path: Path, text="int x;\n"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


# --------------------------------------------------------------------------- loading and defaults
def test_empty_project_file_gets_sensible_defaults(tmp_path):
    p = Project.load(write_project(tmp_path, {}))
    assert p.name == "demo" and p.output_name == "demo" and p.build_dir == "build"
    assert p.config_names == ["Debug", "Release"] and p.default_configuration == "Debug"
    assert "src/**/*.cpp" in p.sources and "*.c" in p.sources
    assert p.run_args == [] and p.run_cwd == "." and p.root == tmp_path


def test_full_file_is_read(tmp_path):
    data = {
        "version": 1, "name": "My App", "sources": ["a/*.c"], "exclude": ["a/old*.c"],
        "include_dirs": ["inc", "/abs/inc"], "library_dirs": ["lib"], "libraries": ["m", "pthread"],
        "defines": ["A=1"], "flags": ["-pthread"], "c_flags": ["-std=c11"], "cpp_flags": ["-std=c++20"],
        "link_flags": ["-s"], "env": {"K": "v"}, "output_name": "myapp", "build_dir": "out",
        "run": {"args": ["--fast", "x y"], "cwd": "data"},
        "configurations": {"Fast": {"flags": ["-O3"], "defines": ["FAST"], "env": {"K": "w", "Z": "1"}}},
        "default_configuration": "Fast",
    }
    p = Project.load(write_project(tmp_path, data))
    assert (p.name, p.output_name, p.build_dir, p.run_args, p.run_cwd) == ("My App", "myapp", "out", ["--fast", "x y"], "data")
    assert p.config_names == ["Fast"] and p.default_configuration == "Fast"


def test_utf8_bom_is_accepted(tmp_path):
    f = tmp_path / "bom.miniide"
    f.write_bytes(b"\xef\xbb\xbf" + json.dumps({"name": "bom"}).encode())
    assert Project.load(f).name == "bom"


def test_name_with_spaces_gets_a_clean_output_name(tmp_path):
    assert Project.load(write_project(tmp_path, {"name": "My  Cool App."})).output_name == "My_Cool_App"


# --------------------------------------------------------------------------- validation
@pytest.mark.parametrize("data,expect", [
    ("{ not json", r"invalid JSON at line 1, column 3"),
    ("[1, 2]", "top level must be a JSON object"),
    ('{"version": "one"}', '"version" must be a whole number'),
    ('{"version": 99}', "newer|update MiniIDE|only understands"),
    ('{"name": 5}', '"name" must be a string'),
    ('{"name": "  "}', '"name" must not be empty'),
    ('{"sources": "src/*.c"}', '"sources" must be a list of strings'),
    ('{"include_dirs": [1]}', '"include_dirs" must be a list of strings'),
    ('{"env": {"A": 1}}', '"env" must be an object whose keys and values are strings'),
    ('{"run": []}', '"run" must be an object'),
    ('{"run": {"args": "x"}}', 'run.args'),
    ('{"output_name": "a/b"}', "plain file name"),
    ('{"output_name": ".."}', "plain file name"),
    ('{"output_name": "bad:name"}', "plain file name"),
    ('{"output_name": "trailing."}', "plain file name"),
    ('{"build_dir": "/tmp/x"}', "relative folder"),
    ('{"build_dir": "C:\\\\x"}', "relative folder"),
    ('{"build_dir": ".."}', "sub-folder of the project"),
    ('{"build_dir": "."}', "sub-folder of the project"),
    ('{"build_dir": "../elsewhere"}', "sub-folder of the project"),
    ('{"build_dir": "a/../.."}', "sub-folder of the project"),
    ('{"configurations": {}}', "at least one configuration"),
    ('{"configurations": [1]}', "at least one configuration"),
    ('{"configurations": {"a/b": {}}}', "not allowed"),
    ('{"configurations": {"Debug": 3}}', 'configuration "Debug" must be an object'),
    ('{"configurations": {"Debug": {"flags": "-g"}}}', 'configuration "Debug"'),
    ('{"configurations": {"Debug": {}}, "default_configuration": "Nope"}', '"default_configuration" is "Nope"'),
])
def test_invalid_project_files_give_helpful_errors(tmp_path, data, expect):
    with pytest.raises(ProjectError) as e:
        Project.load(write_project(tmp_path, data))
    assert re.search(expect, str(e.value)), str(e.value)
    assert "demo.miniide" in str(e.value)                       # always names the file


def test_unreadable_and_non_utf8_files(tmp_path):
    with pytest.raises(ProjectError, match="cannot read"):
        Project.load(tmp_path / "missing.miniide")
    bad = tmp_path / "latin.miniide"
    bad.write_bytes(b'{"name": "caf\xe9"}')
    with pytest.raises(ProjectError, match="not valid UTF-8"):
        Project.load(bad)


# --------------------------------------------------------------------------- saving
def test_save_and_load_round_trip_keeps_unknown_keys(tmp_path):
    f = write_project(tmp_path, {
        "name": "rt", "future_feature": {"x": [1, 2]}, "libraries": ["m"],
        "configurations": {"Debug": {"flags": ["-g"], "new_setting": True}},
    })
    p = Project.load(f)
    p.libraries.append("pthread")
    p.save()
    data = json.loads(f.read_text(encoding="utf-8"))
    assert data["future_feature"] == {"x": [1, 2]} and data["libraries"] == ["m", "pthread"]
    assert data["configurations"]["Debug"]["new_setting"] is True and data["version"] == 1
    assert Project.load(f).to_dict() == data                   # stable: loading what we saved changes nothing
    assert f.read_text(encoding="utf-8").endswith("\n") and "  " in f.read_text(encoding="utf-8")   # readable, indented
    assert [n for n in os.listdir(tmp_path) if n.startswith(".miniide-")] == []   # atomic write left no temp files


def test_unicode_survives_saving(tmp_path):
    f = write_project(tmp_path, {"name": "مشروع 中文"})
    p = Project.load(f)
    p.save()
    assert "مشروع 中文" in f.read_text(encoding="utf-8") and Project.load(f).name == "مشروع 中文"


# --------------------------------------------------------------------------- merged settings
def test_flag_merging_order_and_scope(tmp_path):
    p = Project.load(write_project(tmp_path, {
        "flags": ["-pthread"], "c_flags": ["-std=c11"], "cpp_flags": ["-std=c++17"], "link_flags": ["-s"],
        "defines": ["TOP"], "env": {"A": "top", "B": "top"},
        "configurations": {"Dbg": {"flags": ["-g"], "c_flags": ["-Wall"], "cpp_flags": ["-Weffc++"],
                                   "link_flags": ["-static"], "defines": ["DBG"], "env": {"B": "cfg"}}},
    }))
    assert p.compile_flags("Dbg", "c") == ["-pthread", "-g", "-std=c11", "-Wall"]
    assert p.compile_flags("Dbg", "c++") == ["-pthread", "-g", "-std=c++17", "-Weffc++"]
    assert p.link_flags_for("Dbg") == ["-pthread", "-g", "-s", "-static"]       # common flags apply to linking too
    assert p.defines_for("Dbg") == ["TOP", "DBG"]
    assert p.env_for("Dbg") == {"A": "top", "B": "cfg"}                          # configuration wins
    with pytest.raises(ProjectError, match="no configuration called 'Nope'"):
        p.config("Nope")


# --------------------------------------------------------------------------- finding sources
def test_recursive_globs_exclude_and_extension_filter(tmp_path):
    for rel in ("src/main.cpp", "src/util/a.cpp", "src/util/deep/b.cc", "src/c_part.c", "src/readme.md",
                "src/util/header.h", "src/legacy/old.cpp", "other/x.cpp"):
        touch(tmp_path / rel)
    f = write_project(tmp_path, {"sources": ["src/**/*", "other"], "exclude": ["src/legacy/**"]})
    got = [str(p.relative_to(tmp_path)).replace("\\", "/") for p in Project.load(f).resolved_sources()]
    assert got == ["other/x.cpp", "src/c_part.c", "src/main.cpp", "src/util/a.cpp", "src/util/deep/b.cc"]


def test_generated_files_in_the_build_folder_are_never_sources(tmp_path):
    touch(tmp_path / "main.c")
    touch(tmp_path / "build" / "Debug" / "generated.c")
    got = Project.load(write_project(tmp_path, {"sources": ["**/*.c"]})).resolved_sources()
    assert [p.name for p in got] == ["main.c"]


@pytest.mark.parametrize("dirname", ["plain", "with space", "br[ack]ets", "star*and?q", "ünï-文字", "amp & 100%"])
def test_globbing_works_inside_awkward_project_folders(tmp_path, dirname):
    root = tmp_path / dirname
    try:
        touch(root / "src" / "a.c")
    except OSError:
        pytest.skip("filesystem cannot create this folder name")
    got = Project.load(write_project(root, {"sources": ["src/*.c"]})).resolved_sources()
    assert [p.name for p in got] == ["a.c"] and got[0].parent == root / "src"


def test_sources_outside_the_project_folder_and_absolute_patterns(tmp_path):
    touch(tmp_path / "shared" / "lib.c")
    touch(tmp_path / "proj" / "main.c")
    f = write_project(tmp_path / "proj", {"sources": ["main.c", "../shared/*.c", str(tmp_path / "shared" / "lib.c")]})
    got = Project.load(f).resolved_sources()
    assert sorted(p.name for p in got) == ["lib.c", "main.c"]                    # duplicates collapse


def test_no_matching_sources_is_an_error_that_explains_where_it_looked(tmp_path):
    f = write_project(tmp_path, {"sources": ["nothing/**/*.c"], "exclude": ["x"]})
    with pytest.raises(ProjectError, match=r"no source files found.*nothing/\*\*/\*\.c.*exclude"):
        Project.load(f).resolved_sources()


def test_source_order_is_deterministic(tmp_path):
    for n in ("c.c", "a.c", "b.c"):
        touch(tmp_path / n)
    f = write_project(tmp_path, {"sources": ["*.c"]})
    assert [p.name for p in Project.load(f).resolved_sources()] == ["a.c", "b.c", "c.c"]


# --------------------------------------------------------------------------- output locations
def test_object_paths_never_collide(tmp_path):
    p = Project.load(write_project(tmp_path, {"name": "x"}))
    sources = [tmp_path / "src/a/util.c", tmp_path / "src/b/util.c", tmp_path / "main.c", tmp_path / "main.cpp",
               tmp_path / "src/main.c"]
    objs = [p.object_path(s, "Debug") for s in sources]
    assert len(set(objs)) == len(objs)
    assert all(o.is_relative_to(tmp_path / "build" / "Debug" / "obj") and o.name.endswith(".o") for o in objs)
    assert objs[2].name == "main.c.o" and objs[3].name == "main.cpp.o"
    assert p.object_path(sources[0], "Release") != objs[0]                          # per configuration


def test_objects_of_external_sources_stay_inside_the_build_folder(tmp_path):
    p = Project.load(write_project(tmp_path / "proj", {"name": "x"}))
    a = p.object_path(tmp_path / "shared1" / "lib.c", "Debug")
    b = p.object_path(tmp_path / "shared2" / "lib.c", "Debug")
    assert a != b and a.is_relative_to(tmp_path / "proj" / "build" / "Debug" / "obj") and "_external" in a.parts


def test_exe_path_per_platform(tmp_path):
    p = Project.load(write_project(tmp_path, {"name": "tool"}))
    assert p.exe_path("Release", windows=False) == tmp_path / "build" / "Release" / "tool"
    assert p.exe_path("Release", windows=True) == tmp_path / "build" / "Release" / "tool.exe"


# --------------------------------------------------------------------------- cleaning
def test_clean_one_configuration_or_everything(tmp_path):
    p = Project.load(write_project(tmp_path, {"name": "x"}))
    for cfg in ("Debug", "Release"):
        touch(p.build_root(cfg) / "obj" / "a.o")
    touch(tmp_path / "main.c")
    assert p.clean("Debug") == [tmp_path / "build" / "Debug"]
    assert not (tmp_path / "build" / "Debug").exists() and (tmp_path / "build" / "Release" / "obj" / "a.o").exists()
    assert p.clean() == [tmp_path / "build"] and not (tmp_path / "build").exists()
    assert (tmp_path / "main.c").exists() and p.path.exists()                       # source and project untouched
    assert p.clean() == [] and p.clean("Debug") == []                                # nothing to do is fine


def test_clean_refuses_anything_outside_the_build_folder(tmp_path):
    touch(tmp_path / "main.c")
    for bad in (".", "..", "../other", "/"):
        p = Project(path=tmp_path / "x.miniide", name="x", build_dir=bad)           # bypasses load-time validation
        with pytest.raises(ProjectError, match="refusing to clean"):
            p.clean()
    p = Project(path=tmp_path / "x.miniide", name="x")
    with pytest.raises(ProjectError, match="refusing to clean"):
        p.clean("../..")
    assert (tmp_path / "main.c").exists()


@pytest.mark.skipif(IS_WINDOWS, reason="needs POSIX symlinks")
def test_clean_does_not_follow_symlinks_out_of_the_build_folder(tmp_path):
    precious = tmp_path / "precious"
    touch(precious / "keep.txt", "keep")
    p = Project.load(write_project(tmp_path / "proj", {"name": "x"}))
    (tmp_path / "proj" / "build").mkdir()
    (tmp_path / "proj" / "build" / "Debug").symlink_to(precious, target_is_directory=True)
    p.clean("Debug")
    assert (precious / "keep.txt").read_text(encoding="utf-8") == "keep"            # the target survived
    assert not (tmp_path / "proj" / "build" / "Debug").exists()                      # only the link was removed


# --------------------------------------------------------------------------- finding and creating projects
def test_find_project_file(tmp_path):
    assert find_project_file(tmp_path) is None and find_project_file(tmp_path / "missing") is None
    write_project(tmp_path, {}, "b.miniide")
    write_project(tmp_path, {}, "a.miniide")
    (tmp_path / "notes.txt").write_text("x", encoding="utf-8")
    assert find_project_file(tmp_path).name == "a.miniide"


@pytest.mark.parametrize("language,main", [("c", "main.c"), ("c++", "main.cpp")])
def test_create_project_skeleton(tmp_path, language, main):
    path = create_project(tmp_path, "Hello World", language)
    assert path == tmp_path / "Hello World" / "Hello World.miniide"
    p = Project.load(path)
    assert p.output_name == "Hello_World" and p.include_dirs == ["include"]
    assert [s.name for s in p.resolved_sources()] == [main]
    text = (tmp_path / "Hello World" / "src" / main).read_text(encoding="utf-8")
    assert "Hello from Hello World!" in text
    assert (tmp_path / "Hello World" / "include").is_dir()
    assert "build/" in (tmp_path / "Hello World" / ".gitignore").read_text(encoding="utf-8")
    if language == "c":
        assert all(c.cpp_flags == [] for c in p.configurations.values())


def test_create_project_refuses_bad_input(tmp_path):
    create_project(tmp_path, "dup")
    with pytest.raises(ProjectError, match="already exists and is not empty"):
        create_project(tmp_path, "dup")
    (tmp_path / "empty_ok").mkdir()
    create_project(tmp_path, "empty_ok")                                              # an empty folder is fine
    for bad in ("", "  ", "a/b", "a\\b", "x:y", 'q"q', "dots.", "..", "a" * 101):
        with pytest.raises(ProjectError):
            check_project_name(bad)
    with pytest.raises(ProjectError, match="unknown language"):
        create_project(tmp_path, "z", "rust")
    assert check_project_name("  fine name  ") == "fine name"


def test_configuration_dataclass_is_independent_per_project(tmp_path):
    a = Project.load(write_project(tmp_path / "a", {}))
    b = Project.load(write_project(tmp_path / "b", {}))
    a.configurations["Debug"].flags.append("-DMUTATED")
    assert "-DMUTATED" not in b.configurations["Debug"].flags and isinstance(a.config(), Configuration)
