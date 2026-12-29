"""Read-only table models for the desktop's history, library and transfers."""

from operator import itemgetter

from PySide6.QtCore import QAbstractTableModel, QCollator, Qt
from PySide6.QtGui import QBrush

from .i18n import texts, tr
from .theme import status_color

Role = Qt.ItemDataRole


class RecordModel(QAbstractTableModel):
    """Keep references in display order, formatting only the requested cells."""

    sort_fields = {}

    def __init__(self, identity, headings):
        super().__init__()
        self.identity = identity
        self.headings = texts(headings)
        self.records = []

    def rowCount(self, parent=None):
        return 0 if parent and parent.isValid() else len(self.records)

    def columnCount(self, parent=None):
        return 0 if parent and parent.isValid() else len(self.headings)

    def headerData(self, section, orientation, role=Role.DisplayRole):
        if role == Role.DisplayRole:
            return self.headings[section] if orientation == Qt.Orientation.Horizontal else section + 1

    def flags(self, index):
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        return super().flags(index) | Qt.ItemFlag.ItemIsDragEnabled | Qt.ItemFlag.ItemIsDropEnabled

    def data(self, index, role=Role.DisplayRole):
        if not index.isValid() or index.row() >= len(self.records):
            return None
        record = self.records[index.row()]
        if role == Role.UserRole:
            return record[self.identity]
        if role == Role.DisplayRole:
            return self.value(record, index.column())
        if role == Role.ToolTipRole:
            return self.tooltip(record, index.column())
        if role == Role.ForegroundRole:
            return self.foreground(record, index.column())

    def tooltip(self, record, column):
        return tr(str(self.value(record, column)))

    def foreground(self, record, column):
        return None

    def _sorted(self, records, column, order):
        if not records or not 0 <= column < len(self.headings):
            return records
        reverse = order == Qt.SortOrder.DescendingOrder
        if column in self.sort_fields:
            return sorted(records, key=itemgetter(self.sort_fields[column]), reverse=reverse)
        collator = QCollator()

        def key(record):
            value = self.value(record, column)
            return collator.sortKey(value) if isinstance(value, str) else value

        return sorted(records, key=key, reverse=reverse)

    def replace(self, records):
        table = self.parent()
        if table.isSortingEnabled():
            header = table.horizontalHeader()
            records = self._sorted(records, header.sortIndicatorSection(), header.sortIndicatorOrder())
        rows = {}
        if table.currentIndex().isValid() or table.selectionModel().hasSelection():
            rows = {record[self.identity]: i for i, record in enumerate(records)}
        with table.refresh_rows(rows):
            self.beginResetModel()
            self.records = records
            self.endResetModel()

    def sort(self, column, order=Qt.SortOrder.AscendingOrder):
        self._reorder(self._sorted(self.records, column, order))

    def reorder_rows(self, indices):
        self._reorder([self.records[row] for row in indices])

    def _reorder(self, records):
        if self.records == records:
            return
        self.layoutAboutToBeChanged.emit()
        previous = self.persistentIndexList()
        if previous:
            rows = {record[self.identity]: i for i, record in enumerate(records)}
            mapped = [self.index(rows[self.records[i.row()][self.identity]], i.column()) for i in previous]
            self.changePersistentIndexList(previous, mapped)
        self.records = records
        self.layoutChanged.emit()


class HistoryModel(RecordModel):
    statuses = {3: "download_status", 4: "caption_status", 5: "translation_status", 6: "status"}
    # Keep sub-second precision from the store's UTC timestamps when sorting.
    sort_fields = {8: "updated"}

    def __init__(self):
        super().__init__("id", ["#", "Title", "Format", "Download", "Captions", "Translation",
                                "Result", "Output / error", "Updated"])

    def value(self, job, column):
        if column == 0:
            return job["sequence"]
        if column == 1:
            return job["title"]
        if column == 2:
            return job["settings"]["format"].upper()
        if column in self.statuses:
            status = job[self.statuses[column]]
            return tr(status.capitalize() if column == 6 else status.replace("_", " ").capitalize() or "—")
        if column == 7:
            return job["error"] or job["output"]
        return job["updated"][:19].replace("T", " ") + " UTC"

    def tooltip(self, job, column):
        if column == 1:
            return tr(f"{job['title']}\n{job['url']}\n{job['uploader']}\n{job['notes']}")
        if column == 7:
            return tr(f"{job['output']}\n{job['error']}")
        return super().tooltip(job, column)

    def foreground(self, job, column):
        if column in self.statuses:
            return QBrush(status_color(job[self.statuses[column]]))


class LibraryModel(RecordModel):
    fields = ("title", "collection", "uploader", "url", "notes")

    def __init__(self):
        super().__init__("record_key", ["Title", "Collection", "Uploader", "Link", "Notes"])

    def value(self, record, column):
        return str(record.get(self.fields[column], ""))


class UploadModel(RecordModel):
    def __init__(self):
        super().__init__("job_id", ["Title", "Status", "Progress", "Output / error"])

    def value(self, upload, column):
        if column == 0:
            return upload["title"] or upload["job_id"]
        if column == 1:
            return tr(upload["state"].capitalize())
        if column == 2:
            return f"{upload['progress']:.0f}%"
        return upload["error"] or " · ".join(
            file.get("webViewLink", file.get("name", "")) for file in upload["files"]
        )
