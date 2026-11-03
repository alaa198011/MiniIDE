# Contributing to MiniIDE

Thanks for helping! This is a small project; the guidelines are short.

## Set up

```bash
git clone <your-fork-url> miniide && cd miniide
python -m venv .venv
# Linux:   source .venv/bin/activate
# Windows: .venv\Scripts\activate
pip install -e ".[dev]"
python -m pytest        # needs gcc and g++ on PATH; the GUI tests run headless (offscreen)
python -m pyflakes miniide tests tools   # pip install pyflakes
```

On a headless Linux machine Qt needs a few system libraries:
`sudo apt install libegl1 libgl1 libxkbcommon0 libdbus-1-3 libfontconfig1`.

## How the code is organised

| Layer | Modules | Rules |
|---|---|---|
| **Core (no Qt)** | `toolchain`, `diagnostics`, `exitcodes`, `terminal`, `runwrap`, `log`, `fileio`, `project`, `projectbuild`, `setup_tools`, `completion`, `languages` | Pure Python. Anything that behaves differently on Windows takes a `windows=` argument so both paths are unit-tested on any machine. |
| **Background work** | `runner` | `BuildController` runs compiler and program via `QProcess`; it reports through signals only. |
| **GUI** | `main_window`, `editor`, `completion_popup`, `highlighter`, `panels`, `dialogs`, `theme`, `settings` | Keep logic out of widgets where you can; put it in the core layer and test it there. |

Please keep the core layer free of Qt imports.

## Making changes

- **Write a test.** Bug fixes should come with a test that fails without the fix. The suite builds and runs
  real programs with the installed gcc, so prefer end-to-end tests through `BuildController` / `MainWindow`
  (see `tests/test_runner.py`, `tests/test_main_window.py`, `tests/test_projects_ui.py`) for behaviour users can see.
  `tests/helpers_projects.py` builds a small mixed C/C++ project on disk that you can reuse.
- Tests must not depend on timing luck: use `wait_until(...)` from `tests/conftest.py`, and set file timestamps
  explicitly instead of sleeping.
- Avoid platform-specific assumptions in tests; build paths from `tmp_path`. Mark genuinely platform-specific
  tests with `skipif`/`xfail` and a reason.
- Keep `python -m pyflakes miniide tests tools` clean.
- Use type hints and `from __future__ import annotations` (the code supports Python 3.9+).
- Update `CHANGELOG.md` under an `[Unreleased]` heading for user-visible changes.

## Adding a language

1. Add the extensions and a `Language` member in `toolchain.py`; extend `make_plan` to return a `BuildPlan`.
2. Add token rules in `highlighter.py` and a parser in `diagnostics.py` if the tool has a recognisable error format.
3. Add example programs to `examples/` (the test-suite builds and runs them) and tests next to the existing ones.

## Adding completion words, snippets or a theme

- **Words and snippets** are plain data in `miniide/languages.py` (keywords, `C_FUNCTIONS` name -> signature,
  `CPP_STD`, headers, modules, `Snippet(key, label, body, detail)` with `$0` marking the caret). `tests/test_completion.py`
  checks the data is well formed. Logic (what is offered where) belongs in `completion.py`, which has no Qt imports.
- **A theme** is one `Theme` in `miniide/theme.py` plus an entry in `THEMES`. `tests/test_themes.py` then checks the
  contrast of its text, syntax colours, selection, gutter, diagnostics and application palette; if a colour fails,
  the failing assertion names it and the ratio. Add the theme's title to the README (a test checks that).
- Theme tests change the application-wide style and palette; `tests/conftest.py` restores them after every test.

## Changing the icon

`miniide/resources/icon.svg` is the only file to edit. Then run `python tools/make_icons.py`, which rewrites
`icon-256.png`, `icon-512.png` and the multi-size `icon.ico` next to it, and commit all of them.
`tests/test_icon.py` fails if the exports no longer match the SVG, so a forgotten regeneration is caught.
The application itself loads the SVG; the `.ico` is for shortcuts and installers.

## Reporting bugs

Use **Help > Copy Diagnostic Info** in the IDE and paste the result into the issue, together with the log file
(**Help > Open Log Folder**) and the steps to reproduce. Windows users: please say which compiler you installed
(for example "MSYS2 UCRT64 gcc 15") and whether the project path contains spaces or non-ASCII characters.

## Testing on Windows

CI runs the suite on Windows with the runner's MinGW and with MSYS2 UCRT64, but nothing replaces trying the IDE
by hand: install MSYS2 as described in the README, run `miniide`, build a program from a folder with a space in its
name, press **Run in Terminal**, and check that the console window opens, shows the output and stays open.
