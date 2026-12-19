"""Application entry point: ``python -m orbital`` or the ``orbital`` console script."""

from __future__ import annotations

import argparse
import logging
import signal
import sys
import traceback
from pathlib import Path
from types import TracebackType

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication

from orbital import APP_NAME, __version__

log = logging.getLogger("orbital.app")


def _parse_arguments(argv: list[str]) -> tuple[argparse.Namespace, list[str]]:
    from orbital.presets import PRESETS

    parser = argparse.ArgumentParser(prog="orbital", description=f"{APP_NAME} — satellite receiver & noise simulator")
    parser.add_argument("file", nargs="?", type=Path, help="receiver file (.orbital) to open")
    parser.add_argument("--preset", choices=[p.key for p in PRESETS], help="start with this example instead")
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {__version__}")
    return parser.parse_known_args(argv[1:])


def _install_exception_hook() -> None:
    """Report unexpected exceptions in the console instead of failing silently."""

    def hook(kind: type[BaseException], value: BaseException, tb: TracebackType | None) -> None:
        if issubclass(kind, KeyboardInterrupt):
            sys.__excepthook__(kind, value, tb)
            return
        log.error("Unexpected error: %s: %s", kind.__name__, value)
        traceback.print_exception(kind, value, tb, file=sys.stderr)

    sys.excepthook = hook


def _install_interrupt_handler(app: QApplication) -> None:
    """Quit cleanly on Ctrl+C in the terminal (Qt's loop would otherwise swallow SIGINT)."""
    signal.signal(signal.SIGINT, lambda *_: app.quit())
    heartbeat = QTimer(app)  # lets the interpreter run its signal handlers periodically
    heartbeat.start(250)
    heartbeat.timeout.connect(lambda: None)


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv if argv is None else argv)
    arguments, qt_arguments = _parse_arguments(argv)
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication([argv[0], *qt_arguments])
    app.setOrganizationName("Orbital")
    app.setApplicationName("orbital")
    app.setApplicationDisplayName(APP_NAME)
    app.setApplicationVersion(__version__)

    from orbital.application.context import AppContext
    from orbital.gui.main_window import MainWindow
    from orbital.gui.theme import apply_theme
    from orbital.gui.widgets.logo import logo_icon

    apply_theme(app)
    app.setWindowIcon(logo_icon())
    _install_exception_hook()
    context = AppContext.create()
    app.aboutToQuit.connect(context.shutdown)  # stop the worker thread on every quit path
    _install_interrupt_handler(app)
    window = MainWindow(context, load_example=arguments.file is None)
    if arguments.file is not None:
        try:
            context.document.open_file(arguments.file)
        except Exception as error:  # noqa: BLE001 - report and fall back to the example
            log.error("Could not open %s: %s", arguments.file, error)
            window.load_preset("dual_conversion", confirm=False)
    elif arguments.preset:
        window.load_preset(arguments.preset, confirm=False)
    _show_sized(window)
    return app.exec()


def _show_sized(window) -> None:
    """Maximise on small screens; otherwise use most of the screen, centred."""
    screen = window.screen() or QGuiApplication.primaryScreen()
    if screen is None:
        window.show()
        return
    available = screen.availableGeometry()
    if available.width() <= 1920 or available.height() <= 1100:
        window.showMaximized()
        return
    width = min(int(available.width() * 0.9), 2200)
    height = min(int(available.height() * 0.9), 1300)
    window.resize(width, height)
    window.move(available.center().x() - width // 2, available.center().y() - height // 2)
    window.show()


if __name__ == "__main__":
    raise SystemExit(main())
