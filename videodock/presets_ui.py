"""Review and restore settings presets without touching existing jobs."""

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QPlainTextEdit,
    QVBoxLayout,
)

from . import presets
from .i18n import tr


class PresetDialog(QDialog):
    def __init__(self, window, *, target_panel=None, on_loaded=None):
        super().__init__(window)
        from .ui import button, label
        self.window, self.store, self.incoming = window, window.store, None
        self.target_panel, self.on_loaded = target_panel, on_loaded
        self.setWindowTitle(tr("Settings presets and backup"))
        self.resize(680, 570)
        layout = QVBoxLayout(self)
        layout.addWidget(label(tr("Save the current configuration, or review a preset before restoring it.")))
        self.choices = QComboBox()
        layout.addWidget(self.choices)
        actions = QHBoxLayout()
        for text, fn in (("Save current as…", self.save), ("Delete preset", self.delete),
                         ("Import backup…", self.load), ("Export current…", self.export)):
            actions.addWidget(button(tr(text), fn))
        layout.addLayout(actions)
        self.review = QPlainTextEdit()
        self.review.setReadOnly(True)
        layout.addWidget(self.review, 1)
        layout.addWidget(label(tr("Load a preset into the editor, review the changed fields, then apply the job edits. Global preferences and other jobs are unchanged."
                                 if target_panel else "Backups include settings and layout preferences. Accounts, credentials, queues, history, models and media are excluded. Existing jobs keep their settings."), "muted"))
        self.message = label(tr(""))
        layout.addWidget(self.message)
        layout.addWidget(button(tr("Load into editor" if target_panel else "Restore reviewed settings"), self.apply, True))
        layout.addWidget(button(tr("Close"), self.close))
        self.choices.currentIndexChanged.connect(self.select)
        self.refresh()

    def refresh(self):
        self.choices.clear()
        for name, data in {**presets.builtin_presets(), **self.store.preference("settings_presets", {})}.items():
            self.choices.addItem(tr(name), data)
        self.select()

    def select(self, *_):
        import json
        self.incoming = self.choices.currentData()
        self.review.setPlainText(json.dumps(self.incoming, ensure_ascii=False, indent=2))

    def current(self):
        panel = self.target_panel or self.window.settings_panel
        data = presets.snapshot(self.store, panel.settings().to_dict())
        data["preferences"]["destination"] = self.window.destination.text().strip()
        data["preferences"]["playlist_folders"] = self.window.playlist_folders.isChecked()
        return presets.validate_backup(data)

    def save(self):
        name, accepted = QInputDialog.getText(self, tr("Save preset"), tr("Preset name"))
        if accepted:
            try:
                presets.save_preset(self.store, name, self.current())
                self.refresh()
                self.choices.setCurrentText(name.strip())
            except ValueError as exc:
                self.message.setText(str(exc))

    def delete(self):
        data = self.store.preference("settings_presets", {})
        data.pop(self.choices.currentText(), None)
        self.store.set_preference("settings_presets", data)
        self.refresh()

    def load(self):
        import json
        path, _ = QFileDialog.getOpenFileName(self, tr("Import settings backup"), "", "JSON (*.json)")
        if path:
            try:
                self.incoming = presets.read_backup(path)
                self.review.setPlainText(json.dumps(self.incoming, ensure_ascii=False, indent=2))
                self.message.setText(tr("Backup validated. Review it, then restore when ready."))
            except (OSError, ValueError, TypeError) as exc:
                self.incoming = None
                self.message.setText(str(exc))

    def export(self):
        path, _ = QFileDialog.getSaveFileName(self, tr("Export settings backup"), "videodock-settings.json", "JSON (*.json)")
        if path:
            try:
                presets.write_backup(path, self.current())
                self.message.setText(tr("Settings backup saved."))
            except (OSError, ValueError) as exc:
                self.message.setText(str(exc))

    def apply(self):
        if self.incoming is None:
            return
        try:
            if self.target_panel:
                from .models import DownloadSettings
                data = presets.validate_backup(self.incoming)
                self.target_panel.load(DownloadSettings.from_dict(data["settings"]))
                if self.on_loaded:
                    self.on_loaded()
                self.accept()
                return
            presets.restore(self.store, self.incoming)
            self.window.apply_preferences()
            self.message.setText(tr("Settings restored. Interface language changes apply after restarting VideoDock."))
        except (OSError, ValueError, TypeError) as exc:
            self.message.setText(str(exc))
