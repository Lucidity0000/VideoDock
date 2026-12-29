"""Batch playlist insertion, stable checkbox identities and local preview filtering."""

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import QTableWidgetItem

from .i18n import tr
from .models import canonical_url
from .preview import DownloadIndex, matches_preview
from .widgets import SortItem, duration_text


class PreviewRows:
    def __init__(self, table, items, store):
        self.table, self.items, self.store = table, items, store
        self.checks = []
        self.keys = []
        self.checked = set()
        self.downloads = None
        self.hidden = 0
        self.filtered = False

    def reset(self):
        self.checks.clear()
        self.keys.clear()
        self.checked.clear()
        self.items.clear()
        self.downloads = None
        self.hidden = 0
        self.filtered = False
        self.table.setRowCount(0)

    def visual_row(self, index):
        return self.checks[index].row() if 0 <= index < len(self.checks) else -1

    def selected_indices(self):
        # Read visual order, including checked entries temporarily hidden by filters.
        role = Qt.ItemDataRole.UserRole
        return [index for row in range(self.table.rowCount())
                if (index := self.table.item(row, 0).data(role)) in self.checked]

    def append(self, entries, manual):
        table = self.table
        if self.downloads is None:
            self.downloads = DownloadIndex(self.store.preview_sources())
        tooltip = tr("Matches video identity across saved jobs. Queue duplicate checks also compare settings and destination.")
        with QSignalBlocker(table):
            table.setSortingEnabled(False)
            table.setRowCount(len(self.items) + len(entries))
            for item in entries:
                index = len(self.items)
                self.items.append(item)
                key = canonical_url(item["url"])
                self.keys.append(key)
                check = QTableWidgetItem()
                check.setData(Qt.ItemDataRole.UserRole, index)
                check.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
                check.setCheckState(Qt.CheckState.Checked)
                self.checks.append(check)
                self.checked.add(index)
                table.setItem(index, 0, check)
                duration = item.get("duration")
                values = (item.get("index") or index + 1, item["title"], duration_text(duration),
                          item.get("playlist", ""), tr(self.downloads.state(key)))
                for col, text in enumerate(values, 1):
                    cell = SortItem()
                    cell.setData(Qt.ItemDataRole.DisplayRole, text)
                    if col == 3:
                        cell.setData(Qt.ItemDataRole.UserRole + 1, duration if duration is not None else -1)
                    cell.setToolTip(tooltip if col == 5 else str(text))
                    table.setItem(index, col, cell)
            table.setSortingEnabled(not manual)

    def refresh_states(self, jobs=None):
        if not self.items:
            self.downloads = None
            return False
        downloads = DownloadIndex(self.store.preview_sources() if jobs is None else jobs)
        changes = [(i, downloads.state(key)) for i, key in enumerate(self.keys)
                   if downloads.state(key) != self.downloads.state(key)]
        self.downloads = downloads
        if not changes:
            return False
        table = self.table
        sorting = table.isSortingEnabled() and table.horizontalHeader().sortIndicatorSection() == 5
        with QSignalBlocker(table):
            if sorting:
                table.setSortingEnabled(False)
            for index, state in changes:
                table.item(self.visual_row(index), 5).setText(tr(state))
            if sorting:
                table.setSortingEnabled(True)
        return True

    def filter(self, query):
        active = any(query.values())
        if not active and not self.filtered:
            return
        self.filtered = active
        self.hidden = 0
        with QSignalBlocker(self.table):
            for index, item in enumerate(self.items):
                row = self.visual_row(index)
                hidden = active and not matches_preview(
                    item, query, self.downloads.state(self.keys[index]), index in self.checked
                )
                if hidden != self.table.isRowHidden(row):
                    self.table.setRowHidden(row, hidden)
                self.hidden += hidden

    def check_changed(self, check):
        index = check.data(Qt.ItemDataRole.UserRole)
        if check.checkState() == Qt.CheckState.Checked:
            self.checked.add(index)
        else:
            self.checked.discard(index)

    def select(self, indices):
        with QSignalBlocker(self.table):
            for index in self.checked ^ indices:
                self.checks[index].setCheckState(
                    Qt.CheckState.Checked if index in indices else Qt.CheckState.Unchecked
                )
        self.checked = indices
