"""On-demand engines. All transfers, verification and cleanup run outside the UI."""

from __future__ import annotations

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from . import components
from .caption_models import is_ready, model_spec, storage_folder
from .i18n import tr
from .icons import INK, LILAC, decorate, icon

DETAILS = {
    "cpu": ("captions", "Whisper speech recognition and M2M100 translation"),
    "index": ("translate", "Index translation with 4-bit models"),
    "qwen": ("pulse", "Qwen speech recognition with 4-bit models"),
    "transformers": ("models", "Full-precision speech, translation and word alignment"),
}


def size_text(count):
    return f"{count / 2**30:,.2f} GiB" if count >= 2**30 else f"{count / 2**20:,.1f} MiB"


def label(text, name="muted"):
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setObjectName(name)
    return widget


class ComponentRow(QFrame):
    def __init__(self, dialog, family):
        super().__init__()
        self.dialog, self.family = dialog, family
        self.setObjectName("card")
        self.setMinimumHeight(85)
        row = QHBoxLayout(self)
        row.setContentsMargins(16, 12, 16, 12)
        row.setSpacing(14)
        glyph, description = DETAILS[family]
        image = label("", "thumbnail")
        image.setFixedSize(38, 38)
        image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        image.setPixmap(icon(glyph, LILAC, 22).pixmap(22, 22))
        row.addWidget(image)
        info = QVBoxLayout()
        info.setSpacing(3)
        info.addWidget(label(tr(components.TITLES[family]), "modelTitle"))
        detail = label(tr(description))
        detail.setWordWrap(True)
        info.addWidget(detail)
        self.state = label("", "modelStatus")
        info.addWidget(self.state)
        row.addLayout(info, 1)
        self.device = QComboBox()
        self.device.setAccessibleName(tr("Device for {0}", tr(components.TITLES[family])))
        cpu, gpu = components.FAMILIES[family]
        if dialog.requested != gpu:
            self.device.addItem("CPU", cpu)
        self.device.addItem("NVIDIA", gpu)
        self.device.setMinimumWidth(104)
        self.device.setEnabled(self.device.count() > 1)
        row.addWidget(self.device)
        self.action = QPushButton()
        self.action.setMinimumWidth(115)
        self.action.setAutoDefault(False)
        self.action.clicked.connect(self.apply)
        row.addWidget(self.action)
        self.device.currentIndexChanged.connect(self.update_state)

    def refresh(self):
        self.current = next((k for k in components.FAMILIES[self.family] if k in self.dialog.selected), "")
        selected = self.dialog.requested or self.current or self.family
        self.device.setCurrentIndex(self.device.findData(selected))
        self.update_state()

    def update_state(self):
        key = self.device.currentData()
        ready = key in self.dialog.active
        damaged = key == self.current and not ready
        if ready:
            text = tr("Installed")
        elif damaged:
            text = tr("Repair needed")
        else:
            size = components.download_size(key)
            text = tr("{0} download", size_text(size)) if size else tr("Ready to activate")
            if self.current:
                text += "  ·  " + tr("Replaces {0}", "CPU" if self.current == self.family else "NVIDIA")
        self.state.setText(text)
        self.state.setProperty("ready", ready)
        self.state.style().unpolish(self.state)
        self.state.style().polish(self.state)
        self.action.setText(tr("Manage" if ready or damaged else "Switch" if self.current else "Install"))
        self.action.setObjectName("secondary" if ready or damaged else "primary")
        decorate(self.action, "more" if ready or damaged else "downloads", LILAC if ready or damaged else INK)
        self.action.style().unpolish(self.action)
        self.action.style().polish(self.action)

    def apply(self):
        key = self.device.currentData()
        if key != self.current:
            self.dialog.begin("install", key)
            return
        menu = QMenu(self)
        for action, text in (("verify", "Verify"), ("repair", "Repair"), ("remove", "Remove")):
            item = menu.addAction(tr(text))
            item.setData(action)
        picked = menu.exec(self.action.mapToGlobal(self.action.rect().bottomLeft()))
        if picked:
            self.dialog.begin(picked.data(), key)


class ComponentDialog(QDialog):
    def __init__(self, controller, parent=None, *, model_id="", requested=""):
        super().__init__(parent)
        self.controller, self.requested = controller, requested
        self.model = model_spec(model_id) if model_id else None
        self.running = False
        self.setWindowTitle(tr("Components"))
        self.resize(760, 324 if requested else 588)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(12)
        heading = QHBoxLayout()
        heading.addWidget(label(tr("Set up model" if requested else "Local engines"), "pageTitle"), 1)
        self.summary = label("", "keycap")
        heading.addWidget(self.summary)
        layout.addLayout(heading)
        intro = label(tr("Choose an engine for {0}.", self.model["title"]) if requested else
                      tr("Add only the engines you use. Video downloads and creator captions work without them."), "summary")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget()
        body.setObjectName("engineList")
        cards = QVBoxLayout(body)
        cards.setSpacing(10)
        cards.setContentsMargins(0, 0, 2, 0)
        self.rows = {}
        for family in components.FAMILIES:
            if requested and family != components.VARIANTS[requested]:
                continue
            self.rows[family] = row = ComponentRow(self, family)
            cards.addWidget(row)
        cards.addStretch()
        scroll.setWidget(body)
        self.scroll = scroll
        layout.addWidget(scroll, 1)
        self.include_model = QCheckBox()
        if self.model and not is_ready(storage_folder(controller.store), self.model):
            self.include_model.setText(tr("Also download {0}  ·  {1}", self.model["title"], size_text(self.model["bytes"])))
            self.include_model.setChecked(True)
            layout.addWidget(self.include_model)
        else:
            self.include_model.hide()
        self.status = label("")
        self.status.setWordWrap(True)
        self.status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.status)
        self.progress = QProgressBar()
        self.progress.hide()
        layout.addWidget(self.progress)
        bottom = QHBoxLayout()
        self.folder = decorate(QPushButton(tr("Open folder")), "folder")
        self.folder.setToolTip(str(components.storage()))
        self.folder.clicked.connect(self.open_folder)
        self.clean = QPushButton(tr("Clear unused files"))
        self.clean.clicked.connect(lambda: self.begin("clean", None))
        if not requested:
            bottom.addWidget(self.folder)
            bottom.addWidget(self.clean)
        bottom.addStretch()
        self.close_button = QPushButton(tr("Close"))
        self.close_button.setMinimumWidth(94)
        self.close_button.clicked.connect(self.reject)
        bottom.addWidget(self.close_button)
        layout.addLayout(bottom)
        if self.model:
            self.include_model.toggled.connect(self.update_summary)
            for row in self.rows.values():
                row.device.currentIndexChanged.connect(self.update_summary)
        controller.component_event.connect(self.event_received)
        controller.component_finished.connect(self.finished_operation)
        self.refresh()

    def update_summary(self):
        if self.model:
            row = self.rows[components.VARIANTS[self.requested]]
            size = components.download_size(row.device.currentData())
            if self.include_model.isChecked():
                size += self.model["bytes"]
            self.summary.setText(tr("Up to {0}", size_text(size)))
        else:
            summary = tr("{0} of {1} installed", len(self.active), len(components.FAMILIES))
            if self.active:
                summary += "  ·  " + size_text(components.storage_usage())
            self.summary.setText(summary)

    def refresh(self):
        self.active = components.installed()
        try:
            self.selected = components.read_active()["engines"]
        except (ValueError, OSError) as error:
            self.selected = []
            self.status.setText(tr(str(error)))
            self.scroll.setEnabled(False)
            return
        self.update_summary()
        self.folder.setEnabled(components.storage().is_dir())
        self.clean.setEnabled(components.storage().is_dir())
        for row in self.rows.values():
            row.refresh()
        if not self.status.text():
            if self.requested and components.VARIANTS[self.requested] in components.NEEDS_SPEECH and not self.active.intersection(components.FAMILIES["cpu"]):
                self.status.setText(tr("Includes the shared speech engine. Model files are stored separately."))
            else:
                self.status.setText(tr("Sizes exclude model files and packages already installed. NVIDIA builds can also run on CPU."))

    def open_folder(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(components.storage())))

    def begin(self, operation, key):
        if self.running:
            return
        if operation in ("remove", "clean"):
            message = (tr("Remove this engine? Your models and saved files will stay in place.") if operation == "remove"
                       else tr("Delete interrupted downloads and unused engine packages? This keeps all active engines and models."))
            if QMessageBox.question(self, tr("Components"), message) != QMessageBox.StandardButton.Yes:
                return
        self.running = True
        self.scroll.setEnabled(False)
        self.include_model.setEnabled(False)
        self.clean.setEnabled(False)
        self.close_button.setText(tr("Cancel"))
        self.progress.setRange(0, 0)
        self.progress.show()
        self.status.setText(tr("Preparing components…"))
        try:
            self.controller.change_component(operation, key)
        except ValueError as error:
            self.status.setText(tr(str(error)))
            self.finished_operation(False)

    def event_received(self, event):
        if not self.running:
            return
        kind = event["type"]
        if kind == "component_progress":
            self.progress.setRange(0, 100)
            self.progress.setValue(int(event["bytes"] * 100 / event["total"]))
            self.status.setText(tr("Processing {0}…", event["package"]))
        elif kind == "component_check":
            self.progress.setRange(0, 0)
            self.status.setText(tr("Checking the engine…"))
        elif kind == "error":
            self.status.setText(tr(event["message"]))
        elif kind == "cancelled":
            self.status.setText(tr("Cancelled. Install again to resume."))
        elif kind == "component_done":
            self.status.setText(tr({"install": "Engine installed.", "verify": "Verification passed.",
                                    "repair": "Repair complete.", "remove": "Engine removed.",
                                    "clean": "Unused files cleared."}[event["action"]]))

    def finished_operation(self, success):
        if not self.running:
            return
        self.running = False
        self.progress.hide()
        self.scroll.setEnabled(True)
        self.include_model.setEnabled(True)
        self.close_button.setEnabled(True)
        self.close_button.setText(tr("Close"))
        self.refresh()
        if success and self.model and not self.controller.shutting_down and not components.missing(self.model, active=self.active):
            if self.include_model.isChecked():
                self.controller.start_model_download(self.model["id"])
            self.accept()

    def reject(self):
        if self.running:
            if self.controller.component_worker:
                self.controller.component_worker.cancel()
            self.close_button.setEnabled(False)
            self.status.setText(tr("Cancelling…"))
            return
        super().reject()
