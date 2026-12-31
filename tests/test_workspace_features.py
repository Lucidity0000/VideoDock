import json
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from string import Formatter

import pytest
from PySide6.QtCore import QObject, Qt, Signal

from videodock import controller, i18n, presets
from videodock.models import DownloadSettings
from videodock.ui import MainWindow


def preview(window):
    for title, duration, index in (("Zulu", 600, 12), ("Alpha", 60, 2), ("Beta", 120, 3)):
        window._preview_event({"type": "item", "item": {"title": title, "url": "https://youtu.be/" + title,
            "duration": duration, "index": index, "playlist": "Test", "uploader": "Creator"}})


def test_preview_sort_preserves_checks_overrides_and_visual_incoming_order(app, store, tmp_path):
    window = MainWindow(store)
    preview(window)
    window.overrides[0] = replace(DownloadSettings(), format="mp3")
    window.preview.item(window.preview_row(2), 0).setCheckState(Qt.CheckState.Unchecked)
    window.preview.sortItems(2, Qt.SortOrder.AscendingOrder)
    assert [item["title"] for item in window.checked_preview_items()] == ["Alpha", "Zulu"]
    assert window.items[window.preview_index(0)]["title"] == "Alpha"
    window.destination.setText(str(tmp_path / "out"))
    window.enqueue()
    assert [j["title"] for j in store.jobs()] == ["Alpha", "Zulu"]
    assert [j["settings"]["format"] for j in store.jobs()] == ["mp4", "mp3"]
    window.preview.sortItems(3, Qt.SortOrder.DescendingOrder)
    assert [window.preview_index(r) for r in range(3)] == [0, 2, 1]
    window.intervals.setText("12")
    window.select_intervals()
    assert [item["title"] for item in window.checked_preview_items()] == ["Zulu"]
    window.close()


def test_preview_search_combines_filters_and_existing_file_checks(app, store, tmp_path):
    output = tmp_path / "alpha.mp4"
    output.write_bytes(b"media")
    store.enqueue([{"url": "https://youtu.be/Alpha", "title": "Old Alpha"}], DownloadSettings(), str(tmp_path))
    store.update(store.jobs()[0]["id"], status="completed", output=str(output))
    window = MainWindow(store)
    preview(window)
    window.preview_search.setText("alpha creator")
    window.preview_state.setCurrentIndex(window.preview_state.findData("Downloaded"))
    visible = [window.preview_index(r) for r in range(3) if not window.preview.isRowHidden(r)]
    assert visible == [1]
    assert window.preview.item(window.preview_row(1), 5).text() == "Downloaded"
    output.unlink()
    window.refresh_jobs()
    assert all(window.preview.isRowHidden(r) for r in range(3))
    assert window.preview.item(window.preview_row(1), 5).text() == "Missing file"
    window.reset_preview_filters()
    assert all(not window.preview.isRowHidden(r) for r in range(3))
    assert len(window.checked_preview_items()) == 3
    window.close()


def test_dedicated_queue_actions_use_page_selection_and_filter(app, store, tmp_path):
    window = MainWindow(store)
    preview(window)
    store.enqueue(window.items, DownloadSettings(), str(tmp_path))
    window.refresh_jobs()
    window.tabs.setCurrentWidget(window.queue_page)
    view = window.queue_page.queues["download"]
    view.selectRow(1)
    identifier = window.selected_job_ids()[0]
    window.cancel_jobs()
    assert store.get(identifier)["status"] == "cancelled"
    original = next(r for r in range(window.queue.rowCount()) if window.queue.item(r, 0).data(Qt.ItemDataRole.UserRole) == identifier)
    assert window.queue.item(original, 3).text() == "Cancelled"
    window.queue_page.search.setText("Beta")
    assert view.rowCount() == 1 and view.item(0, 1).text() == "Beta"
    window.queue_page.tabs.setCurrentIndex(2)
    assert window.current_stage() == "translation"
    window.close()


def test_panel_and_column_preferences_survive_restart(app, store):
    window = MainWindow(store)
    window.resize(1380, 900)
    window.show()
    app.processEvents()
    window.download_splitter.setSizes([440, 200])
    window.download_splitter.splitterMoved.emit(440, 1)
    saved = store.preference("download_splitter")
    window.preview_layout.set_visible(4, False)
    window.preview_layout.set_compact(True)
    window.preview.horizontalHeader().moveSection(5, 1)
    window.preview.setColumnWidth(5, 180)
    window.preview_pane.toggle.click()
    window.queue_pane.toggle.click()
    assert window.preview_pane.content.isHidden() and window.queue_pane.content.isHidden()
    window.close()
    second = MainWindow(store)
    assert second.preview_pane.toggle.isChecked() and second.queue_pane.toggle.isChecked()
    assert second.preview.isColumnHidden(4)
    assert second.preview.verticalHeader().defaultSectionSize() == 27
    assert second.preview.horizontalHeader().logicalIndex(1) == 5
    # Preferred widths persist; rendered columns now fit the current viewport.
    assert store.preference("table_layout_preview")["widths"][5] == 180
    assert second.preview.columnWidth(5) >= second.preview_layout.minimum_width
    assert store.preference("download_splitter") == saved
    second.preview_layout.reset()
    assert not second.preview.isColumnHidden(4)
    assert second.preview.verticalHeader().defaultSectionSize() == 39
    second.close()


def test_minimizing_preview_reclaims_space_for_original_queue(app, store):
    window = MainWindow(store)
    window.resize(1380, 900)
    window.show()
    app.processEvents()
    original = window.queue_pane.height()
    window.preview_pane.toggle.click()
    app.processEvents()
    assert window.queue_pane.height() > original
    assert window.preview_pane.content.isHidden()
    window.preview_pane.toggle.click()
    app.processEvents()
    assert not window.preview_pane.content.isHidden()
    window.close()


def test_presets_roundtrip_settings_layouts_without_accounts_or_jobs(app, store, tmp_path):
    store.set_preference("drive", {"refresh_token": "private", "client_file": "private.json"})
    store.set_preference("video_players", ["personal.exe"])
    store.set_preference("interface_language", "zh-Hant")
    store.set_preference("concurrency", 3)
    store.set_preference("table_layout_preview", {"compact": True, "hidden": [4]})
    store.enqueue([{"title": "Kept", "url": "https://youtu.be/kept"}], DownloadSettings(), str(tmp_path))
    backup = presets.snapshot(store, replace(DownloadSettings(), format="mp3").to_dict())
    assert backup["format"] == "zido-settings"
    assert presets.validate_backup({**backup, "format": "videodock-settings"}) == backup
    assert "private" not in json.dumps(backup) and "video_players" not in backup["preferences"]
    file = tmp_path / "設定.json"
    presets.write_backup(file, backup)
    presets.save_preset(store, "Travel", backup)
    presets.restore(store, presets.read_backup(file))
    assert store.preference("settings")["format"] == "mp3"
    assert store.preference("concurrency") == 3
    assert store.preference("drive")["refresh_token"] == "private"
    assert len(store.jobs()) == 1
    assert store.preference("settings_presets")["Travel"]["version"] == 1


@pytest.mark.parametrize("patch", [
    {"settings": {"height": "720"}}, {"settings": {"height": 17}},
    {"preferences": {"concurrency": 50}}, {"preferences": {"drive": {}}},
    {"preferences": {"interface_language": "unknown"}}, {"preferences": {"table_layout_preview": {"hidden": [-1]}}},
])
def test_backup_rejects_invalid_inputs_atomically(store, patch):
    store.set_preference("concurrency", 2)
    value = {"format": presets.FORMAT, "version": 1, "settings": {}, **patch}
    with pytest.raises((TypeError, ValueError)):
        presets.restore(store, value)
    assert store.preference("concurrency") == 2 and store.preference("settings") is None


def test_traditional_chinese_interface_preserves_user_titles_and_settings(app, store):
    store.set_preference("interface_language", "zh-Hant")
    window = MainWindow(store)
    try:
        assert window.windowTitle() == window.shell.sidebar.name.text() == "Zido 字動"
        assert window.tabs.tabText(0) == "下載"
        assert window.tabs.tabText(1) == "佇列"
        assert window.preview.horizontalHeaderItem(2).text() == "標題"
        assert window.start_button.text() == "啟動佇列"
        assert window.preview_pane.toggle.text() == "收合"
        assert window.settings_panel.format.currentData() == "mp4"
        window._preview_event({"type": "item", "item": {"url": "https://youtu.be/literal", "title": "Downloaded",
                                  "playlist": "My list", "index": 1, "duration": 20}})
        assert window.preview.item(0, 2).text() == "Downloaded"
        assert window.preview_count.text() == "已勾選 1 個"
        assert i18n.tr("Unknown upstream error") == "Unknown upstream error"
        assert i18n.tr("{0} selected", 5) == "已勾選 5 個"
    finally:
        window.close()
        i18n.configure("en")


def test_localization_catalog_preserves_all_format_placeholders():
    catalog = json.loads((Path(i18n.__file__).with_name("locales") / "zh-Hant.json").read_text(encoding="utf-8"))
    def fields(text):
        return sorted((name, spec, conv) for _, name, spec, conv in Formatter().parse(text) if name is not None)
    for source, translated in catalog.items():
        assert fields(source) == fields(translated), source


def command(tmp_path, *arguments):
    return subprocess.run([sys.executable, "-m", "zido", "cli", "--data-dir", str(tmp_path / "data"),
                           "--json", *arguments], capture_output=True, encoding="utf-8", timeout=60)


def test_cli_presets_and_json_errors(tmp_path):
    result = command(tmp_path, "preset", "list")
    assert result.returncode == 0 and "Audio · MP3" in json.loads(result.stdout)
    assert command(tmp_path, "preset", "apply", "Audio · MP3").returncode == 0
    backup = tmp_path / "備份.json"
    assert command(tmp_path, "preset", "export", str(backup)).returncode == 0
    assert presets.read_backup(backup)["settings"]["format"] == "mp3"
    bad = command(tmp_path, "preset", "apply", "absent")
    assert bad.returncode == 2 and "Unknown preset" in bad.stderr


def test_cli_real_download_and_persisted_jobs(media_server, tmp_path):
    destination = tmp_path / "下載"
    result = command(tmp_path, "download", media_server + "/index.html", "--destination", str(destination), "--height", "360")
    assert result.returncode == 0, result.stderr + result.stdout
    jobs = command(tmp_path, "jobs")
    job = json.loads(jobs.stdout)[0]
    assert job["status"] == "completed" and Path(job["output"]).is_file()
    assert command(tmp_path, "run", "--stage", "download").returncode == 0


class FakeWorker(QObject):
    event = Signal(dict)
    ended = Signal(int)
    instances = []

    def __init__(self, request, parent):
        super().__init__(parent)
        self.request, self.errors = request, ""
        self.instances.append(self)

    def start(self):
        pass

    def cancel(self):
        self.event.emit({"type": "cancelled"})
        self.ended.emit(2)


def test_drive_handoff_failure_retry_recovery_and_completion_guard(app, store, tmp_path, monkeypatch):
    monkeypatch.setattr(controller, "WorkerProcess", FakeWorker)
    FakeWorker.instances.clear()
    config = {"enabled": True, "mode": "backup", "client_file": "client.json", "folder_id": "folder", "account_id": "account"}
    store.enqueue([{"title": "Drive", "url": "https://youtu.be/drive"}], DownloadSettings(), str(tmp_path), drive=config)
    job = store.jobs()[0]
    control = controller.QueueController(store)
    control.timer.stop()
    control.uploads_started = True
    control.pump_uploads()
    assert not FakeWorker.instances  # Media is not completed yet.
    store.update(job["id"], status="completed", output=str(tmp_path / "media.mp4"))
    control.run_jobs.add(job["id"])
    outcomes = []
    control.run_finished.connect(outcomes.append)
    control.pump_uploads()
    assert len(FakeWorker.instances) == 1 and store.uploads()[0]["state"] == "uploading"
    control._check_completion()
    assert not outcomes
    worker = FakeWorker.instances[-1]
    worker.event.emit({"type": "error", "message": "quota"})
    worker.ended.emit(1)
    assert store.get(job["id"])["status"] == "completed"
    assert store.uploads()[0]["state"] == "failed" and outcomes == [False]
    control.retry_uploads()
    worker = FakeWorker.instances[-1]
    worker.event.emit({"type": "drive_completed", "files": [{"id": "remote"}]})
    worker.ended.emit(0)
    assert store.uploads()[0]["files"] == [{"id": "remote"}]
    control.shutdown()
    store.update_upload(job["id"], state="uploading")
    restarted = controller.QueueController(store)
    restarted.timer.stop()
    assert store.uploads()[0]["state"] == "pending" and not restarted.upload_workers
    restarted.shutdown()


def test_cloud_target_fingerprint_survives_bulk_edit_and_frozen_configuration(store, tmp_path):
    item = {"title": "One", "url": "https://youtu.be/one"}
    config = {"enabled": True, "mode": "backup", "client_file": "client.json", "folder_id": "first", "account_id": "account"}
    assert store.enqueue([item], DownloadSettings(), str(tmp_path)) == (1, 0)
    assert store.enqueue([item], DownloadSettings(), str(tmp_path), drive=config) == (1, 0)
    cloud = store.jobs()[-1]
    assert store.enqueue([item], DownloadSettings(), str(tmp_path), drive=config) == (0, 1)
    config["folder_id"] = "second"
    assert store.upload_config(cloud["id"])["folder_id"] == "first"
    store.bulk_settings([cloud["id"]], {"height": 480})
    assert store.enqueue([item], replace(DownloadSettings(), height=480), str(tmp_path),
                         drive={**config, "folder_id": "first"}) == (0, 1)
    assert store.enqueue([item], DownloadSettings(), str(tmp_path), drive=config) == (1, 0)


def test_upload_pause_resumes_checkpoint_without_starting_media_queues(app, store, tmp_path, monkeypatch):
    monkeypatch.setattr(controller, "WorkerProcess", FakeWorker)
    config = {"enabled": True, "mode": "destination", "client_file": "client.json", "folder_id": "folder", "account_id": "account"}
    store.enqueue([{"title": "One", "url": "https://youtu.be/one"}], DownloadSettings(), str(tmp_path), drive=config)
    identifier = store.jobs()[0]["id"]
    store.update(identifier, status="completed", output=str(tmp_path / "test.mp4"))
    control = controller.QueueController(store)
    control.timer.stop()
    control.resume_uploads()
    assert control.upload_workers and not control.running
    control.cancel_uploads()
    assert store.uploads()[0]["state"] == "pending" and not control.upload_workers
    control.resume_uploads()
    assert control.upload_workers and not control.active
    control.shutdown()
