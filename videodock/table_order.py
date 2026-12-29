"""Stable display ordering; queue/list scheduling uses explicit store operations."""

import json


def move_ids(order, selected, before=None):
    selected = set(selected)
    if not selected or not selected <= set(order) or before is not None and before not in order:
        raise ValueError("Select entries in this panel before reordering.")
    if before in selected:
        return list(order)
    moving = [key for key in order if key in selected]
    remaining = [key for key in order if key not in selected]
    index = remaining.index(before) if before is not None else len(remaining)
    return remaining[:index] + moving + remaining[index:]


class RowOrder:
    def __init__(self, table, store, key):
        from PySide6.QtCore import Qt
        self.table, self.store, self.key, self.Qt = table, store, key, Qt
        self.known = []
        self.applying = False
        table.enable_queue_drag()
        table.reorder_requested.connect(self.reorder)
        table.horizontalHeader().sortIndicatorChanged.connect(self.sorted)
        table.row_order = self

    @staticmethod
    def encode(key):
        return json.dumps(key, sort_keys=True, ensure_ascii=True)

    @property
    def manual(self):
        return self.store.preference("manual_order_" + self.key, False)

    def ordered(self, records, identity):
        # Keep references to the original IDs. Encoding is needed only for a drag
        # or a saved manual order, never for ordinary filtering and sorting.
        self.known = [identity(record) for record in records]
        if not self.manual:
            return records
        order = self.store.preference("row_order_" + self.key, [])
        rank = {key: index for index, key in enumerate(order)}
        return sorted(records, key=lambda record: rank.get(self.encode(identity(record)), len(rank)))

    def reorder(self, identifiers, before):
        table = self.table
        model = table.model()
        current = [self.encode(model.index(row, 0).data(self.Qt.ItemDataRole.UserRole)) for row in range(table.rowCount())]
        previous = self.store.preference("row_order_" + self.key, []) if self.manual else []
        available = [self.encode(key) for key in self.known] if self.known else current
        available_keys, previous_keys = set(available), set(previous)
        full = [key for key in previous if key in available_keys] + [key for key in available if key not in previous_keys]
        if not self.manual:
            visible = set(current)
            iterator = iter(current)
            full = [next(iterator) if key in visible else key for key in full]
        result = move_ids(full, [self.encode(key) for key in identifiers], self.encode(before) if before is not None else None)
        self.store.set_preference("row_order_" + self.key, result)
        self.store.set_preference("manual_order_" + self.key, True)
        self.apply()

    def apply(self):
        from PySide6.QtCore import QItemSelectionModel
        if not self.manual or not self.table.rowCount():
            return
        table, role = self.table, self.Qt.ItemDataRole.UserRole
        model = table.model()
        current = [self.encode(model.index(row, 0).data(role)) for row in range(table.rowCount())]
        order = self.store.preference("row_order_" + self.key, [])
        ranks = {key: index for index, key in enumerate(order)}
        indices = sorted(range(len(current)), key=lambda row: ranks.get(current[row], len(ranks)))
        if indices == list(range(len(current))):
            table.setSortingEnabled(False)
            return
        if hasattr(table.model(), "reorder_rows"):
            table.setSortingEnabled(False)
            table.model().reorder_rows(indices)
            return
        selected = {current[index.row()] for index in table.selectionModel().selectedRows()}
        current_key = current[table.currentRow()] if table.currentRow() >= 0 else None
        blocked = table.blockSignals(True)
        self.applying = True
        table.setSortingEnabled(False)
        hidden = [table.isRowHidden(row) for row in range(table.rowCount())]
        contents = [[table.takeItem(row, col) for col in range(table.columnCount())] for row in range(table.rowCount())]
        table.clearSelection()
        for row, original in enumerate(indices):
            for col, item in enumerate(contents[original]):
                table.setItem(row, col, item)
            table.setRowHidden(row, hidden[original])
            if current[original] == current_key:
                table.setCurrentCell(row, 0, QItemSelectionModel.SelectionFlag.NoUpdate)
            if current[original] in selected:
                table.selectionModel().select(table.model().index(row, 0),
                    QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows)
        self.applying = False
        table.blockSignals(blocked)

    def sorted(self, *_):
        if self.applying:
            return
        self.store.set_preference("manual_order_" + self.key, False)
        if not self.table.isSortingEnabled():
            self.table.setSortingEnabled(True)

    def reset(self):
        self.store.set_preference("manual_order_" + self.key, False)
        self.store.set_preference("row_order_" + self.key, [])
        self.known = []
