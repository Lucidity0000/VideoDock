"""The same incremental queue presentation for Downloads and the full Queue page."""

from weakref import proxy

from PySide6.QtCore import QAbstractTableModel, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QPainter
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHeaderView,
    QProgressBar,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
)

from .i18n import texts, tr
from .library import matches_record
from .queue_ui import differences, display
from .theme import status_color
from .widgets import RecordTable, duration_text

STAGES = (("download", "Downloading"), ("caption", "Captioning"), ("translation", "Translating"))
HEADINGS = ["#", "Title", "Format", "Status", "Progress", "Speed", "ETA", "Settings"]
Role = Qt.ItemDataRole


def settings_indicator(settings, shared):
    if shared is None:
        return "—", "Complete the shared settings to compare this job's saved values."
    changes = differences(settings, shared)
    if not changes:
        return "Shared", "Matches the current shared settings. Queued jobs keep their saved values."
    return "Custom", "Differences from current shared settings (shared → job):\n" + "\n".join(
        f"{key.replace('_', ' ')}: {display(baseline)} → {display(value)}" for key, baseline, value in changes)


class ProgressDelegate(QStyledItemDelegate):
    """Paint only on-screen bars. A native editor is available on explicit request."""

    def paint(self, painter, option, index):
        value = index.data()
        if value is None:
            return
        panel = QStyleOptionViewItem(option)
        self.initStyleOption(panel, index)
        panel.text = ""
        option.widget.style().drawControl(QStyle.ControlElement.CE_ItemViewItem, panel, painter, option.widget)
        rect = option.rect.adjusted(9, 0, -9, 0)
        painter.save()
        painter.setClipRect(option.rect)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        width = rect.width() - option.fontMetrics.horizontalAdvance("100%") - 10
        if width > 12:
            bar = QRectF(rect.left(), rect.center().y() - 2, width, 5)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#394059"))
            painter.drawRoundedRect(bar, 2.5, 2.5)
            if value:
                bar.setWidth(max(4.0, width * value / 100))
                painter.setBrush(QColor("#9d99ff" if value < 100 else "#60dcb0"))
                painter.drawRoundedRect(bar, 2.5, 2.5)
        painter.setPen(QColor("#e1e4f2"))
        painter.drawText(rect, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, f"{value}%")
        painter.restore()

    def createEditor(self, parent, option, index):
        return QProgressBar(parent)

    def setEditorData(self, editor, index):
        editor.setValue(index.data())


def job_tooltip(job):
    retry = f"Retry {job['retry_count']} at {job['retry_at']}\n" if job["retry_at"] else ""
    preview = job["caption_preview"]
    detail = f"Processed {duration_text(job['processed_duration'])}\n{preview}" if preview else job["destination"]
    return retry + (job["error"] or detail)


class QueueModel(QAbstractTableModel):
    """Keep the view's order only. Both queue views read the current job snapshot."""

    def __init__(self, window, stage):
        super().__init__()
        self.window = proxy(window)
        self.ids = []
        self.headings = texts(HEADINGS)
        self.status_key = stage + "_status"
        self.shared = None
        self._profile = None

    def rowCount(self, parent=None):
        return 0 if parent and parent.isValid() else len(self.ids)

    def columnCount(self, parent=None):
        return 0 if parent and parent.isValid() else len(self.headings)

    def headerData(self, section, orientation, role=Role.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Role.DisplayRole:
            return self.headings[section]
        return super().headerData(section, orientation, role)

    def flags(self, index):
        if not index.isValid():
            return Qt.ItemFlag.ItemIsDropEnabled
        return super().flags(index) | Qt.ItemFlag.ItemIsDragEnabled | Qt.ItemFlag.ItemIsDropEnabled

    def data(self, index, role=Role.DisplayRole):
        if role not in (Role.DisplayRole, Role.UserRole, Role.ToolTipRole, Role.ForegroundRole):
            return None
        if not index.isValid() or index.row() >= len(self.ids):
            return None
        key = self.ids[index.row()]
        if role == Role.UserRole:
            return key
        column = index.column()
        if role == Role.ForegroundRole and column != 3:
            return None
        # During a refresh an old view may still be asked about a now-removed job.
        job = self.window._queue_jobs.get(key)
        if job is None:
            return None
        if column == 7:
            # Adjacent jobs typically share a single immutable settings profile.
            # Keep at most one comparison, even with thousands of custom overrides.
            if self._profile is not job["settings"]:
                self._profile = job["settings"]
                self._indicator = texts(settings_indicator(self._profile, self.shared))
            return self._indicator[1 if role == Role.ToolTipRole else 0]
        if role == Role.ToolTipRole:
            return job_tooltip(job)
        if column == 0:
            return str(job["sequence"])
        if column == 1:
            return job["title"]
        if column == 2:
            return job["settings"]["format"].upper()
        if column == 3:
            status = job[self.status_key] or job["status"]
            if role == Role.ForegroundRole:
                return QBrush(status_color(status))
            state = "Pausing" if job["held"] and job["status"] == "cancelling" else status
            return tr(state.replace("_", " ").capitalize())
        if column == 4:
            return min(100, max(0, int(job["progress"])))
        if job["stage"] != "download":
            return "—"
        if column == 5:
            return f"{job['speed'] / 1024**2:.1f} MB/s" if job.get("speed") else "—"
        return duration_text(job.get("eta"))

    def reset_order(self, ids):
        self.beginResetModel()
        self.ids = ids
        self.endResetModel()

    def set_shared(self, shared):
        self.shared = shared
        self._profile = None


class QueueTable(RecordTable):
    def __init__(self, window, stage):
        super().__init__(QueueModel(window, stage))
        self.stage = stage
        self.rows_by_id = {}
        self.setAccessibleName(tr('Persistent {0} queue', stage))
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setShowGrid(False)
        self.setWordWrap(False)
        self.verticalHeader().hide()
        self.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        self.setColumnWidth(4, 160)
        self.setItemDelegateForColumn(4, ProgressDelegate(self))
        self.enable_queue_drag()
        self.reorder_requested.connect(lambda ids, before: window.reorder_jobs(ids, before, stage))
        self.itemSelectionChanged.connect(window.job_selected)
        self.itemDoubleClicked.connect(window.show_job_details)

    def cellWidget(self, row, column):
        # Preserve the original table's native progress control API without allocating
        # a QWidget for each row (including rows on inactive stages).
        index = self.model().index(row, column)
        if column == 4 and index.isValid() and not self.isPersistentEditorOpen(index):
            self.openPersistentEditor(index)
        return self.indexWidget(index)

    def update_progress(self, job):
        row = self.rows_by_id.get(job["id"])
        if row is None:
            return
        model = self.model()
        model.dataChanged.emit(model.index(row, 0 if job["caption_preview"] else 4), model.index(row, 6))

    def populate(self, records, query, changed, shared):
        model = self.model()
        visible = [job["id"] for job in records if matches_record(job, query)]
        model.set_shared(shared)
        if visible != model.ids:
            self.rows_by_id = {key: row for row, key in enumerate(visible)}
            with self.refresh_rows(self.rows_by_id):
                model.reset_order(visible)
        elif not changed.isdisjoint(self.rows_by_id):
            rows = [self.rows_by_id[key] for key in changed if key in self.rows_by_id]
            model.dataChanged.emit(model.index(min(rows), 0), model.index(max(rows), len(HEADINGS) - 1))
        return len(visible)
