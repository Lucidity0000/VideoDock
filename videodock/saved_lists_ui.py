from __future__ import annotations

import json
from copy import deepcopy

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTableWidgetItem,
    QVBoxLayout,
)

from .controller import WorkerProcess
from .i18n import texts, tr
from .layouts import TableLayout
from .models import canonical_url, parse_urls
from .playlist_updates import list_diff
from .store import Store
from .table_order import RowOrder
from .widgets import EmptyStateTable


def plain_label(text):
    label = QLabel(tr(text))
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    return label


class SaveListDialog(QDialog):
    def __init__(self, has_selection: bool, playlist_name="", parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Save a list"))
        self.setMinimumWidth(460)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.name = QLineEdit(playlist_name)
        self.name.setMaxLength(160)
        self.name.setAccessibleName(tr("Saved list name"))
        self.kind = QComboBox()
        self.kind.addItem(tr("Custom list"), "custom")
        self.kind.addItem(tr("Favorite playlist"), "favorite")
        self.kind.setCurrentIndex(1 if playlist_name else 0)
        form.addRow(tr("Name"), self.name)
        form.addRow(tr("Type"), self.kind)
        layout.addLayout(form)
        self.include_selected = QCheckBox(tr("Include checked preview entries"))
        self.include_selected.setChecked(has_selection)
        self.include_selected.setEnabled(has_selection)
        layout.addWidget(self.include_selected)
        layout.addWidget(plain_label(tr("Both types are editable. To create an empty list, uncheck the option above.")))
        self.error = plain_label(tr(""))
        layout.addWidget(self.error)
        controls = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        controls.accepted.connect(self.validate)
        controls.rejected.connect(self.reject)
        layout.addWidget(controls)

    def validate(self):
        try:
            Store._list_name(self.name.text())
        except ValueError as exc:
            self.error.setText(str(exc))
            return
        self.accept()


class SavedListEditor(QDialog):
    changed = Signal(str)

    def __init__(self, store: Store, list_id: str, parent=None):
        super().__init__(parent)
        self.store, self.list_id = store, list_id
        self.setWindowTitle(tr("Edit saved list"))
        self.resize(780, 520)
        layout = QVBoxLayout(self)
        row = QHBoxLayout()
        self.name = QLineEdit()
        self.name.setMaxLength(160)
        self.name.setAccessibleName(tr("Saved list name"))
        row.addWidget(self.name, 1)
        rename = QPushButton(tr("Rename"))
        rename.clicked.connect(self.rename)
        row.addWidget(rename)
        layout.addLayout(row)
        self.origin = plain_label(tr(""))
        self.origin.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.origin)
        layout.addWidget(plain_label(
            tr("To add videos from any link: close this editor, Preview links on Downloads, "
            "choose this saved list, then click Add selected. Load list restores its saved entries.")
        ))
        self.entries = EmptyStateTable(0, 3)
        self.entries.setHorizontalHeaderLabels(texts(["#", "Title", "Link"]))
        self.entries.set_empty_message(tr("This list is empty"), tr("Preview links on Downloads, then use Add selected."))
        self.entries.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.entries.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.entries.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.entries.verticalHeader().hide()
        self.entries.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.entries.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.entries.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.entries.setAccessibleName(tr("Saved list entries"))
        layout.addWidget(self.entries, 1)
        self.table_layout = TableLayout(self.entries, self.store, "saved_list_editor")
        self.entries.enable_queue_drag()
        self.entries.reorder_requested.connect(self.reorder)
        row = QHBoxLayout()
        self.remove_button = QPushButton(tr("Remove selected entries"))
        self.remove_button.clicked.connect(self.remove_selected)
        self.entries.itemSelectionChanged.connect(self._update_remove_button)
        row.addWidget(self.remove_button)
        delete = QPushButton(tr("Delete list"))
        delete.clicked.connect(self.delete_list)
        row.addWidget(delete)
        row.addStretch()
        close = QPushButton(tr("Close"))
        close.clicked.connect(self.accept)
        row.addWidget(close)
        layout.addLayout(row)
        self.message = plain_label(tr(""))
        layout.addWidget(self.message)
        self.refresh()

    def _update_remove_button(self):
        self.remove_button.setEnabled(self.entries.selectionModel().hasSelection())

    def refresh(self):
        saved = self.store.saved_list(self.list_id)
        if saved is None:
            self.reject()
            return
        self.name.setText(saved["name"])
        origins = "\n".join(saved["source_urls"]) or "No original link; custom entries."
        # Keep long playlist URLs from expanding the dialog beyond the screen.
        self.origin.setText("Source links (refresh is optional): " + origins[:400])
        self.origin.setToolTip(tr(origins))
        self.entries.setRowCount(len(saved["items"]))
        for row, item in enumerate(saved["items"]):
            for col, value in enumerate((str(row + 1), item["title"], item["url"])):
                cell = QTableWidgetItem(value)
                cell.setData(Qt.ItemDataRole.UserRole, item["id"])
                cell.setToolTip(tr(value))
                self.entries.setItem(row, col, cell)
        self.entries.clearSelection()
        self.remove_button.setEnabled(False)

    def rename(self):
        try:
            self.store.rename_saved_list(self.list_id, self.name.text())
        except ValueError as exc:
            self.message.setText(str(exc))
            return
        self.changed.emit(self.list_id)
        self.message.setText(tr("List name saved."))

    def reorder(self, identifiers, before):
        try:
            self.store.reorder_saved_items(self.list_id, identifiers, before)
            self.refresh()
            self.changed.emit(self.list_id)
        except ValueError as exc:
            self.message.setText(str(exc))

    def remove_selected(self):
        ids = [self.entries.item(index.row(), 0).data(Qt.ItemDataRole.UserRole)
               for index in self.entries.selectionModel().selectedRows()]
        removed = self.store.remove_saved_items(self.list_id, ids)
        self.refresh()
        self.changed.emit(self.list_id)
        self.message.setText(tr('Removed {0} entries. Downloads and queued jobs are kept.', removed))

    def delete_list(self):
        if QMessageBox.question(self, tr("Delete saved list"), tr("Delete this list and its saved entries? "
                                "Downloads and queued jobs are kept.")) != QMessageBox.StandardButton.Yes:
            return
        self.store.delete_saved_list(self.list_id)
        self.changed.emit("")
        self.accept()


class PlaylistUpdateDialog(QDialog):
    changed = Signal(str)

    def __init__(self, store, list_id, parent=None, *, preview_items=()):
        super().__init__(parent)
        self.store, self.list_id = store, list_id
        self.saved = store.saved_list(list_id)
        if self.saved is None:
            raise ValueError("The saved list no longer exists.")
        self.source = store.saved_source(list_id)
        self.baseline = "current"
        self.input_kind = "links"
        self.preview_items = deepcopy(list(preview_items))
        self.worker = None
        self.items, self.problems = [], []
        self.complete = self.closing = self.failed = False
        self.fetched_urls = []
        self.setWindowTitle(tr("Refresh / update saved playlist"))
        self.resize(900, 680)
        layout = QVBoxLayout(self)
        layout.addWidget(plain_label(tr('Update {0}. Fetch links or use checked preview videos, then choose a comparison.', self.saved['name'])))
        self.urls = QPlainTextEdit("\n".join(self.saved["source_urls"]))
        self.urls.setPlaceholderText(tr("Source playlist or video links, one per line"))
        self.urls.setAccessibleName(tr("Playlist update source links"))
        self.urls.setMaximumHeight(80)
        layout.addWidget(self.urls)
        row = QHBoxLayout()
        self.fetch = QPushButton(tr("Fetch links"))
        self.fetch.clicked.connect(self.start_fetch)
        row.addWidget(self.fetch)
        self.use_preview_button = QPushButton(tr('Use checked preview videos ({0})', len(self.preview_items)))
        self.use_preview_button.setEnabled(bool(self.preview_items))
        self.use_preview_button.setToolTip(tr("Use the videos checked on Downloads when this dialog opened, without fetching links. Stored source links and the last fetched snapshot are kept."))
        self.use_preview_button.clicked.connect(self.use_preview)
        row.addWidget(self.use_preview_button)
        row.addStretch()
        self.stop = QPushButton(tr("Stop"))
        self.stop.setEnabled(False)
        self.stop.clicked.connect(self.cancel_fetch)
        row.addWidget(self.stop)
        layout.addLayout(row)
        row = QHBoxLayout()
        self.comparison_group = QButtonGroup(self)
        self.comparison_buttons = {}
        for key, title in (("current", "Compare with saved playlist"), ("source", "Compare with previous source")):
            control = QPushButton(tr(title))
            control.setObjectName("playlistComparison")
            control.setCheckable(True)
            control.setAccessibleName(tr(title))
            control.clicked.connect(lambda _, key=key: self.compare(key))
            self.comparison_group.addButton(control)
            self.comparison_buttons[key] = control
            row.addWidget(control, 1)
        self.comparison_buttons["current"].setChecked(True)
        self.comparison_buttons["source"].setEnabled(self.source is not None)
        self.comparison_buttons["source"].setToolTip(tr("Compare changes since the last accepted fetched source. Fetch and apply a first source update to establish this baseline."))
        layout.addLayout(row)
        self.summary = plain_label(tr("No previous source snapshot exists until you apply an update." if not self.source else
                                   f"Last accepted source: {self.source['updated'][:19]} UTC"))
        layout.addWidget(self.summary)
        self.entries = EmptyStateTable(0, 4)
        self.entries.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.entries.setHorizontalHeaderLabels(texts(["Apply", "Change", "Title", "Link"]))
        self.entries.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.entries.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.entries.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.entries.setColumnWidth(0, 65)
        self.entries.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.table_layout = TableLayout(self.entries, self.store, "playlist_comparison")
        self.row_order = RowOrder(self.entries, self.store, "playlist_comparison")
        self.row_order.reset()
        self.entries.verticalHeader().hide()
        layout.addWidget(self.entries, 1)
        row = QHBoxLayout()
        for text, change, checked in (("Select additions", "additions", True), ("Select removals", "removals", True),
                                       ("Clear selections", None, False)):
            control = QPushButton(tr(text))
            control.clicked.connect(lambda _, change=change, checked=checked: self.check_changes(change, checked))
            row.addWidget(control)
        row.addStretch()
        layout.addLayout(row)
        self.source_order = QCheckBox(tr("Use incoming order; keep local-only entries at the end"))
        layout.addWidget(self.source_order)
        self.effect = plain_label(tr(""))
        layout.addWidget(self.effect)
        self.message = plain_label(tr(""))
        layout.addWidget(self.message)
        controls = QDialogButtonBox(QDialogButtonBox.StandardButton.Apply | QDialogButtonBox.StandardButton.Cancel)
        self.apply = controls.button(tr(QDialogButtonBox.StandardButton.Apply))
        self.apply.setText(tr("Apply selected changes"))
        self.apply.setEnabled(False)
        self.apply.clicked.connect(self.apply_changes)
        controls.rejected.connect(self.reject)
        layout.addWidget(controls)
        self.urls.textChanged.connect(self.invalidate)
        self.update_effect()

    def update_effect(self):
        self.effect.setText("Removals start unchecked. " + (
            "Applying updates the saved playlist and keeps its stored source links and last fetched source snapshot."
            if self.input_kind == "preview" else
            "Applying saves the fetched links and videos as the next source baseline, including changes left unchecked.")
            + " Queue jobs and files are kept.")

    def load_baselines(self):
        saved = self.store.saved_list(self.list_id)
        if not saved:
            self.invalidate()
            self.message.setText(tr("The saved list no longer exists."))
            return False
        self.saved, self.source = saved, self.store.saved_source(self.list_id)
        self.comparison_buttons["source"].setEnabled(self.source is not None and self.worker is None)
        if self.baseline == "source" and self.source is None:
            self.message.setText(tr("No previous source snapshot exists. Compare with the saved playlist first."))
            self.apply.setEnabled(False)
            return False
        return True

    def compare(self, baseline):
        if self.worker or baseline not in self.comparison_buttons:
            return
        if baseline == "source" and self.store.saved_source(self.list_id) is None:
            self.invalidate()
            self.comparison_buttons["source"].setEnabled(False)
            self.comparison_buttons[self.baseline].setChecked(True)
            self.message.setText(tr("No previous source snapshot exists. Compare with the saved playlist first."))
            return
        self.baseline = baseline
        self.comparison_buttons[baseline].setChecked(True)
        if not self.load_baselines():
            return
        if self.complete:
            self.review()
        else:
            self.start_fetch()

    def use_preview(self):
        if self.worker:
            return
        self.invalidate()
        try:
            if not self.preview_items:
                raise ValueError("Check preview videos on Downloads before opening Refresh / update.")
            prepared = [json.loads(self.store._list_item(item)[1]) for item in self.preview_items]
        except (ValueError, KeyError, TypeError) as exc:
            self.message.setText(str(exc))
            return
        if not self.load_baselines():
            return
        self.items, self.fetched_urls, self.problems = prepared, [], []
        self.input_kind, self.complete = "preview", True
        self.update_effect()
        self.message.setText(tr("Using the checked preview videos captured when this dialog opened. No links were fetched."))
        self.review()

    def invalidate(self):
        self.complete = False
        self.apply.setEnabled(False)
        self.entries.setRowCount(0)
        self.summary.setText(tr("Choose incoming videos and compare again to review the changes."))

    def start_fetch(self):
        if self.worker:
            return
        self.invalidate()
        self.input_kind = "links"
        self.update_effect()
        try:
            urls = parse_urls(self.urls.toPlainText())
        except ValueError as exc:
            self.message.setText(str(exc))
            return
        if not self.load_baselines():
            return
        self.failed = False
        self.fetched_urls, self.items, self.problems = urls, [], []
        self.invalidate()
        self.message.setText(tr("Fetching source entries…"))
        self.urls.setEnabled(False)
        self.fetch.setEnabled(False)
        self.use_preview_button.setEnabled(False)
        for control in self.comparison_buttons.values():
            control.setEnabled(False)
        self.stop.setEnabled(True)
        self.worker = WorkerProcess({"action": "inspect", "urls": urls}, self)
        self.worker.event.connect(self.source_event)
        self.worker.ended.connect(self.fetch_done)
        self.worker.start()

    def source_event(self, event):
        kind = event["type"]
        if kind == "item":
            try:
                _, data = self.store._list_item(event["item"])
            except (ValueError, KeyError, TypeError):
                self.problems.append("An unavailable entry was skipped. Review removals carefully.")
            else:
                self.items.append(json.loads(data))
        elif kind == "warning":
            self.problems.append(event["message"])
        elif kind in {"inspection_error", "error", "cancelled"}:
            self.complete = False
            self.problems.append(event.get("message", "Fetch cancelled."))
            self.failed = True
        elif kind == "done":
            self.complete = not getattr(self, "failed", False)

    def cancel_fetch(self):
        self.failed, self.complete = True, False
        if self.worker:
            self.worker.cancel()

    def fetch_done(self, code):
        worker, self.worker = self.worker, None
        self.urls.setEnabled(True)
        self.fetch.setEnabled(True)
        self.use_preview_button.setEnabled(bool(self.preview_items))
        self.comparison_buttons["current"].setEnabled(True)
        self.comparison_buttons["source"].setEnabled(self.source is not None)
        self.stop.setEnabled(False)
        self.complete = self.complete and not code and not worker.cancel_requested
        try:
            links_unchanged = parse_urls(self.urls.toPlainText()) == self.fetched_urls
        except ValueError:
            links_unchanged = False
        if not links_unchanged:
            self.complete = False
            self.problems.append("Source links changed during the fetch. Fetch and compare again.")
        self.message.setText(tr("\n".join(self.problems) or ("Review the comparison below." if self.complete else "Fetch did not finish. Try again.")))
        self.review()
        self.failed = False
        worker.deleteLater()
        if self.closing:
            super().reject()

    def review(self):
        self.apply.setEnabled(self.complete and self.worker is None)
        if not self.complete:
            return
        if self.baseline == "source" and self.source is None:
            self.apply.setEnabled(False)
            return
        previous = self.saved["items"] if self.baseline == "current" else self.source["items"]
        diff = list_diff(previous, self.items)
        incoming = "Checked preview" if self.input_kind == "preview" else "Fetched links"
        target = "saved playlist" if self.baseline == "current" else "previous source"
        current = {canonical_url(item["url"]) for item in self.saved["items"]}
        actionable_count = sum(canonical_url(item["url"]) not in current for item in diff["additions"]) + sum(
            canonical_url(item["url"]) in current for item in diff["removals"])
        self.summary.setText(tr('{0} compared with {1}: {2} additions · {3} removals · {4} unchanged\n{5} membership changes affect the saved playlist.', incoming, target, len(diff['additions']), len(diff['removals']), diff['unchanged'], actionable_count))
        self.entries.set_empty_message(tr("No additions or removals"), tr("The compared lists contain the same video identities."))
        self.entries.setRowCount(len(diff["additions"]) + len(diff["removals"]))
        row = 0
        for change in ("additions", "removals"):
            for entry in diff[change]:
                check = QTableWidgetItem()
                check.setFlags(check.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                identity = canonical_url(entry["url"])
                actionable = identity not in current if change == "additions" else identity in current
                check.setCheckState(Qt.CheckState.Checked if change == "additions" and actionable else Qt.CheckState.Unchecked)
                check.setData(Qt.ItemDataRole.UserRole, (change, identity))
                if not actionable:
                    check.setFlags(check.flags() & ~Qt.ItemFlag.ItemIsEnabled & ~Qt.ItemFlag.ItemIsUserCheckable)
                    check.setToolTip(tr("Already in the saved playlist." if change == "additions" else "Already absent from the saved playlist."))
                self.entries.setItem(row, 0, check)
                action = ("Add" if change == "additions" else "Remove") if actionable else ("Already saved" if change == "additions" else "Already absent")
                for col, value in enumerate((action, entry["title"], entry["url"]), 1):
                    cell = QTableWidgetItem(value)
                    cell.setToolTip(tr(value))
                    self.entries.setItem(row, col, cell)
                row += 1

        if not hasattr(self, "table_layout"):
            self.table_layout = TableLayout(self.entries, self.store, "playlist_comparison")
            self.row_order = RowOrder(self.entries, self.store, "playlist_comparison")
        self.row_order.reset()

    def check_changes(self, change, checked):
        for row in range(self.entries.rowCount()):
            cell = self.entries.item(row, 0)
            if cell.flags() & Qt.ItemFlag.ItemIsUserCheckable and (change is None or cell.data(Qt.ItemDataRole.UserRole)[0] == change):
                cell.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)

    def apply_changes(self):
        if not self.complete or self.worker:
            return
        selected = {"additions": [], "removals": []}
        for row in range(self.entries.rowCount()):
            cell = self.entries.item(row, 0)
            if cell.checkState() == Qt.CheckState.Checked:
                change, identity = cell.data(Qt.ItemDataRole.UserRole)
                selected[change].append(identity)
        try:
            self.store.apply_list_update(self.list_id, self.fetched_urls, self.items, **selected,
                                         baseline=self.baseline, expected_updated=self.saved["updated"],
                                         source_order=self.source_order.isChecked(), remember_source=self.input_kind == "links")
        except ValueError as exc:
            self.message.setText(str(exc))
            return
        self.changed.emit(self.list_id)
        self.accept()

    def reject(self):
        if self.worker:
            self.closing = True
            self.cancel_fetch()
            self.message.setText(tr("Stopping the source fetch…"))
            return
        self.invalidate()
        super().reject()

    def closeEvent(self, event):
        if self.worker:
            event.ignore()
            self.reject()
        else:
            super().closeEvent(event)
