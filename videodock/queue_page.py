"""A full-page view of the same persistent three-stage queue."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QHBoxLayout,
    QHeaderView,
    QScrollArea,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from .i18n import tr
from .icons import LILAC, icon
from .layouts import TableLayout
from .library_ui import SearchFilters
from .queue_table import STAGES, QueueTable
from .table_order import RowOrder


class QueuePage(QWidget):
    def __init__(self, window, *, deferred=False):
        super().__init__(window)
        self.window = window
        self.ready = False
        if not deferred:
            self.build()

    def build(self):
        from .ui import button, label, table
        window = self.window
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        scroll.setWidget(content)
        outer.addWidget(scroll)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        self.summary = window.summary
        self.filters = SearchFilters(queue=True)
        self.search = self.filters.search
        self.filters.changed.connect(window.filter_queues)
        layout.addWidget(self.filters)
        self.primary_actions = actions = QHBoxLayout()
        self.start = button(tr("Start queue"), lambda: window.controller.start(window.current_stage()), True, glyph="play")
        self.pause = button(tr("Pause queue"), lambda: window.controller.pause(window.current_stage()), glyph="pause")
        actions.addWidget(self.start)
        actions.addWidget(self.pause)
        actions.addStretch()

        def selected(text, description, callback, glyph):
            control = button(tr(text), callback, glyph=glyph)
            control.setToolTip(tr(description))
            control.setAccessibleName(tr(description))
            actions.addWidget(control)
            return control

        self.pause_selected = selected("Hold", "Pause selected jobs",
                                       lambda: window.controller.pause_jobs(window.selected_job_ids()), "pause")
        self.resume_selected = selected("Resume", "Resume selected jobs",
                                        lambda: window.controller.resume_jobs(window.selected_job_ids()), "play")
        self.cancel = selected("Cancel", "Cancel selected", window.cancel_jobs, "stop")
        self.retry = selected("Retry", "Retry selected", window.retry_jobs, "retry")
        self.remove = selected("Remove", "Remove selected", window.remove_jobs, "close")
        layout.addLayout(actions)
        self.tabs = QTabWidget()
        self.queues = {}
        self.layouts = []
        for stage, title in STAGES:
            view = QueueTable(window, stage)
            glyph = {"download": "downloads", "caption": "captions", "translation": "translate"}[stage]
            view.set_empty_message(tr("No matching queue entries"), tr("Add videos on Downloads or reset your search."), glyph)
            view.setMinimumHeight(110)
            self.queues[stage] = view
            self.tabs.addTab(view, icon(glyph, LILAC, 16), tr(title))
            self.layouts.append(TableLayout(view, window.store, "page_" + stage, required=(0, 1)))
        self.tabs.currentChanged.connect(window.queue_changed)
        layout.addWidget(self.tabs, 1)
        self.expanded_actions = QWidget()
        expanded = QHBoxLayout(self.expanded_actions)
        expanded.setContentsMargins(0, 0, 0, 0)
        options = QHBoxLayout()
        self.action_buttons = {}
        for row, text, description, glyph, callback in (
            (expanded, "Prioritize", "Prioritize selected", "up", window.prioritize_jobs),
            (expanded, "Edit settings…", "Edit selected pending jobs…", "edit", window.bulk_edit_jobs),
            (expanded, "Compare…", "Compare selected with shared settings…", "sliders", window.compare_jobs),
            (expanded, "Required model", "Download required model", "models", window.download_required_model),
            (expanded, "Timeline…", "Job timeline…", "history", window.show_timeline),
            (options, "Queue schedules…", "Queue schedules…", "clock", window.queue_schedules),
            (options, "Background and completion…", "Background and completion…", "settings", window.queue_options),
        ):
            control = button(tr(text), callback, glyph=glyph, style="subtle" if row is options else "")
            control.setAccessibleName(tr(description))
            control.setToolTip(tr(description))
            row.addWidget(control)
            self.action_buttons[description] = control
        expanded.addStretch()
        layout.addWidget(self.expanded_actions)
        self.transfers = label("", "muted")
        self.transfers.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.transfers)
        self.upload_table = table(["Title", "Status", "Progress", "Output / error"])
        self.upload_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.upload_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.upload_table.setMaximumHeight(170)
        self.upload_table.hide()
        layout.addWidget(self.upload_table)
        self.upload_layout = TableLayout(self.upload_table, window.store, "uploads")
        self.upload_order = RowOrder(self.upload_table, window.store, "uploads")
        self.transfer_controls = QWidget()
        transfer_actions = QHBoxLayout(self.transfer_controls)
        transfer_actions.setContentsMargins(0, 0, 0, 0)
        transfer_actions.addWidget(button(tr("Retry failed uploads"), lambda: window.controller.retry_uploads()))
        transfer_actions.addWidget(button(tr("Pause uploads"), lambda: window.controller.cancel_uploads()))
        transfer_actions.addWidget(button(tr("Resume uploads"), lambda: window.controller.resume_uploads()))
        transfer_actions.addStretch()
        layout.addWidget(self.transfer_controls)
        options.addStretch()
        options.addWidget(button(tr("Google Drive settings…"), window.cloud_dialog, glyph="cloud", style="subtle"))
        layout.addLayout(options)
        self.ready = True

    def selected_ids(self):
        view = self.tabs.currentWidget()
        return [view.item(index.row(), 0).data(Qt.ItemDataRole.UserRole)
                for index in view.selectionModel().selectedRows()]
