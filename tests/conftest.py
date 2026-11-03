import os
import shutil
import sys
import time

import pytest

# Must be set before Qt is imported anywhere: run the GUI tests without a display.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

IS_WINDOWS = sys.platform.startswith("win")
needs_gcc = pytest.mark.skipif(not (shutil.which("gcc") and shutil.which("g++")), reason="gcc/g++ not installed")


@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtGui import QPalette
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    app._test_baseline = (app.style().objectName(), QPalette(app.palette()))     # restored after every test
    yield app


@pytest.fixture(autouse=True)
def _restore_application_look():
    """Theme tests change the application-wide style and palette: put them back so tests cannot affect each other."""
    yield
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    baseline = getattr(app, "_test_baseline", None) if app is not None else None
    if baseline is None:
        return
    style, palette = baseline
    if app.style().objectName() != style:
        app.setStyle(style)
    if app.palette() != palette:
        app.setPalette(palette)
    for name in ("miniideBaseStyle", "miniideBasePalette", "miniideBaseScheme", "miniideCustom"):
        app.setProperty(name, None)


def wait_until(predicate, timeout: float = 30.0, interval_ms: int = 10) -> bool:
    """Spin the Qt event loop until ``predicate()`` is true."""
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        QApplication.processEvents()
        if predicate():
            return True
        QTest.qWait(interval_ms)
    return predicate()


@pytest.fixture
def window(qapp, tmp_path):
    from PySide6.QtCore import QSettings

    from miniide.main_window import MainWindow

    qs = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    w = MainWindow(qsettings=qs, folder=tmp_path, restore=False)
    w.show()
    yield w
    for ed in w.editors():
        ed.document().setModified(False)
    w.controller.stop()
    w.close()
    w.deleteLater()


class Recorder:
    def __init__(self, ctrl):
        self.text = ""
        self.kinds: list[str] = []
        self.diags: list = []
        self.phases: list[str] = []
        self.build_ok = None
        self.exit_code = None
        self.busy_events: list[bool] = []
        ctrl.output.connect(self._out)
        ctrl.diagnostics_ready.connect(self._diag)
        ctrl.build_finished.connect(lambda ok: setattr(self, "build_ok", ok))
        ctrl.run_finished.connect(lambda c: setattr(self, "exit_code", c))
        ctrl.busy_changed.connect(self.busy_events.append)

    def _out(self, text, kind):
        self.text += text
        self.kinds.append(kind)

    def _diag(self, diags, phase):
        self.diags.extend(diags)
        self.phases.append(phase)


@pytest.fixture(autouse=True)
def _fail_on_exceptions_inside_qt_slots():
    """PySide6 prints (and swallows) an exception raised inside a slot, so a test could pass while the code is broken.
    Route those reports here and fail the test that caused them."""
    import traceback

    errors = []
    previous = sys.excepthook
    sys.excepthook = lambda *exc_info: errors.append("".join(traceback.format_exception(*exc_info)))
    yield
    sys.excepthook = previous
    assert not errors, "an exception was raised inside a Qt slot:\n" + "\n".join(errors)
