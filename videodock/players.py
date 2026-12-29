"""Launch an explicitly selected local player without a shell or command templates."""

from pathlib import Path

from PySide6.QtCore import QProcess, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QComboBox, QFileDialog, QHBoxLayout, QPushButton, QWidget

from .i18n import tr
from .icons import LILAC, decorate


def playback_path(job, captioned=False):
    if not job or not job.get("settings"):
        raise ValueError("Select a saved media entry first.")
    if captioned:
        if job["settings"].get("caption_mode") not in {"embed", "burn"} or job.get("caption_status") not in {"complete", "completed", "partial"}:
            raise ValueError("This entry has no embedded or burned captioned video. Use Correct / re-export captions to create one.")
        paths = [job.get("output")]
    else:
        paths = [job.get("media_path"), job.get("output")]
    for value in paths:
        if value and Path(value).is_file():
            return str(Path(value).resolve())
    raise ValueError("The saved media file is missing. Open its folder to check its location.")


def open_media(path, player=""):
    if player:
        if not Path(player).is_file():
            raise ValueError("The selected player is missing. Choose another executable.")
        started, _ = QProcess.startDetached(player, [path])
        if not started:
            raise ValueError("The selected video player could not start.")
    elif not QDesktopServices.openUrl(QUrl.fromLocalFile(path)):
        raise ValueError("The system default media application could not open the file.")


class PlayerControls(QWidget):
    def __init__(self, store, selected, notice, parent=None):
        super().__init__(parent)
        self.store, self.selected, self.notice = store, selected, notice
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        self.player = QComboBox()
        self.player.setAccessibleName(tr("Video player"))
        self.player.setMinimumContentsLength(14)
        self.player.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        row.addWidget(self.player, 1)
        add = QPushButton(tr("Choose player…"))
        add.clicked.connect(self.choose_player)
        row.addWidget(add)
        remove = QPushButton(tr("Forget player"))
        remove.clicked.connect(self.forget_player)
        row.addWidget(remove)
        self.original = decorate(QPushButton(tr("Play media")), "play", LILAC)
        self.original.setObjectName("secondary")
        self.original.setToolTip(tr("Play downloaded media"))
        self.captioned = decorate(QPushButton(tr("Play captioned video")), "captions")
        self.original.clicked.connect(lambda: self.play(False))
        self.captioned.clicked.connect(lambda: self.play(True))
        row.addWidget(self.original)
        row.addWidget(self.captioned)
        self.player.currentIndexChanged.connect(self.remember)
        self.refresh()

    def refresh(self):
        selected = self.store.preference("video_player", "")
        self.player.blockSignals(True)
        self.player.clear()
        self.player.addItem(tr("System default"), "")
        for path in self.store.preference("video_players", []):
            self.player.addItem(tr(Path(path).stem), path)
            self.player.setItemData(self.player.count() - 1, path, 3)
        self.player.setCurrentIndex(max(0, self.player.findData(selected)))
        self.player.blockSignals(False)

    def showEvent(self, event):
        self.refresh()
        super().showEvent(event)

    def remember(self):
        self.store.set_preference("video_player", self.player.currentData() or "")

    def choose_player(self):
        path, _ = QFileDialog.getOpenFileName(self, tr("Choose a video player executable"), "", "Applications (*.exe);;All files (*)")
        if path:
            players = list(dict.fromkeys([*self.store.preference("video_players", []), path]))
            self.store.set_preference("video_players", players)
            self.store.set_preference("video_player", path)
            self.refresh()

    def forget_player(self):
        path = self.player.currentData()
        self.store.set_preference("video_players", [p for p in self.store.preference("video_players", []) if p != path])
        self.store.set_preference("video_player", "")
        self.refresh()

    def play(self, captioned):
        try:
            open_media(playback_path(self.selected(), captioned), self.player.currentData() or "")
        except (ValueError, OSError) as exc:
            self.notice(str(exc))
