"""Small presentation helpers; the underlying table selection model stays intact."""


from contextlib import contextmanager
from weakref import WeakValueDictionary

from PySide6.QtCore import (
    QItemSelection,
    QItemSelectionModel,
    QMimeData,
    QPersistentModelIndex,
    QSignalBlocker,
    Qt,
    Signal,
)
from PySide6.QtGui import QBrush, QDrag, QIcon, QPainter
from PySide6.QtWidgets import QLabel, QTableView, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget

from .i18n import tr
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


class _TableFeatures:
    """Common empty-state, selection and drag behavior for both kinds of table."""

    def _init_table(self):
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
        self._filtered_empty = False

    def enable_queue_drag(self):
        self.queue_drag = True
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDragDropMode(QTableWidget.DragDropMode.InternalMove)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setDragDropOverwriteMode(False)

    @contextmanager
    def refresh_rows(self, rows):
        """Paint a refresh together and retain selection/current row by identity."""
        role = Qt.ItemDataRole.UserRole
        selected = {i.data(role) for i in self.selectionModel().selectedRows()}
        current_id = self.currentIndex().siblingAtColumn(0).data(role)
        scroll = self.verticalScrollBar().value()
        updates = self.updatesEnabled()
        self.setUpdatesEnabled(False)
        table_blocker = QSignalBlocker(self)
        selection_blocker = QSignalBlocker(self.selectionModel())
        try:
            yield
            if selected:
                self._select_rows(sorted(rows[key] for key in selected if key in rows))
            if current_id in rows:
                self.setCurrentCell(rows[current_id], 0, QItemSelectionModel.SelectionFlag.NoUpdate)
            self.verticalScrollBar().setValue(scroll)
        finally:
            selection_blocker.unblock()
            table_blocker.unblock()
            self.setUpdatesEnabled(updates)

    def _select_rows(self, positions):
        # Keep contiguous rows in one range, especially after Select All.
        selection = QItemSelection()
        model = self.model()
        last_column = model.columnCount() - 1
        for i, row in enumerate(positions):
            if not i or positions[i - 1] + 1 != row:
                start = row
            if i + 1 == len(positions) or positions[i + 1] != row + 1:
                selection.select(model.index(start, 0), model.index(row, last_column))
        self.selectionModel().select(selection, QItemSelectionModel.SelectionFlag.ClearAndSelect)

    def clear_hidden_selection(self):
        # Hiding a row does not clear Qt's current index or highlight. Work
        # from selection ranges to avoid allocating an index for every row.
        selection = self.selectionModel()
        if self.currentRow() >= 0 and self.isRowHidden(self.currentRow()):
            selection.clearCurrentIndex()
        if selection.hasSelection():
            spans = selection.selection()
            visible = [row for span in spans for row in range(span.top(), span.bottom() + 1)
                       if not self.isRowHidden(row)]
            if len(visible) != sum(span.height() for span in spans):
                self._select_rows(visible)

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
        selected = [index.data(Qt.ItemDataRole.UserRole)
                    for index in sorted(self.selectionModel().selectedRows(), key=lambda index: index.row())
                    if not self.isRowHidden(index.row())]
        row = (self.indexAt(event.position().toPoint()).row()
               if self.viewport().rect().contains(event.position().toPoint()) else -1)
        if row >= 0 and event.position().y() > self.visualRect(self.model().index(row, 0)).center().y():
            row += 1
        before = self.model().index(row, 0).data(Qt.ItemDataRole.UserRole)
        self.reorder_requested.emit(selected, before)
        event.acceptProposedAction()

    def set_empty_message(self, title, detail, glyph=""):
        self._empty_message = title, detail
        self._filtered_empty = False
        if glyph == "preview":
            self.art_height = 74
            self.empty_art.setPixmap(QIcon(f"{ASSETS}/preview.svg").pixmap(176, self.art_height))
        elif glyph:
            self.art_height = 31
            self.empty_art.setPixmap(icon(glyph, "#8784b5", self.art_height).pixmap(self.art_height))
        self.empty_title.setText(title)
        self.empty_detail.setText(detail)
        self.update_empty_state()

    def set_filtered_empty(self, title=""):
        """Distinguish no matches from an empty collection, even with hidden rows."""
        if self._filtered_empty == bool(title):
            return
        self._filtered_empty = bool(title)
        heading, detail = self._empty_message
        self.empty_title.setText(title or heading)
        self.empty_detail.setText(tr("Try another search or reset the filters.") if title else detail)
        self.update_empty_state()

    def update_empty_state(self, *_):
        empty = self._filtered_empty or (self.rowCount() == 0 and bool(self.empty_title.text()))
        if self.art_height and self.horizontalHeader().isHidden() != empty:
            self.horizontalHeader().setVisible(not empty)
        self.empty_state.setVisible(empty)
        if empty:
            self.empty_state.setGeometry(self.viewport().rect())
            self.empty_art.setVisible(not self._filtered_empty and bool(self.art_height)
                                      and self.viewport().height() >= self.art_height + 57)
            self.empty_detail.setVisible(self.viewport().height() >= 54)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.update_empty_state()


class EmptyStateTable(_TableFeatures, QTableWidget):
    reorder_requested = Signal(list, object)

    def __init__(self, rows, columns, parent=None):
        super().__init__(rows, columns, parent)
        self._init_table()


class _Cell(QPersistentModelIndex):
    """Handle for callers using the item API. Qt paints directly from the model."""

    def text(self):
        value = self.data()
        return "" if value is None else str(value)

    def toolTip(self):
        return self.data(Qt.ItemDataRole.ToolTipRole) or ""

    def foreground(self):
        return QBrush(self.data(Qt.ItemDataRole.ForegroundRole) or QBrush())

    def checkState(self):
        return self.data(Qt.ItemDataRole.CheckStateRole)

    def setCheckState(self, state):
        if self.isValid():
            self.model().setData(self, state, Qt.ItemDataRole.CheckStateRole)


class RecordTable(_TableFeatures, QTableView):
    """Display large collections without storing a Qt item for every cell."""

    reorder_requested = Signal(list, object)
    itemSelectionChanged = Signal()
    itemDoubleClicked = Signal(object)
    itemChanged = Signal(object)

    def __init__(self, model, parent=None):
        super().__init__(parent)
        model.setParent(self)
        self.setModel(model)
        self._init_table()
        self._cells = WeakValueDictionary()
        self.selectionModel().selectionChanged.connect(self.itemSelectionChanged)
        self.doubleClicked.connect(self._double_clicked)
        model.dataChanged.connect(self._check_changed)

    def _double_clicked(self, index):
        self.itemDoubleClicked.emit(self.item(index.row(), index.column()))

    def _check_changed(self, first, last, roles):
        if first == last and Qt.ItemDataRole.CheckStateRole in roles and not self.signalsBlocked():
            self.itemChanged.emit(self.item(first.row(), first.column()))

    def startDrag(self, supported_actions):
        # The drop handler reads selected IDs directly. Never serialize whole rows.
        if self.queue_drag and self.selectionModel().hasSelection():
            drag = QDrag(self)
            mime = QMimeData()
            mime.setData("application/x-videodock-rows", b"")
            drag.setMimeData(mime)
            drag.exec(Qt.DropAction.MoveAction)

    def rowCount(self):
        return self.model().rowCount()

    def columnCount(self):
        return self.model().columnCount()

    def currentRow(self):
        return self.currentIndex().row()

    def setCurrentCell(self, row, column, flags=None):
        index = self.model().index(row, column)
        if flags is None:
            self.setCurrentIndex(index)
        else:
            self.selectionModel().setCurrentIndex(index, flags)

    def item(self, row, column):
        index = self.model().index(row, column)
        if not index.isValid():
            return None
        cell = self._cells.get((row, column))
        if cell is None or cell != index:
            cell = self._cells[row, column] = _Cell(index)
        return cell

    def selectedItems(self):
        return [self.item(i.row(), i.column()) for i in self.selectedIndexes()]

    def visualItemRect(self, item):
        return self.visualRect(item)

    def horizontalHeaderItem(self, column):
        return QTableWidgetItem(self.model().headerData(column, Qt.Orientation.Horizontal))

    def sortItems(self, column, order=Qt.SortOrder.AscendingOrder):
        self.sortByColumn(column, order)
