from PySide6.QtCore import Qt

from videodock import queue_table
from videodock.models import DownloadSettings
from videodock.ui import MainWindow


def test_queue_renders_details_on_demand_across_filtered_views(app, store, tmp_path, monkeypatch):
    """Loading either queue should not build tooltips for every row."""
    items = [{"url": f"https://youtu.be/video{i}", "title": f"Track {i:03}"} for i in range(300)]
    store.enqueue(items, DownloadSettings(), str(tmp_path))
    calls = []
    original = queue_table.job_tooltip

    def tooltip(job):
        calls.append(job["id"])
        return original(job)

    monkeypatch.setattr(queue_table, "job_tooltip", tooltip)
    window = MainWindow(store)
    try:
        window.controller.timer.stop()
        main = window.queue
        dedicated = window.queue_page.queues["download"]
        assert main.rowCount() == dedicated.rowCount() == 300
        window.queue_page.filters.search.setText("Track 217")
        assert dedicated.rowCount() == 1 and main.rowCount() == 300
        assert not calls
        key = main.model().index(217, 0).data(Qt.ItemDataRole.UserRole)
        assert dedicated.item(0, 1).toolTip() == str(tmp_path)
        assert calls == [key]

        # An unchanged refresh can replace the window's data without resetting the
        # models. Both views must read subsequent updates from the live snapshot.
        progress = main.cellWidget(217, 4)
        window.refresh_jobs()
        window.controller._event(key, {"type": "progress", "progress": 74, "eta": 47})
        assert progress.value() == 74
        assert dedicated.item(0, 4).text() == "74"
        assert dedicated.item(0, 6).text() == "0:47"
        store.update(key, error="Updated diagnostic")
        window.refresh_jobs()
        assert dedicated.item(0, 1).toolTip() == main.item(217, 3).toolTip() == "Updated diagnostic"
    finally:
        window.close()
