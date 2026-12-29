import sqlite3

from PySide6.QtCore import Qt

from videodock.models import DownloadSettings
from videodock.ui import MainWindow


def enqueue(store, tmp_path, count=3, **kwargs):
    store.enqueue([{"url": f"https://youtu.be/lesson{i}", "title": f"Lesson {i}"} for i in range(count)],
                  DownloadSettings(), str(tmp_path), **kwargs)
    return [row["id"] for row in store.desktop_jobs("queue")]


def test_secondary_pages_are_built_once_even_on_direct_access(app, store):
    window = MainWindow(store)
    try:
        assert window.history_page.layout() is None and window.preferences_page.layout() is None
        assert not window._history_jobs
        window.table_layouts()
        window.refresh_jobs()
        assert window.history_page.layout() is None and window.preferences_page.layout() is None
        filters = window.history_filters
        window.tabs.setCurrentWidget(window.history_page)
        assert window.history_filters is filters and window.history.rowCount() == 0
        assert window.preferences_page.layout() is None
        monitor = window.show_system_resources
        assert window.preferences_page.layout() is not None and window.show_system_resources is monitor
    finally:
        window.close()


def test_unchanged_jobs_skip_snapshot_and_external_commits_are_visible(app, store, tmp_path, monkeypatch):
    key = enqueue(store, tmp_path)[0]
    window = MainWindow(store)
    calls = []
    read = store.desktop_jobs

    def snapshot(scope):
        calls.append(scope)
        return read(scope)

    monkeypatch.setattr(store, "desktop_jobs", snapshot)
    try:
        window.refresh_jobs()
        window.refresh_jobs()
        assert calls == []
        # A commit outside this connection doesn't advance its total_changes.
        other = sqlite3.connect(tmp_path / "queue.sqlite3")
        try:
            with other:
                other.execute("UPDATE jobs SET title=? WHERE id=?", ("External edit", key))
        finally:
            other.close()
        window.refresh_jobs()
        assert calls == ["queue"] and window.queue.item(0, 1).text() == "External edit"
        store.update(key, status="completed", output="lecture.mp4")
        window.refresh_jobs()
        assert window.queue.rowCount() == 2
        assert window.history.item(0, 1).text() == "External edit"
        assert window.library.entries.item(0, 0).text() == "External edit"
    finally:
        window.close()


def test_desktop_shares_profiles_and_projects_track_languages_without_losing_details(app, store, tmp_path):
    first, second, third = enqueue(store, tmp_path)
    track = {"language": "ja", "role": "translation", "text": "Long subtitle " * 10000}
    store.upsert_track(first, track)
    store.update(second, status="completed", output="video.mp4")
    store.update(third, status="cancelled", removed=True)
    jobs = store.desktop_jobs()
    assert all(job["settings"] is jobs[0]["settings"] for job in jobs)
    assert jobs[0]["tracks"] == [{"language": "ja"}]
    assert [job["id"] for job in store.desktop_jobs("history")] == [second, third]
    assert [job["id"] for job in store.desktop_jobs("library")] == [second]
    assert [job["id"] for job in store.desktop_jobs("queue")] == [first]
    window = MainWindow(store)
    try:
        language = window.download_queue_filters.language
        assert language.findData("ja") > 0
        language.setCurrentIndex(language.findData("ja"))
        assert window.queue.rowCount() == 1
        assert store.get(first)["tracks"] == [track]
    finally:
        window.close()


def test_upload_rows_retain_selection_and_link_text_after_reordering(app, store, tmp_path):
    config = {"enabled": True, "mode": "backup", "client_file": "client.json",
              "folder_id": "folder", "account_id": "account"}
    first, second, third = enqueue(store, tmp_path, drive=config)
    window = MainWindow(store)
    try:
        table = window.queue_page.upload_table
        table.selectAll()
        table.row_order.reorder([first], None)
        store.update_upload(first, state="completed", progress=100, files=[{"webViewLink": "https://example.org"}])
        window.refresh_uploads()
        assert {i.data(Qt.ItemDataRole.UserRole) for i in table.selectionModel().selectedRows()} == {first, second, third}
        assert table.item(2, 0).text() == "Lesson 0"
        assert table.item(2, 2).text() == "100%"
        assert table.item(2, 3).toolTip() == "https://example.org"
    finally:
        window.close()
