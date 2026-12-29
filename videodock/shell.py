"""Responsive native navigation and keyboard access for the desktop workspace."""

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from . import __version__
from .i18n import tr
from .icons import LILAC, MUTED, decorate, icon
from .theme import ASSETS

# The original tab indices are also used by saved workspace tools and the GUI smoke test.
NAVIGATION = (
    (0, "Downloads", "downloads"),
    (1, "Queue", "queue"),
    (4, "Library", "library"),
    (5, "History", "history"),
    (2, "Download settings", "sliders"),
    (3, "Models", "models"),
    (6, "Preferences", "settings"),
)

SHORTCUTS = (
    ("Ctrl+L", "Focus the link input"),
    ("Ctrl+O", "Import links from a text file"),
    ("Ctrl+Enter", "Preview links"),
    ("Ctrl+Shift+Enter", "Add selected to queue"),
    ("Ctrl+F", "Search the current page"),
    ("Ctrl+1 – 7", "Switch pages in sidebar order"),
    ("Ctrl+B", "Toggle the sidebar"),
    ("F1", "Keyboard shortcuts"),
)


def shortcut(parent, sequence, callback):
    key = QShortcut(QKeySequence(sequence), parent)
    key.setAutoRepeat(False)
    key.activated.connect(callback)
    return key


def show_shortcuts(window):
    dialog = QDialog(window)
    dialog.setWindowTitle(tr("Keyboard shortcuts"))
    grid = QGridLayout(dialog)
    grid.setContentsMargins(24, 20, 24, 20)
    grid.setHorizontalSpacing(40)
    grid.setVerticalSpacing(12)
    for row, (keys, description) in enumerate(SHORTCUTS):
        grid.addWidget(QLabel(tr(description)), row, 0)
        control = QLabel(keys)
        control.setObjectName("keycap")
        grid.addWidget(control, row, 1, Qt.AlignmentFlag.AlignRight)
    close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
    close.rejected.connect(dialog.reject)
    grid.addWidget(close, len(SHORTCUTS), 0, 1, 2)
    dialog.exec()
    dialog.deleteLater()


class Sidebar(QFrame):
    def __init__(self, window):
        super().__init__()
        self.setObjectName("sidebar")
        self.tabs = window.tabs
        self.store = window.store
        self.compact = self.store.preference("sidebar_compact", False)
        self.narrow = None
        self.expand_small = False
        self.group = QButtonGroup(self)
        self.column = QVBoxLayout(self)
        self.column.setContentsMargins(12, 16, 12, 14)
        self.column.setSpacing(5)
        self.brand = QWidget()
        brand = QHBoxLayout(self.brand)
        brand.setContentsMargins(0, 0, 0, 0)
        brand.setSpacing(9)
        mark = QIcon(f"{ASSETS}/mark.svg")
        window.setWindowIcon(mark)
        self.logo = QLabel()
        self.logo.setPixmap(mark.pixmap(QSize(34, 34), window.devicePixelRatioF()))
        self.logo.setToolTip(f"VideoDock {__version__}")
        brand.addWidget(self.logo)
        self.name = QLabel("VideoDock")
        self.name.setObjectName("brand")
        brand.addWidget(self.name)
        self.column.addWidget(self.brand, 0, Qt.AlignmentFlag.AlignHCenter)
        self.column.addSpacing(22)
        self.sections = []
        for position, (index, title, _) in enumerate(NAVIGATION, 1):
            if position in (1, 5):
                if position == 5:
                    self.column.addSpacing(20)
                section = QLabel(tr("Workspace" if position == 1 else "Tools").upper())
                section.setObjectName("navSection")
                self.sections.append(section)
                self.column.addWidget(section)
                self.column.addSpacing(2)
            if index == 6:
                self.column.addStretch()
                self.help = self.action("Keyboard shortcuts", "F1")
                self.help.clicked.connect(lambda: show_shortcuts(window))
                self.column.addWidget(self.help)
                shortcut(window, "F1", self.help.click)
            control = self.action(title, f"Ctrl+{position}")
            control.setCheckable(True)
            self.group.addButton(control, index)
            self.column.addWidget(control)
            shortcut(window, f"Ctrl+{position}", control.click)
        self.group.idClicked.connect(self.tabs.setCurrentIndex)
        self.tabs.currentChanged.connect(self.activate)
        self.activate(self.tabs.currentIndex())
        self.adapt(window.width())
        shortcut(window, "Ctrl+B", self.toggle)

    @staticmethod
    def action(title, key):
        control = QPushButton()
        control.setObjectName("navAction")
        control.setAccessibleName(tr(title))
        control.setToolTip(f"{tr(title)}   {key}")
        control.setFixedHeight(42)
        control.setCursor(Qt.CursorShape.PointingHandCursor)
        return control

    def toggle(self):
        width = self.window().width()
        if width < 1090:
            self.expand_small = self.narrow
        else:
            self.compact = not self.compact
            self.store.set_preference("sidebar_compact", self.compact)
        self.adapt(width)

    def adapt(self, width):
        narrow = not self.expand_small if width < 1090 else self.compact
        if narrow == self.narrow:
            return
        self.narrow = narrow
        self.setFixedWidth(70 if narrow else 203)
        self.name.setHidden(narrow)
        for section in self.sections:
            section.setVisible(not narrow)
        for index, title, _ in NAVIGATION:
            self._size_button(self.group.button(index), title)
        self._size_button(self.help, "Keyboard shortcuts")
        decorate(self.help, "keyboard", MUTED, 19)

    def _size_button(self, button, title):
        button.setText("" if self.narrow else "  " + tr(title))
        button.setProperty("compact", self.narrow)
        button.style().unpolish(button)
        button.style().polish(button)

    def activate(self, index):
        self.group.button(index).setChecked(True)
        for page, _, glyph in NAVIGATION:
            decorate(self.group.button(page), glyph, LILAC if page == index else MUTED, 19)


class WindowShell(QWidget):
    def __init__(self, window):
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        self.sidebar = Sidebar(window)
        row.addWidget(self.sidebar)
        body = QWidget()
        row.addWidget(body, 1)
        self.body_layout = layout = QVBoxLayout(body)
        self.short_window = False
        layout.setContentsMargins(22, 14, 22, 9)
        layout.setSpacing(10)
        header = QHBoxLayout()
        header.setSpacing(10)
        toggle = decorate(QPushButton(), "panel", MUTED, 18)
        toggle.setObjectName("iconButton")
        toggle.setFixedSize(30, 30)
        toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        toggle.setAccessibleName(tr("Toggle the sidebar"))
        toggle.setToolTip(tr("Toggle the sidebar") + "   Ctrl+B")
        toggle.clicked.connect(self.sidebar.toggle)
        header.addWidget(toggle)
        self.title = QLabel(window.tabs.tabText(0))
        self.title.setObjectName("pageTitle")
        header.addWidget(self.title, 1)
        activity = QLabel()
        activity.setPixmap(icon("pulse", LILAC, 18).pixmap(18))
        header.addWidget(activity)
        header.addWidget(window.summary)
        layout.addLayout(header)
        layout.addWidget(window.tabs, 1)
        status = QHBoxLayout()
        info = QLabel()
        info.setPixmap(icon("info", MUTED, 15).pixmap(15))
        status.addWidget(info)
        status.addWidget(window.notice, 1)
        layout.addLayout(status)
        self.monitors = QFrame()
        self.monitors.setObjectName("monitors")
        metrics = QHBoxLayout(self.monitors)
        metrics.setContentsMargins(0, 7, 0, 0)
        metrics.setSpacing(10)
        metrics.addWidget(window.resources, 1)
        metrics.addWidget(window.app_resources, 1)
        layout.addWidget(self.monitors)
        self.tabs = window.tabs
        self.tabs.currentChanged.connect(self.page_changed)

    def page_changed(self, index):
        self.title.setText(self.tabs.tabText(index))

    def resizeEvent(self, event):
        self.sidebar.adapt(event.size().width())
        short = event.size().height() < 680
        if short != self.short_window:
            self.short_window = short
            self.body_layout.setContentsMargins(*((16, 6, 16, 4) if short else (22, 14, 22, 9)))
            self.body_layout.setSpacing(6 if short else 10)
            # Keep the first result visible beside the filter controls at minimum height.
            window = self.window()
            window.preview_body.layout().setSpacing(5 if short else 9)
            window.preview_pane.set_compact(short)
            window.queue_pane.set_compact(short)
            if window.preview_pane.toggle.isChecked():
                window.resize_download_panes()
        super().resizeEvent(event)
