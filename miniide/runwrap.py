"""Launcher that runs a program inside an external terminal window and keeps the window open.

    python runwrap.py [--cwd DIR] [--env K=V]... [--path-prepend DIR]... [--no-pause] -- COMMAND ARGS...

Why a wrapper instead of ``cmd.exe /c "prog & pause"`` or ``sh -c '...'``?  Every program and
argument is passed as a list straight to the OS (no shell), so spaces, quotes, ``%``, ``&``, ``^``,
``!``, Unicode and trailing backslashes in paths cannot be misinterpreted.  It also sets the
environment itself, because terminal servers (gnome-terminal, Windows Terminal) do not always
forward the environment of the process that launched them.

Run it by *file path*, not ``-m``: the terminal's working directory is the user's project, where
the ``miniide`` package may not be importable.
"""
from __future__ import annotations

import os
import signal
import subprocess
import sys

# Make `miniide` importable when this file is executed directly.
_PACKAGE_PARENT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PACKAGE_PARENT not in sys.path:
    sys.path.insert(0, _PACKAGE_PARENT)

from miniide.exitcodes import describe_exit  # noqa: E402  (needs the sys.path tweak above)


def _parse(argv: list[str]):
    if "--" not in argv:
        raise SystemExit("usage: runwrap [options] -- command [args...]")
    split = argv.index("--")
    opts, cmd = argv[:split], argv[split + 1:]
    cwd, env, prepend, pause = None, {}, [], True
    i = 0
    while i < len(opts):
        flag = opts[i]
        if flag == "--no-pause":
            pause = False
            i += 1
        elif flag in ("--cwd", "--env", "--path-prepend") and i + 1 < len(opts):
            value = opts[i + 1]
            if flag == "--cwd":
                cwd = value
            elif flag == "--env":
                key, _, val = value.partition("=")
                env[key] = val
            else:
                prepend.append(value)
            i += 2
        else:
            raise SystemExit(f"runwrap: unknown option {flag!r}")
    if not cmd:
        raise SystemExit("runwrap: no command given")
    return cwd, env, prepend, pause, cmd


def main(argv: list[str] | None = None, input_fn=input) -> int:
    cwd, env_extra, prepend, pause, cmd = _parse(list(sys.argv[1:] if argv is None else argv))
    env = dict(os.environ)
    env.update(env_extra)
    if prepend:
        env["PATH"] = os.pathsep.join([*prepend, env.get("PATH", "")])

    # Ctrl+C should stop the program, not this wrapper (a handler - unlike SIG_IGN - is reset
    # to the default when the child is exec'ed, so the child still receives the interrupt).
    previous = signal.signal(signal.SIGINT, lambda *_: None)
    try:
        code = subprocess.call(cmd, cwd=cwd, env=env)
    except OSError as e:
        print(f"Failed to start {cmd[0]!r}: {e}")
        code = 127
    finally:
        signal.signal(signal.SIGINT, previous)

    hint = describe_exit(code, crashed=code < 0)
    print(f"\n[Process exited with code {code}]" + (f" - {hint}" if hint else ""))
    if pause:
        try:
            input_fn("Press Enter to close...")
        except (EOFError, KeyboardInterrupt):
            pass
    return code if 0 <= code < 256 else 1


if __name__ == "__main__":
    sys.exit(main())
