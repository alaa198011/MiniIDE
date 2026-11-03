import logging
import sys
import threading

import pytest

from miniide import log as miniide_log


@pytest.fixture(autouse=True)
def restore_logging():
    logger = logging.getLogger("miniide")
    saved = (list(logger.handlers), logger.level, logger.propagate, sys.excepthook, threading.excepthook)
    yield
    for h in list(logger.handlers):
        if getattr(h, "_miniide", False):
            logger.removeHandler(h)
            h.close()
    logger.handlers[:] = saved[0]
    logger.setLevel(saved[1])
    logger.propagate = saved[2]
    sys.excepthook, threading.excepthook = saved[3], saved[4]


def flush():
    for h in logging.getLogger("miniide").handlers:
        h.flush()


def test_log_dir_per_platform(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    assert miniide_log.log_dir(windows=True) == tmp_path / "local" / "MiniIDE" / "logs"
    assert miniide_log.log_dir(windows=False) == tmp_path / "state" / "miniide"


def test_setup_creates_file_and_is_idempotent(tmp_path):
    path = tmp_path / "deep" / "dir" / "m.log"
    assert miniide_log.setup_logging(path, console=False) == path
    miniide_log.setup_logging(path, console=False)                     # second call must not duplicate output
    logging.getLogger("miniide.test").warning("hello unicode ü 文字")
    flush()
    text = path.read_text(encoding="utf-8")
    assert text.count("hello unicode ü 文字") == 1
    assert "WARNING" in text and "miniide.test" in text and "starting" in text


def test_level_from_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("MINIIDE_LOG_LEVEL", "debug")
    path = tmp_path / "d.log"
    miniide_log.setup_logging(path, console=False)
    logging.getLogger("miniide.x").debug("fine detail")
    flush()
    assert "fine detail" in path.read_text(encoding="utf-8")
    monkeypatch.setenv("MINIIDE_LOG_LEVEL", "nonsense")                # unknown level falls back to INFO
    miniide_log.setup_logging(path, console=False)
    assert logging.getLogger("miniide").level == logging.INFO


def test_unwritable_log_location_does_not_crash(tmp_path, capsys):
    blocker = tmp_path / "file"
    blocker.write_text("x", encoding="utf-8")
    miniide_log.setup_logging(blocker / "sub" / "m.log", console=False)    # parent is a file -> OSError inside
    assert "cannot write log file" in capsys.readouterr().err


def test_excepthook_logs_and_reports_once(tmp_path):
    path = tmp_path / "e.log"
    miniide_log.setup_logging(path, console=False)
    reports = []
    miniide_log.install_excepthook(reports.append)
    try:
        raise ValueError("kaboom")
    except ValueError:
        sys.excepthook(*sys.exc_info())
    flush()
    assert len(reports) == 1 and "ValueError: kaboom" in reports[0]
    text = path.read_text(encoding="utf-8")
    assert "CRITICAL" in text and "kaboom" in text


def test_excepthook_survives_a_failing_reporter_and_does_not_nest(tmp_path):
    miniide_log.setup_logging(tmp_path / "f.log", console=False)
    calls = []

    def reporter(trace):
        calls.append(trace)
        try:
            raise RuntimeError("raised while the dialog is open")
        except RuntimeError:
            sys.excepthook(*sys.exc_info())                            # nested error: must not open a second dialog
        raise OSError("reporter itself is broken")

    miniide_log.install_excepthook(reporter)
    try:
        raise KeyError("first")
    except KeyError:
        sys.excepthook(*sys.exc_info())                               # must not raise
    assert len(calls) == 1


def test_thread_exceptions_are_logged(tmp_path):
    path = tmp_path / "t.log"
    miniide_log.setup_logging(path, console=False)
    miniide_log.install_excepthook(None)

    def boom():
        raise RuntimeError("in worker thread")

    t = threading.Thread(target=boom)
    t.start()
    t.join()
    flush()
    assert "in worker thread" in path.read_text(encoding="utf-8")


def test_keyboard_interrupt_is_left_to_python(tmp_path, monkeypatch):
    miniide_log.setup_logging(tmp_path / "k.log", console=False)
    seen = []
    monkeypatch.setattr(sys, "__excepthook__", lambda *a: seen.append(a[0]))
    miniide_log.install_excepthook(lambda t: seen.append("reported"))
    sys.excepthook(KeyboardInterrupt, KeyboardInterrupt(), None)
    assert seen == [KeyboardInterrupt]


def test_diagnostic_info_contains_versions_and_toolchain():
    text = miniide_log.diagnostic_info("gcc: /usr/bin/gcc  (gcc 13)")
    assert "MiniIDE 0." in text and "Python 3." in text and "PySide6 6." in text and "Qt 6." in text
    assert "gcc: /usr/bin/gcc" in text and "miniide.log" in text
