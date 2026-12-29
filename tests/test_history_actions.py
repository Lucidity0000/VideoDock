import pytest
from PySide6.QtCore import Qt

from videodock.models import DownloadSettings
from videodock.ui import MainWindow


def test_restore_checks_for_duplicates_without_loading_the_entire_history(store, tmp_path, monkeypatch):
    video = {"title": "One", "url": "https://example.org/video"}
    store.enqueue([video, video], DownloadSettings(), str(tmp_path), allow_duplicates=True)
    first, second = [job["id"] for job in store.jobs()]
    for key in (first, second):
        store.update(key, status="cancelled", removed=1)
    monkeypatch.setattr(store, "jobs", lambda: pytest.fail("Restore loaded the entire history"))
    assert store.restore_cancelled([first, second]) == (1, 1)
    assert store.get(first)["status"] == "queued"
    assert store.get(second)["status"] == "cancelled"


def test_history_sorts_by_full_timestamp_and_preserves_selection(app, store, tmp_path):
    store.enqueue([{"title": title, "url": f"https://youtu.be/{title}"} for title in ("A", "B", "C")],
                  DownloadSettings(), str(tmp_path))
    with store.db:
        for title, fraction in (("A", "900000"), ("B", "100000"), ("C", "500000")):
            store.db.execute("UPDATE jobs SET status='completed', updated=? WHERE title=?",
                             (f"2026-05-01T12:34:56.{fraction}+00:00", title))
    window = MainWindow(store)
    try:
        history = window.history
        assert [history.item(i, 1).text() for i in range(3)] == ["A", "C", "B"]
        assert history.item(0, 8).text() == "2026-05-01 12:34:56 UTC"
        history.selectRow(0)
        history.sortItems(8, Qt.SortOrder.AscendingOrder)
        assert [history.item(i, 1).text() for i in range(3)] == ["B", "C", "A"]
        assert window._history_job()["title"] == "A"
    finally:
        window.close()


@pytest.mark.parametrize("stage", ["download", "caption"])
def test_history_reenables_cancelled_actions_when_worker_exits(app, store, tmp_path, stage):
    store.enqueue([{"title": "A", "url": "https://youtu.be/A"}], DownloadSettings(), str(tmp_path))
    key = store.jobs()[0]["id"]
    store.update(key, stage=stage, status="cancelled")
    window = MainWindow(store)
    controller = window.controller
    try:
        if stage == "download":
            controller.active[key] = object()
        else:
            controller.caption_id = key
        window.history.selectRow(0)
        assert not window.clear_selected_button.isEnabled()
        assert not window.clear_cancelled_button.isEnabled()
        assert window.restore_cancelled_button.isHidden()

        # The worker's exit signal need not coincide with a database change.
        controller.active.clear()
        controller.caption_id = None
        controller.changed.emit()
        assert window.selected_history_ids() == [key]
        assert window.clear_selected_button.isEnabled()
        assert window.clear_cancelled_button.isEnabled()
        assert not window.restore_cancelled_button.isHidden()
    finally:
        controller.active.clear()
        controller.caption_id = None
        window.close()


def test_history_protects_upload_until_worker_exits(app, store, tmp_path):
    drive = {"enabled": True, "mode": "backup", "client_file": "client.json",
             "folder_id": "folder", "account_id": "account"}
    store.enqueue([{"title": "A", "url": "https://youtu.be/A"}], DownloadSettings(), str(tmp_path), drive=drive)
    key = store.jobs()[0]["id"]
    store.update(key, status="completed")
    window = MainWindow(store)
    try:
        window.history.selectRow(0)
        assert not window.clear_selected_button.isEnabled()
        window.controller.upload_workers[key] = object()
        store.update_upload(key, state="uploading")
        window.refresh_jobs()
        assert not window.clear_selected_button.isEnabled()
        store.update_upload(key, state="completed", progress=100)
        window.clear_selected_history()
        assert store.get(key) is not None
        window.controller.upload_workers.clear()
        window.refresh_jobs()
        assert window.clear_selected_button.isEnabled()
        window.clear_selected_history()
        assert store.get(key) is None
    finally:
        window.controller.upload_workers.clear()
        window.close()


@pytest.mark.parametrize("state", ["waiting", "pending"])
def test_history_keeps_queued_transfers_but_clears_cancelled_downloads(app, store, tmp_path, state):
    drive = {"enabled": True, "mode": "backup", "client_file": "client.json",
             "folder_id": "folder", "account_id": "account"}
    store.enqueue([{"title": title, "url": f"https://youtu.be/{title}"} for title in ("A", "B")],
                  DownloadSettings(), str(tmp_path), drive=drive)
    completed, cancelled = [job["id"] for job in store.jobs()]
    store.update(completed, status="completed")
    store.update_upload(completed, state=state)
    store.update(cancelled, status="cancelled")
    window = MainWindow(store)
    try:
        window.history.selectAll()
        assert window.clear_selected_button.isEnabled() and window.clear_cancelled_button.isEnabled()
        window.clear_selected_history()
        assert store.get(cancelled) is None
        assert store.get(completed) and store.has_pending_uploads()
        assert window.selected_history_ids() == [completed]
        assert not window.clear_selected_button.isEnabled()
        assert store.clear_history([completed]) == 0
        # A transfer can finish without a change to the media job or live worker set.
        store.update_upload(completed, state="completed", progress=100)
        window.refresh_jobs()
        assert window.clear_selected_button.isEnabled()
    finally:
        window.close()
