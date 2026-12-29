"""The same incremental queue presentation for Downloads and the full Queue page."""

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter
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
from .widgets import EmptyStateTable, duration_text

STAGES = (("download", "Downloading"), ("caption", "Captioning"), ("translation", "Translating"))
HEADINGS = ["#", "Title", "Format", "Status", "Progress", "Speed", "ETA", "Settings"]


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


def progress_values(job):
    download = job["stage"] == "download"
    speed = f"{job['speed'] / 1024**2:.1f} MB/s" if download and job.get("speed") else "—"
    return (min(100, max(0, int(job["progress"]))), speed, duration_text(job.get("eta")) if download else "—")


class QueueTable(EmptyStateTable):
    def __init__(self, window, stage):
        super().__init__(0, len(HEADINGS))
        self.stage = stage
        self.rows_by_id = {}
        self.setHorizontalHeaderLabels(texts(HEADINGS))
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
        if column == 4 and self.item(row, column) is not None and not super().cellWidget(row, column):
            self.openPersistentEditor(self.item(row, column))
        return super().cellWidget(row, column)

    def update_progress(self, job):
        row = self.rows_by_id.get(job["id"])
        if row is None:
            return
        for column, value in enumerate(progress_values(job), 4):
            cell = self.item(row, column)
            if cell.data(Qt.ItemDataRole.DisplayRole) != value:
                cell.setData(Qt.ItemDataRole.DisplayRole, value)
        if job["caption_preview"]:
            detail = job_tooltip(job)
            for column in range(7):
                self.item(row, column).setToolTip(detail)

    def populate(self, records, query, changed, indicators, shared):
        visible = [job for job in records if matches_record(job, query)]
        rows = {job["id"]: row for row, job in enumerate(visible)}
        if self.rows_by_id == rows and changed.isdisjoint(rows):
            return len(rows)
        with self.refresh_rows():
            self.setRowCount(len(rows))
            for row, job in enumerate(visible):
                key = job["id"]
                if self.rows_by_id.get(key) == row and key not in changed:
                    continue
                status = job[self.stage + "_status"] or job["status"]
                state = "Pausing" if job["held"] and job["status"] == "cancelling" else status
                profile = id(job["settings"])
                if profile not in indicators:
                    indicators[profile] = settings_indicator(job["settings"], shared)
                settings_text, settings_detail = indicators[profile]
                values = (str(job["sequence"]), job["title"], job["settings"]["format"].upper(),
                          tr(state.replace("_", " ").capitalize()), *progress_values(job), tr(settings_text))
                tooltip = job_tooltip(job)
                for col, value in enumerate(values):
                    self.update_cell(row, col, value, key, tr(settings_detail) if col == 7 else tooltip,
                                     foreground=status_color(status) if col == 3 else None)
        self.rows_by_id = rows
        return len(rows)
