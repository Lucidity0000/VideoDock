import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from PySide6.QtCore import QItemSelectionModel, Qt

from videodock import caption_models
from videodock.controller import QueueController
from videodock.library import library_records
from videodock.models import CAPTION_PENDING, DownloadSettings


def enqueue(store, tmp_path, count):
    store.enqueue([{"url": f"https://youtu.be/efficiency{i}", "title": f"Video {i}"} for i in range(count)],
                  DownloadSettings(), str(tmp_path))
    return store.jobs()


def test_cli_job_listing_reads_uploads_once_and_preserves_status_filter(app, tmp_path, monkeypatch, capsys):
    from videodock import cli
    from videodock.store import Store

    data = tmp_path / "cli-data"
    data.mkdir()
    store = Store(data / "videodock.sqlite3")
    config = {"enabled": True, "mode": "backup", "client_file": "client.json",
              "folder_id": "folder", "account_id": "account"}
    store.enqueue([{"url": "https://youtu.be/cloud", "title": "Cloud"}], DownloadSettings(), str(tmp_path), drive=config)
    store.enqueue([{"url": f"https://youtu.be/local{i}", "title": f"Local {i}"} for i in range(20)],
                  DownloadSettings(), str(tmp_path))
    cloud = store.jobs()[0]
    store.update_upload(cloud["id"], state="failed")
    store.update(cloud["id"], status="completed")
    store.close()

    calls = []
    original = Store.uploads

    def counted_uploads(self):
        calls.append(1)
        return original(self)

    monkeypatch.setattr(Store, "uploads", counted_uploads)
    assert cli.main(["--data-dir", str(data), "--json", "jobs"]) == 0
    jobs = json.loads(capsys.readouterr().out)
    assert len(jobs) == 21 and jobs[0]["upload"] == "failed"
    assert all(job["upload"] == "" for job in jobs[1:])
    assert len(calls) == 1

    calls.clear()
    assert cli.main(["--data-dir", str(data), "--json", "jobs", "--status", "completed"]) == 0
    jobs = json.loads(capsys.readouterr().out)
    assert len(jobs) == 1 and jobs[0]["id"] == cloud["id"] and jobs[0]["upload"] == "failed"
    assert len(calls) == 1


def test_job_snapshot_batches_tracks_and_retains_live_order(store, tmp_path):
    jobs = enqueue(store, tmp_path, 100)
    for job in jobs[::3]:
        for language in ("zh-Hant", "en"):
            store.upsert_track(job["id"], {"language": language, "role": "translation", "text": language})
    store.reorder([jobs[-1]["id"]], jobs[0]["id"], stage="download")
    expected = [store.get(job["id"]) for job in [jobs[-1], *jobs[:-1]]]
    queries = []
    store.db.set_trace_callback(queries.append)
    try:
        assert store.jobs() == expected
    finally:
        store.db.set_trace_callback(None)
    assert len(queries) == 2
    # A later read sees edits immediately; returned objects cannot alter stored tracks.
    expected[0]["tracks"].append({"language": "fake"})
    store.upsert_track(jobs[0]["id"], {"language": "en", "role": "translation", "text": "edited"})
    assert store.jobs()[1]["tracks"] == store.tracks(jobs[0]["id"])
    assert all(track["language"] != "fake" for track in store.jobs()[0]["tracks"])


def test_library_batches_lists_without_losing_metadata_or_item_order(store, tmp_path):
    enqueue(store, tmp_path, 30)
    expected = []
    for name in ("Zulu", "alpha", "Beta"):
        identifier = store.create_saved_list(name, items=[
            {"url": f"https://youtu.be/{name}{index}", "title": f"影片 {index}", "notes": f"Note {index}"}
            for index in range(3)])
        saved = store.saved_list(identifier)
        store.reorder_saved_items(identifier, [item["id"] for item in reversed(saved["items"])])
    for saved in store.saved_lists():
        for item in store.saved_list(saved["id"])["items"]:
            expected.append((saved["id"], item["id"], item["notes"]))
    queries = []
    store.db.set_trace_callback(queries.append)
    try:
        records = library_records(store)
    finally:
        store.db.set_trace_callback(None)
    assert len(queries) == 4
    assert [(record["list_id"], record["id"], record["notes"]) for record in records] == expected
    assert all(record["created"] and record["updated"] for record in records)
    assert all("items" not in saved for saved in store.saved_lists())


def test_scheduler_reads_candidates_and_respects_due_time_holds_and_queue_pause(store, tmp_path, monkeypatch):
    jobs = enqueue(store, tmp_path, 100)
    instant = datetime.now(UTC)
    for index, job in enumerate(jobs[:4]):
        store.update(job["id"], status="retry_wait", retry_at=(instant + timedelta(seconds=index)).isoformat(),
                     held=index == 2, removed=index == 3)
    controller = QueueController(store)
    controller.timer.stop()
    monkeypatch.setattr(store, "jobs", lambda: pytest.fail("Scheduler scanned the full history"))
    monkeypatch.setattr(controller, "pump", lambda: None)
    controller.tick(instant + timedelta(seconds=5))
    assert store.get(jobs[0]["id"])["status"] == "retry_wait"
    controller.start("download", dispatch=False)
    controller.tick(instant)
    assert store.get(jobs[0]["id"])["status"] == "queued"
    assert all(store.get(job["id"])["status"] == "retry_wait" for job in jobs[1:4])
    controller.tick(instant + timedelta(seconds=5))
    assert store.get(jobs[1]["id"])["status"] == "queued"
    assert all(store.get(job["id"])["status"] == "retry_wait" for job in jobs[2:4])


def test_upload_scheduler_filters_and_orders_candidates_with_bounded_queries(app, store, tmp_path, monkeypatch):
    from PySide6.QtCore import QObject, Signal

    from videodock import controller as controller_module

    config = {"enabled": True, "mode": "backup", "client_file": "client.json",
              "folder_id": "folder", "account_id": "account"}
    store.enqueue([{"url": f"https://youtu.be/upload{i}", "title": f"Upload {i}"} for i in range(60)],
                  DownloadSettings(), str(tmp_path), drive=config)
    ids = [job["id"] for job in store.jobs()]
    control = QueueController(store)
    control.timer.stop()
    with store.db:
        store.db.execute("UPDATE jobs SET status='completed'")
        store.db.execute("UPDATE drive_uploads SET state='completed'")
        for index, identifier in enumerate(ids):
            store.db.execute("UPDATE drive_uploads SET updated=? WHERE job_id=?", (f"{index:04}", identifier))
        for index, state in enumerate(("waiting", "waiting", "failed", "waiting", "uploading", "pending", "waiting")):
            store.db.execute("UPDATE drive_uploads SET state=? WHERE job_id=?", (state, ids[index]))
        store.db.execute("UPDATE jobs SET status='queued' WHERE id=?", (ids[0],))
        store.db.execute("UPDATE jobs SET removed=1 WHERE id=?", (ids[1],))
    store.upsert_track(ids[5], {"language": "en", "role": "source", "text": "Saved cue"})

    queries = []
    store.db.set_trace_callback(queries.append)
    try:
        assert control.pending_uploads()
        candidate, saved_config = store.next_upload(exclude={ids[3]})
    finally:
        store.db.set_trace_callback(None)
    assert len(queries) == 4  # Existence check, candidate query, job, and tracks.
    assert candidate["id"] == ids[5] and candidate["tracks"][0]["text"] == "Saved cue"
    assert saved_config == config

    class FakeWorker(QObject):
        event = Signal(dict)
        ended = Signal(int)

        def __init__(self, request, parent):
            super().__init__(parent)
            self.request = request

        def start(self):
            pass

    monkeypatch.setattr(controller_module, "WorkerProcess", FakeWorker)
    monkeypatch.setattr(control, "worker_ids", lambda: {ids[3]})
    control.uploads_started = True
    control.pump_uploads()
    assert list(control.upload_workers) == [ids[5]]
    assert control.upload_workers[ids[5]].request == {"action": "drive_upload", "job": candidate, "config": config}
    control.pump_uploads()
    assert list(control.upload_workers) == [ids[5]]
    control.upload_workers.pop(ids[5]).deleteLater()

    with store.db:
        store.db.execute("UPDATE drive_uploads SET state='completed' WHERE job_id IN (?,?,?)", (ids[3], ids[5], ids[6]))
    assert control.pending_uploads()  # An uploading record still blocks completion.
    assert store.next_upload() is None
    with store.db:
        store.db.execute("UPDATE drive_uploads SET state='completed' WHERE job_id=?", (ids[4],))
    assert not control.pending_uploads()  # Removed and unfinished jobs are not eligible.
    control.shutdown()


def test_caption_candidates_preserve_execution_order_and_tracks(store, tmp_path):
    jobs = enqueue(store, tmp_path, 30)
    for index, status in enumerate(sorted(CAPTION_PENDING)):
        for offset in (0, 3, 6):
            job = jobs[index + offset]
            store.update(job["id"], status=status, stage="caption", held=offset == 3, removed=offset == 6)
            store.upsert_track(job["id"], {"language": "en", "role": "source", "text": job["title"]})
    store.reorder([jobs[2]["id"]], jobs[0]["id"], stage="caption")
    expected = [job for job in store.jobs() if job["status"] in CAPTION_PENDING and not job["held"] and not job["removed"]]
    assert store.pending_captions() == expected


def test_catalog_reads_once_and_copies_cannot_change_pinned_integrity(monkeypatch):
    original = Path.read_text
    reads = []
    def read_text(path, *args, **kwargs):
        if path.name == "model_catalog.json":
            reads.append(path)
        return original(path, *args, **kwargs)
    caption_models._catalog.cache_clear()
    monkeypatch.setattr(Path, "read_text", read_text)
    try:
        spec = caption_models.model_spec("base")
        expected = spec["files"][0]["sha256"]
        spec["files"][0]["sha256"] = "changed"
        catalog = caption_models.catalog()
        catalog.clear()
        speech = caption_models.task_models("speech")
        speech[0]["files"].clear()
        assert caption_models.model_spec("base")["files"][0]["sha256"] == expected
        with pytest.raises(ValueError, match="revision"):
            caption_models.model_spec("base", "wrong-revision")
        assert len(reads) == 1
    finally:
        caption_models._catalog.cache_clear()


def test_ui_refresh_query_cost_is_bounded_and_preview_files_stay_live(app, store, tmp_path):
    from videodock.ui import MainWindow

    jobs = enqueue(store, tmp_path, 100)
    media = tmp_path / "media.mp4"
    media.write_bytes(b"fixture")
    store.update(jobs[0]["id"], status="completed", output=str(media))
    window = MainWindow(store)
    try:
        window._preview_event({"type": "item", "item": {"url": jobs[0]["url"], "title": "Video 0",
            "index": 0, "duration": 1, "playlist": ""}})
        queries = []
        store.db.set_trace_callback(queries.append)
        try:
            window.refresh_jobs()
        finally:
            store.db.set_trace_callback(None)
        assert len(queries) < 25
        assert window.preview.item(0, 5).text() == "Downloaded"
        media.unlink()
        window.refresh_jobs()
        assert window.preview.item(0, 5).text() == "Missing file"
        assert window.history.rowCount() == 1 and window.library.entries.rowCount() == 1
    finally:
        window.close()


@pytest.mark.parametrize("language", ["en", "zh-Hant"])
def test_warm_refresh_reuses_queue_history_cells_without_rewriting_them(app, store, tmp_path, language):
    from videodock.ui import MainWindow

    jobs = enqueue(store, tmp_path, 8)
    for index, job in enumerate(jobs[3:]):
        store.update(job["id"], status="completed", download_status="complete", title=f"Completed {index}")
    store.set_preference("interface_language", language)
    window = MainWindow(store)
    try:
        views = [window.queue, window.queue_page.queues["download"], window.history]
        for view in views:
            view.selectRow(0)
        before = [[view.item(row, col) for row in range(view.rowCount()) for col in range(view.columnCount())
                   if view.item(row, col) is not None] for view in views]
        selected = [{item.data(Qt.ItemDataRole.UserRole) for item in view.selectedItems()} for view in views]
        changes = []
        for view in views:
            view.model().dataChanged.connect(lambda *_: changes.append(True))
        window.refresh_jobs()
        assert changes == []
        for view, cells, identifiers in zip(views, before, selected, strict=True):
            assert [view.item(row, col) for row in range(view.rowCount()) for col in range(view.columnCount())
                    if view.item(row, col) is not None] == cells
            assert {item.data(Qt.ItemDataRole.UserRole) for item in view.selectedItems()} == identifiers
    finally:
        window.close()


def test_cell_reuse_updates_identity_status_tooltips_and_filtered_selection(app, store, tmp_path):
    from videodock.i18n import tr
    from videodock.theme import status_color
    from videodock.ui import MainWindow

    jobs = enqueue(store, tmp_path, 5)
    window = MainWindow(store)
    try:
        for view in (window.queue, window.queue_page.queues["download"]):
            view.selectRow(1)
        store.reorder([jobs[4]["id"]], jobs[0]["id"], stage="download")
        store.update(jobs[1]["id"], status="downloading", download_status="downloading", title="Changed title",
                     progress=37, speed=2 * 1024**2, eta=65, error="Changed diagnostic")
        store.update(jobs[0]["id"], status="completed", download_status="complete")
        window.refresh_jobs()
        for view in (window.queue, window.queue_page.queues["download"]):
            assert view.rowCount() == 4 and view.item(0, 0).data(Qt.ItemDataRole.UserRole) == jobs[4]["id"]
            row = next(row for row in range(view.rowCount()) if view.item(row, 0).data(Qt.ItemDataRole.UserRole) == jobs[1]["id"])
            assert view.item(row, 1).text() == "Changed title"
            assert view.item(row, 1).toolTip() == "Changed diagnostic"
            assert view.item(row, 3).text() == tr("Downloading")
            assert view.item(row, 3).foreground().color() == status_color("downloading")
            assert view.cellWidget(row, 4).value() == 37
            assert view.item(row, 5).text() == "2.0 MB/s" and view.item(row, 6).text() == "1:05"
            assert {item.data(Qt.ItemDataRole.UserRole) for item in view.selectedItems()} == {jobs[1]["id"]}
        window.history.selectRow(0)
        store.update(jobs[2]["id"], status="failed", download_status="failed", error="Different error")
        window.history.sortItems(0, Qt.SortOrder.DescendingOrder)
        window.refresh_jobs()
        assert window.selected_history_ids() == [jobs[0]["id"]]
        assert window.history.item(0, 0).data(Qt.ItemDataRole.DisplayRole) == jobs[2]["sequence"]
        window.history_filters.search.setText("Different error")
        assert window.history.rowCount() == 0  # History search intentionally excludes errors.
        window.history_filters.search.setText("Video 2")
        assert window.history.rowCount() == 1
        assert window.history.item(0, 0).data(Qt.ItemDataRole.UserRole) == jobs[2]["id"]
        assert window.selected_history_ids() == []
    finally:
        window.close()


def test_settings_comparison_keeps_normalization_and_independent_changed_values():
    from videodock.queue_ui import differences

    shared = DownloadSettings().to_dict()
    variants = [{}, {"height": 480, "model_revision": "old"}, {"target_languages": ["ja", "zh-Hant"]},
                {"target_languages": [], "retry_categories": ["network"], "future_field": True},
                {"burn_font": "字型", "burn_size": 42, "cpu_fallback": False}]
    for value in variants:
        current, baseline = DownloadSettings.from_dict(value).to_dict(), DownloadSettings.from_dict(shared).to_dict()
        expected = [(key, baseline[key], item) for key, item in current.items()
                    if not key.endswith("revision") and item != baseline[key]]
        assert differences(value, shared) == expected
    value = {"target_languages": [{"language": "en"}]}
    result = differences(value, shared)
    result[0][2][0]["language"] = "edited"
    assert value["target_languages"][0]["language"] == "en"


def test_unchanged_filter_choices_do_not_copy_the_catalog(app, monkeypatch):
    from videodock import library_ui

    filters = library_ui.SearchFilters()
    records = [{"settings": {"caption_mode": "sidecar", "caption_source": "local", "caption_model": "base",
                             "spoken_language": "en"}}]
    filters.choices(records)
    filters.model.setCurrentIndex(filters.model.findData("base"))
    def unexpected_catalog():
        pytest.fail("Unchanged filter choices copied the model catalog")
    monkeypatch.setattr(library_ui, "catalog", unexpected_catalog)
    filters.choices(records)
    assert filters.model.currentData() == "base"
    assert filters.language.findData("en") > 0
    filters.close()


def test_history_multi_selection_survives_shrinking_and_growth(app, store, tmp_path):
    from videodock.ui import MainWindow

    jobs = enqueue(store, tmp_path, 12)
    for job in jobs:
        store.update(job["id"], status="completed", download_status="complete")
    window = MainWindow(store)
    try:
        selection = window.history.selectionModel()
        for row in (1, 4, 9):
            selection.select(window.history.model().index(row, 0),
                             QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows)
        selected = set(window.selected_history_ids())
        window.refresh_jobs()
        assert set(window.selected_history_ids()) == selected
        removed = next(job["id"] for job in jobs if job["id"] not in selected)
        store.clear_history([removed])
        window.refresh_jobs()
        assert window.history.rowCount() == 11 and set(window.selected_history_ids()) == selected
        store.enqueue([{"url": "https://youtu.be/new", "title": "New"}], DownloadSettings(), str(tmp_path))
        identifier = store.jobs()[-1]["id"]
        store.update(identifier, status="failed", download_status="failed")
        window.refresh_jobs()
        assert window.history.rowCount() == 12 and set(window.selected_history_ids()) == selected
    finally:
        window.close()
