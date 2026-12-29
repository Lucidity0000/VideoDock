"""Small presentation helpers; the underlying table selection model stays intact."""


from contextlib import contextmanager

from PySide6.QtCore import QItemSelectionModel, QSignalBlocker, Qt, Signal
from PySide6.QtGui import QIcon, QPainter
from PySide6.QtWidgets import QLabel, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget

from .icons import icon
from .theme import ASSETS


def run_dialog(dialog):
    """Release a one-shot dialog and its signal connections after the modal loop."""
    try:
        return dialog.exec()
    finally:
        dialog.deleteLater()


def duration_text(value) -> str:
    if value is None:
        return "—"
    seconds = int(value)
    if seconds >= 3600:
        return f"{seconds // 3600}:{seconds // 60 % 60:02d}:{seconds % 60:02d}"
    return f"{seconds // 60}:{seconds % 60:02d}"


class ElidedLabel(QLabel):
    """Keep the full plain text accessible while fitting each line in a toolbar."""

    def __init__(self, name="muted"):
        super().__init__()
        self.setObjectName(name)
        self.setTextFormat(Qt.TextFormat.PlainText)

    def paintEvent(self, event):
        area = self.contentsRect()
        font = self.fontMetrics()
        lines = self.text().splitlines()
        if not lines:
            return
        text = "\n".join(font.elidedText(line, Qt.TextElideMode.ElideRight, area.width()) for line in lines)
        with QPainter(self) as painter:
            painter.setPen(self.palette().windowText().color())
            painter.drawText(area, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)


class SortItem(QTableWidgetItem):
    """Optional numeric sort key for formatted durations."""

    def __lt__(self, other):
        left, right = self.data(Qt.ItemDataRole.UserRole + 1), other.data(Qt.ItemDataRole.UserRole + 1)
        if isinstance(left, (int, float)) and isinstance(right, (int, float)):
            return left < right
        left, right = self.data(Qt.ItemDataRole.DisplayRole), other.data(Qt.ItemDataRole.DisplayRole)
        if isinstance(left, (int, float)) and isinstance(right, (int, float)):
            return left < right
        return str(left or "").casefold() < str(right or "").casefold()


class EmptyStateTable(QTableWidget):
    reorder_requested = Signal(list, object)

    def __init__(self, rows, columns, parent=None):
        super().__init__(rows, columns, parent)
        self.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.empty_state = QWidget(self.viewport())
        self.empty_state.setObjectName("emptyState")
        self.empty_state.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        layout = QVBoxLayout(self.empty_state)
        layout.setContentsMargins(12, 4, 12, 4)
        layout.setSpacing(4)
        layout.addStretch()
        self.empty_art = QLabel()
        self.empty_art.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_art.hide()
        self.art_height = 0
        layout.addWidget(self.empty_art)
        self.empty_title = QLabel()
        self.empty_detail = QLabel()
        for control, name in ((self.empty_title, "emptyTitle"), (self.empty_detail, "emptyDetail")):
            control.setObjectName(name)
            control.setTextFormat(Qt.TextFormat.PlainText)
            control.setAlignment(Qt.AlignmentFlag.AlignCenter)
            control.setWordWrap(True)
            layout.addWidget(control)
        layout.addStretch()
        self.model().rowsInserted.connect(self.update_empty_state)
        self.model().rowsRemoved.connect(self.update_empty_state)
        self.model().modelReset.connect(self.update_empty_state)
        self.empty_state.hide()
        self.queue_drag = False

    def enable_queue_drag(self):
        self.queue_drag = True
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDragDropMode(QTableWidget.DragDropMode.InternalMove)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setDragDropOverwriteMode(False)

    def update_cell(self, row, column, value, identity, tooltip, *, foreground=None):
        """Reuse cells and notify Qt only when displayed data actually changes."""
        item = self.item(row, column)
        created = item is None
        if created:
            item = QTableWidgetItem()
        for role, data in ((Qt.ItemDataRole.DisplayRole, value), (Qt.ItemDataRole.UserRole, identity),
                           (Qt.ItemDataRole.ToolTipRole, tooltip)):
            if item.data(role) != data:
                item.setData(role, data)
        if foreground is not None and item.foreground().color() != foreground:
            item.setForeground(foreground)
        if created:
            self.setItem(row, column, item)
        return item

    @contextmanager
    def refresh_rows(self):
        """Paint a refresh together and retain selection/current row by identity."""
        role = Qt.ItemDataRole.UserRole
        selected = {self.item(i.row(), 0).data(role) for i in self.selectionModel().selectedRows()}
        current = self.item(self.currentRow(), 0)
        current_id = current.data(role) if current else None
        scroll = self.verticalScrollBar().value()
        updates = self.updatesEnabled()
        self.setUpdatesEnabled(False)
        table_blocker = QSignalBlocker(self)
        selection_blocker = QSignalBlocker(self.selectionModel())
        try:
            yield
            rows = {self.item(row, 0).data(role): row for row in range(self.rowCount()) if self.item(row, 0)}
            actual = {self.item(i.row(), 0).data(role) for i in self.selectionModel().selectedRows()}
            if actual != selected & rows.keys():
                self.clearSelection()
                for identity in selected & rows.keys():
                    self.selectionModel().select(self.model().index(rows[identity], 0),
                        QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows)
            current = self.item(self.currentRow(), 0)
            if (current.data(role) if current else None) != current_id:
                self.setCurrentCell(rows.get(current_id, -1), 0, QItemSelectionModel.SelectionFlag.NoUpdate)
            self.verticalScrollBar().setValue(scroll)
        finally:
            selection_blocker.unblock()
            table_blocker.unblock()
            self.setUpdatesEnabled(updates)

    def dragEnterEvent(self, event):
        if self.queue_drag and event.source() is self:
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        self.dragEnterEvent(event)

    def dropEvent(self, event):
        if not self.queue_drag or event.source() is not self:
            event.ignore()
            return
        selected = [self.item(index.row(), 0).data(Qt.ItemDataRole.UserRole)
                    for index in sorted(self.selectionModel().selectedRows(), key=lambda index: index.row())]
        row = (self.indexAt(event.position().toPoint()).row()
               if self.viewport().rect().contains(event.position().toPoint()) else -1)
        if row >= 0 and event.position().y() > self.visualRect(self.model().index(row, 0)).center().y():
            row += 1
        before = self.item(row, 0).data(Qt.ItemDataRole.UserRole) if 0 <= row < self.rowCount() else None
        self.reorder_requested.emit(selected, before)
        event.acceptProposedAction()

    def set_empty_message(self, title, detail, glyph=""):
        if glyph == "preview":
            self.art_height = 74
            self.empty_art.setPixmap(QIcon(f"{ASSETS}/preview.svg").pixmap(176, self.art_height))
        elif glyph:
            self.art_height = 31
            self.empty_art.setPixmap(icon(glyph, "#8784b5", self.art_height).pixmap(self.art_height))
        self.empty_title.setText(title)
        self.empty_detail.setText(detail)
        self.update_empty_state()

    def update_empty_state(self, *_):
        empty = self.rowCount() == 0 and bool(self.empty_title.text())
        if self.art_height and self.horizontalHeader().isHidden() != empty:
            self.horizontalHeader().setVisible(not empty)
        self.empty_state.setVisible(empty)
        if empty:
            self.empty_state.setGeometry(self.viewport().rect())
            self.empty_art.setVisible(bool(self.art_height) and self.viewport().height() >= self.art_height + 57)
            self.empty_detail.setVisible(self.viewport().height() >= 54)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.update_empty_state()
