# MiniIDE projects

A *project* describes a C / C++ program that is made of several files. It lives in a folder, next to a small
JSON file called `<name>.miniide`. Open it with **Project > Open Project...**, or by opening the folder
(**File > Open Folder**) or by running `miniide path/to/name.miniide`.

Without a project MiniIDE builds one file at a time (see the README). With a project open:

* **Build / Run / Build & Run / Run in Terminal / Debug** work on the whole project - whenever the current file is
  inside the project folder (Python scripts are always run on their own; files outside the folder are built as single files);
* the toolbar shows the **configuration** (Debug, Release, ...);
* **Clean**, **Clean All Configurations** and **Rebuild** are available in the *Build* menu;
* `compile_commands.json` is written next to the project file at every build (and by
  *Project > Generate compile_commands.json*), so tools such as `clangd` understand your includes and flags.

Create a project with **Project > New Project...** (a folder with `src/main.cpp` or `src/main.c`, `include/`,
and a project file), or write the file by hand.

## A complete example

```json
{
  "version": 1,
  "name": "Shapes",
  "sources": ["src/**/*.cpp", "src/**/*.c"],
  "exclude": ["src/experimental/**"],
  "include_dirs": ["include"],
  "library_dirs": [],
  "libraries": ["m"],
  "defines": ["APP_NAME=\"Shapes\""],
  "flags": [],
  "c_flags": [],
  "cpp_flags": [],
  "link_flags": [],
  "env": {},
  "output_name": "shapes",
  "build_dir": "build",
  "run": { "args": ["3", "4"], "cwd": "." },
  "configurations": {
    "Debug":   { "flags": ["-g", "-O0"], "cpp_flags": ["-std=c++17", "-Wall", "-Wextra"], "c_flags": ["-Wall", "-Wextra"] },
    "Release": { "flags": ["-O2"], "defines": ["NDEBUG"], "cpp_flags": ["-std=c++17", "-Wall"] }
  },
  "default_configuration": "Debug"
}
```

Every key is optional. A working file can be as small as `{ "sources": ["*.c"] }`. See `examples/project-demo/`.

## Settings

All paths are relative to the folder that contains the project file (absolute paths work too). Use `/` as the
separator; it works on Windows as well.

| Key | Meaning |
|---|---|
| `version` | Project format version (currently `1`). A file from a newer MiniIDE is refused with a clear message. |
| `name` | Display name. Default: the file name without `.miniide`. |
| `sources` | Glob patterns of the files to compile. `*` matches within a folder, `**` any number of folders, and a plain folder name means "everything below it". Only `.c`, `.cpp`, `.cc`, `.cxx`, `.c++` files are compiled; other matches (headers, text) are ignored. Default: `*.c`, `*.cpp`, ... in the project folder and below `src/`. |
| `exclude` | Glob patterns removed from `sources`. Files inside `build_dir` are never compiled. |
| `include_dirs` | Folders searched for headers (`-I`). |
| `library_dirs` | Folders searched for libraries (`-L`). At run time they are also made findable for shared libraries (`PATH` on Windows, `LD_LIBRARY_PATH` on Linux). |
| `libraries` | Libraries to link: `"m"` becomes `-lm`. An entry that starts with `-` is passed through unchanged. They are placed after the object files, as the linker needs. |
| `defines` | Preprocessor definitions: `"NAME"` or `"NAME=value"` (`-D`). |
| `flags` | Flags used for **both** compiling and linking: `-g`, `-O2`, `-pthread`, `-fsanitize=address`, ... |
| `c_flags` / `cpp_flags` | Flags for compiling C files / C++ files only (e.g. `-std=c11` / `-std=c++20`). |
| `link_flags` | Flags for the link step only (e.g. `-static`, `-s`). |
| `env` | Environment variables for the running program. |
| `output_name` | Name of the executable (without `.exe`). Default: the project name with spaces replaced by `_`. It must be a plain file name. |
| `build_dir` | Where build output goes (default `build`). It must be a sub-folder of the project, so *Clean* can never delete anything else. |
| `run.args` | Arguments passed to the program (each list entry is one argument; spaces and quotes inside an entry are kept). Also used by *Debug*. |
| `run.cwd` | Working directory of the running program (default: the project folder). Must exist. |
| `configurations` | Named build settings. Each can contain `flags`, `c_flags`, `cpp_flags`, `link_flags`, `defines` and `env`. If you leave `configurations` out you get `Debug` and `Release`. |
| `default_configuration` | The configuration selected when the project is opened. |

**How settings combine.** The project-level value comes first and the configuration's value is added after it:
compile flags are `flags`, then the configuration's `flags`, then the language-specific `c_flags` / `cpp_flags`
(project, then configuration). Link flags are `flags` + configuration `flags` + `link_flags` + configuration
`link_flags`. For `env` the configuration wins. Keys MiniIDE does not know are kept when it saves the file.

## What a build does

```
build/<Configuration>/
  obj/src/main.cpp.o          one object file per source (the original extension is kept: main.c and main.cpp never collide)
  obj/src/main.cpp.o.d        the headers gcc saw for that file (-MMD)
  shapes                      the executable  (shapes.exe on Windows)
  .miniide-build.json         the exact command line of every step, used to detect changes
```

Each source file is compiled separately, then everything is linked (with `g++` if there is any C++ source,
otherwise `gcc`). Mixed C and C++ projects work because every file is compiled with its own compiler.

**Build** is incremental, like `make`: a file is recompiled only if the source, a header it includes, or the
command line used to compile it changed - so editing one `.cpp` recompiles just that file and relinks, and editing
a header recompiles the files that include it. Changing a flag or define rebuilds what it affects. The program is
relinked when any object changed, when `libraries` / `link_flags` changed, or when the executable is missing.
**Rebuild** cleans the configuration first and compiles everything. All errors from all files are collected in the
*Problems* list; the link is skipped if any file failed to compile.

Each configuration has its own folder, so Debug and Release builds do not disturb each other.

**Clean** deletes `build/<current configuration>`; **Clean All Configurations** deletes the whole build folder.
Sources and the project file are never touched.

## Editing the project file

*Project > Edit Project File* opens it in the editor; when you save, the project is reloaded and the toolbar updates.
If the file has a mistake, the console explains it (with line and column for JSON syntax errors) and the previous
settings stay active until you fix it. Edits made outside MiniIDE are picked up at the next build.

## Limitations (0.3)

* Files are compiled one after another (no parallel compilation yet).
* All files of a configuration share the same flags - there are no per-file flags and no pre/post-build commands.
* A change to a library file itself (for example a rebuilt `libfoo.a`) does not trigger a relink; use *Rebuild*.
* No CMake / Makefile / Ninja projects yet (planned). If you already use CMake, run it from a terminal and
  open the sources as single files or write a small `.miniide` for them.
