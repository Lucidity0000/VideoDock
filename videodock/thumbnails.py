"""Fetch the selected preview only. Keep a small, per-playlist cache in memory."""

from collections import OrderedDict

from PySide6.QtCore import QBuffer, QIODevice, Qt, QTimer, QUrl, Slot
from PySide6.QtGui import QImageReader, QPixmap
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest

MAX_BYTES = 3 * 1024 * 1024
MAX_PIXELS = 4096 * 4096
CACHE_SIZE = 24


def decode(data, size, ratio):
    """Ask the image plugin for display-sized pixels and reject oversized inputs."""
    if not data or len(data) > MAX_BYTES:
        return None
    source = QBuffer()
    source.setData(data)
    source.open(QIODevice.OpenModeFlag.ReadOnly)
    reader = QImageReader(source)
    dimensions = reader.size()
    if dimensions.isEmpty() or dimensions.width() * dimensions.height() > MAX_PIXELS:
        return None
    reader.setScaledSize(dimensions.scaled(size * ratio, Qt.AspectRatioMode.KeepAspectRatio))
    image = reader.read()
    if image.isNull():
        return None
    pixmap = QPixmap.fromImage(image)
    pixmap.setDevicePixelRatio(ratio)
    return pixmap


class ThumbnailLoader(QNetworkAccessManager):
    def __init__(self, label):
        super().__init__(label)
        self.label = label
        self.cache = OrderedDict()
        self.reply = None
        self.url = ""
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(120)
        self.timer.timeout.connect(self.fetch)
        self.finished.connect(self.complete)
        self.setAutoDeleteReplies(True)

    def cancel(self):
        self.timer.stop()
        self.url = ""
        reply, self.reply = self.reply, None
        if reply is not None:
            reply.abort()

    def select(self, url):
        if url == self.url and (self.timer.isActive() or self.reply is not None):
            return
        self.cancel()
        if url in self.cache:
            self.cache.move_to_end(url)
            self.label.setPixmap(self.cache[url])
        elif url:
            target = QUrl(url)
            if target.isValid() and target.scheme() in {"http", "https"} and target.host() and not target.userInfo():
                self.url = url
                self.timer.start()

    def fetch(self):
        request = QNetworkRequest(QUrl(self.url))
        request.setTransferTimeout(15000)
        self.reply = self.get(request)
        self.reply.setReadBufferSize(MAX_BYTES + 1)
        self.reply.readyRead.connect(self.check_size)

    @Slot()
    def check_size(self):
        if self.reply is not None and self.reply.bytesAvailable() > MAX_BYTES:
            self.cancel()

    @Slot(QNetworkReply)
    def complete(self, reply):
        if reply is not self.reply:
            return
        self.reply = None
        if reply.error() != QNetworkReply.NetworkError.NoError:
            return
        ratio = min(2.0, self.label.devicePixelRatioF())
        pixmap = decode(reply.readAll(), self.label.size(), ratio)
        if pixmap is None:
            return
        self.label.setPixmap(pixmap)
        self.cache[self.url] = pixmap
        if len(self.cache) > CACHE_SIZE:
            self.cache.popitem(last=False)
