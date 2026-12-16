"""Only one Snip Sorter runs at a time; starting it again just brings the window forward.
Uses a local named pipe (QLocalServer) — never a network socket."""
from __future__ import annotations

import getpass

from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

from . import winint


class SingleInstance(QObject):
    activated = Signal()

    def __init__(self):
        super().__init__()
        try:
            user = getpass.getuser()
        except Exception:
            user = "user"
        self.name = f"SnipSorter-{user}"
        self.server = None

    def acquire(self, wait_for_old=False) -> bool:
        if wait_for_old:                     # restarting after an update: let the old copy close first
            import time
            end = time.time() + 10
            while time.time() < end:
                probe = QLocalSocket()
                probe.connectToServer(self.name)
                if not probe.waitForConnected(200):
                    break
                probe.disconnectFromServer()
                time.sleep(0.3)
        sock = QLocalSocket()
        sock.connectToServer(self.name)
        if sock.waitForConnected(300):
            winint.allow_other_to_foreground()
            sock.write(b"show")
            sock.waitForBytesWritten(300)
            sock.disconnectFromServer()
            return False
        QLocalServer.removeServer(self.name)
        self.server = QLocalServer(self)
        self.server.setSocketOptions(QLocalServer.UserAccessOption)
        self.server.newConnection.connect(self._on_connection)
        self.server.listen(self.name)
        return True

    def _on_connection(self):
        while self.server.hasPendingConnections():
            c = self.server.nextPendingConnection()
            c.disconnected.connect(c.deleteLater)
            self.activated.emit()
