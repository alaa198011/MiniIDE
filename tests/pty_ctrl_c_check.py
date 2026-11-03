"""Helper for test_terminal.py: run runwrap.py in a pseudo-terminal and press Ctrl+C.

Exit status 0 = the child was interrupted, the wrapper survived and reported the exit code.
"""
import os
import pty
import select
import sys
import time

runwrap = sys.argv[1]
child_code = "import time; print('ready', flush=True); time.sleep(60)"

pid, fd = pty.fork()
if pid == 0:  # child: becomes the wrapper
    os.execv(sys.executable, [sys.executable, runwrap, "--", sys.executable, "-c", child_code])


def read_until(marker, timeout=20.0):
    buf, deadline = "", time.monotonic() + timeout
    while marker not in buf and time.monotonic() < deadline:
        if select.select([fd], [], [], 0.2)[0]:
            try:
                buf += os.read(fd, 4096).decode("utf-8", "replace")
            except OSError:
                break
    return buf


status = 1
try:
    if "ready" not in read_until("ready"):
        print("child never became ready")
    else:
        os.write(fd, b"\x03")  # what the terminal sends for Ctrl+C
        out = read_until("Press Enter")
        if "[Process exited with code" not in out:
            print("wrapper did not report the exit code:", repr(out))
        else:
            os.write(fd, b"\n")
            _, st = os.waitpid(pid, 0)
            status = 0 if os.WIFEXITED(st) else 2
finally:
    try:
        os.kill(pid, 9)
    except OSError:
        pass
sys.exit(status)
