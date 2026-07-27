"""Entry point: python -m apoeditor [config file]"""

from __future__ import annotations

import sys

from PySide6.QtCore import QLocale, Qt
from PySide6.QtWidgets import QApplication, QStyleFactory

from .ui.mainwindow import MainWindow


def _configure(app: QApplication) -> None:
    # Numbers are edited with '.' as the decimal separator and no grouping,
    # so what the spin boxes show is exactly what is written to the file.
    locale = QLocale(QLocale.C)
    locale.setNumberOptions(QLocale.OmitGroupSeparator)
    QLocale.setDefault(locale)

    # The stock editor is a light Qt widget application; keep the same look
    # regardless of the Windows dark mode setting.
    available = {name.lower(): name for name in QStyleFactory.keys()}
    for style in ("windowsvista", "windows", "fusion"):
        if style in available:
            app.setStyle(available[style])
            break
    try:
        app.styleHints().setColorScheme(Qt.ColorScheme.Light)
    except AttributeError:
        pass


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("Configuration Editor")
    app.setOrganizationName("Equalizer APO")
    _configure(app)

    path = sys.argv[1] if len(sys.argv) > 1 else None
    window = MainWindow(path)
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
