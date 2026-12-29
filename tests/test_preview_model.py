from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from videodock import preview_ui
from videodock.preview import DownloadIndex
from videodock.ui import MainWindow


def test_preview_accepts_only_valid_web_urls_and_matches_aliases(app, store):
    window = MainWindow(store)
    try:
        window._append_preview([{"title": "Video", "url": url} for url in (
            "file:///video.mp4", "https://user@example.org/video", "https:///missing",
            "  https://youtu.be/one  ", "https://www.youtube.com/watch?v=one",
        )])
        assert window.preview_rows.keys == ["youtube:one", "youtube:one"]
        assert len(window.checked_preview_items()) == 2
    finally:
        window.close()


def test_preview_formats_on_demand_and_batches_checks(app, store, monkeypatch):
    window = MainWindow(store)
    try:
        calls = []
        original = preview_ui.duration_text
        monkeypatch.setattr(preview_ui, "duration_text", lambda value: calls.append(value) or original(value))
        window._append_preview([{"title": f"Video {i}", "url": f"https://youtu.be/{i}", "duration": i}
                                for i in range(1000)])
        assert not calls
        assert window.preview.item(999, 3).text() == "16:39"
        assert calls == [999]
        changes = []
        window.preview.model().dataChanged.connect(lambda first, last, _: changes.append((first.row(), last.row())))
        window.select_all(False)
        assert changes == [(0, 999)]
        assert not window.enqueue_button.isEnabled()
        window.preview.setCurrentCell(7, 0)
        QTest.keyClick(window.preview, Qt.Key.Key_Space)
        assert changes[-1] == (7, 7)
        assert window.enqueue_button.isEnabled()
        assert window.checked_preview_items() == [window.items[7]]
    finally:
        window.close()


def test_inspection_and_streamed_rows_follow_selected_identity(app, store, monkeypatch):
    window = MainWindow(store)
    try:
        items = [{"title": title, "url": f"https://youtu.be/{title}", "playlist": "List", "index": i}
                 for i, title in enumerate(("Beta", "Charlie", "Alpha"), 1)]
        window._append_preview(items[:2])
        window.preview.sortItems(2, Qt.SortOrder.AscendingOrder)
        window.preview.selectRow(0)
        checkbox = window.preview.item(0, 0)
        checkbox.setCheckState(Qt.CheckState.Unchecked)
        window._append_preview(items[2:])
        assert checkbox.row() == 1 and window.preview_index() == 0
        detail = dict(items[0], title="Zulu", duration=600)
        monkeypatch.setattr(window, "_background_request", lambda _, handler: handler({"type": "detail", "item": detail}))
        window.inspect_selected()
        assert checkbox.row() == 2 and window.preview_index() == 0
        assert window.preview.item(2, 3).text() == "10:00"
        assert window.preview.item(2, 3).data(Qt.ItemDataRole.UserRole + 1) == 600
        assert [item["title"] for item in window.checked_preview_items()] == ["Alpha", "Charlie"]
        window.preview_checked.setChecked(True)
        window.preview_order.reorder([0], 2)
        assert checkbox.row() == 0 and window.preview.isRowHidden(0)
        assert not window.preview.isRowHidden(2)
        window.clear_preview()
        assert not checkbox.isValid()
    finally:
        window.close()


def test_download_index_duplicate_priority_and_lazy_paths(monkeypatch):
    probes = []
    monkeypatch.setattr(Path, "is_file", lambda path: probes.append(path.name) or path.name == "found")
    jobs = [{"url": f"https://youtu.be/{key}", "status": status, "output": path, "removed": False}
            for key, status, path in (("A", "completed", "found"), ("A", "queued", ""),
                                      ("B", "failed", "missing"), ("B", "partial", "found"),
                                      ("C", "completed", "missing"), ("C", "failed", ""),
                                      ("D", "failed", ""), ("E", "completed", "unrelated"))]
    index = DownloadIndex(iter(jobs))
    assert index.state("youtube:A") == "In queue"
    assert not probes
    assert index.state("youtube:B") == index.state("youtube:B") == "Downloaded"
    assert index.state("youtube:C") == "Missing file"
    assert index.state("youtube:D") == "Previous attempt"
    assert index.state("youtube:F") == "New"
    assert probes == ["missing", "found", "missing"]
