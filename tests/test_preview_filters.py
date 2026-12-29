from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFileDialog

from videodock import i18n
from videodock.models import DownloadSettings
from videodock.ui import MainWindow


def videos():
    return [
        {"title": title, "url": f"https://example.org/{i}", "index": i, "playlist": "Design"}
        for i, title in enumerate(("Buildings", "Bridges in Rome", "Towers", "Bridges in Berlin"), 1)
    ]


@pytest.fixture
def window(app, store, tmp_path):
    window = MainWindow(store)
    window.destination.setText(str(tmp_path))
    window._append_preview(videos())
    window.resize(1280, 850)
    window.show()
    app.processEvents()
    try:
        yield window
    finally:
        window.close()


def test_filter_clears_hidden_row_actions_but_retains_download_checks(window):
    table = window.preview
    table.selectRow(0)
    table.selectAll()
    assert window.detail_button.isEnabled()
    assert window.settings_panel.details["title"] == "Buildings"
    window.preview_search.setText("Bridges")
    assert table.currentRow() == -1
    assert [index.row() for index in table.selectionModel().selectedRows()] == [1, 3]
    assert not window.detail_button.isEnabled() and not window.override_button.isEnabled()
    assert window.settings_panel.details is None and not window.preview_description.text()
    assert window.preview_count.text() == "4 selected\n(2 hidden)"
    assert len(window.checked_preview_items()) == 4

    table.selectRow(1)
    window.preview_search.setText("Rome")
    assert window.detail_button.isEnabled()
    assert window.settings_panel.details["title"] == "Bridges in Rome"
    window.preview_checked.setChecked(True)
    table.item(1, 0).setCheckState(Qt.CheckState.Unchecked)
    assert not window.detail_button.isEnabled()
    assert window.preview_count.text() == "3 selected\n(3 hidden)"
    assert table.empty_state.isVisible() and table.empty_title.text() == "No matching videos"
    assert not window.select_shown_button.isEnabled()
    window.reset_preview_filters()
    assert not table.empty_state.isVisible() and window.preview_count.text() == "3 selected"
    window.preview_search.setText("Missing")
    window.clear_preview()
    assert table.empty_state.isVisible() and table.empty_title.text() == "Add videos to preview"


def test_select_shown_only_preserves_sorted_order_and_handles_incoming_rows(window, store):
    window.focus_search()
    window.preview.sortItems(2, Qt.SortOrder.AscendingOrder)
    window.preview_search.setText("Bridges")
    window.preview.item(0, 0).setCheckState(Qt.CheckState.Unchecked)
    assert window.preview_count.text() == "3 selected\n(2 hidden)"
    window.select_shown_button.click()
    assert [item["title"] for item in window.checked_preview_items()] == ["Bridges in Berlin", "Bridges in Rome"]
    assert not window.select_shown_button.isEnabled()
    window._append_preview([{"title": "Museum", "url": "https://example.org/5"}])
    assert window.preview_count.text() == "3 selected\n(1 hidden)"
    assert window.preview_filters_button.text() == "Filters · 2/5"
    window.select_shown_button.click()
    window.reset_preview_filters()
    window.enqueue_button.click()
    assert [job["title"] for job in store.jobs()] == ["Bridges in Berlin", "Bridges in Rome"]


def test_compare_limits_highlighted_rows_to_visible_results(window, monkeypatch):
    from videodock import queue_ui, ui

    compared = []
    monkeypatch.setattr(queue_ui, "ComparisonDialog", lambda entries, *_: [title for title, _ in entries])
    monkeypatch.setattr(ui, "run_dialog", compared.append)
    window.preview_search.setText("Bridges")
    window.preview.selectAll()  # Qt includes hidden indexes in its selection model.
    window.compare_preview()
    window.preview.clearSelection()
    window.compare_preview()
    window.preview_search.setText("Nothing")
    window.compare_preview()
    assert compared == [["Bridges in Rome", "Bridges in Berlin"]] * 2


def test_inspecting_a_saved_video_retains_notes_and_playlist_position(window, store, monkeypatch):
    item = dict(videos()[1], notes="Review this design", playlist_key="architecture")
    saved = store.create_saved_list("To study", items=[item])
    window.refresh_saved_lists(saved)
    window.load_saved_list()
    window.preview.selectRow(0)
    detail = {"url": item["url"], "title": "Updated", "playlist": "", "index": 0, "duration": 60}
    monkeypatch.setattr(window, "_background_request", lambda _, handler: handler({"type": "detail", "item": detail}))
    window.inspect_selected()
    assert window.items[0]["playlist_key"] == item["playlist_key"]
    window.enqueue()
    job, = store.jobs()
    assert job["title"] == "Updated" and job["notes"] == item["notes"]
    assert job["playlist"] == item["playlist"] and job["playlist_index"] == 2


@pytest.mark.parametrize("language", ["en", "zh-Hant"])
def test_filtered_preview_fits_at_minimum_size(app, store, language):
    store.set_preference("interface_language", language)
    window = MainWindow(store)
    try:
        window.resize(960, 620)
        window.show()
        window._append_preview(videos())
        window.focus_search()
        window.preview_search.setText("Bridges")
        window.preview.selectRow(1)
        for _ in range(3):
            app.processEvents()
        assert window.preview_scroll.verticalScrollBar().maximum() == 0
        assert window.preview_scroll.horizontalScrollBar().maximum() == 0
        assert window.preview.viewport().height() >= window.preview.rowHeight(1)
        assert window.select_shown_button.isVisible()
        if language == "zh-Hant":
            assert window.preview_count.text() == "已勾選 4 個\n（隱藏 2 個）"
    finally:
        window.close()
        i18n.configure("en")


def test_enqueue_targets_paused_downloads_when_translation_is_running(window, store):
    window.queue_tabs.setCurrentWidget(window.translation_queue)
    window.controller.start("translation")
    window.enqueue_button.click()
    assert window.queue_tabs.currentWidget() is window.queue
    assert window.start_button.isVisible() and window.start_button.isEnabled()
    assert "Click Start queue to download." in window.notice.text()
    assert window.controller.stage_running("translation")
    assert not window.controller.stage_running("download")
    assert len(store.jobs()) == 4
    window.download_queue_filters.search.setText("No such job")
    assert window.queue.empty_title.text() == "No matching queue entries"
    window.download_queue_filters.reset()
    assert window.queue.rowCount() == 4 and not window.queue.empty_state.isVisible()
    window.queue_tabs.setCurrentWidget(window.translation_queue)
    window.enqueue_button.click()
    assert "Skipped 4 duplicates." in window.notice.text()
    assert window.queue_tabs.currentWidget() is window.translation_queue


def test_destination_is_shared_by_downloads_imports_and_open(window, store, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: opened.append(Path(url.toLocalFile())) or True)
    window.destination.setText("~/Exports")
    window.open_destination()
    assert not opened and not (tmp_path / "Exports").exists()
    window.enqueue()
    window.open_destination()
    assert opened == [tmp_path / "Exports"]
    monkeypatch.setattr(window.settings_panel, "settings", lambda: DownloadSettings(translation_source_language="en"))
    for file, action in (("clip.mp4", window.import_local_media), ("text.srt", window.import_subtitles)):
        source = tmp_path / file
        source.touch()
        monkeypatch.setattr(QFileDialog, "getOpenFileNames", lambda *_, path=source: ([str(path)], ""))
        action()
    jobs = store.jobs()
    assert len(jobs) == 6 and all(Path(job["destination"]).is_relative_to(opened[0]) for job in jobs)
    window.destination.setText("invalid\x00folder")
    window.open_destination()
    assert "Choose an existing" in window.notice.text() and len(opened) == 1
    window.enqueue()
    assert "Choose a destination" in window.notice.text() and len(store.jobs()) == 6
