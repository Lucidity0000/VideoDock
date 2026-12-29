"""Playlist preview backed directly by the incoming records and a visual order."""

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSignalBlocker, Qt

from .i18n import texts, tr
from .models import canonical_url
from .preview import DownloadIndex, matches_preview
from .widgets import duration_text

Role = Qt.ItemDataRole


class PreviewRows(QAbstractTableModel):
    """The input index identifies a video even after a sort, drag or detail update."""

    def __init__(self, items, store):
        super().__init__()
        self.items, self.store = items, store
        self.headings = texts(["✓", "#", "Title", "Duration", "Playlist", "Existing download"])
        self.order = []
        self.positions = []
        self.keys = []
        self.states = []
        self.checked = bytearray()
        self.checked_count = 0
        self.downloads = None
        self.hidden = 0
        self.hidden_checked = 0
        self.filtered = False

    def rowCount(self, parent=None):
        return 0 if parent and parent.isValid() else len(self.order)

    def columnCount(self, parent=None):
        return 0 if parent and parent.isValid() else len(self.headings)

    def headerData(self, section, orientation, role=Role.DisplayRole):
        if role == Role.DisplayRole:
            return self.headings[section] if orientation == Qt.Orientation.Horizontal else section + 1

    def flags(self, index):
        if not index.isValid():
            return Qt.ItemFlag.ItemIsDropEnabled
        if index.column() == 0:
            return Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable
        return super().flags(index) | Qt.ItemFlag.ItemIsDragEnabled | Qt.ItemFlag.ItemIsDropEnabled

    def _value(self, key, column):
        item = self.items[key]
        if column == 1:
            return item.get("index") or key + 1
        if column == 2:
            return item["title"]
        if column == 3:
            return duration_text(item.get("duration"))
        if column == 4:
            return item.get("playlist", "")
        if column == 5:
            return tr(self.states[key])

    def data(self, index, role=Role.DisplayRole):
        if not index.isValid():
            return None
        key, column = self.order[index.row()], index.column()
        if column == 0:
            if role == Role.UserRole:
                return key
            if role == Role.CheckStateRole:
                return Qt.CheckState.Checked if self.checked[key] else Qt.CheckState.Unchecked
        elif role == Role.DisplayRole:
            return self._value(key, column)
        elif role == Role.ToolTipRole:
            if column == 5:
                return tr("Matches video identity across saved jobs. Queue duplicate checks also compare settings and destination.")
            return str(self._value(key, column))
        elif column == 3 and role == Role.UserRole + 1:
            return self._duration(key)

    def setData(self, index, value, role=Role.EditRole):
        if not index.isValid() or index.column() != 0 or role != Role.CheckStateRole:
            return False
        key = self.order[index.row()]
        checked = value in (Qt.CheckState.Checked, Qt.CheckState.Checked.value)
        if checked != self.checked[key]:
            self.checked[key] = checked
            self.checked_count += 1 if checked else -1
            if self.hidden and self.parent().isRowHidden(index.row()):
                self.hidden_checked += 1 if checked else -1
            self.dataChanged.emit(index, index, [Role.CheckStateRole])
        return True

    def _duration(self, key):
        duration = self.items[key].get("duration")
        return duration if duration is not None else -1

    def sort(self, column, order=Qt.SortOrder.AscendingOrder):
        if column <= 0 or not self.order:
            return

        def sort_key(key):
            if column == 3:
                return self._duration(key)
            value = self._value(key, column)
            return value if column == 1 else str(value or "").casefold()

        self._set_order(sorted(self.order, key=sort_key, reverse=order == Qt.SortOrder.DescendingOrder))

    def _resort(self):
        header = self.parent().horizontalHeader()
        self.sort(header.sortIndicatorSection(), header.sortIndicatorOrder())

    def reorder_rows(self, indices):
        self._set_order([self.order[row] for row in indices])

    def _set_order(self, order):
        if order == self.order:
            return
        # Qt owns the selection/current indexes. Map those few persistent
        # indexes to their new rows instead of rebuilding the entire table.
        self.layoutAboutToBeChanged.emit()
        previous = self.persistentIndexList()
        for row, key in enumerate(order):
            self.positions[key] = row
        mapped = [self.index(self.positions[self.order[i.row()]], i.column()) for i in previous]
        self.order = order
        self.changePersistentIndexList(previous, mapped)
        self.layoutChanged.emit()

    def reset(self):
        self.beginResetModel()
        self.order.clear()
        self.positions.clear()
        self.keys.clear()
        self.states.clear()
        self.checked.clear()
        self.checked_count = 0
        self.items.clear()
        self.downloads = None
        self.hidden = 0
        self.hidden_checked = 0
        self.filtered = False
        self.endResetModel()

    def visual_row(self, index):
        return self.positions[index] if 0 <= index < len(self.positions) else -1

    def selected_indices(self):
        # Include checked entries temporarily hidden by filters.
        return [key for key in self.order if self.checked[key]]

    def visible_indices(self):
        table = self.parent()
        return [key for row, key in enumerate(self.order) if not table.isRowHidden(row)]

    def append(self, entries, keys, manual):
        if not entries:
            return
        if self.downloads is None:
            self.downloads = DownloadIndex(self.store.preview_sources())
        states = [self.downloads.state(key) for key in keys]
        first = len(self.items)
        table = self.parent()
        with QSignalBlocker(table):
            self.beginInsertRows(QModelIndex(), first, first + len(entries) - 1)
            self.items.extend(entries)
            self.keys.extend(keys)
            self.states.extend(states)
            self.order.extend(range(first, len(self.items)))
            self.positions.extend(self.order[first:])
            self.checked.extend(b"\x01" * len(entries))
            self.checked_count += len(entries)
            self.endInsertRows()
            if not manual:
                if table.isSortingEnabled():
                    self._resort()
                else:
                    table.setSortingEnabled(True)

    def replace(self, index, item):
        key = canonical_url(item["url"])
        self.items[index] = item
        self.keys[index] = key
        self.states[index] = self.downloads.state(key)
        row = self.visual_row(index)
        self.dataChanged.emit(self.index(row, 2), self.index(row, 5))
        if self.parent().isSortingEnabled():
            self._resort()

    def refresh_states(self, jobs=None):
        if not self.items:
            self.downloads = None
            return False
        self.downloads = DownloadIndex(self.store.preview_sources() if jobs is None else jobs)
        states = [self.downloads.state(key) for key in self.keys]
        if states == self.states:
            return False
        self.states = states
        self.dataChanged.emit(self.index(0, 5), self.index(len(states) - 1, 5), [Role.DisplayRole])
        table = self.parent()
        if table.isSortingEnabled() and table.horizontalHeader().sortIndicatorSection() == 5:
            self._resort()
        return True

    def filter(self, query):
        active = any(query.values())
        if not active and not self.filtered:
            return
        self.filtered = active
        self.hidden = 0
        self.hidden_checked = 0
        table = self.parent()
        words = query.get("text", "").casefold().split()
        with QSignalBlocker(table):
            for row, key in enumerate(self.order):
                hidden = active and not matches_preview(
                    self.items[key], query, self.states[key], self.checked[key], words
                )
                if hidden != table.isRowHidden(row):
                    table.setRowHidden(row, hidden)
                if hidden:
                    self.hidden += 1
                    self.hidden_checked += self.checked[key]
            if self.hidden:
                table.clear_hidden_selection()

    def select(self, indices):
        mask = bytearray(len(self.items))
        for key in indices:
            mask[key] = 1
        self._set_checks(mask, len(indices))

    def select_all(self, checked):
        count = len(self.items) if checked else 0
        if count != self.checked_count:
            self._set_checks(bytearray([checked]) * len(self.items), count)

    def _set_checks(self, mask, count):
        if mask == self.checked:
            return
        self.checked = mask
        self.checked_count = count
        with QSignalBlocker(self.parent()):
            self.dataChanged.emit(self.index(0, 0), self.index(len(self.items) - 1, 0), [Role.CheckStateRole])
