from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import Qt, QThreadPool, QUrl, Slot
from PySide6.QtGui import QDesktopServices, QIcon
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from . import components, dependencies
from .caption_models import is_ready, model_path, model_spec, storage_folder
from .captions import validate_cues
from .i18n import texts, tr
from .icons import INK, LILAC, decorate, icon
from .layouts import TableLayout, panel_store
from .model_ui import ADVANCED, HardwareProbe, hardware_guidance, model_choices, model_state, purpose
from .table_order import RowOrder
from .widgets import EmptyStateTable


def _label(text, name):
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    label.setObjectName(name)
    return label


class ModelCard(QFrame):
    """A family shares a heading. Each precision owns its files, progress and actions."""

    def __init__(self, specs, library):
        super().__init__()
        self.setObjectName("card")
        self.specs = specs
        self.buttons = {}
        self.packages = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(5)
        heading = QHBoxLayout()
        name = specs[0].get("family", specs[0]["title"])
        heading.addWidget(_label(name, "modelTitle"), 1)
        layout.addLayout(heading)
        choices = QButtonGroup(self) if len(specs) > 1 else None
        mixed = any(s["id"] in ADVANCED for s in specs)
        sizes = []
        for spec in specs:
            key = spec["id"]
            package = QWidget()
            self.packages[key] = package
            body = QVBoxLayout(package)
            body.setContentsMargins(0, 0, 0, 0)
            body.setSpacing(5)
            body.addWidget(_label(purpose(spec), "summary"))
            metadata = [tr(spec["languages"]), spec["license"]]
            if spec.get("format"):
                metadata.extend((spec["format"], tr(spec["external_runtime"])))
                if len(specs) == 1 or spec["precision"] == "q4_k_m":
                    metadata.append(spec["precision"].upper())
            details = _label(" · ".join(metadata), "metric")
            details.setToolTip(tr("{0} @ {1}", spec["repository"], spec["revision"]))
            details.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            body.addWidget(details)
            library.add_package_actions(spec, body)
            layout.addWidget(package)
            size = QLabel(f"{spec['bytes'] / 1024**3:,.2f} GiB")
            size.setToolTip(tr("{0:,} bytes", spec["bytes"]))
            size.setObjectName("keycap")
            if choices is not None:
                caption = "BF16" if spec["precision"] == "bf16" else tr("4-bit")
                if mixed:
                    caption += " · " + tr("Advanced" if key in ADVANCED else "Recommended")
                button = QPushButton(caption)
                button.setObjectName("precision")
                button.setCheckable(True)
                button.setAccessibleName(tr("Precision for {0} · {1}", name, caption))
                choices.addButton(button)
                self.buttons[key] = button
                heading.addWidget(button)
                button.toggled.connect(package.setVisible)
                button.toggled.connect(size.setVisible)
                package.hide()
                size.hide()
            sizes.append(size)
        for size in sizes:
            heading.addWidget(size)

    def update_precision(self, installed, workers, reset):
        if not self.buttons:
            return
        for spec in self.specs:
            key = spec["id"]
            button = self.buttons[key]
            if key in workers:
                button.setIcon(icon("downloads", LILAC))
                state = tr("Downloading…")
            elif key in installed:
                button.setIcon(icon("check", LILAC))
                state = tr("Installed")
            else:
                button.setIcon(QIcon())
                state = tr("Not downloaded")
            button.setToolTip(f"{purpose(spec)}\n{state} · {spec['bytes'] / 1024**3:,.2f} GiB")
        if reset:
            # Prefer an active download, then a local copy. Never change the user's
            # choice in response to a background progress update.
            key = min(self.buttons, key=lambda k: (k not in workers, k not in installed))
            self.buttons[key].setChecked(True)


class ModelLibrary(QWidget):
    def __init__(self, store, controller, use_model, parent=None, *, deferred=False):
        super().__init__(parent)
        self.store, self.controller, self.use_model = store, controller, use_model
        self.ready = False
        if not deferred:
            self.build()

    def build(self):
        store, controller = self.store, self.controller
        self.setObjectName("modelLibrary")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        folder = QHBoxLayout()
        folder.addWidget(QLabel(tr("Model storage")))
        self.folder = QLineEdit(str(storage_folder(store)))
        self.folder.setReadOnly(True)
        folder.addWidget(self.folder, 1)
        choose = decorate(QPushButton(tr("Choose folder…")), "folder")
        choose.clicked.connect(self.choose_folder)
        folder.addWidget(choose)
        if components.managed():
            self.components_button = decorate(QPushButton(tr("Components…")), "models", LILAC)
            self.components_button.setObjectName("secondary")
            self.components_button.clicked.connect(self.open_components)
            folder.addWidget(self.components_button)
        layout.addLayout(folder)
        note = QLabel(tr("Set up an engine once, then download the models you need. Sizes below are for model files."
                         if components.managed() else
                         "Downloads are verified and run locally. Sizes show storage space. Select Use to apply a model to new jobs."
                         if dependencies.local_models_available() else
                         "Lightweight setup. Run setup.ps1 or use the full build to run speech and translation models."))
        note.setWordWrap(True)
        note.setObjectName("muted")
        layout.addWidget(note)
        self.tabs = QTabWidget()
        self.controls = {}
        self.cards = []
        self.specs = {}
        self.speech_groups = {}
        self.model_root = None
        self.hints = {}
        self._probe = None
        for task, title in [
            ("speech", "Speech models"),
            ("translation", "Translation models"),
            ("alignment", "Alignment models"),
        ]:
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            body = QWidget()
            rows = QVBoxLayout(body)
            rows.setContentsMargins(0, 0, 6, 0)
            rows.setSpacing(10)
            scroll.setWidget(body)
            glyph = {"speech": "captions", "translation": "translate", "alignment": "pulse"}[task]
            self.tabs.addTab(scroll, icon(glyph, LILAC, 16), tr(title))
            if task != "alignment":
                header = QHBoxLayout()
                if task == "speech":
                    categories = QButtonGroup(self)
                    self.recommended = QPushButton(tr("Recommended"))
                    self.advanced = QPushButton(tr("Advanced"))
                    for button in (self.recommended, self.advanced):
                        button.setCheckable(True)
                        categories.addButton(button)
                        header.addWidget(button)
                hint = _label(tr("Checking hardware…"), "muted")
                hint.setToolTip(tr("Suggestions use total memory. Available memory and engine support may vary."))
                header.addWidget(hint, 1)
                if task == "speech":
                    advanced_hint = _label(tr("Choose a smaller CPU model, English-only speech or a larger ARK model."), "muted")
                    header.addWidget(advanced_hint, 1)
                    self.advanced.toggled.connect(hint.setHidden)
                    self.advanced.toggled.connect(advanced_hint.setVisible)
                    advanced_hint.hide()
                self.hints[task] = hint
                rows.addLayout(header)
            families = {}
            for spec in model_choices(task):
                self.specs[spec["id"]] = spec
                families.setdefault(spec.get("family", spec["id"]), []).append(spec)
            for specs in families.values():
                card = ModelCard(specs, self)
                self.cards.append(card)
                rows.addWidget(card)
                if task == "speech":
                    category = self.advanced if specs[0]["id"] in ADVANCED else self.recommended
                    self.speech_groups.setdefault(category, set()).update(spec["id"] for spec in specs)
                    category.toggled.connect(card.setVisible)
                    card.hide()
            rows.addStretch()
        self.recommended.setChecked(True)
        layout.addWidget(self.tabs)
        controller.models_changed.connect(self.refresh)
        controller.changed.connect(self._check_usage)
        self.ready = True
        self.refresh()
        if self.isVisible():
            self._check_hardware()

    def showEvent(self, event):
        super().showEvent(event)
        self._check_hardware()

    def _check_hardware(self):
        if self.ready and self._probe is None:
            self._probe = HardwareProbe()
            self._probe.finished.connect(self._show_guidance)
            QThreadPool.globalInstance().start(self._probe.run)

    @Slot(dict)
    def _show_guidance(self, snapshot):
        speech, translation = hardware_guidance(snapshot)
        self.hints["speech"].setText(speech)
        self.hints["translation"].setText(translation)

    def add_package_actions(self, spec, rows):
        controller, identifier = self.controller, spec["id"]
        state = _label("", "modelStatus")
        bar = QProgressBar()
        rows.addWidget(bar)
        actions = QHBoxLayout()
        actions.addWidget(state, 1)
        download = decorate(QPushButton(tr("Download")), "downloads", INK)
        download.setObjectName("primary")
        download.clicked.connect(lambda _, key=identifier: controller.start_model_download(key))
        repair = QPushButton(tr("Repair / retry"))
        repair.clicked.connect(lambda _, key=identifier: controller.start_model_download(key))
        cancel = QPushButton(tr("Cancel download"))
        cancel.clicked.connect(lambda _, key=identifier: controller.cancel_model_download(key))
        use = decorate(QPushButton(tr("Use")), "check", INK)
        use.setObjectName("primary")
        if spec.get("download_only", False):
            use.setToolTip(tr("This package can be downloaded, but its inference runtime is not bundled."))
        use.clicked.connect(lambda _, key=identifier: self.select_model(key))
        open_folder = decorate(QPushButton(tr("Open folder")), "folder")
        open_folder.clicked.connect(lambda _, key=identifier: self.open_folder(key))
        remove = QPushButton(tr("Remove"))
        remove.clicked.connect(lambda _, key=identifier: self.remove(key))
        for control in (remove, repair, open_folder, cancel, download, use):
            actions.addWidget(control)
        rows.addLayout(actions)
        self.controls[identifier] = (state, bar, download, repair, cancel, use, remove, open_folder)

    def open_components(self):
        from .component_ui import ComponentDialog

        dialog = ComponentDialog(self.controller, self)
        dialog.exec()
        dialog.deleteLater()

    def _check_usage(self):
        if self._caption_id != self.controller.caption_id:
            self.refresh()

    def refresh(self):
        self._caption_id = self.controller.caption_id
        in_use_models = self.controller.models_in_use()
        root = storage_folder(self.store)
        managed = components.managed()
        available = managed or dependencies.local_models_available()
        active = components.installed() if managed else ()
        installed_keys = set()
        for key, spec in self.specs.items():
            state, bar, download, repair, cancel, use, remove, open_folder = self.controls[key]
            installed = is_ready(root, spec)
            if installed:
                installed_keys.add(key)
            busy = key in self.controller.model_workers
            missing = components.missing(spec, active=active) if managed else ""
            in_use = key in in_use_models
            progress = self.controller.model_states.get(key, {})
            text = model_state(root, spec, self.controller.model_workers, self.controller.model_states,
                               installed=installed)
            state.setText(
                tr(text) + (f"\n{progress['message']}" if progress.get("message") else "")
            )
            if missing and not busy:
                state.setText(tr("{0}  ·  Needs {1}", tr(text), tr(components.TITLES[components.VARIANTS[missing]])))
            state.setToolTip(tr('Installed revision: {0}\nStorage: {1}', spec['revision'] if installed else '—', model_path(root, spec)))
            ready = installed and not busy and not missing
            if state.property("ready") != ready:
                state.setProperty("ready", ready)
                state.style().unpolish(state)
                state.style().polish(state)
            total = progress.get("total") or spec["bytes"]
            bar.setValue(100 if installed and not busy else int(progress.get("bytes", 0) / total * 100))
            bar.setVisible(busy or text == "Retry / resume")
            bar.setFormat("%p%")
            download.setText(
                tr("Downloading…" if busy else "Resume download" if text == "Retry / resume" else "Download")
            )
            if missing and not busy:
                download.setText(tr("Set up…"))
            download.setEnabled(available and (not installed or bool(missing)) and not busy and not in_use)
            repair.setEnabled(available and not busy and not in_use)
            cancel.setEnabled(busy)
            use.setEnabled(available and ready and not spec.get("download_only", False))
            if not available:
                for control in (download, repair, use):
                    control.setToolTip(tr(dependencies.LOCAL_MODELS_NOTICE))
            open_folder.setEnabled(installed and not busy)
            has_files = installed or (root / key).exists() or (root / ".staging" / key).exists()
            remove.setEnabled(has_files and not busy and not in_use)
            download.setVisible((not installed or bool(missing)) and not busy)
            cancel.setVisible(busy)
            repair.setVisible(has_files and not busy and not missing and text != "Retry / resume")
            open_folder.setVisible(installed and not busy)
            remove.setVisible(has_files and not busy)
            use.setVisible(ready)
        workers = self.controller.model_workers
        for card in self.cards:
            card.update_precision(installed_keys, workers, root != self.model_root)
        self.model_root = root
        for button, keys in self.speech_groups.items():
            busy = not keys.isdisjoint(workers)
            button.setIcon(icon("downloads", LILAC) if busy else QIcon())

    def select_model(self, key):
        if components.issue(key) or not is_ready(storage_folder(self.store), model_spec(key)):
            return
        self.use_model(key)

    def open_folder(self, key):
        spec = model_spec(key)
        root = storage_folder(self.store)
        if is_ready(root, spec):
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(model_path(root, spec))))

    def remove(self, key):
        try:
            self.controller.remove_model(key)
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, tr("Cannot remove model"), tr(str(exc)))
        self.refresh()

    def choose_folder(self):
        if self.controller.caption_id or self.controller.model_workers:
            QMessageBox.information(
                self,
                tr("Model storage in use"),
                tr("Wait for model downloads and captioning to finish before changing storage."),
            )
            return
        selected = QFileDialog.getExistingDirectory(self, tr("Choose model storage"), self.folder.text())
        if selected:
            self.store.set_preference("model_folder", str(Path(selected).resolve()))
            self.controller.model_states.clear()
            self.folder.setText(selected)
            self.controller.models_changed.emit()


class ModelManager(QDialog):
    """Modal library used by per-item settings and isolated developer checks."""

    def __init__(self, store, controller, use_model, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Models"))
        self.resize(960, 720)
        layout = QVBoxLayout(self)

        def select(key):
            use_model(key)
            self.accept()

        self.library = ModelLibrary(store, controller, select, self)
        layout.addWidget(self.library)
        self.controls, self.tabs = self.library.controls, self.library.tabs
        self.refresh, self.select_model = self.library.refresh, self.library.select_model
        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(self.reject)
        layout.addWidget(close)


class CaptionEditor(QDialog):
    def __init__(self, job, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Correct captions — " + job["title"]))
        self.resize(1050, 680)
        self.job = job
        layout = QVBoxLayout(self)
        note = QLabel(
            tr("Edit source text, timing, or cue language overrides. Source edits mark translations stale. Manual target edits survive regeneration. Re-export preserves prior files.")
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        self.tabs = QTabWidget()
        self.tables = {}
        tracks = job.get("tracks", []) or [
            {
                "language": job.get("caption_language_result") or job["settings"]["caption_language"],
                "role": "source",
                "cues_path": job["cues_path"],
                "status": "complete",
            }
        ]
        source_track = next(track for track in tracks if track["role"] == "source")
        source = json.loads(Path(source_track["cues_path"]).read_text(encoding="utf-8"))
        source_by_id = {cue.get("id", str(index)): cue for index, cue in enumerate(source)}
        self.original = {}
        for track in tracks:
            path = Path(track.get("cues_path") or "")
            if not path.is_file() or track["role"] == "bilingual":
                continue
            cues = json.loads(path.read_text(encoding="utf-8"))
            self.original[track["language"]] = cues
            table = EmptyStateTable(len(cues), 6)
            table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
            table.verticalHeader().setVisible(False)
            table.verticalHeader().setDefaultSectionSize(56)
            table.setAlternatingRowColors(True)
            table.setHorizontalHeaderLabels(
                texts(["Start", "End", "Cue source language", "Source text", "Text", "Readability"])
            )
            table.setEditTriggers(
                QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed
            )
            for column, width in [(0, 65), (1, 65), (2, 165), (5, 100)]:
                table.setColumnWidth(column, width)
            for column in (3, 4):
                table.horizontalHeader().setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch)
            for row, cue in enumerate(cues):
                original = source_by_id.get(cue.get("id", str(row)), cue)
                warning = (
                    "Long cue"
                    if cue["end"] - cue["start"] > job["settings"].get("caption_max_duration", 6)
                    or len(cue["text"].splitlines()) > 2
                    else ""
                )
                values = [
                    cue["start"],
                    cue["end"],
                    cue.get("language", "") if track["role"] == "source" else original.get("language", ""),
                    original["text"],
                    cue["text"],
                    warning,
                ]
                for col, value in enumerate(values):
                    item = QTableWidgetItem(str(value))
                    item.setData(Qt.ItemDataRole.UserRole, row)
                    if col in {3, 5} or (track["role"] == "target" and col in {0, 1, 2}):
                        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    table.setItem(row, col, item)
            self.tables[track["language"]] = (table, track["role"])
            store = panel_store(parent)
            TableLayout(table, store, "caption_editor", normal_height=56)
            order = RowOrder(table, store, "caption_editor_" + track["language"])
            order.reset()
            self.tabs.addTab(table, tr(track["language"] + " · " + track["status"]))
        self.table = next(iter(self.tables.values()))[0]
        layout.addWidget(self.tabs)
        self.error = QLabel()
        self.error.setWordWrap(True)
        layout.addWidget(self.error)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(tr(QDialogButtonBox.StandardButton.Save)).setText(tr("Re-export"))
        buttons.accepted.connect(self.validate)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def cues(self):
        result = {}
        for language, (table, role) in self.tables.items():
            cues = []
            for row in range(table.rowCount()):
                cue = {
                    **self.original[language][table.item(row, 0).data(Qt.ItemDataRole.UserRole)],
                    "start": float(table.item(row, 0).text()),
                    "end": float(table.item(row, 1).text()),
                    "text": table.item(row, 4).text(),
                }
                if role == "source":
                    override = table.item(row, 2).text().strip()
                    if override:
                        from .languages import model_language

                        model_language(override)
                        cue["language"] = override
                    else:
                        cue.pop("language", None)
                cues.append(cue)
            result[language] = sorted(cues, key=lambda cue: (cue["start"], cue["end"]))
        return result

    def validate(self):
        try:
            for cues in self.cues().values():
                validate_cues(cues)
        except (ValueError, KeyError) as exc:
            self.error.setText(str(exc))
            return
        self.accept()
