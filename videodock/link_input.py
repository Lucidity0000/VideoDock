"""Local link entry. Pasting and dropping only edit the list, never start a worker."""

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QApplication, QPlainTextEdit, QWidget

from .i18n import tr
from .models import parse_urls


def accepts_links(mime):
    if mime.hasUrls():
        return all(url.scheme().lower() in {"http", "https"} or
                   (url.isLocalFile() and not url.host() and url.toLocalFile().lower().endswith(".txt"))
                   for url in mime.urls())
    return mime.hasText() and mime.text().strip().lower().startswith(("http://", "https://"))


def dropped_text(mime):
    if not accepts_links(mime):
        raise ValueError(tr("Drop video links or a UTF-8 .txt file."))
    if not mime.hasUrls():
        return mime.text().strip()
    parts = []
    for url in mime.urls():
        if url.isLocalFile():
            parts.append(Path(url.toLocalFile()).read_text(encoding="utf-8-sig").strip())
        else:
            parts.append(bytes(url.toEncoded()).decode("ascii"))
    return "\n".join(parts)


class DownloadSurface(QWidget):
    def __init__(self):
        super().__init__()
        self.setAcceptDrops(True)

    def dragEnterEvent(self, event):
        if accepts_links(event.mimeData()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event):
        self.window().urls.receive_drop(event)


class LinkInput(QPlainTextEdit):
    message = Signal(str)

    def __init__(self):
        super().__init__()
        self.setObjectName("links")
        self.setPlaceholderText(tr("Paste video or playlist links, one per line…"))
        self.setAccessibleName(tr("Video and playlist links"))
        self.setToolTip(tr("Drop video links or a UTF-8 .txt file.") + "   Ctrl+L")
        self.setTabChangesFocus(True)
        self.setMinimumHeight(42)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

    def append_links(self, text):
        try:
            parse_urls(text)
        except ValueError as exc:
            self.message.emit(tr(str(exc)))
            return False
        if not self.document().isEmpty() and self.document().lastBlock().text().strip():
            text = "\n" + text
        self.moveCursor(QTextCursor.MoveOperation.End)
        self.insertPlainText(text)
        self.setFocus()
        return True

    def paste_links(self):
        self.append_links(QApplication.clipboard().text().strip())

    def receive_drop(self, event):
        try:
            accepted = self.append_links(dropped_text(event.mimeData()))
        except (OSError, UnicodeError, ValueError) as exc:
            self.message.emit(tr("Cannot read the link file: {0}", exc))
            accepted = False
        if accepted:
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
        else:
            event.ignore()

    def dropEvent(self, event):
        self.receive_drop(event)
