from __future__ import annotations

from PySide6.QtCore import QDate, QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDateEdit,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .caption_models import catalog
from .i18n import texts, tr
from .icons import decorate, icon
from .layouts import TableLayout
from .library import library_records, matches_record, record_languages, record_models
from .table_order import RowOrder
from .widgets import EmptyStateTable


class SearchFilters(QWidget):
    changed = Signal()

    def __init__(self, parent=None, *, queue=False):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.toolbar = row = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Search titles, URLs, uploaders and notes…"))
        self.search.setAccessibleName(tr("Search titles, URLs, uploaders and notes"))
        self.search.setClearButtonEnabled(True)
        self.search.addAction(icon("search", size=16), QLineEdit.ActionPosition.LeadingPosition)
        row.addWidget(self.search, 1)
        expand = decorate(QPushButton(tr("Filters…")), "filter")
        expand.setCheckable(True)
        row.addWidget(expand)
        clear = QPushButton(tr("Reset"))
        clear.clicked.connect(self.reset)
        row.addWidget(clear)
        layout.addLayout(row)
        self.panel = QWidget()
        form = QFormLayout(self.panel)
        form.setContentsMargins(0, 0, 0, 0)
        self.stage, self.result = QComboBox(), QComboBox()
        for title, value in (("Overall result", "status"), ("Download result", "download_status"),
                              ("Caption result", "caption_status"), ("Translation result", "translation_status")):
            self.stage.addItem(tr(title), value)
        self.result.addItem(tr("Any recorded outcome"), "")
        if queue:
            self.result.insertItem(0, tr("Any status"), "any_status")
            self.result.setCurrentIndex(0)
        self.result.addItem(tr("No result yet"), "no_result")
        for value in ("complete", "partial", "failed", "cancelled", "skipped", "saved", "pending", "queued", "imported", "stale"):
            self.result.addItem(tr("Completed" if value == "complete" else value.capitalize()), value)
        if queue:
            from .models import ACTIVE, PENDING
            present = {self.result.itemData(i) for i in range(self.result.count())}
            for value in sorted((ACTIVE | PENDING | {"waiting_model", "paused"}) - present):
                self.result.addItem(tr(value.replace("_", " ").capitalize()), value)
            self.search.setPlaceholderText(tr("Search queued titles, URLs, uploaders, notes and errors…"))
        self.queue = queue
        self.stage.setToolTip(tr("Choose which saved result to filter. A stage with no outcome is hidden unless you select No result yet, Pending or Queued."))
        self.result.setToolTip(tr("Any recorded outcome shows the selected stage's completed, partial, failed, cancelled, skipped, imported or stale results. No result yet includes absent, pending and queued stages."))
        self.format, self.language, self.model = QComboBox(), QComboBox(), QComboBox()
        self.format.addItem(tr("Any format"), "")
        for value in ("mp4", "webm", "mp3", "m4a"):
            self.format.addItem(tr(value.upper()), value)
        self.language.addItem(tr("Any language"), "")
        self.model.addItem(tr("Any model"), "")
        for combo, name in ((self.stage, "Stage to filter"), (self.result, "Stage result filter"),
                             (self.format, "Format filter"), (self.language, "Language filter"), (self.model, "Model filter")):
            combo.setAccessibleName(tr(name))
            combo.setMinimumContentsLength(6)
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.currentIndexChanged.connect(self._changed)
        row = QHBoxLayout()
        for control, weight in ((self.stage, 12), (self.result, 15), (self.format, 9),
                                (self.language, 11), (self.model, 12)):
            row.addWidget(control, weight)
        form.addRow(tr("Match"), row)
        row = QHBoxLayout()
        self.date_field = QComboBox()
        for title, value in (("Updated (local time)", "updated"), ("Added (local time)", "created"), ("Upload date", "upload_date")):
            self.date_field.addItem(tr(title), value)
        row.addWidget(self.date_field)
        self.from_enabled, self.to_enabled = QCheckBox(tr("From")), QCheckBox(tr("Through"))
        self.from_date, self.to_date = QDateEdit(QDate.currentDate().addMonths(-1)), QDateEdit(QDate.currentDate())
        for check, date, name in ((self.from_enabled, self.from_date, "Earliest date"), (self.to_enabled, self.to_date, "Latest date")):
            date.setDisplayFormat("yyyy-MM-dd")
            date.setCalendarPopup(True)
            date.setAccessibleName(tr(name))
            date.setEnabled(False)
            check.toggled.connect(date.setEnabled)
            check.toggled.connect(self._changed)
            date.dateChanged.connect(self._changed)
            row.addWidget(check)
            row.addWidget(date)
        self.date_field.currentIndexChanged.connect(self._changed)
        row.addStretch()
        form.addRow(tr("Dates"), row)
        layout.addWidget(self.panel)
        self.panel.hide()
        expand.toggled.connect(self.panel.setVisible)
        self.search.textChanged.connect(self._changed)

    def _changed(self, *_):
        self.changed.emit()

    def query(self):
        return dict(text=self.search.text(), stage=self.stage.currentData(), result=self.result.currentData(),
                    format=self.format.currentData(), language=self.language.currentData(), model=self.model.currentData(),
                    date_field=self.date_field.currentData(), include_errors=self.queue,
                    **{"from": self.from_date.date().toString(Qt.DateFormat.ISODate) if self.from_enabled.isChecked() else "",
                       "to": self.to_date.date().toString(Qt.DateFormat.ISODate) if self.to_enabled.isChecked() else ""})

    def choices(self, records):
        titles = None
        for combo, values, empty in ((self.language, {v for r in records for v in record_languages(r)}, "Any language"),
                                      (self.model, {v for r in records for v in record_models(r)}, "Any model")):
            selected = combo.currentData()
            values |= {selected} if selected else set()
            if {combo.itemData(i) for i in range(1, combo.count())} == values:
                continue
            if titles is None:
                titles = {spec["id"]: spec["title"] for spec in catalog()}
            combo.blockSignals(True)
            combo.clear()
            combo.addItem(tr(empty), "")
            for value in sorted(values):
                combo.addItem(tr(titles.get(value, value)), value)
            combo.setCurrentIndex(max(0, combo.findData(selected)))
            combo.blockSignals(False)

    def reset(self):
        with QSignalBlocker(self):
            self.search.clear()
            for combo in (self.stage, self.result, self.format, self.language, self.model, self.date_field):
                combo.setCurrentIndex(0)
            self.from_enabled.setChecked(False)
            self.to_enabled.setChecked(False)
        self.changed.emit()


class LibraryPage(QWidget):
    def __init__(self, window, *, deferred=False):
        super().__init__(window)
        self.window, self.store, self.records = window, window.store, {}
        self.ready = False
        if not deferred:
            self.build()

    def build(self):
        window = self.window
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        self.filters = SearchFilters()
        self.filters.date_field.setToolTip(tr("Saved-list entries use the list's added/updated timestamps. Media entries use job timestamps."))
        self.filters.changed.connect(self.filter_entries)
        saved = decorate(QPushButton(tr("Saved lists")), "saved")
        saved.setObjectName("secondary")
        saved.clicked.connect(self.view_lists)
        self.filters.toolbar.addWidget(saved)
        layout.addWidget(self.filters)
        self.count = QLabel(tr('{0} of {1} library entries', 0, 0))
        self.count.setObjectName("muted")
        self.count.setToolTip(tr("Library · saved media and list entries"))
        self.entries = EmptyStateTable(0, 5)
        self.entries.setHorizontalHeaderLabels(texts(["Title", "Collection", "Uploader", "Link", "Notes"]))
        self.entries.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.entries.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.entries.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.entries.verticalHeader().hide()
        self.entries.setShowGrid(False)
        self.entries.setWordWrap(False)
        for index in range(5):
            self.entries.horizontalHeader().setSectionResizeMode(index, QHeaderView.ResizeMode.Stretch)
        self.entries.set_empty_message(tr("Your library is empty"), tr("Save a list or finish a download to see it here."), "library")
        layout.addWidget(self.entries, 1)
        self.table_layout = TableLayout(self.entries, self.store, "library", required=(0,))
        self.row_order = RowOrder(self.entries, self.store, "library")
        from .players import PlayerControls
        self.players = PlayerControls(self.store, self.selected, window.show_notice)
        row = QHBoxLayout()
        row.addWidget(self.count)
        row.addStretch()
        for title, glyph, callback in (("Edit notes…", "edit", self.edit_note), ("Load saved list", "saved", self.load_list),
                                       ("Show in history", "history", self.show_history)):
            control = decorate(QPushButton(tr(title)), glyph)
            control.clicked.connect(callback)
            row.addWidget(control)
        layout.addLayout(row)
        layout.addWidget(self.players)
        self.ready = True
        self.all_records = []

    def selected(self):
        row = self.entries.currentRow()
        return self.records.get(self.entries.item(row, 0).data(Qt.ItemDataRole.UserRole)) if row >= 0 else None

    def refresh(self, *_, jobs=None):
        records = library_records(self.store, jobs)
        if records == self.all_records:
            return
        self.all_records = records
        self.filters.choices(records)
        self.filter_entries()

    def filter_entries(self):
        records = self.row_order.ordered(self.all_records, lambda record: record["record_key"])
        query = self.filters.query()
        visible = [record for record in records if matches_record(record, query)]
        self.records = {record["record_key"]: record for record in visible}
        if not visible:
            self.entries.empty_title.setText(tr("No matching library entries" if records else "Your library is empty"))
            self.entries.empty_detail.setText(tr("Try another search or reset the filters." if records else
                                                 "Save a list or finish a download to see it here."))
        with self.entries.refresh_rows():
            self.entries.setRowCount(len(visible))
            for row, record in enumerate(visible):
                for col, value in enumerate((record["title"], record["collection"], record.get("uploader", ""), record["url"], record.get("notes", ""))):
                    self.entries.update_cell(row, col, str(value), record["record_key"], tr(str(value)))
        self.count.setText(tr('{0} of {1} library entries', len(visible), len(records)))

    def edit_note(self):
        record = self.selected()
        if not record:
            return
        notes, accepted = QInputDialog.getMultiLineText(self, tr("Library notes"), tr("Notes"), record.get("notes", ""))
        if accepted:
            if record.get("job_id"):
                self.store.update(record["job_id"], notes=notes)
            else:
                self.store.set_saved_note(record["list_id"], record["id"], notes)
            self.window.refresh_jobs()

    def view_lists(self):
        self.window.tabs.setCurrentIndex(0)
        self.window.preview_pane.toggle.setChecked(False)
        self.window.saved_lists_button.setChecked(True)
        self.window.saved_lists.setFocus()

    def load_list(self):
        record = self.selected()
        if record and record.get("list_id"):
            self.window.refresh_saved_lists(record["list_id"])
            self.window.load_saved_list()
            self.window.tabs.setCurrentIndex(0)

    def show_history(self):
        record = self.selected()
        if record and record.get("job_id"):
            self.window.history_filters.reset()
            self.window.tabs.setCurrentWidget(self.window.history.parentWidget())
            for row in range(self.window.history.rowCount()):
                if self.window.history.item(row, 0).data(Qt.ItemDataRole.UserRole) == record["job_id"]:
                    self.window.history.selectRow(row)
                    break
