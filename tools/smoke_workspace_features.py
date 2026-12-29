"""Isolated bilingual layout captures for preview, queue, cloud and settings UI.

No network, account authorization, model download or real user data is used.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    output = parser.parse_args().output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    os.environ["VIDEODOCK_DATA_DIR"] = str(output / "private-data")
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QFontDatabase
    from PySide6.QtWidgets import QApplication

    from videodock.drive_ui import DriveDialog
    from videodock.models import DownloadSettings
    from videodock.presets_ui import PresetDialog
    from videodock.queue_ui import BulkSettingsDialog
    from videodock.store import Store
    from videodock.ui import MainWindow

    application = QApplication([])
    application.setStyle("Fusion")
    for font in ("segoeui.ttf", "msjh.ttc"):
        file = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / font
        if file.is_file():
            QFontDatabase.addApplicationFont(str(file))
    captures = []
    for language in ("en", "zh-Hant"):
        folder = output / language
        folder.mkdir()
        store = Store(folder / "data/queue.sqlite3")
        store.set_preference("interface_language", language)
        window = MainWindow(store)
        window.controller.timer.stop()
        window.destination.setText(str(folder / "影片"))
        for index, title in enumerate(("Z · Intro 簡介", "A · Learning 機器學習", "B · Practice 練習"), 1):
            window._preview_event({"type": "item", "item": {"title": title, "url": f"https://youtu.be/fixture{index}",
                "playlist": "Learning · 學習", "index": index, "duration": 60 * index, "uploader": "Test creator"}})
        config = {"enabled": True, "mode": "backup", "folder_id": "fixture", "account_id": "fixture", "client_file": "fixture-only.json"}
        store.enqueue(window.items, DownloadSettings(), str(folder / "影片"), drive=config)
        jobs = store.jobs()
        store.update(jobs[1]["id"], stage="caption", status="caption_queued", download_status="complete", caption_status="queued")
        store.update(jobs[2]["id"], stage="translation", status="failed", download_status="complete", caption_status="complete", translation_status="failed", error="Fixture: translation interrupted")
        store.update_upload(jobs[0]["id"], state="failed", error="Fixture: upload interrupted, local files retained")
        window.refresh_jobs()
        window.show()

        def capture(widget, name, folder=folder):
            application.processEvents()
            path = folder / (name + ".png")
            assert widget.grab().save(str(path))
            captures.append(str(path.relative_to(output)))

        for width, height in ((1100, 680), (1380, 900)):
            window.resize(width, height)
            size = f"{width}x{height}"
            window.tabs.setCurrentIndex(0)
            window.preview.sortItems(2, Qt.SortOrder.AscendingOrder)
            capture(window, size + "-downloads")
            window.preview_filters_button.setChecked(True)
            window.preview_search.setText("learning")
            capture(window, size + "-preview-filters")
            window.reset_preview_filters()
            window.preview_filters_button.setChecked(False)
            window.preview_pane.toggle.setChecked(True)
            capture(window, size + "-preview-minimized")
            window.queue_pane.toggle.setChecked(True)
            capture(window, size + "-both-minimized")
            window.preview_pane.toggle.setChecked(False)
            window.queue_pane.toggle.setChecked(False)
            window.tabs.setCurrentWidget(window.queue_page)
            for index in range(3):
                window.queue_page.tabs.setCurrentIndex(index)
                capture(window, size + f"-queue-{index}")
            window.queue_page.filters.panel.show()
            capture(window, size + "-queue-filters")
            window.queue_page.filters.panel.hide()
            window.tabs.setCurrentIndex(0)
            window.preview_pane.toggle.setChecked(True)
            window.queue_filters_button.setChecked(True)
            window.download_queue_filters.panel.show()
            capture(window, size + "-download-queue-filters")
            window.download_queue_filters.panel.hide()
            window.queue_filters_button.setChecked(False)
            window.preview_pane.toggle.setChecked(False)
            window.preview_layout.collapse(2)
            capture(window, size + "-collapsed-column")
            window.preview_layout.restore_columns()
            for page in (window.download_settings_page, window.library, window.history.parentWidget()):
                window.tabs.setCurrentWidget(page)
                capture(window, size + f"-page-{window.tabs.currentIndex()}")
            window.tabs.setCurrentIndex(window.tabs.count() - 1)
            capture(window, size + "-preferences")
            window.show_system_resources.setChecked(False)
            capture(window, size + "-application-monitor-only")
            window.show_application_resources.setChecked(False)
            capture(window, size + "-monitors-hidden")
            window.show_system_resources.setChecked(True)
            window.show_application_resources.setChecked(True)
        for dialog_type, name in ((DriveDialog, "drive-setup"), (PresetDialog, "settings-presets")):
            dialog = dialog_type(window)
            dialog.show()
            capture(dialog, name)
            dialog.close()
        editor = BulkSettingsDialog(store.jobs(), DownloadSettings().to_dict(), window)
        editor.show()
        capture(editor, "job-editor-preset-access")
        picker = PresetDialog(window, target_panel=editor.panel, on_loaded=editor.preset_loaded)
        picker.show()
        capture(picker, "job-preset-picker")
        picker.apply()
        capture(editor, "job-editor-preset-loaded")
        editor.close()
        window.close()
        store.close()
    report = {"captures": captures, "count": len(captures), "languages": ["en", "zh-Hant"],
              "network_requests": 0, "fixture_upload_states_only": True, "real_account_used": False}
    (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"captures": len(captures), "report": str(output / 'report.json')}))


if __name__ == "__main__":
    main()
