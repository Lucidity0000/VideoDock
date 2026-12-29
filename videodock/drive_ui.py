"""Optional Drive destination/backup setup, without embedded sign-in."""

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QVBoxLayout,
)

from .drive import disconnect, token_path, validate_config
from .i18n import tr


class DriveDialog(QDialog):
    def __init__(self, window):
        super().__init__(window)
        from .ui import button, label
        self.window, self.store = window, window.store
        self.setWindowTitle(tr("Google Drive destination and backup"))
        self.resize(720, 430)
        layout = QVBoxLayout(self)
        self.enabled = QCheckBox(tr("Automatically upload completed jobs to Google Drive"))
        layout.addWidget(self.enabled)
        form = QFormLayout()
        self.mode = QComboBox()
        self.mode.addItem(tr("Backup · keep local destination"), "backup")
        self.mode.addItem(tr("Destination · download to local staging, then upload"), "destination")
        form.addRow(tr("Mode"), self.mode)
        self.client = QLineEdit()
        row = QHBoxLayout()
        row.addWidget(self.client, 1)
        row.addWidget(button(tr("Browse…"), self.browse))
        form.addRow(tr("Desktop OAuth client JSON"), row)
        self.folder = QLineEdit()
        self.folder.setPlaceholderText(tr("Leave blank to create/use VideoDock in My Drive"))
        form.addRow(tr("Drive folder ID"), self.folder)
        layout.addLayout(form)
        layout.addWidget(label(tr("Create a Desktop app OAuth client with Google Drive API enabled. Sign in through your browser. Access is limited to files/folders available to this app; an arbitrary existing folder may need additional access."), "muted"))
        layout.addWidget(label(tr("New jobs capture this destination. Uploads begin after all enabled stages finish successfully. Local media stays available for recovery; destination mode uses the Save to folder as staging. Keep VideoDock open for uploads."), "muted"))
        self.status = label(tr(""))
        layout.addWidget(self.status)
        actions = QHBoxLayout()
        self.connect_button = button(tr("Connect Google Drive…"), self.connect_account, True)
        actions.addWidget(self.connect_button)
        actions.addWidget(button(tr("Save configuration"), self.save))
        actions.addWidget(button(tr("Disconnect"), self.disconnect_account))
        actions.addWidget(button(tr("Close"), self.hide))
        layout.addLayout(actions)
        self.refresh()

    def refresh(self):
        config = self.store.preference("drive", {})
        self.enabled.setChecked(config.get("enabled", False))
        self.mode.setCurrentIndex(max(0, self.mode.findData(config.get("mode", "backup"))))
        self.client.setText(config.get("client_file", ""))
        self.folder.setText(config.get("folder_id", ""))
        self.status.setText(tr("Connected" if token_path().is_file() else "Not connected"))

    def config(self):
        current = self.store.preference("drive", {})
        return {"enabled": self.enabled.isChecked(), "mode": self.mode.currentData(),
                "client_file": self.client.text().strip(), "folder_id": self.folder.text().strip(),
                "account_id": current.get("account_id", "")}

    def browse(self):
        path, _ = QFileDialog.getOpenFileName(self, tr("Desktop OAuth client JSON"), "", "JSON (*.json)")
        if path:
            self.client.setText(path)

    def connect_account(self):
        if self.window.background:
            self.status.setText(tr("Wait for the current background operation to finish."))
            return
        try:
            config = validate_config({**self.config(), "enabled": True})
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        self.status.setText(tr("Complete Google Drive sign-in in your browser within five minutes."))
        self.connect_button.setEnabled(False)
        self.window._background_request({"action": "drive_auth", "config": config}, self.auth_event)
        if self.window.background:
            self.window.background.ended.connect(lambda *_: self.connect_button.setEnabled(True))

    def auth_event(self, event):
        if event["type"] == "drive_auth_url":
            QDesktopServices.openUrl(QUrl(event["url"]))
        elif event["type"] == "drive_connected":
            self.store.set_preference("drive", event["config"])
            self.refresh()
            self.window.update_cloud_summary()
        elif event["type"] in {"error", "cancelled"}:
            self.status.setText(event.get("message", "Sign-in cancelled."))

    def save(self):
        try:
            config = self.config()
            if config["enabled"]:
                config = validate_config(config)
                if not token_path().is_file() or not config.get("account_id") or not config.get("folder_id"):
                    raise ValueError("Connect Google Drive before enabling automatic uploads.")
            self.store.set_preference("drive", config)
            self.window.update_cloud_summary()
            self.status.setText(tr("Google Drive configuration saved for new jobs."))
        except ValueError as exc:
            self.status.setText(str(exc))

    def disconnect_account(self):
        self.window.controller.cancel_uploads()
        if self.window.background and self.window.background.request.get("action") == "drive_auth":
            self.window.background.cancel()
        disconnect()
        self.store.set_preference("drive", {})
        self.refresh()
        self.window.update_cloud_summary()
