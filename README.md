<p align="center"><img src="miniide/resources/icon-256.png" width="112" alt="MiniIDE icon: braces around a play button"></p>

# MiniIDE

A small, cross-platform IDE for **C, C++ and Python** that builds with **GCC / G++**.
Written in Python with Qt ([PySide6](https://doc.qt.io/qtforpython-6/)); runs on **Linux and Windows**.

<!-- After pushing to GitHub, uncomment this line and replace OWNER/REPO:
[![CI](https://github.com/OWNER/REPO/actions/workflows/ci.yml/badge.svg)](https://github.com/OWNER/REPO/actions/workflows/ci.yml)
-->

> **Status: alpha (0.5).** A solid lightweight IDE core with project support, not yet a replacement for VSCodium or
> Code::Blocks. See [What works today](#what-works-today) for exactly what is and is not there.

![A project with several C and C++ files, built in the Debug configuration](docs/project-run.png)

## Features

- Tabbed code editor with syntax highlighting for C, C++ and Python, line numbers, auto-indent,
  Tab / Shift+Tab block indent, comment toggling, find & replace, go to line, zoom
- **Code completion** ([details](#code-completion)): keywords, types, C / C++ library functions with their signatures,
  `std::` names, Python built-ins, code snippets (`main`, `for`, `while`, `def`, ...), `#include` headers, `import`
  modules and the words already used in the file. It opens while you type; **Ctrl+Space** asks for it
- **Themes and your own colours** ([details](#themes)): six built-in themes - Light, Dark, Sepia, Ocean, Midnight, High
  Contrast - or *System*, which follows the operating system, or a **Custom** theme whose colours you pick yourself with a
  live preview and warnings for hard-to-read combinations. The whole window changes, not only the editor;
  **Ctrl+Shift+T** or the half-moon button at the top right flips between light and dark
- **Fonts and zoom** ([details](#fonts-and-zoom)): choose the editor font and the editor / console sizes in
  **Settings > Appearance**; **Ctrl+=** / **Ctrl+-** / **Ctrl+0** or **Ctrl + mouse wheel** zoom everywhere, and the size is remembered
- **Projects** ([docs/PROJECTS.md](docs/PROJECTS.md)): a small `.miniide` JSON file lists the sources (glob patterns),
  include / library folders, libraries, defines, flags, program arguments and environment. Mixed C and C++ in one project;
  **Debug / Release configurations** chosen from the toolbar; *New Project* wizard; writes `compile_commands.json` for clangd
- **Incremental builds:** each file is compiled separately; editing one file recompiles only that file (and files that
  include a changed header), then relinks. **Clean** and **Rebuild** included
- **Build**, **Run**, **Build & Run** and **Stop** - the compiler runs in the background, the GUI never freezes.
  Single files work without a project
- **Problems panel**: GCC errors and warnings (including linker errors) and Python tracebacks are parsed;
  click one to jump to the line. Affected lines are marked in the editor gutter
- **Console** with live output and a `stdin` box, so programs that read input work inside the IDE; crashes are
  explained (`SIGSEGV`, "DLL not found", ...)
- **Run in Terminal** (real terminal window, like Code::Blocks) and **Debug** (opens `gdb` for C/C++, `pdb` for Python)
- **Safe saving:** files are written atomically, so a crash or power loss cannot leave a half-written source file
- **External-change detection:** files modified by Git, a formatter or another editor are reloaded (or you are asked
  if you have unsaved edits); deleted files are flagged
- **Preferences** for compiler paths and default flags, with live "found / not found" status per tool (checked in
  the background); settings, open files and the open project are remembered
- **Automatic setup:** if the compiler (or Python) is missing, MiniIDE offers to install it - `winget` on Windows (WinLibs
  GCC + MinGW-w64, Python), the package manager on Linux - showing the commands first and asking before it runs them
- Log file, error dialog for unexpected exceptions, and *Help > Copy Diagnostic Info* for bug reports

| | |
|---|---|
| ![Compile error in a project file](docs/project-error.png) | ![Dark theme](docs/dark-theme.png) |
| ![Preferences with live tool detection](docs/preferences.png) | ![Python run](docs/python-run.png) |
| ![Automatic setup of the compiler and Python](docs/setup-dialog.png) | |

## What works today

| Area | Supported now | Experimental / lightly tested | Planned | Not supported |
|---|---|---|---|---|
| **Languages** | C, C++, Python | `.h` / `.hpp` editing | more languages via the language hook | Rust, Go, ... |
| **Builds** | Single files; **MiniIDE projects** (many files, mixed C/C++, Debug/Release, incremental, Clean/Rebuild); GCC / G++ | Windows with MinGW-w64 (CI-tested, not hand-tested) | CMake, Makefile, Ninja; parallel compilation | Visual Studio / MSVC projects |
| **Editing** | Highlighting, indentation, find & replace, safe saving, external-change reload, **word / keyword / snippet / header completion**, six themes + your own colours, font and size settings | Completion is lexical: it does not know your structs, classes or imports | Smart completion (members, parameters), go to definition, rename (LSP: clangd / pylsp) | Refactoring tools |
| **Running** | Embedded console + stdin, external terminal, program arguments / environment / working folder (projects) | Interactive C programs in the embedded console on Windows (use *Run in Terminal*) | Embedded terminal (pty / ConPTY) | |
| **Debugging** | `gdb` / `pdb` opened in a terminal | | Integrated debugger panel (GDB/MI): breakpoints, stack, variables | |
| **Platforms** | Linux | Windows 10/11 | | macOS (core features probably work, untested) |
| **Setup** | Linux: install GCC / gdb / Python through apt, dnf, pacman, zypper, apk | Windows: install GCC and Python through winget (written and tested with fake installers; not yet run on a real PC) | A standalone installer that includes Python | |
| **Packaging** | `pip install` | | AppImage, Windows installer / portable ZIP | |

## Requirements

| | Linux | Windows |
|---|---|---|
| Python | 3.9 or newer | 3.9 or newer |
| GCC / G++ | `sudo apt install build-essential` (Debian/Ubuntu), `sudo dnf install gcc gcc-c++` (Fedora), `sudo pacman -S gcc` (Arch) | [MSYS2](https://www.msys2.org) MinGW-w64: in an MSYS2 UCRT64 shell run `pacman -S mingw-w64-ucrt-x86_64-gcc mingw-w64-ucrt-x86_64-gdb`, then add `C:\msys64\ucrt64\bin` to `PATH` |
| gdb (optional, for Debug) | `sudo apt install gdb` | installed by the pacman line above |

MiniIDE also looks in the usual MSYS2 / MinGW / winget folders on Windows, and you can always set the tool locations in
**Settings > Preferences**. **Help > Toolchain Info** shows what was detected.

**Don't have them yet?** Start MiniIDE: if GCC or Python is missing it offers to install them, or use
**Help > Set Up Compiler & Python...** at any time. It lists the commands it will run (on Windows `winget install` of the
WinLibs GCC / MinGW-w64 package and `Python.Python.3.13`; on Linux `apt-get` / `dnf` / `pacman` / `zypper` / `apk`
through your desktop's password prompt), asks you to click **Install**, shows the progress and checks that the tools
were found. It needs an internet connection. (`pip install` itself needs Python, so Python has to exist before you can
install MiniIDE with pip; a standalone installer that brings Python along is on the roadmap.)

![Automatic setup of the compiler and Python](docs/setup-dialog.png)

## Install and run

```bash
git clone <your-repo-url> miniide
cd miniide
python -m venv .venv
# Linux:   source .venv/bin/activate
# Windows: .venv\Scripts\activate
pip install .            # or:  pip install -r requirements.txt
miniide                  # or:  python -m miniide
```

Open files, a folder or a project directly: `miniide examples/hello.c`, `miniide ~/projects/demo`,
`miniide examples/project-demo/project-demo.miniide`.

## Projects in two minutes

1. **Project > New Project...**, enter a name, pick C or C++ - MiniIDE creates the folder with `src/main.cpp`,
   `include/` and `<name>.miniide`, opens it and shows the first file.
2. Press **F9**. The console lists `[1/2] Compiling src/main.cpp`, `[2/2] Linking ...` and runs the program.
3. Add files under `src/` (they are picked up automatically by the `src/**/*.cpp` pattern). Choose **Release** in the
   toolbar to build an optimized version into `build/Release/`.
4. **Project > Edit Project File** to add include folders, libraries, defines, program arguments - save and the project reloads.

```json
{
  "name": "Shapes",
  "sources": ["src/**/*.cpp", "src/**/*.c"],
  "include_dirs": ["include"],
  "libraries": ["m"],
  "run": { "args": ["3", "4"] },
  "configurations": {
    "Debug":   { "flags": ["-g", "-O0"], "cpp_flags": ["-std=c++17", "-Wall"] },
    "Release": { "flags": ["-O2"], "defines": ["NDEBUG"] }
  }
}
```

Every setting is explained in [docs/PROJECTS.md](docs/PROJECTS.md); a complete example lives in `examples/project-demo`.

## Keyboard shortcuts

| Action | Shortcut | | Action | Shortcut |
|---|---|---|---|---|
| Build | `Ctrl+F9` | | Find / Replace | `Ctrl+F` / `Ctrl+H` |
| Run (builds first if out of date) | `Ctrl+F10` | | Find next / previous | `F3` / `Shift+F3` |
| Build & Run | `F9` | | Go to line | `Ctrl+G` |
| Rebuild (clean + build) | `Ctrl+Shift+F9` | | Toggle comment | `Ctrl+/` |
| Run in Terminal | `F10` | | Indent / unindent | `Tab` / `Shift+Tab` |
| Debug (gdb / pdb in a terminal) | `F8` | | Zoom in / out / reset | `Ctrl+=` (or `Ctrl++`) / `Ctrl+-` / `Ctrl+0` |
| Stop | `Shift+F5` | | Show / hide output | `Ctrl+J` |
| New / Open / Save | `Ctrl+N` / `Ctrl+O` / `Ctrl+S` | | New project | `Ctrl+Shift+N` |
| Open folder | `Ctrl+Shift+O` | | Preferences | `Ctrl+,` |
| Complete now | `Ctrl+Space` | | Toggle light / dark theme | `Ctrl+Shift+T` |

While a completion list is open: `Up` / `Down` / `PageUp` / `PageDown` move, `Enter` or `Tab` accepts, `Esc` closes.

## Code completion

![Completion lists for #include, std::, a snippet and a Python built-in](docs/autocomplete.png)

The list opens by itself after you type two letters of a word (or right after `#include <`, `#`, `std::`, `import `).
**Ctrl+Space** opens it on demand, also on an empty line, and inserts a single match immediately.

| You type | You get |
|---|---|
| `pri` in C / C++ | keywords, types, library functions (`printf` with its signature in the strip below the list), constants, snippets |
| `main`, `for`, `while`, `if`, `struct`, `def`, `class`, `try` ... | a snippet that expands to the whole construct, keeps the indentation and puts the caret inside (the plain keyword is one key down) |
| `#include <std` or `#include "` | standard headers; the closing `>` / `"` is added for you |
| `#de` | preprocessor directives |
| `std::co` (C++) | `std::` names such as `cout`, `vector`, `string`, `unique_ptr` |
| `import o` / `from sy` (Python) | standard-library modules |
| anything else | identifiers that already appear in the current file, most used first |

It stays quiet inside comments and string literals (including multi-line `/* */` comments and Python triple-quoted
strings) and while you type a number. **Edit > Auto-Complete While Typing** turns the automatic list off (Ctrl+Space
keeps working); the choice is remembered.

**Limits:** completion is *lexical*. It knows the language's words, a curated list of the C standard library and
common `std::` names, and the text of the current file. It does not parse your code, so it cannot list the members of
a struct or class, the parameters of your own functions or the contents of other files; for that the planned language
server integration (clangd, pylsp) is needed. The word and snippet lists live in `miniide/languages.py`.

## Themes

![The six themes: Light, Dark, Sepia, Ocean, Midnight and High Contrast](docs/themes.png)

**View > Theme** chooses between *System* (follow the operating system, the default) and six built-in themes. A theme
sets the editor colours, the syntax colours, the console, and the colours of menus, docks, tabs and buttons.
The choice is remembered. *System* keeps your platform's native look; a named theme switches the application to the
cross-platform *Fusion* style so every part can be coloured the same way.

Themes are meant to be readable, not just pretty: the test-suite checks the WCAG contrast of the text, every syntax
colour, comments, selection, line numbers, error and warning colours and the application palette for every theme
(the High Contrast theme is held to the stricter AAA levels).

![Settings > Appearance: colours tab with a custom theme, a live preview and a contrast warning](docs/appearance.png)

**Your own colours.** *Settings > Appearance > Colours* (or *View > Theme > Edit Custom Theme...*) lets you choose
**Custom** and set all 16 colours - background, text, selection, current line, panels, line numbers, keywords, types,
built-ins, functions, strings, comments, numbers, preprocessor lines, errors and warnings. Click a swatch to open the
colour chooser, or type / paste a `#rrggbb` value. The first time, Custom starts as a copy of the theme you were using;
*Start from* + *Copy these colours* restarts it from any built-in theme. Everything is previewed live (editor, line
numbers, error and warning marks, console) and nothing changes in the window until you press **OK**. Colour pairs that
are hard to read (for example comments only 2.6:1 against the background) are listed with their contrast ratio; they
are advice, not a block - you can still use the theme. The theme is stored in your settings and never alters the
built-in ones.

## Fonts and zoom

**Settings > Appearance > Fonts** sets the editor font (any fixed-width font installed on your computer, or the system's
default), the editor size and, if you want a different one, the console size (by default the console follows the editor).

| Action | How |
|---|---|
| Larger / smaller text | `Ctrl+=` or `Ctrl++` / `Ctrl+-`, or **Ctrl + mouse wheel** in the editor, or **View > Zoom In / Zoom Out** |
| Back to the default size (11 pt) | `Ctrl+0` or **View > Reset Zoom** |

Zoom changes every open editor and the console together (unless the console has its own size) and is remembered
immediately. Sizes are limited to 6-40 pt. The menus, file tree and Problems list use your system's UI font.

## How building works

**Single files** (no project open, or a file outside the project):

- The program goes to a `build/` folder next to the source file (`hello.c` -> `build/hello`, `build\hello.exe` on Windows).
- Default flags are `-Wall -Wextra -g` (C), `-std=c++17 -Wall -Wextra -g` (C++) and `-lm` when linking. Change them in Preferences.
- After a successful build MiniIDE stores the command line and the headers (from `gcc -MM`) in
  `build/<name>.buildinfo.json`. *Run* rebuilds only when something changed; **Build** always recompiles.
- *Compile all .c / .cpp files in the file's folder* (Preferences) builds a small multi-file program without a project.

**Projects:** see [docs/PROJECTS.md](docs/PROJECTS.md). In short: one compile step per source file with `-MMD`, then a
link; only out-of-date steps run; every configuration has its own `build/<Configuration>/` folder.

**Everywhere:**

- The compiler is run with `LC_ALL=C` so that messages stay in English and can be parsed on any system language.
- Python scripts run with the same interpreter that runs the IDE (`-u`, UTF-8 output); choose another one in Preferences.
- **Interactive programs.** In the embedded console, a C program's `printf("Name? ")` prompt is only visible while it waits
  for input if stdio is unbuffered. On Linux MiniIDE wraps the program in `stdbuf -o0 -e0` for this. Windows has no
  equivalent for pipes, so use **Run in Terminal** (`F10`) there, or call `fflush(stdout)` / use `std::endl`.
- **Run in Terminal / Debug** start the program through `miniide/runwrap.py` inside a terminal window (gnome-terminal,
  konsole, xfce4-terminal, xterm, ... on Linux; a new console window on Windows). The command is passed as a list, never
  through a shell, so unusual characters in paths are safe, and the window stays open until you press Enter.

## Troubleshooting

| Symptom | What to do |
|---|---|
| "`gcc` was not found" | Install GCC (see Requirements) or set the path in **Settings > Preferences**; the dialog shows what is detected. |
| Windows: program exits with `0xC0000135` ("DLL not found") | The MinGW runtime DLLs are not on `PATH`. MiniIDE adds the compiler's folder to `PATH` for programs it starts; if you run the program elsewhere, add `C:\msys64\ucrt64\bin` to `PATH`. |
| Windows: GCC cannot find a file in a folder with non-English characters | GCC on Windows may not accept paths outside the system ANSI code page. Keep projects in an ASCII-only path (for example `C:\dev\...`). |
| "winget was not found" (Windows) | Install or update **App Installer** from the Microsoft Store, or follow the manual steps shown in the setup dialog (MSYS2 or WinLibs, python.org). |
| The setup finished but a tool still shows "not found" | Close and restart MiniIDE so Windows refreshes its program list; **Help > Toolchain Info** shows what is detected. |
| "The project file has errors" | The console shows what is wrong, with line and column for JSON mistakes; the previous settings stay active until you save a fixed file. |
| A change to a library file does not take effect | Library files are not tracked as dependencies; use **Build > Rebuild**. |
| Something crashed or behaves oddly | **Help > Copy Diagnostic Info** and **Help > Open Log Folder**; run with `MINIIDE_LOG_LEVEL=DEBUG` for details. |

## Project layout

```
miniide/
  toolchain.py     compiler discovery, build plans / steps, single-file build records   (no Qt)
  project.py       the .miniide project model: load, validate, globs, clean             (no Qt)
  projectbuild.py  project -> compile steps + link, freshness checks, compile_commands  (no Qt)
  diagnostics.py   GCC / linker / Python traceback parsing                              (no Qt)
  fileio.py        crash-safe (atomic) file writing                                    (no Qt)
  setup_tools.py   plans for installing the compiler / Python (winget, apt, dnf, ...)   (no Qt)
  setup_dialog.py  the Set Up Compiler & Python dialog and its installer runner
  terminal.py      choose a terminal emulator, build the launcher command              (no Qt)
  runwrap.py       launcher that runs inside the terminal and keeps it open            (stdlib only)
  exitcodes.py     explain crashes and Windows NTSTATUS exit codes                     (no Qt)
  log.py           logging, excepthook, diagnostic info                                (no Qt)
  runner.py        BuildController: runs the build steps and the program via QProcess
  completion.py    what to suggest: context, comment/string check, ranking, snippets     (no Qt)
  languages.py     keyword / function / header / snippet word lists                       (no Qt)
  editor.py        code editor widget          highlighter.py   syntax highlighting
  completion_popup.py  the suggestion list     panels.py        console + problems panel
  dialogs.py       preferences, new project, find bar   main_window.py   the main window
  appearance_dialog.py  fonts, theme, custom colours   fonts.py   font helpers and size limits
  theme.py         themes, custom themes, contrast rules, palette, icons   settings.py   QSettings persistence
  resources/       icon.svg (the source), icon.ico, icon-256.png, icon-512.png
docs/              PROJECTS.md (format reference), WINDOWS_TEST_CHECKLIST.md, screenshots
examples/          small programs and a project, used by the tests and the README
tests/             pytest suite (runs headless with QT_QPA_PLATFORM=offscreen)
tools/             make_icons.py: regenerates the PNG / .ico icons from resources/icon.svg
```

## Development

```bash
pip install -e ".[dev]"
python -m pytest            # needs gcc and g++; GUI tests run headless
```

Continuous integration (`.github/workflows/ci.yml`) runs a lint job and the test-suite on Ubuntu and on Windows
(with the runner's MinGW and with MSYS2 UCRT64), Python 3.9 and 3.13. The tests compile and run real C, C++ and
Python programs - including projects in directories with spaces, `&`, `%`, `#`, accents and Arabic / Chinese names -
through the same controller the GUI uses. See [CONTRIBUTING.md](CONTRIBUTING.md) and [CHANGELOG.md](CHANGELOG.md).
Windows users and testers: [docs/WINDOWS_TEST_CHECKLIST.md](docs/WINDOWS_TEST_CHECKLIST.md).

On a headless Linux box, Qt needs a few system libraries: `sudo apt install libegl1 libgl1 libxkbcommon0 libdbus-1-3 libfontconfig1`.

## Platform status

- Developed and verified on **Linux** (Ubuntu 24.04, GCC 13; the full test-suite passes on Python 3.13 / 3.12 with
  PySide6 6.12 and on Python 3.11 with PySide6 6.5.3, the oldest version `pyproject.toml` allows; Python 3.9 is
  covered by the CI workflow, which has not run yet because the repository has not been pushed). The Windows-specific code
  (MinGW discovery, `.exe` names, `PATH` for MinGW runtime DLLs, launching a console window) is unit-tested by
  simulation and exercised by the Windows CI jobs, but has not been tried by hand on a real Windows desktop yet.
  macOS is not a target.
- Programs that print in a legacy Windows code page may show replacement characters in the embedded console
  (the external terminal is unaffected).

## Roadmap

1. CMake, Makefile and Ninja projects (configure / build / clean), parallel compilation
2. Language Server Protocol: clangd and a Python language server (smart completion of members and parameters, navigation, live diagnostics)
3. Integrated debugger (GDB/MI) with breakpoints, stepping, call stack and variables
4. A settings form for projects (today you edit the JSON), pre/post-build steps, per-file flags
5. AppImage and a standalone Windows installer that includes Python (the compiler setup already exists)

## License

MIT - see [LICENSE](LICENSE).
