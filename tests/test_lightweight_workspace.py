"""Regression coverage for the lighter desktop and its event-driven queue."""

import threading
import weakref
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QProgressBar, QScrollArea

from videodock import controller, dependencies, presets
from videodock.controller import QueueController
from videodock.link_input import accepts_links
from videodock.models import DownloadSettings
from videodock.ui import MainWindow


def entries(count):
    return [{"url": f"https://youtu.be/test{i}", "title": f"Clip {i:04}", "index": i + 1, "duration": 15 + i}
            for i in range(count)]


@pytest.fixture
def desktop(app, store):
    for key in ("show_system_resources", "show_application_resources"):
        store.set_preference(key, False)
    window = MainWindow(store)
    window.controller.timer.stop()
    window.resize(1280, 850)
    window.show()
    app.processEvents()
    yield window
    window.close()


def test_standalone_editors_release_their_controls_and_forward_model_actions(app, store):
    from videodock.saved_lists_ui import SavedListEditor
    from videodock.ui import SettingsPanel

    identifier = store.create_saved_list("Saved videos", items=entries(2))
    editor = SavedListEditor(store, identifier)
    panel = SettingsPanel(DownloadSettings())
    editor.entries.selectRow(1)
    assert editor.remove_button.isEnabled()
    editor.entries.clearSelection()
    assert not editor.remove_button.isEnabled()
    requests = []
    panel.download_model.connect(requests.append)
    panel.download_button.clicked.emit()
    panel.alignment_download.clicked.emit()
    panel.translation_panel.download_button.clicked.emit()
    assert requests == [panel.local_model.currentData(), panel.alignment_model.currentData(),
                        panel.translation_panel.model.currentData()]
    refs = [weakref.ref(editor), weakref.ref(panel)]
    editor.close()
    panel.close()
    del editor, panel
    assert all(ref() is None for ref in refs)


def test_svg_icons_and_embedded_art_render_at_both_scales(desktop):
    from PySide6.QtCore import QSize
    from PySide6.QtGui import QImageReader

    from videodock.icons import icon

    assert b"svg" in QImageReader.supportedImageFormats()
    assert not desktop.shell.sidebar.logo.pixmap().isNull()
    assert not desktop.preview.empty_art.pixmap().isNull()
    for scale in (1, 2):
        pixels = icon("downloads").pixmap(QSize(18, 18), float(scale)).toImage()
        assert pixels.width() == 18 * scale
        assert any(pixels.pixelColor(x, y).alpha() for x in range(pixels.width()) for y in range(pixels.height()))


def test_lazy_pages_and_navigation_shortcuts(app, desktop, store):
    window = desktop
    assert not window._queue_page.ready and not window._model_library.ready and not window._library.ready
    assert window._settings_panel is None and window._history_jobs is None
    assert window.network is None and window._dependency_probe is None

    def control(key):
        QTest.keyClick(window, key, Qt.KeyboardModifier.ControlModifier)
        app.processEvents()

    control(Qt.Key.Key_3)
    assert window.tabs.currentWidget() is window._library and window._library.ready
    control(Qt.Key.Key_F)
    assert window.library.filters.search.hasFocus()
    control(Qt.Key.Key_2)
    assert window._queue_page.ready and window.tabs.currentWidget() is window.queue_page
    control(Qt.Key.Key_L)
    assert window.tabs.currentIndex() == 0 and window.urls.hasFocus()
    assert not window._model_library.ready and window._settings_panel is None
    control(Qt.Key.Key_B)
    assert window.shell.sidebar.narrow and store.preference("sidebar_compact")
    saved = presets.snapshot(store)
    assert saved["preferences"]["sidebar_compact"] is True
    control(Qt.Key.Key_B)
    assert not window.shell.sidebar.narrow
    presets.restore(store, saved)
    window.apply_preferences()
    assert window.shell.sidebar.narrow


def test_link_drop_and_clipboard_are_explicit_and_never_dispatch(desktop, tmp_path, monkeypatch):
    window = desktop
    source = tmp_path / "影片.txt"
    source.write_text("# Text list\nhttps://youtu.be/one", encoding="utf-8-sig")
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(source)), QUrl("https://example.org/video?q=1")])
    keys = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
    enter = QDragEnterEvent(QPoint(10, 10), Qt.DropAction.CopyAction, mime, *keys)
    window.tabs.widget(0).dragEnterEvent(enter)
    assert enter.isAccepted()
    drop = QDropEvent(QPointF(10, 10), Qt.DropAction.CopyAction, mime, *keys)
    window.tabs.widget(0).dropEvent(drop)
    assert drop.isAccepted()
    clipboard = SimpleNamespace(text=lambda: "https://youtu.be/three")
    monkeypatch.setattr("videodock.link_input.QApplication", SimpleNamespace(clipboard=lambda: clipboard))
    window.paste_button.click()
    text = window.urls.toPlainText()
    assert text.splitlines() == ["# Text list", "https://youtu.be/one", "https://example.org/video?q=1",
                                 "https://youtu.be/three"]
    mime.setUrls([QUrl.fromLocalFile(str(tmp_path / "movie.mp4"))])
    assert not accepts_links(mime)
    assert not window.urls.append_links("https://user:password@example.org")
    assert window.urls.toPlainText() == text
    assert window.background is None and not window.controller.running and not window.items
    window.clear_preview_button.click()
    assert not window.urls.toPlainText() and not window.clear_preview_button.isVisible()


def test_thumbnail_requests_follow_selection_reuse_small_images_and_clear(app, desktop, media_server, sample_media):
    from conftest import wait_until
    from PySide6.QtGui import QColor, QImage

    image = QImage(640, 360, QImage.Format.Format_RGB32)
    image.fill(QColor("#ab3342"))
    assert image.save(str(sample_media / "frame.png"))
    first, second, third = entries(3)
    first["thumbnail"] = media_server + "/skipped.png"
    second["thumbnail"] = media_server + "/frame.png"
    desktop._append_preview([first, second, third])
    desktop.preview.selectRow(0)
    loader = desktop.network
    assert loader.timer.isActive() and loader.reply is None
    desktop.preview.selectRow(1)
    wait_until(app, lambda: second["thumbnail"] in loader.cache)
    assert list(loader.cache) == [second["thumbnail"]]
    pixmap = desktop.thumbnail.pixmap()
    assert pixmap.width() <= 104 and pixmap.height() <= 60
    assert pixmap.toImage().pixelColor(0, 0).name() == "#ab3342"
    desktop.preview.selectRow(2)
    desktop.preview.selectRow(1)
    assert not loader.timer.isActive() and loader.reply is None
    assert desktop.thumbnail.pixmap().cacheKey() == pixmap.cacheKey()
    desktop.preview.selectRow(0)
    desktop.reset_preview()
    assert not loader.timer.isActive() and not loader.cache and loader.reply is None
    loader.select("file:///C:/local.png")
    assert not loader.timer.isActive()


def test_thumbnail_limits_reject_large_inputs_and_invalid_images(app, monkeypatch):
    from PySide6.QtCore import QBuffer, QIODevice, QSize
    from PySide6.QtGui import QImage

    from videodock import thumbnails

    image = QImage(320, 180, QImage.Format.Format_RGB32)
    image.fill(Qt.GlobalColor.blue)
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    assert image.save(buffer, "PNG")
    data = buffer.data()
    size = QSize(52, 30)
    pixmap = thumbnails.decode(data, size, 2.0)
    assert pixmap.width() == 104 and pixmap.devicePixelRatio() == 2
    assert thumbnails.decode(b"bad data", size, 1) is None
    monkeypatch.setattr(thumbnails, "MAX_PIXELS", 100)
    assert thumbnails.decode(data, size, 1) is None
    monkeypatch.setattr(thumbnails, "MAX_PIXELS", 320 * 180)
    monkeypatch.setattr(thumbnails, "MAX_BYTES", len(data) - 1)
    assert thumbnails.decode(data, size, 1) is None


@pytest.mark.parametrize("language", ["en", "zh-Hant"])
def test_queue_filters_and_all_primary_actions_fit_compact_windows(app, store, language):
    store.set_preference("interface_language", language)
    store.set_preference("show_system_resources", False)
    store.set_preference("show_application_resources", False)
    window = MainWindow(store)
    try:
        window.tabs.setCurrentIndex(1)
        window.queue_page.filters.panel.show()
        window.show()
        scroll = window.queue_page.findChild(QScrollArea)
        for width, height in ((1100, 680), (960, 620), (1380, 900)):
            window.resize(width, height)
            app.processEvents()
            assert window.shell.sidebar.narrow == (width < 1090)
            assert scroll.horizontalScrollBar().maximum() == 0
            for control in (window.queue_page.start, window.queue_page.remove, window.queue_page.filters.model):
                assert control.isVisible()
                viewport = scroll.viewport()
                assert viewport.rect().contains(control.mapTo(viewport, control.rect().center()))
    finally:
        window.close()


def test_streamed_preview_is_batched_and_preserves_checked_identity(desktop, store):
    items = entries(200)
    queries = []
    store.db.set_trace_callback(queries.append)
    try:
        for item in items:
            desktop._stream_preview({"type": "item", "item": item})
        assert not desktop.items and desktop.preview_timer.isActive()
        desktop._stream_preview({"type": "done"})
    finally:
        store.db.set_trace_callback(None)
    assert sum("FROM jobs" in sql for sql in queries) == 1
    assert not desktop.preview_timer.isActive() and len(desktop.checked_preview_items()) == len(items)
    desktop.preview.sortItems(2, Qt.SortOrder.DescendingOrder)
    desktop.preview.item(0, 0).setCheckState(Qt.CheckState.Unchecked)
    desktop.preview_search.setText("Clip 0001")
    assert len(desktop.checked_preview_items()) == 199
    assert desktop.checked_preview_items()[0] == items[-2]
    desktop._stream_preview({"type": "item", "item": entries(1)[0]})
    desktop.clear_preview()
    desktop.flush_preview()
    assert not desktop.items and desktop.preview.rowCount() == 0


def test_saved_lists_use_the_available_height_and_compact_link_controls_fit(app, desktop):
    desktop.show_system_resources.setChecked(True)
    desktop.show_application_resources.setChecked(True)
    desktop._append_preview(entries(20))
    desktop.preview.selectRow(0)
    desktop.resize(960, 620)
    app.processEvents()
    app.processEvents()
    scroll = desktop.preview_scroll
    assert scroll.verticalScrollBar().maximum() == 0
    assert desktop.preview.viewport().height() >= desktop.preview.rowHeight(0)
    desktop.resize(1100, 680)
    desktop.saved_lists_button.click()
    desktop.ranges_button.click()
    desktop.preview_filters_button.click()
    app.processEvents()
    app.processEvents()
    assert scroll.verticalScrollBar().maximum() < 100


@pytest.mark.parametrize("language", ["en", "zh-Hant"])
def test_expanded_preview_fits_with_long_playlist_titles(app, store, language):
    store.set_preference("interface_language", language)
    store.set_preference("show_system_resources", False)
    store.set_preference("show_application_resources", False)
    window = MainWindow(store)
    try:
        window.show()
        window._append_preview([dict(entries(1)[0], playlist="Field notes 影片 " * 40)])
        window.preview.selectRow(0)
        window.saved_lists_button.click()
        window.ranges_button.click()
        window.preview_filters_button.click()
        for width, height in ((1100, 680), (1090, 680), (960, 620)):
            window.resize(width, height)
            app.processEvents()
            app.processEvents()
            assert window.preview_scroll.horizontalScrollBar().maximum() == 0
        window.shell.sidebar.toggle()
        for height in (620, 680):
            window.resize(960, height)
            app.processEvents()
            assert window.preview_scroll.horizontalScrollBar().maximum() == 0
    finally:
        window.close()


def test_progress_touches_one_job_without_loading_history_or_allocating_per_row(desktop, store, tmp_path):
    store.enqueue(entries(300), DownloadSettings(), str(tmp_path))
    desktop.refresh_jobs()
    primary = desktop.queue
    secondary = desktop.queue_page.queues["download"]
    assert primary.rowCount() == secondary.rowCount() == 300
    assert not primary.findChildren(QProgressBar) and not secondary.findChildren(QProgressBar)
    key = primary.item(5, 0).data(Qt.ItemDataRole.UserRole)
    primary.selectRow(5)
    original = primary.item(5, 1)
    editor = primary.cellWidget(5, 4)
    changes = []
    desktop.controller.changed.connect(lambda: changes.append(True))
    queries = []
    store.db.set_trace_callback(queries.append)
    try:
        desktop.controller._event(key, {"type": "progress", "progress": 64, "speed": 1024**2, "eta": 65})
    finally:
        store.db.set_trace_callback(None)
    assert not changes and not any(sql.startswith("SELECT") for sql in queries)
    assert primary.item(5, 1) is original and desktop.selected_job_ids() == [key]
    assert primary.item(5, 4).text() == "64" and editor.value() == 64
    assert secondary.item(5, 4).text() == "64" and secondary.item(5, 6).text() == "1:05"
    assert desktop._history_jobs is None and not desktop._library.ready
    store.update(key, status="cancelling")
    desktop.controller._event(key, {"type": "progress", "progress": 99})
    assert store.get(key)["progress"] == 64 and editor.value() == 64


def test_idle_timer_makes_no_queries_and_wakes_for_a_new_schedule(app, store):
    control = QueueController(store)
    control.timer.stop()
    control.start("download")
    now = datetime.now(UTC)
    control.tick(now)
    queries = []
    store.db.set_trace_callback(queries.append)
    try:
        for second in range(60):
            control.tick(now + timedelta(seconds=second))
    finally:
        store.db.set_trace_callback(None)
    assert not queries
    due = now + timedelta(minutes=3)
    store.add_schedule("download", "pause", due)
    control.tick(due - timedelta(seconds=1))
    assert control.stage_running("download")
    control.tick(due)
    assert not control.stage_running("download")
    assert store.schedules()[0]["state"] == "executed"
    control.shutdown()


def test_missing_model_is_checked_once_per_batch_with_one_commit(app, store, tmp_path, monkeypatch):
    store.enqueue(entries(60), DownloadSettings(caption_mode="sidecar", caption_source="local"), str(tmp_path))
    with store.db:
        store.db.execute("UPDATE jobs SET status='caption_queued',stage='caption',caption_status='queued'")
    control = QueueController(store)
    control.timer.stop()
    checks = []
    monkeypatch.setattr(controller, "is_ready", lambda root, spec: checks.append(spec["id"]) or False)
    queries = []
    store.db.set_trace_callback(queries.append)
    try:
        control.start("caption")
    finally:
        store.db.set_trace_callback(None)
    assert checks == ["small"]
    assert queries.count("COMMIT") == 1
    assert not any("caption_tracks" in sql for sql in queries)
    assert all(job["status"] == "waiting_model" for job in store.jobs())
    control.shutdown()


def test_lightweight_disables_unusable_downloads_even_with_shared_weights(desktop, monkeypatch):
    from videodock import caption_ui, model_ui

    monkeypatch.setattr(dependencies, "local_models_available", lambda: False)
    for ui in (caption_ui, model_ui):
        monkeypatch.setattr(ui, "is_ready", lambda root, spec: spec["id"] == "base")
    manager = desktop.model_library
    for controls in manager.controls.values():
        assert not any(controls[i].isEnabled() for i in (2, 3, 5))
    assert manager.controls["base"][7].isEnabled()  # Existing files remain accessible.
    panel = desktop.settings_panel
    assert panel.alignment_download.isHidden() and not panel.alignment_download.isEnabled()
    for button in (panel.download_button, panel.translation_panel.download_button):
        assert not button.isEnabled() and button.text() == "Requires Full"
    desktop.controller.start_model_download("small")
    assert not desktop.controller.model_workers and "full build" in desktop.notice.text()


def test_lightweight_skips_local_jobs_and_full_can_resume_them(app, store, tmp_path, monkeypatch):
    local, creator = entries(2)
    for entry, source in ((local, "local"), (creator, "creator")):
        store.enqueue([entry], DownloadSettings(caption_source=source, caption_mode="sidecar"), str(tmp_path))
    with store.db:
        store.db.execute("UPDATE jobs SET status='caption_queued',stage='caption',caption_status='queued'")
    speech_id, creator_id = [job["id"] for job in store.jobs()]
    started = []
    monkeypatch.setattr(controller.WorkerProcess, "start", lambda worker: started.append(worker.request["job"]["id"]))
    monkeypatch.setattr(controller, "is_ready", lambda *_: True)
    monkeypatch.setattr(dependencies, "local_models_available", lambda: False)
    light = QueueController(store)
    light.timer.stop()
    light.start("caption")
    assert started == [creator_id]
    assert store.get(speech_id)["status"] == "waiting_model"
    assert store.get(speech_id)["error"] == dependencies.LOCAL_MODELS_NOTICE
    light.pause("caption")
    light._caption_event({"type": "completed", "job_id": creator_id, "output": str(tmp_path / "creator.mp4")})
    light._caption_event({"type": "caption_idle", "job_id": creator_id})
    light.deleteLater()

    monkeypatch.setattr(dependencies, "local_models_available", lambda: True)
    monkeypatch.setattr(controller, "is_ready", lambda *_: False)
    full = QueueController(store)
    full.timer.stop()
    full.start("caption")
    assert started == [creator_id]
    assert "Download required model" in store.get(speech_id)["error"]
    monkeypatch.setattr(controller, "is_ready", lambda *_: True)
    full.pump()
    assert started == [creator_id, speech_id]
    full.deleteLater()


def test_translation_action_uses_state_instead_of_translated_status(app, store):
    store.set_preference("interface_language", "zh-Hant")
    window = MainWindow(store)
    try:
        translation = window.settings_panel.translation_panel
        assert translation.download_button.text() == "下載翻譯模型"
        window.controller.model_states[translation.model.currentData()] = {"state": "Retry / resume"}
        window.controller.models_changed.emit()
        assert translation.download_button.text() == "繼續下載翻譯模型"
    finally:
        window.close()


def test_batch_failure_rolls_back_job_and_timeline(store, tmp_path):
    store.enqueue(entries(2), DownloadSettings(), str(tmp_path))
    first, second = store.jobs()
    timeline = store.timeline(first["id"])
    with pytest.raises(ValueError, match="Unsupported job fields"):
        store.update_jobs([(first["id"], {"status": "failed", "error": "test"}), (second["id"], {"unknown": 1})])
    assert store.get(first["id"])["status"] == "queued"
    assert store.timeline(first["id"]) == timeline


def test_dependencies_run_off_the_gui_thread_and_coalesce_repeated_visits(app, desktop, monkeypatch):
    from conftest import wait_until

    threads = []
    gate = threading.Event()

    def probe():
        threads.append(threading.get_ident())
        gate.wait(3)
        return {"ffmpeg": "fixture"}

    monkeypatch.setattr("videodock.ui.dependency_report", probe)
    try:
        desktop.tabs.setCurrentWidget(desktop.preferences_page)
        desktop.refresh_dependencies()
        desktop.tabs.setCurrentIndex(0)
        assert not desktop.refresh_tools_button.isEnabled()
    finally:
        gate.set()
    wait_until(app, lambda: desktop._dependency_probe is None)
    assert len(threads) == 1 and threads[0] != threading.get_ident()
    assert "fixture" in desktop.dependencies.toPlainText() and desktop.refresh_tools_button.isEnabled()


def test_javascript_version_is_rechecked_only_after_the_binary_changes(tmp_path, monkeypatch):
    executable = tmp_path / "deno.exe"
    executable.write_bytes(b"fixture")
    probes = []
    monkeypatch.setattr(dependencies, "find_binary", lambda name: str(executable) if name == "deno" else None)

    def probe(command, **kwargs):
        probes.append(command)
        return SimpleNamespace(stdout="deno 2.5.0", returncode=0)

    monkeypatch.setattr(dependencies.subprocess, "run", probe)
    assert dependencies.runtime() == dependencies.runtime() == ("deno", str(executable))
    assert len(probes) == 1
    executable.write_bytes(b"updated executable")
    assert dependencies.runtime() == ("deno", str(executable))
    assert len(probes) == 2


@pytest.mark.parametrize("language", ["en", "zh-Hant"])
def test_selecting_uninspected_videos_keeps_the_caption_language(app, store, language):
    store.set_preference("interface_language", language)
    settings = DownloadSettings(caption_mode="sidecar", caption_language="fr")
    store.set_preference("settings", settings.to_dict())
    window = MainWindow(store)
    try:
        window._append_preview(entries(2))
        window.preview.selectRow(0)
        assert window.shared_comparison_settings() == settings.to_dict()
        panel = window.settings_panel
        assert panel.settings().caption_language == "fr"
        panel.set_details({"detailed": True, "captions": {"creator": ["fr", "de"]}})
        panel.language.setCurrentText("de")
        window.preview.selectRow(1)
        assert panel.settings().caption_language == "de"
        panel.load(DownloadSettings(caption_language="ja"))
        assert panel.settings().caption_language == "ja"
        panel.set_details({"detailed": True, "captions": {"creator": []}})
        assert panel.settings().caption_language == ""
        panel.set_details(None)
        assert panel.settings().caption_language == "ja"
    finally:
        window.close()


def test_diagnostic_result_is_discarded_after_close(app, store, monkeypatch):
    from PySide6.QtCore import QThreadPool

    started, release = threading.Event(), threading.Event()

    def probe():
        started.set()
        release.wait(3)
        return {"fixture": "complete"}

    monkeypatch.setattr("videodock.ui.dependency_report", probe)
    desktop = MainWindow(store)
    desktop.refresh_dependencies()
    worker = desktop._dependency_probe
    reports = []
    worker.finished.connect(reports.append)
    try:
        assert started.wait(2)
        desktop.close()
    finally:
        release.set()
    assert QThreadPool.globalInstance().waitForDone(3000)
    app.processEvents()
    assert worker.cancelled and not reports
