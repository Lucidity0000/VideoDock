import json
import os
import subprocess
import sys
import threading
from dataclasses import replace
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QMessageBox, QPushButton

from videodock import presets, process_resources, resources
from videodock.caption_ui import CaptionEditor
from videodock.models import DownloadSettings
from videodock.presets_ui import PresetDialog
from videodock.queue_ui import BulkSettingsDialog, ComparisonDialog
from videodock.saved_lists_ui import SavedListEditor
from videodock.ui import MainWindow


def items():
    return [{"title": title, "url": "https://youtu.be/" + title, "playlist": "List", "index": i, "duration": 60}
            for i, title in enumerate(("Alpha", "Bravo", "Charlie"), 1)]


def drop_last(table, row):
    table.selectRow(row)
    accepted = []
    event = SimpleNamespace(source=lambda: table, position=lambda: QPointF(5, table.viewport().height() + 10),
                            acceptProposedAction=lambda: accepted.append(True), ignore=lambda: None)
    table.dropEvent(event)
    assert accepted


def test_preset_at_download_settings_bottom_and_job_editor_review(app, store, tmp_path):
    store.enqueue(items(), DownloadSettings(), str(tmp_path))
    window = MainWindow(store)
    assert window.settings_presets_button.parent() is window.download_settings_page
    editor = BulkSettingsDialog(store.jobs(), DownloadSettings().to_dict(), window)
    standard = editor.findChildren(QDialogButtonBox)[-1]
    assert standard.button(QDialogButtonBox.StandardButton.Apply).text()
    assert standard.button(QDialogButtonBox.StandardButton.Cancel).text()
    assert editor.preset_button.text() == "Settings presets / backup…"
    dialog = PresetDialog(window, target_panel=editor.panel, on_loaded=editor.preset_loaded)
    dialog.incoming = presets.snapshot(store, replace(DownloadSettings(), height=720).to_dict())
    dialog.incoming["preferences"]["concurrency"] = 4
    dialog.apply()
    assert dialog.result() == QDialog.DialogCode.Accepted
    assert editor.panel.settings().height == 720
    height = next(editor.fields.item(i) for i in range(editor.fields.count()) if editor.fields.item(i).data(Qt.ItemDataRole.UserRole) == "height")
    assert height.checkState() == Qt.CheckState.Checked
    assert all(job["settings"]["height"] == 1080 for job in store.jobs())
    assert window.settings_panel.settings().height == 1080 and store.preference("concurrency") is None
    editor.apply()
    assert all(job["settings"]["height"] == 720 for job in store.jobs())
    assert window.settings_panel.settings().height == 1080
    editor.close()
    window.close()


def test_job_preset_cannot_bypass_stage_locks(app, store, tmp_path, monkeypatch):
    settings = replace(DownloadSettings(), caption_mode="sidecar", caption_source="local", height=480)
    store.enqueue(items()[:1], settings, str(tmp_path))
    identifier = store.jobs()[0]["id"]
    store.update(identifier, stage="caption", status="caption_queued", media_path=str(tmp_path / "file.mp4"))
    window = MainWindow(store)
    editor = BulkSettingsDialog(store.jobs(), settings.to_dict(), window)
    before = store.get(identifier)["settings"]
    editor.panel.load(replace(settings, height=1080))
    editor.preset_loaded()
    errors = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: errors.append(args[-1]))
    editor.apply()
    assert errors and store.get(identifier)["settings"] == before
    editor.close()
    window.close()


@pytest.mark.parametrize("panel", ["download", "page"])
def test_queue_filters_combine_live_status_format_errors_and_reset(app, store, tmp_path, panel):
    store.enqueue(items(), DownloadSettings(), str(tmp_path), overrides={1: DownloadSettings(format="mp3")})
    identifiers = [job["id"] for job in store.jobs()]
    store.update(identifiers[1], status="failed", download_status="failed", error="timeout on source")
    store.update(identifiers[2], status="downloading", download_status="downloading")
    window = MainWindow(store)
    window.controller.timer.stop()
    # MainWindow recovers interrupted stages; use a live update after launch.
    store.update(identifiers[2], status="downloading", download_status="downloading")
    filters = window.download_queue_filters if panel == "download" else window.queue_page.filters
    view = window.queue if panel == "download" else window.queue_page.queues["download"]
    window.refresh_jobs()
    assert view.rowCount() == 3
    filters.result.setCurrentIndex(filters.result.findData("failed"))
    filters.format.setCurrentIndex(filters.format.findData("mp3"))
    filters.search.setText("bravo timeout")
    assert view.rowCount() == 1 and view.item(0, 0).data(Qt.ItemDataRole.UserRole) == identifiers[1]
    filters.from_enabled.setChecked(True)
    filters.from_date.setDate(filters.from_date.date().addYears(5))
    assert view.rowCount() == 0
    filters.reset()
    assert view.rowCount() == 3 and filters.result.currentData() == "any_status"
    filters.result.setCurrentIndex(filters.result.findData("downloading"))
    assert view.rowCount() == 1 and view.item(0, 1).text() == "Charlie"
    store.update(identifiers[2], status="queued", download_status="queued")
    window.close()


def test_dedicated_queue_actions_are_expanded_without_more(app, store):
    window = MainWindow(store)
    window.tabs.setCurrentWidget(window.queue_page)
    window.show()
    app.processEvents()
    names = [button.text() for button in window.queue_page.findChildren(QPushButton)]
    assert "More…" not in names
    assert len(window.queue_page.action_buttons) == 7
    assert all(button.isVisible() for button in window.queue_page.action_buttons.values())
    window.close()


@pytest.mark.parametrize("panel", ["preview", "history", "library", "uploads", "download", "caption", "translation", "page_download", "page_caption", "page_translation"])
def test_all_main_tables_collapse_identity_columns_and_restore_width(app, store, panel):
    window = MainWindow(store)
    tables = {"preview": window.preview, "history": window.history, "library": window.library.entries,
              "uploads": window.queue_page.upload_table, **window.stage_queues,
              **{"page_" + stage: table for stage, table in window.queue_page.queues.items()}}
    table = tables[panel]
    presentation = table.table_layout
    width = max(table.columnWidth(0), 40)
    table.setColumnWidth(0, width)
    presentation.collapse(0)
    assert table.isColumnHidden(0)
    presentation.set_visible(0, True)
    assert not table.isColumnHidden(0) and table.columnWidth(0) >= 40
    table.horizontalHeader().sectionHandleDoubleClicked.emit(0)
    assert not table.isColumnHidden(0)  # Divider double-click now fits instead of hiding.
    presentation.restore_columns()
    assert not table.isColumnHidden(0)
    for column in range(table.columnCount()):
        presentation.collapse(column)
    assert sum(not table.isColumnHidden(c) for c in range(table.columnCount())) == 1
    window.close()


def test_preview_drag_keeps_checkboxes_overrides_and_incoming_order(app, store):
    window = MainWindow(store)
    window.show()
    for item in items():
        window._preview_event({"type": "item", "item": item})
    window.preview.item(1, 0).setCheckState(Qt.CheckState.Unchecked)
    window.overrides[0] = DownloadSettings(format="mp3")
    drop_last(window.preview, 0)
    assert [window.preview_index(r) for r in range(3)] == [1, 2, 0]
    assert [item["title"] for item in window.checked_preview_items()] == ["Charlie", "Alpha"]
    window.refresh_jobs()
    assert [window.preview_index(r) for r in range(3)] == [1, 2, 0]
    assert window.overrides[0].format == "mp3"
    window.preview.sortItems(2, Qt.SortOrder.AscendingOrder)
    assert [window.preview_index(r) for r in range(3)] == [0, 1, 2]
    window.close()


def test_stretched_title_column_can_be_grabbed_for_manual_resizing(app, store):
    window = MainWindow(store)
    window.show()
    app.processEvents()
    header = window.preview.horizontalHeader()
    assert header.sectionResizeMode(2) == header.ResizeMode.Stretch
    end = header.sectionViewportPosition(2) + header.sectionSize(2)
    event = QMouseEvent(QEvent.Type.MouseButtonPress, QPointF(end - 1, 5), QPointF(end - 1, 5),
                        Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    window.preview_layout.resize_filter.eventFilter(header.viewport(), event)
    assert header.sectionResizeMode(2) == header.ResizeMode.Interactive
    window.preview.setColumnWidth(2, 240)
    assert window.preview.columnWidth(2) == 240
    window.close()


@pytest.mark.parametrize("panel", ["history", "library"])
def test_display_row_drag_survives_refresh_restart_without_changing_jobs(app, store, tmp_path, panel):
    store.enqueue(items(), DownloadSettings(), str(tmp_path))
    for job in store.jobs():
        store.update(job["id"], status="completed", output=str(tmp_path / (job["id"] + ".mp4")))
    before = store.jobs()
    window = MainWindow(store)
    window.show()
    table = window.history if panel == "history" else window.library.entries
    first = table.item(0, 0).data(Qt.ItemDataRole.UserRole)
    drop_last(table, 0)
    expected = [table.item(r, 0).data(Qt.ItemDataRole.UserRole) for r in range(3)]
    assert expected[-1] == first
    window.refresh_jobs()
    assert [table.item(r, 0).data(Qt.ItemDataRole.UserRole) for r in range(3)] == expected
    window.close()
    second = MainWindow(store)
    table = second.history if panel == "history" else second.library.entries
    assert [table.item(r, 0).data(Qt.ItemDataRole.UserRole) for r in range(3)] == expected
    assert store.jobs() == before
    table.setSortingEnabled(True)
    table.sortItems(0, Qt.SortOrder.AscendingOrder)
    identity = table.item(0, 0).data(Qt.ItemDataRole.UserRole)
    table.row_order.reorder([identity], identity)
    assert table.row_order.manual and not table.isSortingEnabled()
    second.close()


def test_saved_list_drag_changes_saved_order_and_preserves_metadata(app, store):
    identifier = store.create_saved_list("List", items=items())
    before = store.saved_list(identifier)
    editor = SavedListEditor(store, identifier)
    editor.show()
    drop_last(editor.entries, 0)
    after = store.saved_list(identifier)
    assert [item["id"] for item in after["items"]] == [item["id"] for item in before["items"]][1:] + [before["items"][0]["id"]]
    assert {item["id"]: item["title"] for item in before["items"]} == {item["id"]: item["title"] for item in after["items"]}
    assert editor.entries.table_layout and not store.jobs()
    editor.close()


def test_saved_list_revisions_advance_on_identical_clock_ticks(store, monkeypatch):
    monkeypatch.setattr("videodock.store.now", lambda: "2026-10-27T01:00:00+00:00")
    identifier = store.create_saved_list("First", items=items())
    original = store.saved_list(identifier)
    stamps = [original["updated"]]
    store.rename_saved_list(identifier, "Second")
    stamps.append(store.saved_list(identifier)["updated"])
    store.reorder_saved_items(identifier, [original["items"][0]["id"]])
    stamps.append(store.saved_list(identifier)["updated"])
    store.set_saved_note(identifier, original["items"][0]["id"], "New note")
    stamps.append(store.saved_list(identifier)["updated"])
    store.add_saved_items(identifier, [{"title": "Extra", "url": "https://youtu.be/extra"}])
    stamps.append(store.saved_list(identifier)["updated"])
    assert stamps == sorted(set(stamps))
    with pytest.raises(ValueError, match="changed during review"):
        store.apply_list_update(identifier, ["https://example.com/list"], items(), [], [], expected_updated=original["updated"])


def test_comparison_and_cue_editor_reorder_preserves_underlying_identity(app, store, tmp_path):
    window = MainWindow(store)
    comparison = ComparisonDialog([("One", {"height": 480}), ("Two", {"format": "mp3"})], DownloadSettings().to_dict(), window)
    comparison.show()
    drop_last(comparison.table, 0)
    assert comparison.table.item(comparison.table.rowCount() - 1, 0).text() == "One"
    comparison.table_layout.collapse(0)
    assert comparison.table.isColumnHidden(0)
    comparison.close()
    file = tmp_path / "cues.json"
    file.write_text(json.dumps([{"id": "a", "start": 0, "end": 1, "text": "first"},
                                {"id": "b", "start": 2, "end": 3, "text": "second"}]))
    job = {"id": "cue", "title": "Example", "cues_path": str(file), "caption_language_result": "en", "settings": DownloadSettings().to_dict()}
    editor = CaptionEditor(job, window)
    editor.show()
    drop_last(editor.table, 0)
    editor.table.item(0, 4).setText("changed second")
    cues = editor.cues()["en"]
    assert [(cue["id"], cue["text"]) for cue in cues] == [("a", "first"), ("b", "changed second")]
    editor.table.table_layout.collapse(0)
    assert editor.table.isColumnHidden(0)
    editor.close()
    window.close()


def test_resource_visibility_is_independent_persistent_and_in_backups(app, store, monkeypatch):
    monkeypatch.setattr(resources.ResourceMonitor, "sample", lambda *_: None)
    window = MainWindow(store)
    window.show()
    app.processEvents()
    assert window.resources.isVisible() and window.app_resources.isVisible()
    window.show_system_resources.setChecked(False)
    assert not window.resources.isVisible() and not window.resources.timer.isActive()
    assert window.app_resources.isVisible()
    window.show_application_resources.setChecked(False)
    assert not window.app_resources.isVisible() and not window.app_resources.timer.isActive()
    data = presets.snapshot(store)
    assert data["preferences"]["show_system_resources"] is False
    assert data["preferences"]["show_application_resources"] is False
    window.close()
    second = MainWindow(store)
    second.show()
    app.processEvents()
    assert not second.resources.isVisible() and not second.app_resources.isVisible()
    second.show_application_resources.setChecked(True)
    assert second.app_resources.isVisible() and not second.resources.isVisible()
    second.close()


def test_process_sampler_includes_speech_translation_and_nested_helpers(monkeypatch):
    root = os.getpid()
    processes = {root: {"parent": 1, "created": 1, "cpu": 1., "ram": 100},
                 10: {"parent": root, "created": 2, "cpu": 2., "ram": 200},
                 20: {"parent": 10, "created": 3, "cpu": 3., "ram": 400},
                 30: {"parent": root, "created": 4, "cpu": 4., "ram": 800},
                 40: {"parent": 1, "created": 5, "cpu": 999., "ram": 999999}}
    monkeypatch.setattr(process_resources, "process_snapshot", lambda: processes)
    times = iter((100., 102., 104.))
    monkeypatch.setattr(process_resources, "time", SimpleNamespace(monotonic=lambda: next(times)))
    monkeypatch.setattr(process_resources.os, "cpu_count", lambda: 4)
    sampler = process_resources.ProcessSampler()
    seen = []
    sampler.gpu_counters = SimpleNamespace(sample=lambda pids: seen.append(pids) or {"gpu": 45, "vram": 1234})
    initial = sampler.sample()
    for pid in (root, 10, 20, 30):
        processes[pid]["cpu"] += .5
    current = sampler.sample()
    assert current["cpu"] == 25 and current["ram"] == 1500
    assert current["pids"] == sorted((root, 10, 20, 30)) and initial["cpu"] is None
    if os.name == "nt":
        assert seen[-1] == {root, 10, 20, 30} and current["vram"] == 1234
    processes[10] = {**processes[10], "created": 55, "cpu": 10000.}
    assert sampler.sample()["cpu"] == 0  # Reused PID does not inflate CPU.


def test_gpu_counters_exclude_other_apps_and_deduplicate_engine_aliases():
    result = process_resources.aggregate_gpu([
        ("pid_10_luid_0_phys_0_eng_0_engtype_Compute", 20),
        ("pid_20_luid_0_phys_0_eng_0_engtype_Compute", 30),
        ("pid_20_luid_0_phys_0_eng_0_engtype_Compute#1", 30),
        ("pid_99_luid_0_phys_0_eng_0_engtype_Compute", 90),
        ("pid_10_luid_1_phys_1_eng_1_engtype_3D", 15)],
        [("pid_10_luid_0_phys_0", 100), ("pid_20_luid_0_phys_0", 200), ("pid_99_luid_0_phys_0", 900)], {10, 20})
    assert result == {"gpu": 50, "vram": 300}
    assert process_resources.aggregate_gpu(None, None, {10}) == {"gpu": None, "vram": None}


def test_reused_parent_pid_does_not_adopt_an_older_unrelated_process(monkeypatch):
    root = os.getpid()
    monkeypatch.setattr(process_resources, "process_snapshot", lambda: {
        root: {"parent": 1, "created": 20, "cpu": 0, "ram": 100},
        10: {"parent": root, "created": 5, "cpu": 999, "ram": 10000},
        20: {"parent": root, "created": 25, "cpu": 0, "ram": 200}})
    sampler = process_resources.ProcessSampler()
    sampler.gpu_counters = SimpleNamespace(sample=lambda _: {"gpu": 0, "vram": 0})
    result = sampler.sample()
    assert result["pids"] == sorted((root, 20)) and result["ram"] == 300


def test_application_monitor_unavailable_counters_are_not_zero(app):
    monitor = resources.ResourceMonitor(scope="application")
    monitor.display({})
    assert "RAM unavailable" in monitor.text() and "GPU unavailable" in monitor.text()
    monitor.display({"cpu": 12.5, "ram": 1024**3, "gpu": 45, "vram": 2 * 1024**3, "pids": [1, 2], "sampled_processes": 2})
    assert "RAM 1.00 GiB" in monitor.text() and "VRAM 2.00 GiB" in monitor.text()
    assert "speech, translation" in monitor.toolTip() and "PIDs: 1, 2" in monitor.toolTip()
    monitor.deleteLater()


def test_resource_sampling_is_shared_and_never_waits_for_another_window(monkeypatch):
    calls = []
    monkeypatch.setattr(resources, "_snapshot_cache", {})
    monkeypatch.setattr(resources, "_snapshot_locks", {scope: threading.Lock() for scope in ("system", "application")})
    monkeypatch.setattr(resources, "_application_sampler", SimpleNamespace(sample=lambda: calls.append(True) or {"cpu": 5}))
    assert resources.resource_snapshot("application") == {"cpu": 5}
    assert resources.resource_snapshot("application") == {"cpu": 5} and len(calls) == 1
    gate = resources._snapshot_locks["application"]
    gate.acquire()
    try:
        assert resources.resource_snapshot("application") == {"cpu": 5}
    finally:
        gate.release()


def test_resource_monitors_exit_cleanly_with_native_probes_in_flight(tmp_path):
    script = """
import os
os.environ['QT_QPA_PLATFORM'] = 'offscreen'
from PySide6.QtWidgets import QApplication
from videodock.resources import ResourceMonitor
app = QApplication([])
monitors = []
for _ in range(8):
    for scope in ('system', 'application'):
        monitor = ResourceMonitor(scope=scope)
        monitors.append(monitor)
        monitor.show()
        app.processEvents()
        monitor.hide()
print('probes started; closing cleanly', flush=True)
"""
    result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "closing cleanly" in result.stdout
