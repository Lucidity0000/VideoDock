import hashlib
import json
import threading

import pytest
from PySide6.QtCore import QItemSelectionModel, QPoint, Qt
from PySide6.QtTest import QTest

from videodock import drive, i18n, presets
from videodock.models import DownloadSettings
from videodock.store import Store
from videodock.ui import MainWindow


def enqueue(store, tmp_path, count=6):
    store.enqueue([{"title": f"Video {i}", "url": f"https://youtu.be/repair{i}"} for i in range(count)],
                  DownloadSettings(), str(tmp_path))
    return [job["id"] for job in store.jobs()]


@pytest.mark.parametrize("stage", ["download", "caption", "translation"])
def test_prioritize_preserves_active_slots_holds_other_stages_and_restart(store, tmp_path, stage):
    ids = enqueue(store, tmp_path)
    for identifier in ids:
        store.update(identifier, stage=stage, status=store.queued_status(stage))
    store.update(ids[0], status="downloading" if stage == "download" else "transcribing")
    store.update(ids[3], held=True, status="paused")
    store.update(ids[5], stage="translation" if stage == "download" else "download", status="queued")
    unchanged = {identifier: store.get(identifier) for identifier in (ids[0], ids[5])}
    store.prioritize([ids[4], ids[2]], stage=stage, exclude=[ids[0]])
    assert [job["id"] for job in store.jobs()] == [ids[0], ids[2], ids[4], ids[1], ids[3], ids[5]]
    assert all(store.get(identifier) == before for identifier, before in unchanged.items())
    assert store.get(ids[3])["held"] and store.get(ids[3])["status"] == "paused"
    assert store.timeline(ids[2])[-1]["detail"] == "Prioritized in queue"
    reopened = Store(tmp_path / "queue.sqlite3")
    try:
        assert [job["id"] for job in reopened.jobs()] == [job["id"] for job in store.jobs()]
        if stage == "download":
            assert reopened.next_queued()["id"] == ids[2]
        else:
            assert reopened.pending_captions()[0]["id"] == ids[2]
    finally:
        reopened.close()
    before = store.jobs()
    for invalid in ([ids[4], ids[0]], [ids[4], ids[5]], [ids[4], "missing"], []):
        with pytest.raises(ValueError, match="pending jobs"):
            store.prioritize(invalid, stage=stage, exclude=[ids[0]])
        assert store.jobs() == before


@pytest.mark.parametrize("dedicated", [False, True])
def test_prioritize_ui_moves_selection_even_when_filter_hides_other_jobs(app, store, tmp_path, dedicated):
    ids = enqueue(store, tmp_path)
    window = MainWindow(store)
    try:
        window.controller.timer.stop()
        if dedicated:
            window.tabs.setCurrentWidget(window.queue_page)
            view, filters = window.queue_page.queues["download"], window.queue_page.filters
            action = window.queue_page.action_buttons["Prioritize selected"]
        else:
            view, filters = window.queue, window.download_queue_filters
            action = window.prioritize_action
        filters.search.setText("Video 4")
        view.selectRow(0)
        assert action.isEnabled()
        action.click() if dedicated else action.trigger()
        assert store.next_queued()["id"] == ids[4]
        assert window.selected_job_ids() == [ids[4]]
        assert not window.controller.running and not window.controller.uploads_started
        filters.reset()
        store.update(ids[4], status="downloading")
        window.refresh_jobs()
        assert not action.isEnabled()
    finally:
        # Avoid shutdown waiting for a synthetic active job.
        store.update(ids[4], status="queued")
        window.close()


@pytest.mark.parametrize(("stage", "label"), [("caption", "字幕等待中"), ("translation", "翻譯等待中")])
def test_traditional_chinese_queued_stage_status_in_both_views(app, store, tmp_path, stage, label):
    identifier = enqueue(store, tmp_path, 1)[0]
    status = store.queued_status(stage)
    store.update(identifier, stage=stage, status=status, **{store.stage_status_field(stage): status})
    store.set_preference("interface_language", "zh-Hant")
    window = MainWindow(store)
    try:
        window.controller.timer.stop()
        window.refresh_jobs()
        assert window.stage_queues[stage].item(0, 3).text() == label
        assert window.queue_page.queues[stage].item(0, 3).text() == label
    finally:
        window.close()
        i18n.configure("en")


@pytest.mark.parametrize("language", ["en", "zh-Hant"])
def test_caption_refresh_keeps_cells_multiselection_scroll_current_and_geometry(app, store, tmp_path, language):
    ids = enqueue(store, tmp_path, 35)
    for identifier in ids[5:]:
        store.update(identifier, status="completed", output=str(tmp_path / "media.mp4"))
    store.set_preference("interface_language", language)
    store.set_preference("show_system_resources", False)
    store.set_preference("show_application_resources", False)
    window = MainWindow(store)
    try:
        window.controller.timer.stop()
        window.show()
        store.update(ids[0], stage="caption", status="transcribing")
        window.controller.caption_id = ids[0]
        window.refresh_jobs()
        app.processEvents()
        views = [window.caption_queue, window.queue_page.queues["caption"], window.library.entries, window.history]
        before, changes = [], []
        for view in views:
            view.selectRow(0)
            if view.rowCount() > 2:
                view.selectionModel().select(view.model().index(2, 0),
                    QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows)
            view.verticalScrollBar().setValue(2)
            before.append(([view.item(r, 0) for r in range(view.rowCount())],
                           {item.data(Qt.ItemDataRole.UserRole) for item in view.selectedItems()},
                           view.currentRow(), view.verticalScrollBar().value()))
            view.selectionModel().selectionChanged.connect(lambda *_: changes.append("selection"))
            view.model().rowsRemoved.connect(lambda *_: changes.append("removed"))
            view.model().rowsInserted.connect(lambda *_: changes.append("inserted"))
        geometry = window.queue_tabs.geometry()
        for index in range(6):
            store.update(ids[0], progress=index * 10, caption_preview=("字幕 line\n" * (index + 1)), processed_duration=index)
            window.refresh_jobs()
            app.processEvents()
            assert window.queue_tabs.geometry() == geometry
        assert changes == []
        for view, (cells, selected, current, scroll) in zip(views, before, strict=True):
            assert [view.item(r, 0) for r in range(view.rowCount())] == cells
            assert {item.data(Qt.ItemDataRole.UserRole) for item in view.selectedItems()} == selected
            assert view.currentRow() == current and view.verticalScrollBar().value() == scroll
    finally:
        window.controller.caption_id = None
        store.update(ids[0], status="caption_queued")
        window.close()


def test_link_input_real_splitter_gesture_persists_and_enters_backup(app, store):
    window = MainWindow(store)
    try:
        window.resize(1380, 980)
        window.show()
        app.processEvents()
        splitter = window.preview_link_splitter
        initial = window.urls.height()
        handle = splitter.handle(1)
        start = handle.rect().center()
        QTest.mousePress(handle, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start)
        QTest.mouseMove(handle, start + QPoint(0, 65), 10)
        QTest.mouseRelease(handle, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start + QPoint(0, 65))
        app.processEvents()
        assert window.urls.height() > initial + 30
        sizes = splitter.sizes()
        assert store.preference("preview_link_splitter") == sizes
        backup = presets.snapshot(store)
        assert backup["preferences"]["preview_link_splitter"] == sizes
        splitter.setSizes([44, 200])
        presets.restore(store, backup)
        window.apply_preferences()
        app.processEvents()
        assert splitter.sizes() == sizes
    finally:
        window.close()
    restored = MainWindow(store)
    try:
        restored.resize(1380, 980)
        restored.show()
        app.processEvents()
        assert restored.preview_link_splitter.sizes() == sizes
    finally:
        restored.close()


@pytest.mark.parametrize("failure", ["before-write", "partial-write", "final-response", "expired", "server-error"])
def test_drive_recovers_ambiguous_uploads_without_duplicate_ids(tmp_path, monkeypatch, failure):
    file = tmp_path / "影片.mp4"
    file.write_bytes(b"a" * (2 * 256 * 1024 + 12))
    config = {"enabled": True, "mode": "backup", "client_file": "client.json", "folder_id": "folder", "account_id": "account"}
    monkeypatch.setattr(drive, "CHUNK", 256 * 1024)
    monkeypatch.setattr(drive, "access_token", lambda *_: "token")
    monkeypatch.setattr(drive, "ensure_folder", lambda folder, token: folder)
    monkeypatch.setattr(drive, "_backoff", lambda *_: None)
    state = {"bytes": bytearray(), "failed": False, "ids": 0, "posts": 0, "probes": 0}

    def receipt():
        return {"id": "remote", "size": str(file.stat().st_size),
                "md5Checksum": hashlib.md5(file.read_bytes(), usedforsecurity=False).hexdigest()}

    def transport(url, *, method="GET", body=None, headers=None, **kwargs):
        if "generateIds" in url:
            state["ids"] += 1
            return 200, {}, b'{"ids": ["remote"]}'
        if method == "GET":
            return 404, {}, b"{}"
        assert kwargs["timeout"] == drive.UPLOAD_TIMEOUT
        if method == "POST":
            state["posts"] += 1
            return 200, {"Location": "https://www.googleapis.com/session"}, b""
        probe = headers["Content-Range"].startswith("bytes */")
        if probe:
            state["probes"] += 1
        if not state["failed"] and not probe and (failure != "final-response" or len(body) < drive.CHUNK):
            state["failed"] = True
            if failure == "partial-write":
                state["bytes"].extend(body[:128 * 1024])
            if failure == "final-response":
                state["bytes"].extend(body)
            if failure == "expired":
                return 410, {}, b""
            if failure == "server-error":
                raise drive.DriveRequestError(503)
            raise TimeoutError("ambiguous write timeout")
        if not probe:
            start = int(headers["Content-Range"].split()[1].split("-")[0])
            assert start == len(state["bytes"])
            state["bytes"].extend(body)
        if len(state["bytes"]) == file.stat().st_size:
            return 200, {}, json.dumps(receipt()).encode()
        return 308, {"Range": f"bytes=0-{len(state['bytes']) - 1}"} if state["bytes"] else {}, b""

    monkeypatch.setattr(drive, "_request", transport)
    events = []
    drive.upload({"id": "recovery", "output": str(file)}, config, threading.Event(), events.append)
    assert state["ids"] == 1 and bytes(state["bytes"]) == file.read_bytes()
    assert state["posts"] == (2 if failure == "expired" else 1)
    assert state["probes"] > 0 or failure == "expired"
    assert events[-1]["type"] == "drive_completed"


def test_drive_backoff_cancels_promptly_and_permanent_errors_never_retry():
    cancel = threading.Event()
    cancel.set()
    from videodock.processes import Cancelled
    with pytest.raises(Cancelled):
        drive._backoff(cancel, 3)
    assert not drive._recoverable(drive.DriveRequestError(403))
    assert not drive._recoverable(drive.DriveRequestError(400))
    assert drive._recoverable(drive.DriveRequestError(429))


def test_drive_setup_retries_network_failures_but_keeps_local_errors(monkeypatch):
    calls = []
    monkeypatch.setattr(drive, "_backoff", lambda cancel, failures: calls.append(failures))

    def temporary():
        if len(calls) < 2:
            raise drive.DriveConnectionError("network")
        return "ready"

    assert drive._retry_network(temporary, threading.Event()) == "ready"
    assert calls == [1, 2]
    with pytest.raises(OSError, match="disk full"):
        drive._retry_network(lambda: (_ for _ in ()).throw(OSError("disk full")), threading.Event())
    assert calls == [1, 2]


def test_drive_response_read_timeout_is_sanitized_and_retryable(monkeypatch):
    class Response:
        status, headers = 200, {}

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def read(self):
            raise TimeoutError("private-session-or-token")

    monkeypatch.setattr(drive, "urlopen", lambda *args, **kwargs: Response())
    with pytest.raises(drive.DriveConnectionError) as error:
        drive._request("https://www.googleapis.com/private-session", token="private-token")
    assert "private" not in str(error.value)
