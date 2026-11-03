"""Entry point:  python -m miniide [files or a folder ...]"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QTimer
from PySide6.QtWidgets import QApplication

from . import __version__
from .log import install_excepthook, setup_logging
from .project import PROJECT_SUFFIX


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["--runwrap"]:            # used by "Run in Terminal" in packaged builds
        from .runwrap import main as runwrap_main

        return runwrap_main(argv[1:])
    parser = argparse.ArgumentParser(prog="miniide", description="MiniIDE - C/C++/Python IDE")
    parser.add_argument("paths", nargs="*", help="files to open, or a folder to browse")
    parser.add_argument("--version", action="version", version=f"MiniIDE {__version__}")
    args, qt_args = parser.parse_known_args(argv)

    log_path = setup_logging()
    QCoreApplication.setOrganizationName("MiniIDE")
    QCoreApplication.setApplicationName("MiniIDE")
    app = QApplication([sys.argv[0], *qt_args])
    app.setApplicationDisplayName("MiniIDE")

    from PySide6.QtWidgets import QMessageBox

    from .main_window import MainWindow  # imported after QApplication exists

    def report_error(trace: str) -> None:
        box = QMessageBox(QMessageBox.Icon.Critical, "MiniIDE - unexpected error",
                          f"Something went wrong. The details were written to:\n{log_path}\n\n"
                          "You can usually keep working, but consider saving your files.")
        box.setDetailedText(trace)
        box.exec()

    install_excepthook(report_error)

    paths = [Path(p) for p in args.paths]
    folder = next((p for p in paths if p.is_dir()), None)
    window = MainWindow(folder=folder, offer_setup=True)
    for p in paths:
        if p.suffix == PROJECT_SUFFIX and p.is_file():
            window.open_project(p)
        elif p.is_file():
            window.open_file(p)
    window.show()
    QTimer.singleShot(400, window.offer_tool_setup_if_needed)   # after the window is visible
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
