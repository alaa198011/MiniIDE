# Windows manual test checklist

The automated tests (including the Windows CI jobs) cannot replace trying the IDE on a real desktop. Work through
this list on a Windows 10 / 11 machine before calling a release "verified on Windows", tick what works, and write
down what does not (use **Help > Copy Diagnostic Info** and attach the log from **Help > Open Log Folder**).

Tester: ____________  Windows version: ____________  MiniIDE version: ______  Python: ______  GCC: ______

## 1. Installation

- [ ] Install Python 3.9+ from python.org (tick "Add python.exe to PATH") - or use an existing installation.
- [ ] Install MSYS2 (https://www.msys2.org) and, in the **MSYS2 UCRT64** shell, run
      `pacman -S mingw-w64-ucrt-x86_64-gcc mingw-w64-ucrt-x86_64-gdb`. Close the shell.
- [ ] Do **not** add MSYS2 to `PATH` yet (this tests auto-detection).
- [ ] In a new `cmd` window: `python -m venv %USERPROFILE%\miniide-venv`, `%USERPROFILE%\miniide-venv\Scripts\activate`,
      `pip install .` inside the unpacked source folder.
- [ ] `miniide --version` prints the version.
- [ ] `miniide` starts **without** a black console window staying open (use `pythonw -m miniide` if it does).
- [ ] The window and taskbar show the MiniIDE icon.

## 2. Toolchain detection

- [ ] **Help > Toolchain Info** finds gcc, g++, gdb (from `C:\msys64\ucrt64\bin`) and Python.
- [ ] **Settings > Preferences** shows green "found" lines with versions, and the dialog opens instantly.
- [ ] Typing a wrong path in a field shows a red "not found" line; OK then asks before saving.
- [ ] Rename `C:\msys64` temporarily: building shows the helpful "gcc was not found ... MSYS2" message. Rename it back.

## 2b. Automatic setup of the compiler and Python (0.3.1)

Use a PC (or a fresh Windows account / VM) **without** MSYS2, WinLibs and `gcc` on PATH. Python is already there because
MiniIDE runs on it.

- [ ] `winget --version` works in a command prompt (if not, the setup dialog must say so and list the manual steps -
      check that message too).
- [ ] Start MiniIDE: a dialog says the compiler was not found and offers *Set Up Now... / Not Now / Don't Ask Again*.
- [ ] *Not Now* closes it; it appears again at the next start. *Don't Ask Again* silences it for good (Help menu still works).
- [ ] **Help > Set Up Compiler & Python...** lists the C/C++ compiler as "not found" and ticked, and shows the exact
      `winget install --id BrechtSanders.WinLibs.POSIX.UCRT ...` command.
- [ ] Click **Install**: the log shows winget's progress without spinner junk; accept any Windows (UAC) or Store agreement prompt.
- [ ] **Cancel installation** stops it (try once on a second attempt).
- [ ] When it finishes the dialog says "Done - the tools were found" and shows a path under
      `%LOCALAPPDATA%\Microsoft\WinGet\Packages\BrechtSanders.WinLibs...`. If it says tools are still missing, restart MiniIDE
      and look at **Help > Toolchain Info**; note which of the two was needed.
- [ ] Without restarting: File > New > C++ Program, save, **F9** builds and runs. **F8** opens gdb (it came with WinLibs).
- [ ] *Python interpreter* shows as found. (Optional, on a PC where `py`/`python` is missing: tick it, install, and check that
      Preferences shows `%LOCALAPPDATA%\Programs\Python\Python313\python.exe`.)

## 3. Single files

- [ ] File > New > C Program, save as `C:\dev\hello world\hello.c` (a folder **with a space**), press **F9**: output appears.
- [ ] Same with C++ and Python templates.
- [ ] A compile error is listed in *Problems*; clicking it jumps to the line; the gutter shows a marker.
- [ ] `examples\interactive.c`: **F9** and type a name into the `stdin` box. (The prompt may only appear after you type -
      this is the known Windows limitation of the embedded console.)
- [ ] **F10 Run in Terminal** opens a console window, shows the output, says `[Process exited with code N]`, and stays open
      until Enter is pressed.
- [ ] **Ctrl+C** in that window stops a program running an endless loop; the window stays and reports the exit code.
- [ ] **F8 Debug** opens `gdb` in a console window; `break main`, `run`, `bt`, `quit` work.
- [ ] A program that crashes (`*(int*)0 = 1;`) shows a description such as "access violation" in the console.
- [ ] Remove `C:\msys64\ucrt64\bin` from `PATH` (it was never added) and run a C++ program in the terminal and in the
      console: it must still start (the compiler's folder is added to `PATH` automatically - no "DLL not found").

## 4. Awkward names

Repeat build + run (F9) for projects/files in each of these folders:

- [ ] `C:\dev\with space`
- [ ] `C:\dev\amp & percent 100% (x)`
- [ ] `C:\dev\it's here`
- [ ] A folder with accented letters, e.g. `C:\dev\café`
- [ ] A folder with **Arabic** letters, e.g. `C:\dev\مشروع` (known risk: GCC on Windows may reject it - note what happens)
- [ ] Under `C:\Users\<your name>\Documents` if your user name contains spaces or non-ASCII letters

## 5. Projects (0.3)

- [ ] **Project > New Project...**: create a C++ project "My Test" in `C:\dev`; `src\main.cpp` opens; **F9** builds and runs.
- [ ] `build\Debug\My_Test.exe` exists; the toolbar shows `Debug`; switch to `Release` and press **F9**: `build\Release\...` appears.
- [ ] Edit a header that two files include and press **F9**: only those two files are recompiled (see `[n/N] Compiling` lines).
- [ ] **Build > Clean** removes `build\Debug`; **Rebuild** compiles everything.
- [ ] Open `examples\project-demo\project-demo.miniide`: builds in Debug and Release; output is
      `right triangle 3 x 4: hypotenuse 5`.
- [ ] **Project > Edit Project File**: change `run.args`, save, **F9**: the new arguments are used. Introduce a typo:
      the console explains the JSON error and the old settings stay active.
- [ ] `compile_commands.json` appears next to the project file and contains Windows paths.
- [ ] Close and restart MiniIDE: the project and configuration are restored.

## 6. Editing and files

- [ ] Open a file, modify it in another editor (Notepad), switch back: it reloads (or asks if you have unsaved edits).
- [ ] Delete an open file in Explorer: the tab shows "(deleted)"; **Ctrl+S** recreates it.
- [ ] Open a file with Windows (CRLF) line endings, save it: it keeps CRLF.
- [ ] Find / replace, go to line, comment toggle, zoom (Ctrl + mouse wheel / Ctrl+plus) work.
- [ ] High-DPI / dark theme: the editor follows the Windows theme; text and icons are sharp.

## 7. Themes and code completion (0.4)

Both were developed and tested on Linux only (headless); please look at them on a real Windows desktop.

- [ ] **View > Theme > Dark**: menus, docks, tabs, buttons, the console and the editor all turn dark (the app switches
      from the native style to Fusion); **System (follow the OS)** brings the native look back.
- [ ] Walk through all six themes: text is readable everywhere, the toolbar icons (Run, Build & Run, Stop) are visible
      on every theme, nothing stays light in a dark theme (check a dialog such as Preferences too).
- [ ] **Ctrl+Shift+T** and the half-moon button (top right of the menu bar) flip light <-> dark; restart MiniIDE: the
      chosen theme is remembered.
- [ ] Switch Windows between light and dark mode while MiniIDE runs with *System* selected: the editor follows.
- [ ] Type `pri` in a `.c` file: a list appears under the cursor, **Enter** inserts `printf`; **Esc** closes it.
- [ ] **Ctrl+Space** opens the list even on an empty line (if another program or an input method (IME) takes the
      key, tell us which one).
- [ ] `#include <std` offers headers and adds the closing `>`; `main` + **Enter** expands the program skeleton.
- [ ] High-DPI: the list is placed right under the cursor and does not leave the editor.

## 8. Fonts, zoom, colours and the icon (0.5)

Developed and tested on Linux only (headless); please look at these on a real Windows desktop.

- [ ] The window, the taskbar button and Alt+Tab show the new icon (braces and an amber play button on a dark tile).
- [ ] **Ctrl+=**, **Ctrl++** (Shift and the plus key), **Ctrl+-** and **Ctrl+0** change the editor and console text size;
      try your own keyboard layout too (for example Arabic) - tell us which keys fail. **Ctrl + mouse wheel** zooms as well.
- [ ] **Settings > Appearance > Fonts**: pick another fixed-width font (for example Consolas or Cascadia Mono) and a size;
      the preview, the editor and the console change after **OK**; restart: still applied.
- [ ] **Settings > Appearance > Colours > Custom**: change a few colours (swatch and typing a `#rrggbb` value), watch the
      preview and the contrast warnings, press **OK**; the whole window follows, including menus and the console.
- [ ] **View > Theme > Edit Custom Theme...** opens the same dialog; **Cancel** changes nothing.
- [ ] Optional: `miniide\resources\icon.ico` opens in Explorer's preview with all sizes (16 to 256 px) and looks sharp
      when used as a shortcut icon.

## 9. Robustness

- [ ] **Help > Open Log Folder** opens `%LOCALAPPDATA%\MiniIDE\logs` and `miniide.log` contains the session.
- [ ] With the embedded console running a long program, **Shift+F5 Stop** ends it.
- [ ] Kill MiniIDE from Task Manager while a file has unsaved edits: nothing is corrupted (files on disk are whole).

## Result

Overall: [ ] all good   [ ] problems (list them below)

```
Notes:
```
