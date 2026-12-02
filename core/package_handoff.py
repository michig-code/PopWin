"""Doppelklick auf ein Paket, während PopWin schon läuft: Der zweite Start gibt den Pfad an das laufende PopWin weiter
und beendet sich. Nur auf diesem PC und nur für diesen Benutzer (lokaler Kanal mit Benutzer-Kennung im Namen)."""
from __future__ import annotations

import getpass
import hashlib
import logging

from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

log = logging.getLogger(__name__)


def channel_name() -> str:
    try:
        user = getpass.getuser()
    except Exception:  # ohne Anmeldenamen (Dienst)
        user = "popwin"
    return "PopWin-Pakete-" + hashlib.sha1(user.encode("utf-8")).hexdigest()[:12]


def send(path: str, timeout: int = 1500) -> bool:
    """Im zweiten Start: Pfad an das laufende PopWin schicken. False, wenn keins zuhört."""
    socket = QLocalSocket()
    socket.connectToServer(channel_name())
    if not socket.waitForConnected(timeout):
        return False
    socket.write(path.encode("utf-8"))
    socket.flush()
    socket.waitForBytesWritten(timeout)
    socket.disconnectFromServer()
    return True


class Receiver(QObject):
    """Im laufenden PopWin: nimmt Pfade aus späteren Starts an."""
    received = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.server = QLocalServer(self)
        self.server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        QLocalServer.removeServer(channel_name())  # Rest eines abgestürzten PopWin
        if not self.server.listen(channel_name()):
            log.info("Paket-Übergabe nicht verfügbar: %s", self.server.errorString())
        self.server.newConnection.connect(self._connected)

    def _connected(self) -> None:
        while self.server.hasPendingConnections():
            socket = self.server.nextPendingConnection()
            socket.readyRead.connect(lambda s=socket: self._read(s))
            socket.disconnected.connect(socket.deleteLater)

    def _read(self, socket) -> None:
        path = bytes(socket.readAll()).decode("utf-8", errors="replace").strip()
        if path:
            self.received.emit(path)
