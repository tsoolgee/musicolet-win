"""Entry point."""
from __future__ import annotations

import ctypes
import os
import sys

from PySide6.QtCore import Qt
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication

from . import APP_ID, APP_NAME
from .config import settings


def _single_instance(server_name: str) -> QLocalServer | None:
    """Return the listening server, or None if another copy already runs."""
    socket = QLocalSocket()
    socket.connectToServer(server_name)
    if socket.waitForConnected(300):
        socket.write(b"raise")
        socket.flush()
        socket.waitForBytesWritten(300)
        socket.disconnectFromServer()
        return None
    QLocalServer.removeServer(server_name)
    server = QLocalServer()
    server.listen(server_name)
    return server


def main(argv: list[str] | None = None) -> int:
    argv = list(argv if argv is not None else sys.argv)

    if sys.platform == "win32":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
        except Exception:
            pass

    QApplication.setApplicationName(APP_NAME)
    QApplication.setOrganizationName(APP_ID)
    QApplication.setDesktopSettingsAware(False)
    app = QApplication(argv)
    app.setQuitOnLastWindowClosed(False)
    app.setLayoutDirection(Qt.LayoutDirection.RightToLeft)

    server = _single_instance("musicolet-win-" + str(os.getuid() if hasattr(os, "getuid")
                                                     else os.environ.get("USERNAME", "u")))
    if server is None:
        print("Musicolet for Windows is already running.")
        return 0

    from .ui.main_window import MainWindow

    window = MainWindow()
    window.show()

    def on_new_connection() -> None:
        conn = server.nextPendingConnection()
        if conn is not None:
            conn.readyRead.connect(lambda: None)
        window.showNormal()
        window.raise_()
        window.activateWindow()

    server.newConnection.connect(on_new_connection)

    # Files passed on the command line play straight away.
    files = [a for a in argv[1:] if os.path.isfile(a)]
    if files:
        from .db import db
        ids = []
        for path in files:
            row = db.song_by_path(os.path.normpath(os.path.abspath(path)))
            if row is not None:
                ids.append(int(row["id"]))
        if ids:
            window.controller.play_songs(ids)

    code = app.exec()
    settings.save()
    return code


if __name__ == "__main__":
    raise SystemExit(main())
