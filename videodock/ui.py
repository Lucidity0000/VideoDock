from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, QSignalBlocker, Qt, QThreadPool, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QAction, QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
)

from . import __version__, components, dependencies
from .caption_models import model_spec, storage_folder
from .caption_ui import CaptionEditor, ModelLibrary
from .controller import QueueController, WorkerProcess
from .dependencies import dependency_report
from .i18n import configure, texts, tr
from .icons import INK, LILAC, MUTED, decorate, icon
from .layouts import CollapsiblePane, TableLayout
from .library import matches_record
from .library_ui import LibraryPage, SearchFilters
from .link_input import DownloadSurface, LinkInput
from .media import check_destination
from .model_ui import populate_selector, refresh_download, refresh_selector
from .models import (
    ACTIVE,
    PENDING,
    DownloadSettings,
    canonical_web_url,
    parse_intervals,
    parse_urls,
)
from .players import PlayerControls
from .preview_ui import PreviewRows
from .queue_page import QueuePage
from .queue_table import STAGES, QueueTable, settings_indicator
from .record_models import HistoryModel
from .resources import ResourceMonitor
from .saved_lists_ui import PlaylistUpdateDialog, SavedListEditor, SaveListDialog
from .shell import WindowShell, shortcut
from .store import Store
from .table_order import RowOrder
from .theme import STYLE, apply_palette
from .translation_ui import TranslationPanel
from .widgets import ElidedLabel, RecordTable, duration_text, run_dialog


def label(text: str, name: str = "") -> QLabel:
    result = QLabel(tr(text))
    result.setTextFormat(Qt.TextFormat.PlainText)
    if name:
        result.setObjectName(name)
    result.setWordWrap(True)
    return result


def button(text: str, callback, primary=False, *, glyph="", style="") -> QPushButton:
    result = QPushButton(tr(text))
    result.setCursor(Qt.CursorShape.PointingHandCursor)
    if primary or style:
        result.setObjectName("primary" if primary else style)
    if glyph:
        decorate(result, glyph, INK if primary else LILAC if style == "secondary" else MUTED)
    result.clicked.connect(callback)
    return result


def playlist_picker(name: str) -> QComboBox:
    """Keep a long playlist title from setting the minimum width of Downloads."""
    picker = QComboBox()
    picker.setAccessibleName(tr(name))
    picker.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    picker.setMinimumContentsLength(8)
    return picker


def table(model):
    result = RecordTable(model)
    result.setAlternatingRowColors(True)
    result.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    result.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
    result.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    result.setShowGrid(False)
    result.setWordWrap(False)
    result.verticalHeader().setVisible(False)
    result.verticalHeader().setDefaultSectionSize(39)
    result.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    return result


class SettingsPanel(QFrame):
    download_model = Signal(str)

    def __init__(self, settings: DownloadSettings, parent=None):
        super().__init__(parent)
        self.setObjectName("card")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        self.pages = QTabWidget()
        layout.addWidget(self.pages)
        self.model_root = None
        self.model_workers = {}
        self.model_states = {}
        self.format = QComboBox()
        for fmt, description in [
            ("mp4", "MP4 · video"),
            ("webm", "WebM · video"),
            ("mp3", "MP3 · audio"),
            ("m4a", "M4A · audio"),
        ]:
            self.format.addItem(tr(description), fmt)
        self.height = QComboBox()
        for height in [0, 4320, 2160, 1440, 1080, 720, 480, 360, 240, 144]:
            self.height.addItem(tr("Best available" if not height else f"{height}p"), height)
        self.bitrate = QComboBox()
        for bitrate in [96, 128, 192, 256, 320]:
            self.bitrate.addItem(tr('{0} kbps', bitrate), bitrate)
        self.mode = QComboBox()
        for value, title in [
            ("none", "No captions"),
            ("sidecar", "Save separate files"),
            ("embed", "Embed + save separate files"),
            ("burn", "Burn into video + save files"),
        ]:
            self.mode.addItem(tr(title), value)
        self.source = QComboBox()
        self.source.addItem(tr("Creator-provided"), "creator")
        self.source.addItem(tr("Automatic (YouTube)"), "auto")
        self.source.addItem(tr("Local model"), "local")
        self.source.addItem(tr("YouTube creator → local fallback"), "fallback_creator")
        self.source.addItem(tr("YouTube automatic → local fallback"), "fallback_auto")
        self.source.addItem(tr("Off"), "off")
        self.source.addItem(tr("Imported SRT/VTT"), "import")
        self.local_model = QComboBox()
        populate_selector(self.local_model, "speech")
        self.alignment_model = QComboBox()
        self.alignment_model.addItem(tr("Off · model timestamps / estimated timing"), "")
        populate_selector(self.alignment_model, "alignment")
        self.spoken = QComboBox()
        self.spoken.setEditable(True)
        self.spoken.addItems(texts(["auto", "en", "zh", "ja", "ko", "es", "fr", "de", "it", "pt", "ru", "ar", "hi"]))
        self.device = QComboBox()
        self.device.addItem(tr("CPU"), "cpu")
        self.device.addItem(tr("NVIDIA GPU · CUDA"), "cuda")
        self.offload = QComboBox()
        self.offload.addItem(tr("Automatic · GPU, then RAM / disk"), "auto")
        self.offload.addItem(tr("GPU only · no weight offloading"), "gpu_only")
        self.gpu_layers = QSpinBox()
        self.gpu_layers.setRange(-1, 999)
        self.gpu_layers.setSpecialValueText(tr("Automatic"))
        self.vram_budget, self.ram_budget = QSpinBox(), QSpinBox()
        for control in (self.vram_budget, self.ram_budget):
            control.setRange(0, 1048576)
            control.setSpecialValueText(tr("Automatic"))
            control.setSuffix(tr(" MiB"))
            control.setSingleStep(256)
        for combo in [self.source, self.local_model, self.spoken, self.device]:
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(14)
        self.cpu_fallback = QCheckBox(tr("Use CPU if GPU is unavailable"))
        self.fallback_model = QComboBox()
        self.fallback_model.addItem(tr("Off · report failed speech segments"), "")
        populate_selector(self.fallback_model, "speech")
        self.retry_checks = {}
        for key, title in (("network", "Connection failures / timeouts"), ("rate_limit", "HTTP 429 rate limits"), ("server", "HTTP 500 / 502 / 503 / 504")):
            self.retry_checks[key] = QCheckBox(tr(title))
        self.retry_limit = QSpinBox()
        self.retry_limit.setRange(0, 10)
        self.retry_delay = QSpinBox()
        self.retry_delay.setRange(1, 3600)
        self.retry_delay.setSuffix(tr(" seconds"))
        self.line_length = QSpinBox()
        self.line_length.setRange(20, 100)
        self.cue_duration = QSpinBox()
        self.cue_duration.setRange(2, 15)
        self.cue_duration.setSuffix(tr(" seconds"))
        self.language = QComboBox()
        self.language.setEditable(True)
        self.language.addItem(tr("en"))
        self.language.setToolTip(
            tr("Exact source language code. Inspect a selected video to see available languages.")
        )
        self.chinese = QComboBox()
        for text, value in [
            ("Keep original script", "original"),
            ("Simplified Chinese · 简体", "zh-Hans"),
            ("Traditional Chinese · 繁體", "zh-Hant"),
        ]:
            self.chinese.addItem(tr(text), value)
        self.caption_format = QComboBox()
        self.caption_format.addItems(texts(["SRT", "VTT"]))
        self.convert = QCheckBox(tr("Convert incompatible streams"))
        self.convert.setToolTip(tr("FFmpeg encodes incompatible codecs. This can take longer than downloading."))
        self.convert.setChecked(settings.allow_conversion)
        self.template = QLineEdit(settings.filename_template)
        self.template.setToolTip(tr("Filename only; include %(id)s. Example: %(title).160s [%(id)s]"))
        media, form = self._page("Media", "Output format and filenames")
        self._rows(form, [("Format", self.format), ("Resolution limit", self.height),
                          ("Audio quality", self.bitrate), ("Filename", self.template)])
        form.addRow(tr(""), self.convert)
        form.addRow(tr(""), label(tr("Audio downloads save captions as separate files."), "muted"))
        form.addRow(label(tr("Automatic retries (initially off)"), "section"))
        for control in self.retry_checks.values():
            form.addRow(tr(""), control)
        self._rows(form, [("Maximum retries per stage", self.retry_limit), ("Initial delay (exponential backoff)", self.retry_delay)])
        captions, form = self._page("Captions", "Source and subtitle files")
        self._rows(form, [("Captions", self.mode), ("Caption source", self.source),
                          ("YouTube language", self.language), ("Caption file", self.caption_format),
                          ("Chinese script", self.chinese)])
        form.addRow(label(tr("Local speech recognition"), "section"))
        self._rows(form, [("Speech model", self.local_model)])
        self.model_status = label(tr(""), "modelStatus")
        self.download_button = button(tr("Download selected model"), self._download_speech)
        form.addRow(tr(""), self._model_row(self.model_status, self.download_button))
        self._rows(form, [("Word alignment", self.alignment_model)])
        self.alignment_status = label(tr(""), "modelStatus")
        self.alignment_download = button(tr("Download selected model"), self._download_alignment)
        form.addRow(tr(""), self._model_row(self.alignment_status, self.alignment_download))
        self._rows(form, [("Spoken language", self.spoken), ("Inference device", self.device)])
        form.addRow(tr(""), self.cpu_fallback)
        form.addRow(label(tr("Model memory placement"), "section"))
        self._rows(form, [("GPU offloading", self.offload), ("Index GGUF GPU layers", self.gpu_layers),
                          ("VRAM placement budget", self.vram_budget), ("RAM weight budget", self.ram_budget)])
        form.addRow(tr(""), label(tr("Original-weight models use GPU/RAM budgets for weight placement. Index GGUF supports automatic VRAM fitting or an explicit layer count (0 uses CPU). RAM budget applies only to original weights. Whisper, M2M100 and Qwen GGUF use their selected device without these placement controls. Budgets leave runtime overhead and are not process memory limits."), "muted"))
        self._rows(form, [("Failed segment fallback", self.fallback_model)])
        form.addRow(tr(""), label(tr("Retries only failed 30-second speech segments with the selected installed model. Completed segments are checkpointed. No model is downloaded automatically."), "muted"))
        form.addRow(tr(""), label(tr("Install and select models on the Models page. ARK needs an explicit spoken language for translation or alignment."), "muted"))
        form.addRow(label(tr("Cue timing and readability"), "section"))
        self._rows(form, [("Characters per line", self.line_length), ("Maximum cue duration", self.cue_duration)])
        self.availability = label(tr("Inspect a video to see available resolutions and captions."), "muted")
        form.addRow(tr(""), self.availability)
        self.translation_panel = TranslationPanel()
        self.translation_panel.download_model.connect(self.download_model)
        self.translation_panel.enabled.toggled.connect(self._translation_changed)
        self._add_page(self.translation_panel, "Translation")
        self._add_page(self.translation_panel.style_panel, "Subtitle style")
        self.details: dict | None = None
        self.load(settings)
        self.format.currentIndexChanged.connect(self._enabled)
        self.mode.currentIndexChanged.connect(self._enabled)
        self.source.currentIndexChanged.connect(self._languages)
        self.source.currentIndexChanged.connect(self._source_changed)
        self.device.currentIndexChanged.connect(self._device_changed)
        self.cpu_fallback.toggled.connect(self._device_changed)
        self.local_model.currentIndexChanged.connect(self.refresh_models)
        self.alignment_model.currentIndexChanged.connect(self.refresh_models)
        self.fallback_model.currentIndexChanged.connect(self.refresh_models)
        self.language.currentTextChanged.connect(self._availability)
        self._enabled()
        self._languages()

    @Slot()
    def _download_speech(self):
        self.download_model.emit(self.local_model.currentData())

    @Slot()
    def _download_alignment(self):
        self.download_model.emit(self.alignment_model.currentData())

    @staticmethod
    def _rows(form, rows):
        for title, control in rows:
            form.addRow(tr(title), control)
            control.setAccessibleName(tr(title))
            if isinstance(control, QComboBox):
                control.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
                control.setMinimumContentsLength(16)

    @staticmethod
    def _model_row(status, download):
        row = QHBoxLayout()
        row.addWidget(status, 1)
        row.addWidget(download)
        return row

    def _add_page(self, body, title):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(body)
        glyph = {"Media": "film", "Captions": "captions", "Translation": "translate", "Subtitle style": "style"}[title]
        self.pages.addTab(scroll, icon(glyph, LILAC, 16), tr(title))

    def _page(self, title, heading):
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.addWidget(label(tr(heading), "section"))
        form = QFormLayout()
        form.setVerticalSpacing(12)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        layout.addLayout(form)
        layout.addStretch()
        self._add_page(body, title)
        return body, form

    def refresh_models(self, root=None, workers=None, states=None):
        if root is None and hasattr(self, "model_store"):
            root = storage_folder(self.model_store)
            workers, states = self.model_controller.model_workers, self.model_controller.model_states
        if isinstance(root, Path):
            self.model_root = root
            self.model_workers = workers if workers is not None else {}
            self.model_states = states if states is not None else {}
        if self.model_root is None:
            return
        device = self.engine_settings()
        self.translation_panel.engine_settings = device
        for combo, status, download in [(self.local_model, self.model_status, self.download_button),
                                        (self.alignment_model, self.alignment_status, self.alignment_download)]:
            refresh_selector(combo, self.model_root, self.model_workers, self.model_states)
            refresh_download(combo, status, download, self.model_root, self.model_workers, self.model_states,
                             settings=device)
        self.translation_panel.refresh_model(self.model_root, self.model_workers, self.model_states)
        refresh_selector(self.fallback_model, self.model_root, self.model_workers, self.model_states)

    def engine_settings(self):
        # The engine can be installed before the rest of the form is complete.
        return DownloadSettings(caption_device=self.device.currentData(), cpu_fallback=self.cpu_fallback.isChecked())

    @Slot(str)
    def request_model(self, key):
        self.model_controller.start_model_download(key, self.engine_settings())

    def bind_models(self, store, controller):
        self.model_store, self.model_controller = store, controller
        self.download_model.connect(self.request_model)
        controller.models_changed.connect(self.refresh_models)
        self.refresh_models()

    def load(self, settings: DownloadSettings):
        for combo, value in [
            (self.format, settings.format),
            (self.height, settings.height),
            (self.bitrate, settings.audio_bitrate),
            (self.mode, settings.caption_mode),
            (self.source, settings.caption_source),
            (self.local_model, settings.caption_model),
            (self.alignment_model, settings.alignment_model),
            (self.fallback_model, settings.fallback_model),
            (self.device, settings.caption_device),
            (self.chinese, settings.chinese_script),
        ]:
            combo.setCurrentIndex(max(0, combo.findData(value)))
        self.preferred_language = settings.caption_language
        if self.language.isEditable():
            self.language.setCurrentText(settings.caption_language)
        self.caption_format.setCurrentText(settings.caption_format.upper())
        self.convert.setChecked(settings.allow_conversion)
        self.template.setText(settings.filename_template)
        self.spoken.setCurrentText(settings.spoken_language)
        self.cpu_fallback.setChecked(settings.cpu_fallback)
        self.offload.setCurrentIndex(self.offload.findData(settings.gpu_offload))
        self.gpu_layers.setValue(settings.gpu_layers)
        self.vram_budget.setValue(settings.vram_budget_mb)
        self.ram_budget.setValue(settings.ram_budget_mb)
        for key, control in self.retry_checks.items():
            control.setChecked(key in settings.retry_categories)
        self.retry_limit.setValue(settings.retry_limit)
        self.retry_delay.setValue(settings.retry_delay)
        self.line_length.setValue(settings.caption_line_length)
        self.cue_duration.setValue(settings.caption_max_duration)
        self.translation_panel.load(settings)
        self.refresh_models()

    def settings(self) -> DownloadSettings:
        language = self.language.currentText().strip()
        if not self.language.isEditable():
            # A flat playlist entry has no language metadata until inspected.
            # Never persist the localized placeholder as a language code.
            language = "" if (self.details or {}).get("detailed") else self.preferred_language
        result = DownloadSettings(
            format=self.format.currentData(),
            height=self.height.currentData(),
            audio_bitrate=self.bitrate.currentData(),
            caption_mode="none" if self.source.currentData() == "off" else self.mode.currentData(),
            caption_source=self.source.currentData(),
            caption_language=language,
            caption_format=self.caption_format.currentText().lower(),
            allow_conversion=self.convert.isChecked(),
            filename_template=self.template.text().strip(),
            caption_model=self.local_model.currentData(),
            alignment_model=self.alignment_model.currentData(),
            spoken_language=self.spoken.currentText().strip().lower(),
            caption_device=self.device.currentData(),
            cpu_fallback=self.cpu_fallback.isChecked(),
            gpu_offload=self.offload.currentData(),
            gpu_layers=self.gpu_layers.value(),
            vram_budget_mb=self.vram_budget.value(),
            ram_budget_mb=self.ram_budget.value(),
            fallback_model=self.fallback_model.currentData(),
            retry_categories=tuple(key for key, control in self.retry_checks.items() if control.isChecked()),
            retry_limit=self.retry_limit.value(),
            retry_delay=self.retry_delay.value(),
            caption_line_length=self.line_length.value(),
            caption_max_duration=self.cue_duration.value(),
            chinese_script=self.chinese.currentData(),
            **self.translation_panel.settings(),
        )
        result.validate()
        return result

    def _enabled(self):
        audio = self.format.currentData() in {"mp3", "m4a"}
        self.height.setEnabled(not audio)
        self.bitrate.setEnabled(audio)
        model = self.mode.model()
        for index in [2, 3]:
            model.item(index).setEnabled(not audio)
        if audio and self.mode.currentData() in {"embed", "burn"}:
            self.mode.setCurrentIndex(1)
        captions = self.mode.currentData() != "none" and self.source.currentData() != "off"
        self.mode.setEnabled(self.source.currentData() != "off")
        for widget in [self.language, self.caption_format, self.chinese]:
            widget.setEnabled(captions)
        local = captions and self.source.currentData() in {"local", "fallback_creator", "fallback_auto"}
        for widget in [
            self.local_model,
            self.alignment_model,
            self.spoken,
            self.device,
            self.cpu_fallback,
            self.line_length,
            self.cue_duration,
        ]:
            widget.setEnabled(local)
        self.language.setEnabled(captions and self.source.currentData() != "local" and self.language.isEditable())
        inference = local or (captions and self.translation_panel.enabled.isChecked())
        for widget in [self.device, self.cpu_fallback, self.line_length]:
            widget.setEnabled(inference)
        for widget in [self.offload, self.gpu_layers, self.vram_budget, self.ram_budget]:
            widget.setEnabled(inference)
        self.alignment_model.setEnabled(captions and self.source.currentData() != "import")
        self.translation_panel.set_caption_mode(self.mode.currentData(), self.source.currentData())
        self._availability()

    def _source_changed(self):
        if (
            self.source.currentData() in {"local", "fallback_creator", "fallback_auto", "import"}
            and self.mode.currentData() == "none"
        ):
            self.mode.setCurrentIndex(1)
        self._enabled()

    def _translation_changed(self):
        if self.translation_panel.enabled.isChecked() and self.mode.currentData() == "none":
            self.mode.setCurrentIndex(1)
        self._enabled()

    def _device_changed(self):
        self._enabled()
        if components.managed():
            self.refresh_models()

    def use_model(self, key):
        spec = model_spec(key)
        if spec.get("format") or components.managed():
            gpu = not components.managed() or components.required(spec, cuda=True) in components.installed()
            self.device.blockSignals(True)
            self.device.setCurrentIndex(self.device.findData("cuda" if gpu else "cpu"))
            self.device.blockSignals(False)
        if spec.get("task") == "translation":
            self.translation_panel.model.setCurrentIndex(self.translation_panel.model.findData(key))
            self.translation_panel.enabled.setChecked(True)
        elif spec.get("task") == "alignment":
            self.alignment_model.setCurrentIndex(self.alignment_model.findData(key))
            if self.mode.currentData() == "none":
                self.mode.setCurrentIndex(self.mode.findData("sidecar"))
        else:
            self.local_model.setCurrentIndex(self.local_model.findData(key))
            self.source.setCurrentIndex(self.source.findData("local"))
        self._enabled()

    def set_details(self, details: dict | None):
        self.details = details
        self._languages()

    def _languages(self):
        if self.language.isEditable() and self.language.currentText().strip():
            self.preferred_language = self.language.currentText().strip()
        self.language.blockSignals(True)
        self.language.clear()
        languages = []
        if self.details:
            source = self.source.currentData().removeprefix("fallback_")
            languages = self.details.get("captions", {}).get(source, [])
        self.language.setEditable(bool(languages))
        if languages:
            self.language.addItems(languages)
            self.language.setCurrentText(self.preferred_language or languages[0])
        else:
            self.language.addItem(tr("N/A"), "")
        self.language.blockSignals(False)
        self._availability()
        self._enabled()

    def _availability(self):
        if not self.details or not self.details.get("detailed"):
            self.availability.setText(
                tr("Select a video and click Inspect selected for available resolutions and captions.")
            )
            return
        heights = ", ".join(f"{height}p" for height in self.details.get("heights", [])) or "No video streams"
        source = self.source.currentData().removeprefix("fallback_")
        languages = self.details.get("captions", {}).get(source, [])
        text = f"Available video: {heights}.\n{len(languages)} caption languages from this source."
        if self.source.currentData() == "local":
            text = f"Available video: {heights}.\nGenerate same-language captions locally from audio."
        elif (
            self.source.currentData().startswith("fallback_") and self.language.currentText() not in languages
        ):
            text += "\nSelected YouTube language is missing; local transcription will be used."
        elif (
            self.mode.currentData() != "none"
            and self.source.currentData() != "off"
            and self.language.currentText() not in languages
        ):
            text += f"\n⚠ {self.language.currentText()} captions are unavailable for this video."
        if self.format.currentData() in {"mp3", "m4a"}:
            text += "\nAudio captions are saved as separate files."
        self.availability.setText(text)


class OverrideDialog(QDialog):
    def __init__(self, settings: DownloadSettings, item: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Item settings — " + item["title"]))
        self.resize(760, 720)
        layout = QVBoxLayout(self)
        self.panel = SettingsPanel(settings)
        if parent:
            self.panel.bind_models(parent.store, parent.controller)
        self.panel.set_details(item)
        layout.addWidget(self.panel)
        if parent:
            self.preset_button = button(tr("Settings presets / backup…"), self.load_preset)
            layout.addWidget(self.preset_button)
        controls = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        controls.accepted.connect(self.validate)
        controls.rejected.connect(self.reject)
        layout.addWidget(controls)

    def load_preset(self):
        from .presets_ui import PresetDialog
        dialog = PresetDialog(self.parent(), target_panel=self.panel)
        dialog.exec()
        dialog.deleteLater()

    def validate(self):
        try:
            self.panel.settings()
        except ValueError as exc:
            QMessageBox.warning(self, tr("Check item settings"), tr(str(exc)))
            return
        self.accept()


class DependencyProbe(QObject):
    """Probe local tools without blocking navigation on a slow executable."""

    finished = Signal(str)
    cancelled = False

    def run(self):
        try:
            result = "\n".join(f"{key}    {value}" for key, value in dependency_report().items())
        except Exception as error:
            result = str(error)
        if not self.cancelled:
            self.finished.emit(result)


class _PageControl:
    """Build the tab on direct access too. Its widgets then shadow these descriptors."""

    def __init__(self, build):
        self.build = build

    def __set_name__(self, owner, name):
        self.name = name

    def __get__(self, window, owner=None):
        if window is None:
            return self
        self.build(window)
        return vars(window)[self.name]


class MainWindow(QMainWindow):
    def __init__(self, store: Store):
        super().__init__()
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.store = store
        configure(store.preference("interface_language", "en"))
        self.controller = QueueController(store, self)
        self._settings_panel = None
        self._dependency_probe = None
        self._defaults = DownloadSettings.from_dict(store.preference("settings", {}))
        self._queue_jobs = {}
        self._jobs_revision = None
        self._shared_settings = None
        self._history_jobs = None
        self._cancelled_ids = set()
        self._history_uploads = set()
        self._upload_jobs = None
        self.items: list[dict] = []
        self.pending_preview = []
        self.preview_timer = QTimer(self)
        self.preview_timer.setSingleShot(True)
        self.preview_timer.setInterval(40)
        self.preview_timer.timeout.connect(self.flush_preview)
        self.preview_errors: list[str] = []
        self.preview_warnings: list[str] = []
        self.overrides: dict[int, DownloadSettings] = {}
        self.background: WorkerProcess | None = None
        self.playlist_update_dialog = None
        self.closing = False
        self.release: dict | None = None
        self.network = None
        self.setWindowTitle(tr("VideoDock"))
        apply_palette(QApplication.instance())
        self.setMinimumSize(960, 620)
        available = self.screen().availableGeometry()
        self.resize(min(1380, available.width() - 40), min(980, available.height() - 60))
        self.setStyleSheet(STYLE)
        self.summary = label(tr("Queue paused"), "summary")
        self.summary.setWordWrap(False)
        self.resources = ResourceMonitor(self)
        self.app_resources = ResourceMonitor(self, scope="application")
        for monitor in (self.resources, self.app_resources):
            monitor.setObjectName("metric")
            monitor.setWordWrap(False)
        self.app_resources.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.tabs = QTabWidget()
        self.tabs.setObjectName("navigation")
        self.tabs.tabBar().hide()
        self.tabs.addTab(self._downloads(), tr("Downloads"))
        self._queue_page = QueuePage(self, deferred=True)
        self.tabs.addTab(self._queue_page, tr("Queue"))
        self.download_settings_page = self._download_settings()
        self.tabs.addTab(self.download_settings_page, tr("Download settings"))
        self._model_library = ModelLibrary(self.store, self.controller, self.use_model, deferred=True)
        self.tabs.addTab(self._model_library, tr("Models"))
        self._library = LibraryPage(self, deferred=True)
        self.tabs.addTab(self._library, tr("Library"))
        self.history_page = QWidget()
        self.tabs.addTab(self.history_page, tr("History"))
        self.preferences_page = QWidget()
        self.tabs.addTab(self.preferences_page, tr("Settings and dependencies"))
        self.tabs.currentChanged.connect(self.page_changed)
        self.notice = label(tr("Paste links to begin. Downloads start when you click Start queue."), "notice")
        self.notice.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.notice.setMaximumHeight(40)
        self.notice.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.shell = WindowShell(self)
        self.setCentralWidget(self.shell)
        self.urls.setFocus()
        self.refresh_resource_visibility()
        shortcut(self, "Ctrl+L", self.focus_links)
        shortcut(self, "Ctrl+O", self.import_urls)
        shortcut(self, "Ctrl+F", self.focus_search)
        shortcut(self, "Ctrl+Shift+Return", self.add_shortcut)
        shortcut(self, "Ctrl+Shift+Enter", self.add_shortcut)
        shortcut(self, "Ctrl+Enter", self.preview_shortcut)
        self.controller.changed.connect(self.refresh_jobs)
        self.controller.progress.connect(self.update_progress)
        self.controller.uploads_changed.connect(self.refresh_uploads)
        self.controller.models_changed.connect(self.refresh_models)
        self.controller.component_requested.connect(self.setup_engine)
        self.controller.message.connect(self.show_notice)
        self.controller.idle.connect(self._close_when_idle)
        from .desktop import DesktopIntegration
        self.desktop = DesktopIntegration(self)
        recovered = store.recover()
        self.refresh_jobs()
        if recovered:
            self.show_notice(tr('Recovered {0} interrupted jobs. Review their status in Queue or History.', recovered))

    @property
    def queue_page(self):
        page = self._queue_page
        if not page.ready:
            page.build()
            page.filters.choices(self._queue_jobs.values())
            self.filter_queues()
            self.refresh_uploads()
            self.queue_changed()
        return page

    @property
    def model_library(self):
        if not self._model_library.ready:
            self._model_library.build()
        return self._model_library

    @property
    def library(self):
        if not self._library.ready:
            self._library.build()
            self._library.refresh()
        return self._library

    @property
    def settings_panel(self):
        if self._settings_panel is None:
            panel = SettingsPanel(self._defaults)
            self._settings_panel = panel
            self.download_settings_page.layout().insertWidget(
                self.download_settings_page.layout().count() - 1, panel, 1
            )
            panel.model_controller = self.controller
            panel.download_model.connect(panel.request_model)
            self.refresh_models()
            index = self.preview_index()
            if index >= 0:
                panel.set_details(self.items[index])
        return self._settings_panel

    @property
    def history(self):
        if self.history_page.layout() is None:
            self._history()
        if self._history_jobs is None:
            self.refresh_history(self.store.desktop_jobs("history"))
        return self._history_table

    def page_changed(self, *_):
        page = self.tabs.currentWidget()
        if page is self._queue_page:
            self.queue_page.tabs.currentWidget().update_empty_state()
        elif page is self._model_library:
            if page.ready:
                page.refresh()
            else:
                page.build()
        elif page is self.download_settings_page:
            if self._settings_panel is None:
                self.settings_panel.setFocus()
            else:
                self.refresh_models()
        elif page is self._library:
            self.library.entries.update_empty_state()
        elif page is self.history_page:
            self.history.update_empty_state()
        elif page is self.preferences_page and not self.dependencies.toPlainText():
            self.refresh_dependencies()
        self.update_settings_summary()
        self.queue_changed()

    def table_layouts(self):
        layouts = [self.preview_layout, *self.queue_layouts]
        if self.history_page.layout() is not None:
            layouts.append(self.history_layout)
        if self._library.ready:
            layouts.append(self._library.table_layout)
        if self._queue_page.ready:
            layouts.extend([*self._queue_page.layouts, self._queue_page.upload_layout])
        return layouts

    def focus_links(self):
        self.tabs.setCurrentIndex(0)
        self.preview_pane.toggle.setChecked(False)
        self.preview_scroll.ensureWidgetVisible(self.urls)
        self.urls.setFocus()
        self.urls.selectAll()

    def focus_search(self):
        page = self.tabs.currentWidget()
        if page is self._library:
            search = self.library.filters.search
        elif page is self.history_page:
            search = self.history_filters.search
        elif page is self._queue_page:
            search = self.queue_page.search
        elif self.tabs.currentIndex() == 0:
            self.preview_pane.toggle.setChecked(False)
            self.preview_filters_button.setChecked(True)
            search = self.preview_search
            self.preview_scroll.ensureWidgetVisible(search)
        else:
            return
        search.setFocus()
        search.selectAll()

    def add_shortcut(self):
        if self.tabs.currentIndex() == 0 and self.enqueue_button.isEnabled():
            self.enqueue_button.click()

    def preview_shortcut(self):
        if self.tabs.currentIndex() == 0:
            self.preview_button.click()

    def _downloads(self) -> QWidget:
        widget = DownloadSurface()
        outer = QVBoxLayout(widget)
        outer.setContentsMargins(0, 0, 0, 0)
        self.download_splitter = QSplitter(Qt.Orientation.Vertical)
        self.download_splitter.setHandleWidth(12)
        self.download_splitter.setChildrenCollapsible(False)
        outer.addWidget(self.download_splitter)
        preview_body = QWidget()
        self.preview_body = preview_body
        layout = QVBoxLayout(preview_body)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(9)
        left = QWidget()
        pane = QVBoxLayout(left)
        pane.setContentsMargins(0, 0, 0, 0)
        pane.setSpacing(7)
        self.saved_list_controls = QWidget()
        saved = QHBoxLayout(self.saved_list_controls)
        saved.setContentsMargins(0, 0, 0, 0)
        saved.setSpacing(4)
        self.saved_lists = playlist_picker("Favorite playlists and custom lists")
        saved.addWidget(self.saved_lists, 1)
        self.load_list_button = button(tr("Load list"), self.load_saved_list)
        self.save_list_button = button(tr("Save as…"), self.save_preview_list)
        self.add_to_list_button = button(tr("Add selected"), self.add_to_saved_list)
        self.edit_list_button = button(tr("Edit list…"), self.edit_saved_list)
        self.update_list_button = button(tr("Refresh / update…"), self.update_saved_list)
        self.add_to_list_button.setToolTip(tr("Append checked preview entries from any link to the chosen saved list."))
        for control in (self.load_list_button, self.save_list_button, self.add_to_list_button, self.edit_list_button):
            saved.addWidget(control)
        saved.addWidget(self.update_list_button)
        pane.addWidget(self.saved_list_controls)
        self.saved_list_controls.hide()
        self.saved_lists.currentIndexChanged.connect(self.saved_list_selected)
        self.refresh_saved_lists()
        source_input = QWidget()
        top = QHBoxLayout(source_input)
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(8)
        self.urls = LinkInput()
        self.urls.message.connect(self.show_notice)
        top.addWidget(self.urls, 1)
        self.paste_button = button(tr("Paste"), self.urls.paste_links, glyph="paste")
        self.paste_button.setToolTip(tr("Append links from the clipboard"))
        top.addWidget(self.paste_button)
        self.import_button = button(tr("Import .txt"), self.import_urls, glyph="file")
        self.import_button.setToolTip(tr("Import links from a text file") + "   Ctrl+O")
        top.addWidget(self.import_button)
        self.preview_button = button(tr("Preview links"), self.inspect, True, glyph="search")
        self.preview_button.setShortcut("Ctrl+Return")
        self.preview_button.setToolTip(tr("Preview links") + "   Ctrl+Enter")
        top.addWidget(self.preview_button)
        self.stop_preview = button(tr("Stop preview"), self.cancel_background, glyph="stop", style="danger")
        self.stop_preview.setEnabled(False)
        self.stop_preview.hide()
        top.addWidget(self.stop_preview)
        for control in (self.paste_button, self.import_button, self.preview_button, self.stop_preview):
            control.setMinimumHeight(40)
        self.saved_lists_button = button(tr("Saved lists"), lambda: None, glyph="saved", style="subtle")
        self.saved_lists_button.setCheckable(True)
        self.saved_lists_button.setToolTip(tr("Save favorite playlists, create custom lists and edit their entries."))
        self.saved_lists_button.toggled.connect(self.saved_list_controls.setVisible)
        self.preview_filters_button = button(tr("Filters…"), lambda: None, glyph="filter", style="subtle")
        self.preview_filters_button.setCheckable(True)
        self.clear_preview_button = button(tr("Clear"), self.clear_preview, glyph="close", style="subtle")
        self.clear_preview_button.setToolTip(tr("Clear links and preview"))
        self.clear_preview_button.hide()
        self.urls.textChanged.connect(self._update_clear_button)
        self.preview_link_splitter = QSplitter(Qt.Orientation.Vertical)
        self.preview_link_splitter.setHandleWidth(8)
        self.preview_link_splitter.setChildrenCollapsible(False)
        self.preview_link_splitter.setAccessibleName(tr("Resize link input and preview table"))
        self.preview_link_splitter.addWidget(source_input)
        preview_results = QWidget()
        results = QVBoxLayout(preview_results)
        results.setContentsMargins(0, 0, 0, 0)
        results.setSpacing(6)
        self.preview_filter_controls = QWidget()
        search_row = QHBoxLayout(self.preview_filter_controls)
        search_row.setContentsMargins(0, 0, 0, 0)
        self.preview_search = QLineEdit()
        self.preview_search.setPlaceholderText(tr("Search preview titles, URLs, uploaders and playlists…"))
        self.preview_search.setAccessibleName(self.preview_search.placeholderText())
        self.preview_search.setClearButtonEnabled(True)
        self.preview_search.addAction(icon("search", size=16), QLineEdit.ActionPosition.LeadingPosition)
        search_row.addWidget(self.preview_search, 1)
        self.preview_playlist = playlist_picker("All playlists")
        self.preview_playlist.setMinimumWidth(130)
        self.preview_playlist.currentTextChanged.connect(self.preview_playlist.setToolTip)
        self.preview_playlist.addItem(tr("All playlists"), "")
        search_row.addWidget(self.preview_playlist)
        self.preview_state = QComboBox()
        self.preview_state.setMinimumWidth(120)
        self.preview_state.currentTextChanged.connect(self.preview_state.setToolTip)
        self.preview_state.setAccessibleName(tr("Existing download"))
        for title, value in (("Any state", ""), ("New", "New"), ("In queue", "In queue"),
                             ("Downloaded", "Downloaded"), ("Missing file", "Missing file"),
                             ("Previous attempt", "Previous attempt")):
            self.preview_state.addItem(tr(title), value)
        search_row.addWidget(self.preview_state)
        self.preview_checked = QCheckBox(tr("Checked only"))
        search_row.addWidget(self.preview_checked)
        self.select_shown_button = button(tr("Select shown only"), self.select_shown)
        self.select_shown_button.setToolTip(tr("Check all visible videos and uncheck hidden videos."))
        self.select_shown_button.setEnabled(False)
        search_row.addWidget(self.select_shown_button)
        search_row.addWidget(button(tr("Reset"), self.reset_preview_filters))
        results.addWidget(self.preview_filter_controls)
        self.preview_filter_controls.hide()
        self.preview_filters_button.toggled.connect(self.preview_filter_controls.setVisible)
        self.preview_rows = PreviewRows(self.items, self.store)
        self.preview = table(self.preview_rows)
        self.preview.set_empty_message(tr("Add videos to preview"), tr("Paste a link above or drop a text file here."), "preview")
        self.preview.setAccessibleName(tr("Preview videos; first column selects each download"))
        self.preview.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.preview.selectionModel().currentChanged.connect(self.preview_selected)
        self.preview.setMinimumHeight(76)
        self.preview_actions = QWidget()
        actions = QHBoxLayout(self.preview_actions)
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(4)
        results.addWidget(self.preview_actions)
        self.preview_actions.hide()
        results.addWidget(self.preview, 1)
        self.preview_link_splitter.addWidget(preview_results)
        self.preview_link_splitter.setStretchFactor(0, 0)
        self.preview_link_splitter.setStretchFactor(1, 1)
        link_sizes = self.store.preference("preview_link_splitter", [44, 180])
        if isinstance(link_sizes, list) and len(link_sizes) == 2 and all(type(v) is int and v > 0 for v in link_sizes):
            self.preview_link_splitter.setSizes(link_sizes)
        self.preview_link_splitter.splitterMoved.connect(
            lambda *_: self.store.set_preference("preview_link_splitter", self.preview_link_splitter.sizes()))
        pane.addWidget(self.preview_link_splitter, 1)
        selection = actions
        self.preview_count = label(tr("0 selected"), "selectionCount")
        self.preview_count.setWordWrap(False)
        selection.addWidget(self.preview_count)
        selection.addSpacing(6)
        selection.addWidget(button(tr("Select all"), lambda: self.select_all(True), style="subtle"))
        selection.addWidget(button(tr("Select none"), lambda: self.select_all(False), style="subtle"))
        self.thumbnail = QLabel()
        self.thumbnail.setObjectName("thumbnail")
        self.thumbnail.setFixedSize(52, 30)
        self.thumbnail.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.thumbnail.hide()
        selection.addWidget(self.thumbnail)
        self.preview_description = ElidedLabel()
        self.preview_description.setMaximumHeight(34)
        self.preview_description.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        selection.addWidget(self.preview_description, 1)
        self.detail_button = button(tr("Inspect selected"), self.inspect_selected, glyph="info", style="subtle")
        self.override_button = button(tr("Item settings…"), self.override_selected, glyph="sliders", style="subtle")
        self.detail_button.setEnabled(False)
        self.override_button.setEnabled(False)
        selection.addWidget(self.detail_button)
        selection.addWidget(self.override_button)
        self.preview.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.preview.customContextMenuRequested.connect(self.preview_settings_menu)
        self.ranges_button = button(tr("Ranges…"), lambda: None, glyph="range", style="subtle")
        self.ranges_button.setCheckable(True)
        self.ranges_button.setToolTip(tr("Show inclusive playlist position controls."))
        selection.addWidget(self.ranges_button)
        self.preview.itemChanged.connect(self.update_preview_controls)
        self.preview_search.textChanged.connect(self.filter_preview)
        self.preview_playlist.currentIndexChanged.connect(self.filter_preview)
        self.preview_state.currentIndexChanged.connect(self.filter_preview)
        self.preview_checked.toggled.connect(self.filter_preview)
        self.preview_layout = TableLayout(self.preview, self.store, "preview", required=(0, 2))
        self.preview_order = RowOrder(self.preview, self.store, "preview")
        self.preview.setSortingEnabled(True)
        sort_column, descending = self.store.preference("preview_sort", [1, False])
        if not isinstance(sort_column, int) or not 0 <= sort_column < self.preview.columnCount():
            sort_column = 1
        self.preview.sortItems(sort_column, Qt.SortOrder.DescendingOrder if descending else Qt.SortOrder.AscendingOrder)
        self.preview.horizontalHeader().sortIndicatorChanged.connect(
            lambda col, order: self.store.set_preference("preview_sort", [col, order == Qt.SortOrder.DescendingOrder]))
        self.preview.model().layoutChanged.connect(self._preview_sorted)
        self.range_controls = QWidget()
        intervals = QHBoxLayout(self.range_controls)
        intervals.setContentsMargins(0, 0, 0, 0)
        self.range_playlist = playlist_picker("Playlist for interval selection")
        self.range_playlist.addItem(tr("All playlists"), "")
        intervals.addWidget(self.range_playlist)
        self.intervals = QLineEdit()
        self.intervals.setPlaceholderText(tr("Positions: 1-5, 8, 12-20"))
        self.intervals.setAccessibleName(tr("Inclusive playlist intervals"))
        self.intervals.setToolTip(
            tr("Original playlist positions, inclusive. Multiple ranges are separated by commas.")
        )
        intervals.addWidget(self.intervals, 1)
        intervals.addWidget(button(tr("Select ranges"), self.select_intervals))
        intervals.addWidget(button(tr("Add ranges"), self.enqueue_intervals))
        pane.addWidget(self.range_controls)
        self.range_controls.hide()
        self.ranges_button.toggled.connect(self.range_controls.setVisible)
        left_scroll = QScrollArea()
        left_scroll.setWidgetResizable(True)
        left_scroll.setWidget(left)
        self.preview_scroll = left_scroll
        self.saved_lists_button.toggled.connect(
            lambda visible: QTimer.singleShot(0, self, lambda: left_scroll.ensureWidgetVisible(self.saved_list_controls))
            if visible else None
        )
        self.ranges_button.toggled.connect(
            lambda visible: QTimer.singleShot(
                0, self, lambda: left_scroll.ensureWidgetVisible(self.range_controls)
                if self.range_controls.isVisible() else None
            ) if visible else None
        )
        self.preview_pane = CollapsiblePane("Download preview", left_scroll, self.store, "preview_minimized")
        for control in (self.clear_preview_button, self.saved_lists_button, self.preview_filters_button):
            self.preview_pane.header.insertWidget(self.preview_pane.header.count() - 1, control)
        self.saved_lists_button.toggled.connect(self.expand_preview)
        self.preview_filters_button.toggled.connect(self.expand_preview)
        layout.addWidget(self.preview_pane, 1)
        destination = QHBoxLayout()
        destination.setSpacing(8)
        folder = QLabel()
        folder.setPixmap(icon("folder", LILAC).pixmap(18))
        destination.addWidget(folder)
        destination.addWidget(label(tr("Save to")))
        self.destination = QLineEdit(
            self.store.preference("destination", str(Path.home() / "Videos" / "VideoDock"))
        )
        self.destination.setAccessibleName(tr("Batch destination folder"))
        destination.addWidget(self.destination, 1)
        destination.addWidget(button(tr("Browse…"), self.browse_destination))
        self.open_destination_button = button(tr("Open"), self.open_destination)
        self.open_destination_button.setToolTip(tr("Open the Save to folder in File Explorer to inspect its files."))
        destination.addWidget(self.open_destination_button)
        destination.addWidget(button(tr("Google Drive…"), self.cloud_dialog, glyph="cloud"))
        self.options_button = button(tr("Options"), lambda: None, glyph="sliders")
        destination.addWidget(self.options_button)
        layout.addLayout(destination)
        options_menu = QMenu(self.options_button)
        self.options_button.setMenu(options_menu)
        options_widget = QFrame()
        options_widget.setObjectName("options")
        options_action = QWidgetAction(options_menu)
        options_action.setDefaultWidget(options_widget)
        options_menu.addAction(options_action)
        options = QVBoxLayout(options_widget)
        options.setContentsMargins(14, 11, 20, 14)
        options.setSpacing(12)
        options.addWidget(label(tr("Destination"), "section"))
        self.playlist_folders = QCheckBox(tr("Create playlist folders"))
        self.playlist_folders.setChecked(self.store.preference("playlist_folders", True))
        self.remember_destination = QCheckBox(tr("Remember destination"))
        self.remember_destination.setChecked(True)
        self.duplicates = QCheckBox(tr("Allow duplicate downloads"))
        options.addWidget(self.playlist_folders)
        options.addWidget(self.remember_destination)
        options.addWidget(self.duplicates)
        options.addSpacing(3)
        options.addWidget(label(tr("Queue automation"), "section"))
        self.cloud_summary = label(tr(""), "muted")
        layout.addWidget(self.cloud_summary)
        self.update_cloud_summary()
        automation = options
        self.auto_caption = QCheckBox(tr("Auto-start captioning after download"))
        self.auto_translation = QCheckBox(tr("Auto-start translation after captioning"))
        for control, stage in ((self.auto_caption, "caption"), (self.auto_translation, "translation")):
            control.setChecked(self.store.preference(f"auto_start_{stage}", False))
            control.setToolTip(tr("Resume this queue at the next successful handoff. Pause queue holds it until "
                               "you start it or re-enable this option. The app always opens paused."))
            control.toggled.connect(lambda checked, value=stage: self.controller.set_auto_start(value, checked))
            automation.addWidget(control)
        shared = QHBoxLayout()
        shared.setSpacing(8)
        movie = QLabel()
        movie.setPixmap(icon("film", LILAC).pixmap(18))
        shared.addWidget(movie)
        self.settings_summary = ElidedLabel()
        self.settings_summary.setMinimumWidth(115)
        shared.addWidget(self.settings_summary)
        shared.addWidget(button(tr("Edit download settings"), lambda: self.tabs.setCurrentWidget(self.download_settings_page),
                                glyph="edit", style="subtle"))
        shared.addStretch()
        self.enqueue_button = button(tr("Add selected to queue"), self.enqueue, True, glyph="add")
        self.enqueue_button.setToolTip(tr("Add selected to queue") + "   Ctrl+Shift+Enter")
        self.enqueue_button.setEnabled(False)
        shared.addWidget(self.enqueue_button)
        layout.addLayout(shared)
        self.download_splitter.addWidget(preview_body)
        queue_content = QWidget()
        layout = QVBoxLayout(queue_content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        self.start_button = button(tr("Start queue"), lambda: self.controller.start(self.current_stage()),
                                   glyph="play", style="secondary")
        self.pause_button = button(tr("Pause queue"), lambda: self.controller.pause(self.current_stage()), glyph="pause")
        self.pause_button.setToolTip(tr("Pause this queue after its active job finishes."))
        self.cancel_button = button(tr("Cancel selected"), self.cancel_jobs)
        self.retry_button = button(tr("Retry selected"), self.retry_jobs)
        self.remove_button = button(tr("Remove selected"), self.remove_jobs)
        self.remove_button.setToolTip(
            tr("Stop active work and remove entries from the queue. Keep history and media files.")
        )
        self.required_model_button = button(tr("Download required model"), self.download_required_model)
        self.queue_tools = button(tr("More"), lambda: None, glyph="more", style="subtle")
        menu = QMenu(self.queue_tools)
        self.queue_menu = menu
        self.prioritize_action = QAction(tr("Prioritize selected"), menu)
        self.prioritize_action.triggered.connect(self.prioritize_jobs)
        menu.addAction(self.prioritize_action)
        menu.addSeparator()
        menu.addAction(tr("Edit selected pending jobs…"), self.bulk_edit_jobs)
        menu.addAction(tr("Compare selected with shared settings…"), self.compare_jobs)
        menu.addAction(tr("Pause selected jobs"), lambda: self.controller.pause_jobs(self.selected_job_ids()))
        menu.addAction(tr("Resume selected jobs"), lambda: self.controller.resume_jobs(self.selected_job_ids()))
        menu.addAction(tr("Job timeline…"), self.show_timeline)
        menu.addSeparator()
        menu.addAction(tr("Queue schedules…"), self.queue_schedules)
        menu.addAction(tr("Background and completion…"), self.queue_options)
        menu.addAction(tr("Hide to tray"), self.hide_to_tray)
        self.queue_tools.setMenu(menu)
        self.queue_filters_button = button(tr("Filters…"), lambda: None, glyph="filter", style="subtle")
        self.queue_filters_button.setCheckable(True)
        self.download_queue_filters = SearchFilters(queue=True)
        self.download_queue_filters.changed.connect(self.filter_queues)
        self.download_queue_filters.hide()
        self.queue_filters_button.toggled.connect(self.download_queue_filters.setVisible)
        layout.addWidget(self.download_queue_filters)
        caption_row = QHBoxLayout()
        caption_row.addWidget(self.required_model_button)
        self.caption_progress = label(tr(""), "muted")
        self.caption_progress.setWordWrap(False)
        self.caption_progress.setFixedHeight(self.caption_progress.fontMetrics().lineSpacing() * 2 + 8)
        caption_row.addWidget(self.caption_progress, 1)
        layout.addLayout(caption_row)
        self.queue_tabs = QTabWidget()
        self.stage_queues = {}
        for stage, title in STAGES:
            queue = QueueTable(self, stage)
            empty = {
                "download": ("Ready for your next video", "Add videos above, then start this queue."),
                "caption": ("Give your videos a voice", "Caption jobs appear after downloads or Generate captions in History."),
                "translation": ("Take your captions further", "Enable translation in Download settings to add languages."),
            }
            queue.set_empty_message(*texts(empty[stage]), glyph={"download": "inbox", "caption": "captions", "translation": "translate"}[stage])
            queue.setMinimumHeight(78)
            self.stage_queues[stage] = queue
            self.queue_tabs.addTab(queue, icon({"download": "downloads", "caption": "captions",
                                                "translation": "translate"}[stage], LILAC, 16), tr("{0} ({1})", tr(title), 0))
        self.queue = self.stage_queues["download"]
        self.caption_queue = self.stage_queues["caption"]
        self.translation_queue = self.stage_queues["translation"]
        self.queue_tabs.currentChanged.connect(self.queue_changed)
        layout.addWidget(self.queue_tabs, 1)
        self.queue_tabs.setToolTip(tr("Start each queue or enable the automatic handoffs above. Captioning and translation share one inference slot."))
        self.queue_layouts = [TableLayout(view, self.store, "download_" + stage, required=(0, 1))
                              for stage, view in self.stage_queues.items()]
        self.queue_pane = CollapsiblePane("Download queues", queue_content, self.store, "queue_minimized")
        for control in (self.cancel_button, self.retry_button, self.remove_button, self.queue_filters_button,
                        self.queue_tools, self.start_button, self.pause_button):
            self.queue_pane.header.insertWidget(self.queue_pane.header.count() - 1, control)
        self.queue_filters_button.toggled.connect(
            lambda enabled: self.queue_pane.toggle.setChecked(False) if enabled else None
        )
        self.queue_pane.set_collapsed(self.queue_pane.toggle.isChecked())
        self.download_splitter.addWidget(self.queue_pane)
        sizes = self.store.preference("download_splitter", [400, 160])
        if isinstance(sizes, list) and len(sizes) == 2 and all(isinstance(v, int) and v > 0 for v in sizes):
            self.download_splitter.setSizes(sizes)
        self.download_splitter.splitterMoved.connect(
            lambda *_: self.store.set_preference("download_splitter", self.download_splitter.sizes()))
        self.preview_pane.toggle.toggled.connect(self.resize_download_panes)
        self.resize_download_panes()
        return widget

    def _update_clear_button(self):
        self.clear_preview_button.setVisible(
            not self.background and (bool(self.items) or not self.urls.document().isEmpty())
        )

    def expand_preview(self, enabled):
        if enabled:
            self.preview_pane.toggle.setChecked(False)

    def clear_preview(self):
        if self.background:
            return
        self.reset_preview()
        self.reset_preview_filters()
        self.urls.clear()
        self.focus_links()
        self.show_notice(tr("Paste links to begin. Downloads start when you click Start queue."))

    def resize_download_panes(self, *_):
        self.preview_body.setMaximumHeight(16777215)
        if self.preview_pane.toggle.isChecked():
            self.preview_body.layout().invalidate()
            self.preview_body.layout().activate()
            self.preview_body.setMaximumHeight(self.preview_body.sizeHint().height())
        else:
            self.download_splitter.setSizes(self.store.preference("download_splitter", [400, 160]))

    def _download_settings(self):
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        layout.addWidget(label(tr("Shared settings apply to new queue entries. Use Item settings in Downloads for individual overrides."), "muted"))
        actions = QHBoxLayout()
        actions.addWidget(button(tr("Save defaults"), self.save_defaults, True, glyph="check"))
        self.settings_presets_button = button(tr("Settings presets / backup…"), self.presets_dialog, glyph="saved")
        actions.addWidget(self.settings_presets_button)
        actions.addWidget(label(tr("Already queued items keep their saved settings."), "muted"), 1)
        layout.addLayout(actions)
        return widget

    def save_defaults(self):
        try:
            self.store.set_preference("settings", self.settings_panel.settings().to_dict())
            self.update_settings_summary()
            self.show_notice(tr("Download defaults saved."))
        except ValueError as exc:
            self.show_notice(tr(str(exc)))

    def update_settings_summary(self, *_, refresh_indicators=True):
        if self._settings_panel is not None:
            panel = self._settings_panel
            fmt = panel.format.currentData()
            resolution = panel.height.currentText() if fmt in {"mp4", "webm"} else panel.bitrate.currentText()
            mode = panel.mode.currentText()
        else:
            settings = self._defaults
            fmt = settings.format
            resolution = f"{settings.height}p" if settings.height else tr("Best available")
            if fmt in {"mp3", "m4a"}:
                resolution = tr("{0} kbps", settings.audio_bitrate)
            mode = tr({"sidecar": "Save separate files", "embed": "Embed + save separate files",
                       "burn": "Burn into video + save files"}.get(settings.caption_mode, "No captions"))
        self.settings_summary.setText(tr('{0} · {1} · {2}', fmt.upper(), resolution, mode))
        self.settings_summary.setToolTip(self.settings_summary.text())
        if refresh_indicators:
            self.refresh_queue_settings()

    def shared_comparison_settings(self):
        try:
            if self._settings_panel is None:
                self._defaults.validate()
                return self._defaults.to_dict()
            return self._settings_panel.settings().to_dict()
        except ValueError:
            return None

    queue_settings_indicator = staticmethod(settings_indicator)

    def refresh_queue_settings(self):
        shared = self.shared_comparison_settings()
        if shared != self._shared_settings:
            self._shared_settings = shared
            self.filter_queues(set(self._queue_jobs))

    def refresh_models(self):
        if self._settings_panel is not None:
            self._settings_panel.refresh_models(storage_folder(self.store), self.controller.model_workers,
                                                self.controller.model_states)

    def setup_engine(self, model_id, key):
        from .component_ui import ComponentDialog

        parent = QApplication.activeModalWidget() or self
        dialog = ComponentDialog(self.controller, parent, model_id=model_id, requested=key)
        dialog.exec()
        dialog.deleteLater()

    def use_model(self, key):
        self.settings_panel.use_model(key)
        self.tabs.setCurrentWidget(self.download_settings_page)
        self.settings_panel.pages.setCurrentIndex(2 if model_spec(key).get("task") == "translation" else 1)
        self.update_settings_summary()
        self.show_notice(tr('Selected {0}. Save defaults or add a batch to remember it.', model_spec(key)['title']))

    def _history(self):
        layout = QVBoxLayout(self.history_page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        self.history_filters = SearchFilters()
        self.history_filters.changed.connect(self.filter_history)
        self.history_filters.toolbar.addWidget(button(tr("Import media…"), self.import_local_media, glyph="add", style="secondary"))
        layout.addWidget(self.history_filters)
        self.history_count = label("", "muted")
        self.history_count.setWordWrap(False)
        controls = QHBoxLayout()
        controls.addWidget(label(tr("Sort by")))
        self.history_sort = QComboBox()
        for title, column, descending in (("Updated · newest first", 8, True), ("Updated · oldest first", 8, False),
                                           ("Added · newest first", 0, True), ("Added · oldest first", 0, False),
                                           ("Title · A–Z", 1, False), ("Title · Z–A", 1, True),
                                           ("Result · A–Z", 6, False), ("Format · A–Z", 2, False)):
            self.history_sort.addItem(tr(title), [column, descending])
        self.history_sort.setAccessibleName(tr("History sorting method"))
        self.history_sort.setPlaceholderText(tr("Column sorting"))
        controls.addWidget(self.history_sort)
        controls.addSpacing(8)
        controls.addWidget(self.history_count)
        controls.addStretch()
        self.clear_selected_button = button(tr("Clear selected history"), self.clear_selected_history)
        self.clear_cancelled_button = button(tr("Clear cancelled history"), self.clear_cancelled_history)
        for control in (self.clear_selected_button, self.clear_cancelled_button):
            control.setToolTip(tr("Clear history records only. Saved media, subtitles and partial files are kept."))
            controls.addWidget(control)
        layout.addLayout(controls)
        self._history_table = table(HistoryModel())
        self._history_table.set_empty_message(tr("No history yet"), tr("Finished downloads and caption jobs will appear in History."), "history")
        self._history_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self._history_table.horizontalHeader().setSectionResizeMode(7, QHeaderView.ResizeMode.Stretch)
        for column, width in ((6, 96), (8, 171)):
            self._history_table.horizontalHeader().setSectionResizeMode(column, QHeaderView.ResizeMode.Interactive)
            self._history_table.setColumnWidth(column, width)
        self._history_table.setSortingEnabled(True)
        self.history_layout = TableLayout(self._history_table, self.store, "history", required=(0, 1))
        self.history_order = RowOrder(self._history_table, self.store, "history")
        self._history_table.reorder_requested.connect(self.filter_history)
        self.history_sort.currentIndexChanged.connect(self.change_history_sort)
        self._history_table.horizontalHeader().sortIndicatorChanged.connect(self.history_sort_changed)
        self._history_table.itemSelectionChanged.connect(self.history_selected)
        self._history_table.itemDoubleClicked.connect(self.show_history_details)
        layout.addWidget(self._history_table)
        row = QHBoxLayout()
        row.addWidget(button(tr("Open file"), self.open_history_file, glyph="open"))
        row.addWidget(button(tr("Open folder"), self.open_history_folder, glyph="folder"))
        row.addWidget(button(tr("Edit notes…"), self.edit_history_notes, glyph="edit"))
        self.restore_cancelled_button = button(tr("Restore cancelled to queue"), self.restore_cancelled_history, glyph="retry")
        row.addWidget(self.restore_cancelled_button)
        row.addStretch()
        self.generate_captions_button = button(tr("Generate captions"), self.generate_history_captions,
                                               glyph="captions", style="secondary")
        self.generate_captions_button.setToolTip(tr("Queue captions for all selected history items using current local model settings."))
        row.addWidget(self.generate_captions_button)
        caption_tools = button(tr("Caption tools"), lambda: None, glyph="down")
        menu = QMenu(caption_tools)
        for title, glyph, action in (
            ("Correct / re-export captions", "edit", self.edit_history_captions),
            ("Translate / add languages", "translate", self.translate_history),
            ("Retry / regenerate language", "retry", self.retry_language),
            ("Import SRT/VTT…", "file", self.import_subtitles),
        ):
            menu.addAction(icon(glyph), tr(title), action)
        caption_tools.setMenu(menu)
        row.addWidget(caption_tools)
        layout.addLayout(row)
        self.history_players = PlayerControls(self.store, self._history_job, self.show_notice)
        layout.addWidget(self.history_players)

    history_filters = _PageControl(_history)
    history_sort = _PageControl(_history)
    history_count = _PageControl(_history)
    history_layout = _PageControl(_history)
    history_order = _PageControl(_history)
    history_players = _PageControl(_history)
    clear_selected_button = _PageControl(_history)
    clear_cancelled_button = _PageControl(_history)
    restore_cancelled_button = _PageControl(_history)
    generate_captions_button = _PageControl(_history)

    def _preferences(self):
        outer = QVBoxLayout(self.preferences_page)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        scroll.setWidget(content)
        outer.addWidget(scroll)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        def section(title, glyph):
            panel = QFrame()
            panel.setObjectName("card")
            layout.addWidget(panel)
            column = QVBoxLayout(panel)
            column.setContentsMargins(16, 14, 16, 14)
            column.setSpacing(10)
            heading = QHBoxLayout()
            badge = QLabel()
            badge.setPixmap(icon(glyph, LILAC, 18).pixmap(18))
            heading.addWidget(badge)
            heading.addWidget(label(tr(title), "section"), 1)
            column.addLayout(heading)
            return column

        general = section("General", "sliders")
        form = QFormLayout()
        form.setHorizontalSpacing(24)
        form.setVerticalSpacing(9)
        self.concurrency = QSpinBox()
        self.concurrency.setRange(1, 4)
        self.concurrency.setMaximumWidth(110)
        self.concurrency.setMinimumHeight(32)
        self.concurrency.setValue(self.controller.limit)
        self.concurrency.valueChanged.connect(self.set_concurrency)
        form.addRow(tr("Concurrent downloads"), self.concurrency)
        self.interface_language = QComboBox()
        self.interface_language.setMinimumHeight(32)
        self.interface_language.setMaximumWidth(260)
        self.interface_language.addItem(tr("English"), "en")
        self.interface_language.addItem(tr("繁體中文"), "zh-Hant")
        self.interface_language.setCurrentIndex(max(0, self.interface_language.findData(self.store.preference("interface_language", "en"))))
        self.interface_language.currentIndexChanged.connect(self.change_language)
        form.addRow(tr("Interface language (restart required)"), self.interface_language)
        self.show_system_resources = QCheckBox(tr("Show whole-computer resource usage"))
        self.show_application_resources = QCheckBox(tr("Show VideoDock resource usage (including model workers)"))
        for control, key in ((self.show_system_resources, "show_system_resources"),
                             (self.show_application_resources, "show_application_resources")):
            control.setChecked(self.store.preference(key, True))
            control.toggled.connect(lambda visible, key=key: self.set_resource_visibility(key, visible))
            form.addRow("", control)
        general.addLayout(form)
        preferences_row = QHBoxLayout()
        preferences_row.addWidget(button(tr("Settings presets / backup…"), self.presets_dialog, glyph="saved"))
        preferences_row.addWidget(button(tr("Background, notifications and completion…"), self.queue_options, glyph="clock"))
        preferences_row.addStretch()
        general.addLayout(preferences_row)
        general.addWidget(label(tr("Save defaults on Download settings, or add a batch to remember them. The queue opens paused after restart."), "muted"))
        files = section("Media and storage", "folder")
        caption_actions = QHBoxLayout()
        caption_actions.addWidget(button(tr("Import local media for captions…"), self.import_local_media, glyph="film"))
        caption_actions.addWidget(button(tr("Import SRT/VTT…"), self.import_subtitles, glyph="captions"))
        caption_actions.addWidget(button(tr("Google Drive destination / backup…"), self.cloud_dialog, glyph="cloud"))
        caption_actions.addStretch()
        files.addLayout(caption_actions)
        tools = section("Dependencies", "settings")
        self.dependencies = QPlainTextEdit()
        self.dependencies.setReadOnly(True)
        self.dependencies.setMinimumHeight(118)
        self.dependencies.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.dependencies.setPlaceholderText(tr("Checking dependencies…"))
        tools.addWidget(self.dependencies)
        tools.addWidget(
            label(
                tr("Windows builds bundle FFmpeg, ffprobe, a JavaScript runtime, and the YouTube engine. "
                "Source installations can place these executables in vendor/ or on PATH."),
                "muted",
            )
        )
        row = QHBoxLayout()
        self.refresh_tools_button = button(tr("Refresh dependencies"), self.refresh_dependencies, glyph="retry")
        row.addWidget(self.refresh_tools_button)
        self.check_update_button = button(tr("Check engine update"), self.check_update, glyph="search")
        self.install_update_button = button(tr("Install verified update"), self.install_update)
        self.check_update_button.setEnabled(self.background is None)
        self.install_update_button.setEnabled(self.background is None and self.release is not None)
        row.addWidget(self.check_update_button)
        row.addWidget(self.install_update_button)
        row.addStretch()
        tools.addLayout(row)
        self.update_info = label(
            tr("Updates use official yt-dlp releases and verify SHA-256 before installation."), "muted"
        )
        tools.addWidget(self.update_info)
        layout.addStretch()
        layout.addWidget(label(tr('VideoDock {0}', __version__), "muted"))

    concurrency = _PageControl(_preferences)
    interface_language = _PageControl(_preferences)
    show_system_resources = _PageControl(_preferences)
    show_application_resources = _PageControl(_preferences)
    dependencies = _PageControl(_preferences)
    refresh_tools_button = _PageControl(_preferences)
    check_update_button = _PageControl(_preferences)
    install_update_button = _PageControl(_preferences)
    update_info = _PageControl(_preferences)

    def show_notice(self, message: str):
        self.notice.setText(message[:1200])
        self.notice.setToolTip(message[:4000])

    def change_language(self, *_):
        self.store.set_preference("interface_language", self.interface_language.currentData())
        self.show_notice(tr("Interface language saved. Restart VideoDock to apply it."))

    def refresh_resource_visibility(self):
        self.resources.setVisible(self.store.preference("show_system_resources", True))
        self.app_resources.setVisible(self.store.preference("show_application_resources", True))
        self.shell.monitors.setVisible(not self.resources.isHidden() or not self.app_resources.isHidden())

    def set_resource_visibility(self, key, visible):
        self.store.set_preference(key, visible)
        self.refresh_resource_visibility()

    def presets_dialog(self):
        from .presets_ui import PresetDialog
        dialog = PresetDialog(self)
        dialog.exec()
        dialog.deleteLater()

    def apply_preferences(self):
        self.settings_panel.load(DownloadSettings.from_dict(self.store.preference("settings", {})))
        self.destination.setText(self.store.preference("destination", self.destination.text()))
        self.playlist_folders.setChecked(self.store.preference("playlist_folders", True))
        self.concurrency.setValue(self.store.preference("concurrency", 2))
        for control, stage in ((self.auto_caption, "caption"), (self.auto_translation, "translation")):
            control.setChecked(self.store.preference("auto_start_" + stage, False))
        self.interface_language.setCurrentIndex(max(0, self.interface_language.findData(self.store.preference("interface_language", "en"))))
        for control, key in ((self.show_system_resources, "show_system_resources"),
                             (self.show_application_resources, "show_application_resources")):
            control.setChecked(self.store.preference(key, True))
        self.refresh_resource_visibility()
        self.shell.sidebar.compact = self.store.preference("sidebar_compact", False)
        self.shell.sidebar.adapt(self.width())
        for presentation in self.table_layouts():
            presentation.apply(self.store.preference("table_layout_" + presentation.key, {}))
        self.preview_pane.toggle.setChecked(self.store.preference("preview_minimized", False))
        self.queue_pane.toggle.setChecked(self.store.preference("queue_minimized", False))
        sizes = self.store.preference("download_splitter", None)
        if sizes:
            self.download_splitter.setSizes(sizes)
        link_sizes = self.store.preference("preview_link_splitter", None)
        if link_sizes:
            self.preview_link_splitter.setSizes(link_sizes)
        self.refresh_jobs()

    def cloud_dialog(self):
        from .drive_ui import DriveDialog
        if not hasattr(self, "cloud_options"):
            self.cloud_options = DriveDialog(self)
        self.cloud_options.refresh()
        self.cloud_options.show()
        self.cloud_options.raise_()

    def update_cloud_summary(self):
        config = self.store.preference("drive", {})
        self.cloud_summary.setVisible(config.get("enabled", False))
        self.cloud_summary.setText(tr("Google Drive destination · local staging retained" if config.get("mode") == "destination"
                                   else "Google Drive backup · automatic upload after completion"))

    def _background_request(self, request: dict, handler):
        if self.background:
            self.show_notice(tr("A preview or engine operation is already running."))
            return
        worker = WorkerProcess(request, self)
        self.background = worker
        self.saved_list_selected()
        worker.event.connect(handler)
        worker.ended.connect(lambda code: self._background_done(worker, code))
        self.preview_button.setEnabled(False)
        self.detail_button.setEnabled(False)
        previewing = request["action"] in {"inspect", "detail"}
        self.preview_button.setHidden(previewing)
        self.stop_preview.setEnabled(previewing)
        self.stop_preview.setVisible(previewing)
        self._update_clear_button()
        if self.preferences_page.layout() is not None:
            self.check_update_button.setEnabled(False)
            self.install_update_button.setEnabled(False)
        worker.start()

    def _background_done(self, worker: WorkerProcess, code: int):
        self.flush_preview()
        self.background = None
        self.saved_list_selected()
        if worker.request["action"] == "update_install":
            self.controller.maintenance = False
            self.refresh_jobs()
        self.preview_button.setEnabled(True)
        self.preview_button.show()
        self.stop_preview.hide()
        self._update_clear_button()
        self.detail_button.setEnabled(0 <= self.preview.currentRow() < len(self.items))
        self.stop_preview.setEnabled(False)
        if self.preferences_page.layout() is not None:
            self.check_update_button.setEnabled(True)
            self.install_update_button.setEnabled(self.release is not None)
        if code and worker.errors:
            self.show_notice(tr(worker.errors))
        worker.deleteLater()
        self._close_when_idle()

    def cancel_background(self):
        if self.background:
            self.background.cancel()
            self.show_notice(tr("Stopping preview…"))

    def inspect(self):
        try:
            urls = parse_urls(self.urls.toPlainText())
        except ValueError as exc:
            self.show_notice(tr(str(exc)))
            return
        if self.background:
            return
        self.reset_preview()
        self.show_notice(tr("Inspecting links and playlists…"))
        self._background_request({"action": "inspect", "urls": urls}, self._stream_preview)

    def reset_preview(self):
        self.preview_timer.stop()
        if self.network is not None:
            self.network.cancel()
            self.network.cache.clear()
        self.pending_preview.clear()
        self.preview_order.reset()
        self.preview_rows.reset()
        self.preview_errors.clear()
        self.preview_warnings.clear()
        self.overrides.clear()
        self.preview_selected()
        self.update_preview_controls()
        self.range_playlist.clear()
        self.range_playlist.addItem(tr("All playlists"), "")
        self.preview_playlist.clear()
        self.preview_playlist.addItem(tr("All playlists"), "")

    def checked_preview_items(self):
        return [self.items[index] for index in self.preview_rows.selected_indices()]

    def preview_index(self, row=None):
        row = self.preview.currentRow() if row is None else row
        return self.preview_rows.order[row] if 0 <= row < len(self.items) else -1

    def preview_row(self, index):
        return self.preview_rows.visual_row(index)

    def reset_preview_filters(self):
        with (QSignalBlocker(self.preview_search), QSignalBlocker(self.preview_playlist),
              QSignalBlocker(self.preview_state), QSignalBlocker(self.preview_checked)):
            self.preview_search.clear()
            self.preview_playlist.setCurrentIndex(0)
            self.preview_state.setCurrentIndex(0)
            self.preview_checked.setChecked(False)
        self.filter_preview()

    def _preview_sorted(self, *_):
        if self.preview_rows.filtered and not self.preview.signalsBlocked():
            self.filter_preview()

    def filter_preview(self, *_):
        query = dict(text=self.preview_search.text(), playlist=self.preview_playlist.currentData(),
                     state=self.preview_state.currentData(), checked=self.preview_checked.isChecked())
        self.preview_rows.filter(query)
        self.update_preview_controls()

    def refresh_preview_states(self, jobs=None):
        if self.preview_rows.refresh_states(jobs):
            self.filter_preview()

    def refresh_saved_lists(self, selected_id=None):
        selected_id = selected_id or self.saved_lists.currentData() or self.store.preference("selected_saved_list", "")
        self.saved_lists.blockSignals(True)
        self.saved_lists.clear()
        self.saved_lists.addItem(tr("Choose a saved list…"), "")
        for saved in self.store.saved_lists():
            kind = "Favorite" if saved["kind"] == "favorite" else "Custom"
            # Limit the display length while retaining the full name in the tooltip/editor.
            self.saved_lists.addItem(tr('{0} · {1} ({2})', kind, saved['name'][:55], saved['count']), saved["id"])
            self.saved_lists.setItemData(self.saved_lists.count() - 1, saved["name"], Qt.ItemDataRole.ToolTipRole)
        self.saved_lists.setCurrentIndex(max(0, self.saved_lists.findData(selected_id)))
        self.saved_lists.blockSignals(False)
        self.saved_list_selected()
        if hasattr(self, "_library") and self._library.ready:
            self._library.refresh()

    def saved_list_selected(self, *_):
        selected = bool(self.saved_lists.currentData())
        identifier = self.saved_lists.currentData() or ""
        if self.store.preference("selected_saved_list", "") != identifier:
            self.store.set_preference("selected_saved_list", identifier)
        self.load_list_button.setEnabled(selected and self.background is None)
        self.edit_list_button.setEnabled(selected)
        self.update_list_button.setEnabled(selected and self.background is None)
        self.add_to_list_button.setEnabled(selected and hasattr(self, "preview_rows") and bool(self.preview_rows.checked_count))

    def save_preview_list(self):
        items = self.checked_preview_items()
        playlists = list(dict.fromkeys(item["playlist"] for item in items if item.get("playlist")))
        dialog = SaveListDialog(bool(items), playlists[0] if len(playlists) == 1 else "", self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            try:
                included = items if dialog.include_selected.isChecked() else []
                try:
                    sources = parse_urls(self.urls.toPlainText()) if included else []
                except ValueError:
                    sources = []
                identifier = self.store.create_saved_list(dialog.name.text(), dialog.kind.currentData(), sources, included)
                self.refresh_saved_lists(identifier)
                self.show_notice(tr('Saved {0} entries. Preview any links and use Add selected to extend this list.', len(self.store.saved_list(identifier)['items'])))
            except ValueError as exc:
                self.show_notice(tr(str(exc)))
        dialog.deleteLater()

    def update_saved_list(self):
        identifier = self.saved_lists.currentData()
        if not identifier or self.background:
            return
        try:
            dialog = PlaylistUpdateDialog(self.store, identifier, self, preview_items=self.checked_preview_items())
        except ValueError as exc:
            self.refresh_saved_lists()
            self.show_notice(tr(str(exc)))
            return
        dialog.changed.connect(self.refresh_saved_lists)
        dialog.changed.connect(lambda _: self.library.refresh())
        self.playlist_update_dialog = dialog
        self.desktop.check_countdown()
        try:
            dialog.exec()
        finally:
            self.playlist_update_dialog = None
            dialog.deleteLater()
            self._close_when_idle()

    def add_to_saved_list(self):
        identifier = self.saved_lists.currentData()
        if not identifier:
            self.show_notice(tr("Choose a saved list first, or use Save as… to create one."))
            return
        try:
            added, skipped = self.store.add_saved_items(identifier, self.checked_preview_items())
            self.refresh_saved_lists(identifier)
            self.show_notice(tr('Added {0} entries to the saved list; {1} already present. Load list to preview the saved entries.', added, skipped))
        except ValueError as exc:
            self.show_notice(tr(str(exc)))

    def load_saved_list(self):
        if self.background:
            self.show_notice(tr("Wait for the current preview or engine operation to finish before loading a list."))
            return
        saved = self.store.saved_list(self.saved_lists.currentData())
        if not saved:
            return
        self.reset_preview()
        self.urls.setPlainText("\n".join(item["url"] for item in saved["items"]))
        self._append_preview(saved["items"])
        self.saved_lists_button.setChecked(False)
        self.preview_scroll.verticalScrollBar().setValue(0)
        self.show_notice(tr('Loaded {0} saved entries from {1}. Current download settings apply. Inspect selected to refresh formats and caption languages.', len(saved['items']), saved['name']))

    def edit_saved_list(self):
        identifier = self.saved_lists.currentData()
        if not identifier or not self.store.saved_list(identifier):
            return
        dialog = SavedListEditor(self.store, identifier, self)
        dialog.changed.connect(self.refresh_saved_lists)
        dialog.exec()
        dialog.deleteLater()

    def _stream_preview(self, event):
        # A worker can deliver thousands of playlist entries in a single pipe read.
        if event["type"] == "item":
            self.pending_preview.append(event["item"])
            if not self.preview_timer.isActive():
                self.preview_timer.start()
        else:
            self.flush_preview()
            self._preview_event(event)

    def flush_preview(self):
        self.preview_timer.stop()
        if self.pending_preview:
            batch, self.pending_preview = self.pending_preview, []
            self._append_preview(batch)

    def _append_preview(self, items):
        entries, keys, playlists = [], [], {}
        for item in items:
            try:
                keys.append(canonical_web_url(item.get("url") or ""))
            except ValueError:
                self.show_notice(tr("An unavailable playlist entry was skipped."))
                continue
            entries.append(item)
            if item.get("playlist"):
                playlists[item.get("playlist_key") or item["playlist"]] = item["playlist"]
        if not entries:
            return
        for key, title in playlists.items():
            if self.range_playlist.findData(key) < 0:
                self.range_playlist.addItem(title, key)
                self.preview_playlist.addItem(title, key)
        manual = self.preview_order.manual
        self.preview_rows.append(entries, keys, manual)
        if manual:
            self.preview_order.apply()
        self.filter_preview()
        self.show_notice(tr('{0} videos found. Select entries to download.', len(self.items)))

    def _preview_event(self, event: dict):
        if event["type"] == "item":
            self._append_preview([event["item"]])
        elif event["type"] in {"error", "inspection_error"}:
            self.preview_errors.append(event["message"])
            self.show_notice(tr(event["message"]))
        elif event["type"] == "warning":
            self.preview_warnings.append(event["message"])
            self.show_notice(tr(event["message"]))
        elif event["type"] == "done":
            if self.preview_errors:
                self.show_notice(
                    tr(f"{len(self.items)} videos found; {len(self.preview_errors)} links failed. "
                    + "\n".join(self.preview_errors))
                )
            elif self.preview_warnings:
                self.show_notice(tr(f"{len(self.items)} videos found. " + "\n".join(self.preview_warnings)))
            elif not self.items:
                self.show_notice(tr("No downloadable videos found. Check the links or source availability."))

    def import_urls(self):
        path, _ = QFileDialog.getOpenFileName(self, tr("Import links"), "", "Text files (*.txt);;All files (*)")
        if path:
            try:
                self.focus_links()
                self.urls.setPlainText(Path(path).read_text(encoding="utf-8-sig"))
            except (OSError, UnicodeError) as exc:
                self.show_notice(tr('Cannot read the link file: {0}', exc))

    def select_all(self, checked: bool):
        self.preview_rows.select_all(checked)
        self.filter_preview()

    def select_shown(self):
        visible = self.preview_rows.visible_indices()
        if visible:
            self.preview_rows.select(visible)
            self.filter_preview()

    def update_preview_controls(self, item=None):
        if item is not None:
            if item.column() != 0:
                return
            if self.preview_checked.isChecked():
                self.filter_preview()
                return
        count = self.preview_rows.checked_count
        hidden_checked = self.preview_rows.hidden_checked
        visible = len(self.items) - self.preview_rows.hidden
        self.preview_actions.setVisible(bool(self.items))
        self._update_clear_button()
        self.preview_filters_button.setText(tr("Filters · {0}/{1}", visible, len(self.items))
                                            if self.preview_rows.filtered else tr("Filters…"))
        self.preview.set_filtered_empty(tr("No matching videos") if self.items and not visible else "")
        self.select_shown_button.setEnabled(visible > 0 and (count != visible or hidden_checked > 0))
        self.preview_count.setText(tr("{0} selected\n({1} hidden)", count, hidden_checked)
                                   if hidden_checked else tr("{0} selected", count))
        self.preview_count.setToolTip(tr('{0}/{1} shown. Hidden checked entries remain selected.', visible, len(self.items)))
        self.enqueue_button.setEnabled(count > 0)
        self.add_to_list_button.setEnabled(count > 0 and bool(self.saved_lists.currentData()))

    def interval_rows(self) -> list[int]:
        ranges = parse_intervals(self.intervals.text())
        playlist = self.range_playlist.currentData()
        matches = [
            row
            for row, item in enumerate(self.items)
            if item.get("playlist")
            and (not playlist or (item.get("playlist_key") or item["playlist"]) == playlist)
            and any(start <= item.get("index", 0) <= end for start, end in ranges)
        ]
        if not matches:
            raise ValueError("No loaded playlist entries match these positions. Preview the playlist first.")
        return matches

    def select_intervals(self):
        try:
            selected = set(self.interval_rows())
            playlist = self.range_playlist.currentData()
            retained = {i for i in self.preview_rows.selected_indices()
                        if not self.items[i].get("playlist") or
                        (playlist and (self.items[i].get("playlist_key") or self.items[i]["playlist"]) != playlist)}
            self.preview_rows.select(retained | selected)
            self.filter_preview()
            self.show_notice(tr('Selected {0} playlist entries in the requested ranges.', len(selected)))
        except ValueError as exc:
            self.show_notice(tr(str(exc)))

    def enqueue_intervals(self):
        try:
            self.enqueue(self.interval_rows())
        except ValueError as exc:
            self.show_notice(tr(str(exc)))

    def preview_selected(self):
        row = self.preview_index()
        has_item = 0 <= row < len(self.items)
        self.detail_button.setEnabled(has_item and self.background is None)
        self.override_button.setEnabled(has_item)
        self.thumbnail.setVisible(has_item)
        if not has_item:
            if self.network is not None:
                self.network.cancel()
            self.thumbnail.clear()
            self.preview_description.clear()
            self.preview_description.setToolTip(tr(""))
            if self._settings_panel is not None:
                self._settings_panel.set_details(None)
            return
        item = self.items[row]
        self.preview_description.setText(
            tr('{0}\n{1}', item['title'], item.get('uploader') or item.get('playlist') or '')
        )
        self.preview_description.setToolTip(tr(self.preview_description.text()))
        if self._settings_panel is not None:
            self._settings_panel.set_details(item)
        self.thumbnail.setPixmap(icon("film", MUTED, 18).pixmap(18))
        url = item.get("thumbnail") or ""
        if url and self.network is None:
            from .thumbnails import ThumbnailLoader
            self.network = ThumbnailLoader(self.thumbnail)
        if self.network is not None:
            self.network.select(url)

    def inspect_selected(self):
        row = self.preview_index()
        if row < 0:
            self.show_notice(tr("Select a preview row to inspect available formats and captions."))
            return
        self.show_notice(tr("Inspecting the selected video…"))

        def handler(event: dict):
            if event["type"] == "detail":
                # Inspect refreshes source metadata, preserving saved-list notes and position.
                previous = self.items[row]
                item = {**previous, **event["item"], "playlist": previous.get("playlist", ""),
                        "index": previous.get("index", 0), "playlist_key": previous.get("playlist_key", "")}
                self.preview_rows.replace(row, item)
                self.filter_preview()
                self.preview_selected()
                self.show_notice(tr("Formats and caption languages loaded for the selected video."))
            elif event["type"] == "error":
                self.show_notice(tr(event["message"]))

        self._background_request({"action": "detail", "url": self.items[row]["url"]}, handler)

    def override_selected(self):
        row = self.preview_index()
        if row < 0:
            self.show_notice(tr("Select a preview row to change its download settings."))
            return
        try:
            settings = self.overrides.get(row) or self.settings_panel.settings()
        except ValueError as exc:
            self.show_notice(tr(str(exc)))
            return
        dialog = OverrideDialog(settings, self.items[row], self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.overrides[row] = dialog.panel.settings()
        dialog.deleteLater()

    def preview_settings_menu(self, position):
        menu = QMenu(self.preview)
        menu.addAction(tr("Compare item settings with shared…"), self.compare_preview)
        menu.exec(self.preview.viewport().mapToGlobal(position))
        menu.deleteLater()

    def compare_preview(self):
        from .queue_ui import ComparisonDialog
        try:
            shared = self.settings_panel.settings().to_dict()
            rows = [self.preview_index(index.row()) for index in self.preview.selectionModel().selectedRows()
                    if not self.preview.isRowHidden(index.row())]
            if not rows:
                rows = self.preview_rows.visible_indices()
            if not rows:
                return
            entries = [(self.items[row]["title"], self.overrides[row].to_dict() if row in self.overrides else shared)
                       for row in rows]
            run_dialog(ComparisonDialog(entries, shared, self))
        except ValueError as exc:
            self.show_notice(tr(str(exc)))

    def bulk_edit_jobs(self):
        from .queue_ui import BulkSettingsDialog
        jobs = [self.store.get(identifier) for identifier in self.selected_job_ids()]
        if not jobs or any(not job or job["status"] not in PENDING or job["removed"]
                           or job["id"] in self.controller.worker_ids() for job in jobs):
            self.show_notice(tr("Select pending jobs without active workers to edit their settings."))
            return
        try:
            run_dialog(BulkSettingsDialog(jobs, self.settings_panel.settings().to_dict(), self))
        except ValueError as exc:
            self.show_notice(tr(str(exc)))

    def compare_jobs(self):
        from .queue_ui import ComparisonDialog
        jobs = [self.store.get(identifier) for identifier in self.selected_job_ids()]
        if not jobs:
            self.show_notice(tr("Select queue entries to compare their saved settings."))
            return
        try:
            run_dialog(ComparisonDialog([(job["title"], job["settings"]) for job in jobs if job],
                                        self.settings_panel.settings().to_dict(), self))
        except ValueError as exc:
            self.show_notice(tr(str(exc)))

    def prioritize_jobs(self):
        try:
            self.store.prioritize(self.selected_job_ids(), stage=self.current_stage(), exclude=self.controller.worker_ids())
        except ValueError as exc:
            self.show_notice(tr(str(exc)))
        self.refresh_jobs()

    def reorder_jobs(self, identifiers, before, stage):
        try:
            self.store.reorder(identifiers, before, stage=stage, exclude=self.controller.worker_ids())
        except ValueError as exc:
            self.show_notice(tr(str(exc)))
        self.refresh_jobs()

    def queue_schedules(self):
        from .queue_ui import ScheduleDialog
        run_dialog(ScheduleDialog(self.store, self))

    def queue_options(self):
        from .queue_ui import QueueOptionsDialog
        run_dialog(QueueOptionsDialog(self))

    def hide_to_tray(self):
        if self.desktop.available:
            self.hide()
        else:
            self.show_notice(tr("A system tray is unavailable. Keep VideoDock open for background work."))

    def show_timeline(self):
        identifiers = self.selected_job_ids()
        if identifiers:
            self.timeline_dialog(identifiers[0])
        else:
            self.show_notice(tr("Select a job to view its timeline."))

    def timeline_dialog(self, identifier):
        job = self.store.get(identifier)
        if not job:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(tr("Job timeline — " + job["title"]))
        dialog.resize(900, 580)
        layout = QVBoxLayout(dialog)
        text = QPlainTextEdit()
        text.setReadOnly(True)
        details = (f"Status: {job['status']} · Stage: {job['stage']} · Download attempts: {job['attempts']}\n"
                   f"Download: {job['download_status']} · Captions: {job['caption_status']} · Translation: {job['translation_status']}\n"
                   f"Source: {job['url']}\nFolder: {job['destination']}\nOutput: {job['output']}\n"
                   f"Subtitles: {', '.join(job['caption_paths'])}\nLanguage: {job['caption_language_result']}\n"
                   f"Processed: {duration_text(job['processed_duration'])}\n{job['caption_preview']}\n{job['error']}\n\n")
        text.setPlainText(details + ("\n\n".join(f"{event['at']} · {event['stage']} · {event['kind']}\n{event['detail']}"
                                              for event in self.store.timeline(identifier)) or "No recorded events for this older job."))
        layout.addWidget(text)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        run_dialog(dialog)

    def browse_destination(self):
        folder = QFileDialog.getExistingDirectory(self, tr("Choose destination"), self.destination.text())
        if folder:
            self.destination.setText(folder)

    def _destination_folder(self, *, existing=False):
        """Use the same Save to path for downloads, imports and Explorer."""
        value = self.destination.text().strip()
        try:
            if not value or "\x00" in value:
                raise ValueError
            folder = Path(value).expanduser().resolve()
            if existing and not folder.is_dir():
                raise ValueError
        except (OSError, RuntimeError, ValueError) as exc:
            message = ("Choose an existing Save to folder before opening it." if existing
                       else "Choose a destination in Downloads first.")
            raise ValueError(message) from exc
        if not existing:
            check_destination(folder)
        return str(folder)

    def enqueue(self, selected=None):
        if selected is None or isinstance(selected, bool):
            selected = self.preview_rows.selected_indices()
        if not selected:
            self.show_notice(tr("Select at least one preview entry."))
            return
        try:
            settings = self.settings_panel.settings()
            destination = self._destination_folder()
            drive = self.store.preference("drive", {})
            added, skipped = self.store.enqueue(
                [self.items[index] for index in selected],
                settings,
                destination,
                {
                    position: self.overrides[index]
                    for position, index in enumerate(selected)
                    if index in self.overrides
                },
                self.playlist_folders.isChecked(),
                self.duplicates.isChecked(),
                drive=drive if drive.get("enabled") else None,
            )
            self.store.set_preference("settings", settings.to_dict())
            self.store.set_preference("playlist_folders", self.playlist_folders.isChecked())
            if self.remember_destination.isChecked():
                self.store.set_preference("destination", destination)
            notice = tr("Added {0} to the queue.", added)
            if skipped:
                notice += " " + (tr("Skipped one duplicate.") if skipped == 1 else tr("Skipped {0} duplicates.", skipped))
            if added:
                running = self.controller.stage_running("download")
                if not running:
                    self.queue_tabs.setCurrentWidget(self.queue)
                notice += " " + tr("Queue is running." if running else "Click Start queue to download.")
            self.refresh_jobs()
            self.show_notice(notice)
            self.controller.pump()
        except (OSError, ValueError) as exc:
            self.show_notice(tr(str(exc)))

    def selected_job_ids(self) -> list[str]:
        if self.tabs.currentWidget() is self._queue_page and self._queue_page.ready:
            return self._queue_page.selected_ids()
        queue = self.queue_tabs.currentWidget()
        return [index.data(Qt.ItemDataRole.UserRole) for index in queue.selectionModel().selectedRows()]

    def current_stage(self):
        if self.tabs.currentWidget() is self._queue_page and self._queue_page.ready:
            return tuple(self._queue_page.queues)[self._queue_page.tabs.currentIndex()]
        return tuple(self.stage_queues)[self.queue_tabs.currentIndex()]

    def queue_changed(self, *_):
        running = self.controller.stage_running(self.current_stage())
        self.start_button.setEnabled(not running and not self.controller.maintenance)
        self.start_button.setVisible(not running)
        self.pause_button.setEnabled(running)
        self.pause_button.setVisible(running)
        if self._queue_page.ready:
            self._queue_page.start.setEnabled(self.start_button.isEnabled())
            self._queue_page.pause.setEnabled(running)
        self.job_selected()

    def show_queue(self, stage):
        self.tabs.setCurrentIndex(0)
        self.queue_tabs.setCurrentWidget(self.stage_queues[stage])

    def open_destination(self):
        try:
            path = self._destination_folder(existing=True)
        except ValueError as exc:
            self.show_notice(tr(str(exc)))
            return
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(path)):
            self.show_notice(tr("Windows could not open the Save to folder."))

    def selected_history_ids(self):
        return [index.data(Qt.ItemDataRole.UserRole) for index in self.history.selectionModel().selectedRows()]

    def _history_worker_ids(self):
        return self.controller.worker_ids() | self.controller.upload_workers.keys()

    def history_selected(self):
        self._history_owners = self._history_worker_ids()
        selectable = set(self.selected_history_ids()).difference(self._history_owners, self._history_uploads)
        self.clear_selected_button.setEnabled(bool(selectable))
        self.clear_cancelled_button.setEnabled(any(
            key not in self._history_owners and key not in self._history_uploads for key in self._cancelled_ids
        ))
        cancelled = bool(selectable & self._cancelled_ids)
        self.restore_cancelled_button.setEnabled(cancelled)
        self.restore_cancelled_button.setVisible(cancelled)

    def restore_cancelled_history(self):
        count, skipped = self.store.restore_cancelled(self.selected_history_ids(), exclude=self._history_worker_ids())
        self.refresh_jobs()
        self.controller.pump()
        self.show_notice(tr('Restored {0} cancelled entries; {1} skipped (ineligible or already queued). Queue start/pause settings are unchanged.', count, skipped))

    def edit_history_notes(self):
        job = self._history_job()
        if job:
            notes, accepted = QInputDialog.getMultiLineText(self, tr("History notes"), tr("Notes"), job.get("notes", ""))
            if accepted:
                self.store.update(job["id"], notes=notes)
                self.refresh_jobs()

    def clear_selected_history(self):
        count = self.store.clear_history(self.selected_history_ids(), exclude=self._history_worker_ids())
        self.refresh_jobs()
        self.show_notice(tr('Cleared {0} selected history records. Saved files are retained.', count))

    def clear_cancelled_history(self):
        count = self.store.clear_history(cancelled_only=True, exclude=self._history_worker_ids())
        self.refresh_jobs()
        self.show_notice(tr('Cleared {0} cancelled history records. Saved files are retained.', count))

    def change_history_sort(self, *_):
        value = self.history_sort.currentData()
        if value is not None:
            self.history_order.sorted()
            self.store.set_preference("history_sort", value)
            self.filter_history()

    def history_sort_changed(self, column, order):
        value = [column, order == Qt.SortOrder.DescendingOrder]
        self.store.set_preference("history_sort", value)
        self.history_sort.blockSignals(True)
        self.history_sort.setCurrentIndex(self.history_sort.findData(value))
        self.history_sort.blockSignals(False)

    def refresh_jobs(self):
        self.update_settings_summary(refresh_indicators=False)
        revision = self.store.desktop_revision
        jobs = None
        if revision != self._jobs_revision:
            jobs = self._refresh_job_rows()
            self._jobs_revision = revision
        else:
            self.refresh_queue_settings()
            if self._history_jobs is not None:
                self._refresh_history_actions()
        self._caption_status(self._queue_jobs.get(self.controller.caption_id))
        active = len(self.controller.active) + bool(self.controller.caption_id)
        self.summary.setText(tr('{0} active · {1} queued · {2} completed', active, self._queued_count, self._complete_count))
        self.queue_changed()
        # A downloaded file can disappear without a database change.
        self.refresh_preview_states(jobs)

    def _refresh_job_rows(self):
        full = self._history_jobs is not None or self._library.ready
        jobs = self.store.desktop_jobs("all" if full else "queue")
        records = {job["id"]: job for job in jobs if job["status"] not in {"completed", "partial"} and not job["removed"]}
        shared = self.shared_comparison_settings()
        if shared != self._shared_settings:
            changed = set(records)
        else:
            changed = {key for key, job in records.items() if job != self._queue_jobs.get(key)}
        reordered = list(records) != list(self._queue_jobs)
        self._queue_jobs, self._shared_settings = records, shared
        if changed or reordered:
            self.download_queue_filters.choices(records.values())
            if self._queue_page.ready:
                self._queue_page.filters.choices(records.values())
            self.filter_queues(changed)
        if self._history_jobs is not None:
            self.refresh_history(jobs)
        if self._library.ready:
            self._library.refresh(jobs=jobs)
        self.required_model_button.setVisible(any(job["status"] == "waiting_model" for job in records.values()))
        self._queued_count = sum(job["status"] in PENDING for job in records.values())
        self._complete_count = sum(job["status"] == "completed" for job in jobs) if full else self.store.completed_count()
        if self._queue_page.ready:
            self.refresh_uploads()
        return jobs if full else None

    def queue_views(self):
        yield self.stage_queues, self.queue_tabs, self.download_queue_filters
        if self._queue_page.ready:
            yield self._queue_page.queues, self._queue_page.tabs, self._queue_page.filters

    def filter_queues(self, changed=frozenset()):
        pending = {stage: [] for stage, _ in STAGES}
        for job in self._queue_jobs.values():
            pending[job["stage"]].append(job)
        for views, tabs, filters in self.queue_views():
            query = filters.query()
            for index, (stage, title) in enumerate(STAGES):
                count = views[stage].populate(pending[stage], query, changed, self._shared_settings)
                total = len(pending[stage])
                views[stage].set_filtered_empty(tr("No matching queue entries") if total and not count else "")
                text = (tr('{0} ({1}/{2})', tr(title), count, total) if count != total
                        else tr('{0} ({1})', tr(title), count))
                if tabs.tabText(index) != text:
                    tabs.setTabText(index, text)
        self.job_selected()

    def update_progress(self, identifier, fields):
        job = self._queue_jobs.get(identifier)
        if not job:
            return
        job.update(fields)
        for views, _, filters in self.queue_views():
            views[job["stage"]].update_progress(job)
            # An updated-date filter can change membership across midnight.
            if filters.date_field.currentData() == "updated" and (
                filters.from_enabled.isChecked() or filters.to_enabled.isChecked()
            ):
                self.filter_queues({identifier})
                break
        if identifier == self.controller.caption_id:
            self._caption_status(job)

    def _caption_status(self, job):
        self.caption_progress.setVisible(bool(job))
        text = (f"{job['stage'].capitalize()} · {job['title']} · processed {duration_text(job['processed_duration'])}\n"
                f"{job['caption_preview']}" if job else "")
        lines = text.split("\n", 1)
        self.caption_progress.setText(lines[0] + ("\n" + " ".join(lines[1].split()) if len(lines) > 1 else ""))
        self.caption_progress.setToolTip(text)

    def refresh_history(self, jobs):
        # Transfer state can change without touching a job. Read it once per
        # snapshot so selecting a row never has to scan the upload queue.
        uploads = self.store.protected_upload_ids()
        uploads_changed = uploads != self._history_uploads
        self._history_uploads = uploads
        entries = [job for job in reversed(jobs) if job["status"] in {"completed", "partial", "failed", "cancelled"}]
        if entries != self._history_jobs:
            self._history_jobs = entries
            self._cancelled_ids = {job["id"] for job in entries if job["status"] == "cancelled"}
            self.history_filters.choices(entries)
            self.filter_history()
        elif uploads_changed:
            self.history_selected()
        else:
            self._refresh_history_actions()

    def _refresh_history_actions(self):
        # A worker can exit after its final database write. Recheck large
        # selections only when the worker set changes.
        if self._history_worker_ids() != self._history_owners:
            self.history_selected()

    def filter_history(self, *_):
        if self._history_jobs is None:
            self.refresh_history(self.store.desktop_jobs("history"))
            return
        history = self.history_order.ordered(self._history_jobs, lambda job: job["id"])
        query = self.history_filters.query()
        visible = [job for job in history if matches_record(job, query)]
        self.history_count.setText(tr('{0} of {1} history entries', len(visible), len(history)))
        self.history.set_filtered_empty(tr("No matching history entries") if history and not visible else "")
        column, descending = self.store.preference("history_sort", [8, True])
        if not isinstance(column, int) or not 0 <= column < self.history.columnCount():
            column = 8
        manual = self.history_order.manual
        if not manual:
            header = self.history.horizontalHeader()
            with QSignalBlocker(header):
                header.setSortIndicator(column, Qt.SortOrder.DescendingOrder if descending else Qt.SortOrder.AscendingOrder)
        self.history.setSortingEnabled(not manual)
        self.history.model().replace(visible)
        with QSignalBlocker(self.history_sort):
            self.history_sort.setCurrentIndex(-1 if manual else self.history_sort.findData([column, descending]))
        self.history_selected()

    def refresh_uploads(self):
        if not self._queue_page.ready:
            return
        uploads = self.store.uploads(with_titles=True)
        if uploads == self._upload_jobs:
            return
        self._upload_jobs = uploads
        transfer_table = self.queue_page.upload_table
        transfer_table.setVisible(bool(uploads))
        self.queue_page.transfers.setVisible(bool(uploads))
        self.queue_page.transfer_controls.setVisible(bool(uploads))
        ordered = self.queue_page.upload_order.ordered(uploads, lambda upload: upload["job_id"])
        transfer_table.model().replace(ordered)
        self.queue_page.transfers.setText("Google Drive · " + " · ".join(f"{sum(u['state'] == state for u in uploads)} {tr(state.capitalize())}"
                                          for state in ("waiting", "uploading", "completed", "failed", "cancelled")) if uploads else "")
        self._queue_page.transfers.setToolTip("\n".join(
            f"{u['title'] or u['job_id']}: {u['state']} {u['progress']:.0f}% {u['error']}" for u in uploads
        ))

    def job_selected(self):
        jobs = [self._queue_jobs[key] for key in self.selected_job_ids() if key in self._queue_jobs]
        self.cancel_button.setEnabled(
            any(job and job["status"] in ACTIVE | PENDING for job in jobs)
        )
        self.retry_button.setEnabled(
            any(job and job["status"] in {"partial", "failed", "cancelled"} for job in jobs)
        )
        prioritizable = bool(jobs) and all(job and job["status"] in PENDING and not job["removed"]
                                         and job["id"] not in self.controller.worker_ids() for job in jobs)
        self.prioritize_action.setEnabled(prioritizable)
        self.remove_button.setEnabled(bool(jobs))
        can_download_model = (any(job["status"] == "waiting_model" for job in jobs)
                              and (components.managed() or dependencies.local_models_available()))
        for action in (self.cancel_button, self.retry_button, self.remove_button):
            action.setVisible(action.isEnabled())
        if self._queue_page.ready:
            page = self._queue_page
            page.action_buttons["Prioritize selected"].setEnabled(prioritizable)
            page.action_buttons["Edit selected pending jobs…"].setEnabled(prioritizable)
            page.action_buttons["Compare selected with shared settings…"].setEnabled(bool(jobs))
            page.action_buttons["Job timeline…"].setEnabled(bool(jobs))
            page.action_buttons["Download required model"].setEnabled(can_download_model)
            page.cancel.setEnabled(self.cancel_button.isEnabled())
            page.retry.setEnabled(self.retry_button.isEnabled())
            page.remove.setEnabled(bool(jobs))
            pausable = PENDING | {"inspecting", "downloading", "preparing", "transcribing", "translating"}
            page.pause_selected.setEnabled(any(not job["held"] and job["status"] in pausable for job in jobs))
            page.resume_selected.setEnabled(any(job["held"] and job["status"] == "paused"
                                                and job["id"] not in self.controller.worker_ids() for job in jobs))
        self.required_model_button.setEnabled(can_download_model)
        if len(jobs) == 1 and jobs[0] and jobs[0]["error"]:
            self.show_notice(tr(jobs[0]["error"]))

    def cancel_jobs(self):
        self.controller.cancel(self.selected_job_ids())

    def remove_jobs(self):
        self.controller.remove(self.selected_job_ids())
        self.show_notice(tr("Removed selected entries from the queue. History and saved files are retained."))

    def download_required_model(self):
        for identifier in self.selected_job_ids():
            job = self.store.get(identifier)
            if job and job["status"] == "waiting_model":
                self.controller.start_model_download(
                    job.get("waiting_model_id") or job["settings"]["caption_model"],
                    DownloadSettings.from_dict(job["settings"]),
                )

    def import_subtitles(self):
        files, _ = QFileDialog.getOpenFileNames(self, tr("Import subtitles"), "", "Subtitles (*.srt *.vtt)")
        if not files:
            return
        try:
            from dataclasses import replace

            settings = self.settings_panel.settings()
            if settings.translation_source_language == "auto":
                raise ValueError("Set Source language override before importing subtitles.")
            destination = self._destination_folder()
            settings = replace(settings, caption_mode="sidecar")
            self.store.queue_subtitles(files, settings, destination)
            self.show_queue("translation" if settings.translate else "caption")
            self.refresh_jobs()
            self.controller.pump()
            self.show_notice(tr("Subtitle jobs added. Click Start queue to process them."))
        except (ValueError, OSError) as exc:
            self.show_notice(tr(str(exc)))

    def translate_history(self):
        job = self._history_job()
        if not job:
            self.show_notice(tr("Select a history item with saved subtitles."))
            return
        try:
            from dataclasses import replace

            settings = self.settings_panel.settings()
            self.store.queue_translation(
                job,
                replace(
                    settings,
                    caption_mode=("sidecar" if settings.caption_mode == "none" else settings.caption_mode),
                ),
            )
            self.show_queue("translation")
            self.refresh_jobs()
            self.controller.pump()
            self.show_notice(tr("Translation queued from saved source subtitles. Click Start queue."))
        except (ValueError, OSError) as exc:
            self.show_notice(tr(str(exc)))

    def retry_language(self):
        from PySide6.QtWidgets import QInputDialog

        job = self._history_job()
        if not job or not job["settings"].get("target_languages"):
            self.show_notice(tr("Select a history item with translation targets."))
            return
        language, ok = QInputDialog.getItem(
            self, tr("Retry language"), tr("Language"), job["settings"]["target_languages"], 0, False
        )
        if ok:
            try:
                choice, selected = QInputDialog.getItem(
                    self,
                    tr("Manual translations"),
                    tr("Regeneration"),
                    ["Keep manual edits", "Regenerate manual edits too"],
                    0,
                    False,
                )
                if not selected:
                    return
                overwrite = choice == "Regenerate manual edits too"
                self.store.retry_language(job["id"], language, overwrite_manual=overwrite)
                self.show_queue("translation")
                self.refresh_jobs()
                self.controller.pump()
                self.show_notice(tr("Language queued for regeneration."))
            except (ValueError, OSError) as exc:
                self.show_notice(tr(str(exc)))

    def import_local_media(self):
        files, _ = QFileDialog.getOpenFileNames(
            self,
            tr("Import audio/video for captions"),
            "",
            "Media (*.mp4 *.webm *.mkv *.mov *.mp3 *.m4a *.wav *.flac *.ogg);;All files (*)",
        )
        if files:
            try:
                settings = self.settings_panel.settings()
                destination = self._destination_folder()
                count = self.store.queue_captions(files, settings, destination)
                self.show_queue("caption")
                self.show_notice(tr('Added {0} local caption jobs. Click Start queue to process them.', count))
                self.refresh_jobs()
                self.controller.pump()
            except (ValueError, OSError) as exc:
                self.show_notice(tr(str(exc)))

    def generate_history_captions(self):
        selected = self.selected_history_ids()
        if not selected:
            self.show_notice(tr("Select one or more history items with saved media to generate captions."))
            return
        try:
            from dataclasses import replace

            settings = self.settings_panel.settings()
        except ValueError as exc:
            self.show_notice(tr(str(exc)))
            return
        added, skipped = 0, []
        owned = set(self.controller.active) | {self.controller.caption_id}
        for identifier in selected:
            job = self.store.get(identifier)
            if not job:
                skipped.append("A selected history item no longer exists")
                continue
            try:
                if identifier in owned:
                    raise ValueError("The job is still finishing; try again when it is idle")
                actual = next((Path(job[field]) for field in ("media_path", "output")
                               if job[field] and Path(job[field]).is_file()), None)
                if actual is None:
                    raise ValueError("Saved media is missing")
                current = settings
                if actual.suffix.lower() in {".mp3", ".m4a"}:
                    current = replace(settings, format=actual.suffix[1:], caption_mode="sidecar")
                added += self.store.queue_captions([str(actual)], current, job["destination"])
            except (ValueError, OSError) as exc:
                skipped.append(f"#{job['sequence']}: {exc}")
        if added:
            self.show_queue("caption")
            self.refresh_jobs()
            self.controller.pump()
        message = f"Added {added} caption jobs from {len(selected)} selected history items."
        if added and not self.controller.stage_running("caption"):
            message += " Click Start queue in Captioning to process them."
        if skipped:
            message += f" Skipped {len(skipped)}: " + "; ".join(skipped) + "."
        self.show_notice(tr(message))

    def edit_history_captions(self):
        job = self._history_job()
        if not job or not job["cues_path"] or not Path(job["cues_path"]).is_file():
            self.show_notice(tr("Select a completed job with local captions to correct text and timing."))
            return
        if job["id"] == self.controller.caption_id:
            return
        try:
            dialog = CaptionEditor(job, self)
            if dialog.exec() == QDialog.DialogCode.Accepted:
                self.controller.reexport(job, dialog.cues())
            dialog.deleteLater()
        except (ValueError, OSError) as exc:
            self.show_notice(tr(str(exc)))

    def retry_jobs(self):
        for job_id in self.selected_job_ids():
            self.store.retry(job_id)
        self.refresh_jobs()
        self.controller.pump()

    def set_concurrency(self, value: int):
        self.controller.limit = value
        self.store.set_preference("concurrency", value)
        self.controller.pump()

    def _history_job(self) -> dict | None:
        row = self.history.currentRow()
        return self.store.get(self.history.item(row, 0).data(Qt.ItemDataRole.UserRole)) if row >= 0 else None

    def open_history_file(self):
        job = self._history_job()
        if job and job["output"] and Path(job["output"]).is_file():
            QDesktopServices.openUrl(QUrl.fromLocalFile(job["output"]))
        else:
            self.show_notice(tr("Select a completed job with an existing output file."))

    def open_history_folder(self):
        job = self._history_job()
        if job:
            QDesktopServices.openUrl(QUrl.fromLocalFile(job["destination"]))

    def show_job_details(self, *_):
        selected = self.selected_job_ids()
        if selected:
            self._job_details(self.store.get(selected[0]))

    def show_history_details(self, *_):
        self._job_details(self._history_job())

    def _job_details(self, job: dict | None):
        if job:
            self.timeline_dialog(job["id"])

    def refresh_dependencies(self):
        if self._dependency_probe is None:
            self.refresh_tools_button.setEnabled(False)
            self._dependency_probe = DependencyProbe()
            self._dependency_probe.finished.connect(self._dependencies_ready)
            QThreadPool.globalInstance().start(self._dependency_probe.run)

    @Slot(str)
    def _dependencies_ready(self, report):
        self._dependency_probe = None
        self.dependencies.setPlainText(report)
        self.refresh_tools_button.setEnabled(True)

    def check_update(self):
        self.update_info.setText(tr("Checking the official release…"))
        self._background_request({"action": "update_check"}, self._update_event)

    def install_update(self):
        if self.controller.active:
            self.show_notice(tr("Pause the queue and wait for active jobs to finish before updating the engine."))
            return
        if self.release:
            self.controller.pause()
            self.controller.maintenance = True
            self.refresh_jobs()
            self.update_info.setText(tr("Downloading and verifying the engine…"))
            self._background_request(
                {"action": "update_install", "release": self.release}, self._update_event
            )

    def _update_event(self, event: dict):
        if event["type"] == "update_available":
            self.release = event["release"]
            self.update_info.setText(
                tr('Installed: {0} · Latest: {1}. Click Install verified update to install this release.', self.release['current'], self.release['version'])
            )
        elif event["type"] == "update_installed":
            self.update_info.setText(tr("Verified engine installed. New jobs will use it."))
            self.release = None
            self.refresh_dependencies()
        elif event["type"] == "error":
            self.update_info.setText(event["message"])

    def closeEvent(self, event):
        for presentation in self.table_layouts():
            if presentation.save_timer.isActive():
                presentation.save()
        if (hasattr(self, "desktop") and not self.desktop.exiting and not self.closing
                and self.desktop.available and self.store.preference("close_to_tray", False)):
            event.ignore()
            self.hide()
            return
        playlist = self.playlist_update_dialog
        if playlist:
            playlist.reject()
        if self.controller.busy or self.background or playlist and playlist.worker:
            event.ignore()
            self.closing = True
            self.setEnabled(False)
            self.show_notice(tr("Stopping workers and preserving partial downloads…"))
            self.controller.shutdown()
            if self.background:
                self.background.cancel()
            QTimer.singleShot(100, self._close_when_idle)
        else:
            self.preview_timer.stop()
            if self._dependency_probe is not None:
                self._dependency_probe.cancelled = True
                self._dependency_probe = None
            if self.network is not None:
                self.network.cancel()
            self.controller.timer.stop()
            self.controller.blockSignals(True)
            self.controller.pause()
            self.controller.blockSignals(False)
            if hasattr(self, "desktop"):
                self.desktop.arm("none")
                self.desktop.tray.hide()
            event.accept()

    def _close_when_idle(self):
        if (self.closing and not self.controller.busy and not self.background
                and not (self.playlist_update_dialog and self.playlist_update_dialog.worker)):
            self.close()
