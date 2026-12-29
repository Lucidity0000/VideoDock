from dataclasses import replace
from datetime import datetime
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QObject, Qt, Signal

from videodock.library import matches_record
from videodock.memory_policy import llama_placement, placement_key, tensor_memory
from videodock.models import DownloadSettings
from videodock.players import open_media, playback_path
from videodock.playlist_updates import list_diff
from videodock.resources import ResourceMonitor, gpu_snapshot
from videodock.saved_lists_ui import PlaylistUpdateDialog
from videodock.store import Store
from videodock.subtitles import ass_text
from videodock.ui import MainWindow, SettingsPanel


def item(video, **extra):
    return {"url": f"https://youtu.be/{video}", "title": f"Video {video}", **extra}


def update(store, identifier, fetched, *, baseline="current", additions=(), removals=(), **kwargs):
    store.apply_list_update(identifier, ["https://example.com/new-playlist"], fetched, additions, removals,
                            baseline=baseline, expected_updated=store.saved_list(identifier)["updated"], **kwargs)


def test_reviewed_source_diff_preserves_local_edits_and_survives_restart(store, tmp_path):
    identifier = store.create_saved_list("Playlist", items=[item("a"), item("b")])
    diff = list_diff(store.saved_list(identifier)["items"], [item("b"), item("c"), item("c")])
    assert [entry["title"] for entry in diff["additions"]] == ["Video c"]
    assert [entry["title"] for entry in diff["removals"]] == ["Video a"]
    update(store, identifier, [item("b"), item("c")], additions=["youtube:c"], removals=["youtube:a"])
    saved = store.saved_list(identifier)
    b = saved["items"][0]
    store.set_saved_note(identifier, b["id"], "Keep my notes 中文")
    store.remove_saved_items(identifier, [b["id"]])
    store.add_saved_items(identifier, [item("local")])
    # The next source diff does not re-add b, which the user removed locally.
    update(store, identifier, [item("b"), item("d")], baseline="source", additions=["youtube:d"], removals=["youtube:c"])
    assert [entry["title"] for entry in store.saved_list(identifier)["items"]] == ["Video local", "Video d"]
    assert list_diff(store.saved_source(identifier)["items"], [item("b"), item("d")])["additions"] == []
    path = tmp_path / "copy.sqlite3"
    import sqlite3
    with sqlite3.connect(path) as target:
        store.db.backup(target)
    reopened = Store(path)
    assert reopened.saved_source(identifier) == store.saved_source(identifier)
    assert reopened.saved_list(identifier) == store.saved_list(identifier)
    reopened.close()


def test_playlist_update_atomic_stale_review_and_explicit_order(store):
    identifier = store.create_saved_list("List", items=[item("a", notes="local note"), item("b"), item("local")])
    before = store.saved_list(identifier)
    with pytest.raises(ValueError, match="previous source"):
        update(store, identifier, [], baseline="source")
    with pytest.raises(ValueError, match="selected changes"):
        update(store, identifier, [item("c")], additions=["youtube:unknown"])
    with pytest.raises(ValueError):
        update(store, identifier, [item("c"), item("invalid", url="file:///private")], additions=["youtube:c"])
    assert store.saved_list(identifier) == before and store.saved_source(identifier) is None
    store.rename_saved_list(identifier, "Changed")
    with pytest.raises(ValueError, match="changed during review"):
        store.apply_list_update(identifier, ["https://example.com/list"], [item("c")], ["youtube:c"], [], expected_updated=before["updated"])
    update(store, identifier, [item("b"), item("a"), item("c")], additions=["youtube:c"], source_order=True)
    saved = store.saved_list(identifier)
    assert [entry["title"] for entry in saved["items"]] == ["Video b", "Video a", "Video c", "Video local"]
    assert saved["items"][1]["id"] == before["items"][0]["id"] and saved["items"][1]["notes"] == "local note"


class FakeFetch(QObject):
    event = Signal(dict)
    ended = Signal(int)

    def __init__(self, request, parent):
        super().__init__(parent)
        self.request = request
        self.cancel_requested = False

    def start(self):
        pass

    def cancel(self):
        self.cancel_requested = True


def test_playlist_dialog_fetch_review_apply_and_new_source(app, store, monkeypatch):
    monkeypatch.setattr("videodock.saved_lists_ui.WorkerProcess", FakeFetch)
    identifier = store.create_saved_list("List", source_urls=["https://example.org/old"], items=[item("old")])
    dialog = PlaylistUpdateDialog(store, identifier)
    assert not dialog.comparison_buttons["source"].isEnabled()
    dialog.urls.setPlainText("https://example.org/new")
    dialog.start_fetch()
    worker = dialog.worker
    worker.event.emit({"type": "item", "item": item("new")})
    worker.event.emit({"type": "done"})
    assert not dialog.apply.isEnabled() and len(store.saved_list(identifier)["items"]) == 1
    worker.ended.emit(0)
    assert dialog.entries.rowCount() == 2 and dialog.apply.isEnabled()
    assert dialog.entries.item(1, 0).checkState() == Qt.CheckState.Unchecked
    dialog.check_changes("removals", True)
    dialog.apply_changes()
    assert store.saved_list(identifier)["source_urls"] == ["https://example.org/new"]
    assert store.saved_list(identifier)["items"][0]["title"] == "Video new"
    assert store.saved_source(identifier)["items"][0]["title"] == "Video new"
    dialog.deleteLater()


@pytest.mark.parametrize("failed", ["inspection_error", "cancelled", "close", "edited"])
def test_playlist_review_never_applies_failed_cancelled_or_edited_fetch(app, store, monkeypatch, failed):
    monkeypatch.setattr("videodock.saved_lists_ui.WorkerProcess", FakeFetch)
    identifier = store.create_saved_list("List", source_urls=["https://example.org/list"], items=[item("keep")])
    before = store.saved_list(identifier)
    dialog = PlaylistUpdateDialog(store, identifier)
    dialog.start_fetch()
    worker = dialog.worker
    worker.event.emit({"type": "item", "item": item("new")})
    if failed == "close":
        dialog.reject()
        assert dialog.worker and worker.cancel_requested
    elif failed != "edited":
        worker.event.emit({"type": failed, "message": "Unavailable"})
    worker.event.emit({"type": "done"})
    worker.ended.emit(0)
    if failed == "edited":
        dialog.urls.setPlainText("https://example.org/changed")
    dialog.apply_changes()
    assert not dialog.apply.isEnabled() and store.saved_list(identifier) == before
    assert store.saved_source(identifier) is None
    dialog.deleteLater()


def test_history_and_library_search_filters_and_notes_remain_independent(app, store, tmp_path):
    source = tmp_path / "media.mp4"
    source.write_bytes(b"media")
    settings = DownloadSettings(caption_mode="embed", caption_source="local", spoken_language="en", translate=True, target_languages=("ja",))
    store.enqueue([item("urltoken", title="Lecture 世界", uploader="UploaderName", notes="research note")], settings, str(tmp_path))
    job = store.jobs()[0]
    store.update(job["id"], status="completed", output=str(source), download_status="complete", caption_status="complete",
                 translation_status="partial", caption_language_result="en")
    identifier = store.create_saved_list("Saved", items=[item("list", notes="libraryonly", uploader="Other author")])
    window = MainWindow(store)
    assert window.library.entries.rowCount() == 2
    for text in ("LECTURE", "urltoken", "uploadername", "research NOTE", "世界"):
        window.history_filters.search.setText(text)
        assert window.history.rowCount() == 1
    window.history_filters.search.setText("libraryonly")
    assert window.history.rowCount() == 0
    window.library.filters.search.setText("libraryonly")
    assert window.library.entries.rowCount() == 1
    window.history_filters.reset()
    filters = window.history_filters
    filters.stage.setCurrentIndex(filters.stage.findData("translation_status"))
    filters.result.setCurrentIndex(filters.result.findData("partial"))
    assert window.history.rowCount() == 1
    filters.language.setCurrentIndex(filters.language.findData("ja"))
    filters.model.setCurrentIndex(filters.model.findData("small"))
    assert window.history.rowCount() == 1
    filters.format.setCurrentIndex(filters.format.findData("mp3"))
    assert window.history.rowCount() == 0
    filters.reset()
    window.history.selectRow(0)
    window.refresh_jobs()
    assert window.selected_history_ids() == [job["id"]]
    assert store.saved_list(identifier)["items"][0]["notes"] == "libraryonly"
    window.close()


def test_combined_date_stage_format_language_and_model_queries(store, tmp_path):
    settings = DownloadSettings(caption_source="local", caption_mode="sidecar", spoken_language="zh", translate=True, target_languages=("ja",))
    store.enqueue([item("a", uploader="Ada", notes="note")], settings, str(tmp_path))
    job = store.jobs()[0]
    job.update(status="failed", download_status="complete", translation_status="failed", upload_date="20261010",
               updated="2026-10-11T12:00:00+00:00")
    query = {"text": "Ada note", "format": "mp4", "language": "ja", "model": "m2m100-418m",
             "stage": "translation_status", "result": "failed", "date_field": "upload_date", "from": "2026-10-10", "to": "2026-10-10"}
    assert matches_record(job, query)
    assert not matches_record(job, {**query, "from": "2026-10-11"})
    assert not matches_record({**job, "upload_date": ""}, query)
    assert matches_record(job, {"stage": "download_status", "result": "complete"})
    assert matches_record({**job, "status": "completed"}, {"result": "complete"})
    assert not matches_record(job, {"language": "en"})
    assert not matches_record(job, {"model": "base"})
    local = datetime.fromisoformat(job["updated"]).astimezone().date().isoformat()
    assert matches_record(job, {"from": local, "to": local})


def test_stage_selector_filters_any_outcome_and_specific_results_in_both_views(app, store, tmp_path):
    cases = [
        ("Download only", "completed", "complete", "", ""),
        ("Captioned local", "completed", "skipped", "complete", ""),
        ("Translation failed", "partial", "complete", "complete", "failed"),
        ("Translated", "completed", "complete", "complete", "complete"),
        ("Download failed", "failed", "failed", "", "pending"),
        ("Caption cancelled", "cancelled", "complete", "cancelled", "pending"),
        ("Caption failed", "failed", "complete", "failed", "pending"),
    ]
    media = tmp_path / "saved.mp4"
    media.write_bytes(b"isolated saved media")
    for index, (title, overall, download, caption, translation) in enumerate(cases):
        store.enqueue([item(str(index), title=title)], DownloadSettings(), str(tmp_path))
        identifier = store.jobs()[-1]["id"]
        store.update(identifier, status=overall, download_status=download, caption_status=caption,
                     translation_status=translation, output=str(media))
    store.create_saved_list("Unprocessed links", items=[item("unprocessed", title="Saved link")])
    window = MainWindow(store)

    def history_titles():
        return {window.history.item(row, 1).text() for row in range(window.history.rowCount())}

    def library_titles():
        return {window.library.entries.item(row, 0).text() for row in range(window.library.entries.rowCount())}

    expected_history = {
        "status": {case[0] for case in cases},
        "download_status": {case[0] for case in cases},
        "caption_status": {"Captioned local", "Translation failed", "Translated", "Caption cancelled", "Caption failed"},
        "translation_status": {"Translation failed", "Translated"},
    }
    expected_library = {
        "status": {"Download only", "Captioned local", "Translation failed", "Translated", "Saved link"},
        "download_status": {"Download only", "Captioned local", "Translation failed", "Translated"},
        "caption_status": {"Captioned local", "Translation failed", "Translated"},
        "translation_status": {"Translation failed", "Translated"},
    }
    for filters, titles, expected in ((window.history_filters, history_titles, expected_history),
                                       (window.library.filters, library_titles, expected_library)):
        for stage, visible in expected.items():
            filters.stage.setCurrentIndex(filters.stage.findData(stage))
            assert filters.result.currentData() == ""
            assert titles() == visible
        filters.result.setCurrentIndex(filters.result.findData("failed"))
        assert titles() == {"Translation failed"}
        filters.result.setCurrentIndex(filters.result.findData("no_result"))
        assert titles() == expected["status"] - {"Translation failed", "Translated"}
        filters.reset()
        assert titles() == expected["status"]

    filters = window.history_filters
    filters.result.setCurrentIndex(filters.result.findData("failed"))
    for stage, expected in (("status", {"Download failed", "Caption failed"}),
                             ("download_status", {"Download failed"}),
                             ("caption_status", {"Caption failed"}),
                             ("translation_status", {"Translation failed"})):
        filters.stage.setCurrentIndex(filters.stage.findData(stage))
        assert history_titles() == expected
    window.close()


@pytest.mark.parametrize("value", [None, "", "pending", "queued"])
def test_unrun_stage_is_excluded_by_any_outcome_but_explicitly_filterable(value):
    record = {"title": "Not translated", "status": "failed", "translation_status": value}
    assert matches_record(record, {})
    assert not matches_record(record, {"stage": "translation_status"})
    assert matches_record(record, {"stage": "translation_status", "result": "no_result"})
    if value in {"pending", "queued"}:
        assert matches_record(record, {"stage": "translation_status", "result": value})


@pytest.mark.parametrize("value", ["complete", "completed", "partial", "failed", "cancelled", "skipped", "imported", "stale"])
def test_recorded_stage_outcomes_remain_in_any_outcome(value):
    record = {"title": "With an outcome", "caption_status": value}
    assert matches_record(record, {"stage": "caption_status"})
    assert not matches_record(record, {"stage": "caption_status", "result": "no_result"})


def test_restore_cancelled_keeps_media_checkpoints_stage_and_queue_pauses(app, store, tmp_path):
    media = tmp_path / "media.mp4"
    media.write_bytes(b"original")
    settings = DownloadSettings(caption_source="local", caption_mode="sidecar", translate=True, target_languages=("ja",))
    store.enqueue([item("a"), item("b"), item("c")], settings, str(tmp_path))
    jobs = store.jobs()
    store.update(jobs[0]["id"], status="cancelled", removed=1)
    store.update(jobs[1]["id"], status="cancelled", removed=1, stage="caption", media_path=str(media), download_status="complete")
    store.update(jobs[2]["id"], status="cancelled", removed=1, stage="translation", media_path=str(media), cues_path="saved-cues.json", caption_status="complete", download_status="complete")
    window = MainWindow(store)
    window.history.selectAll()
    window.restore_cancelled_history()
    assert [job["stage"] for job in store.jobs()] == ["download", "caption", "translation"]
    assert all(not job["removed"] and job["status"] in {"queued", "caption_queued", "translation_queued"} for job in store.jobs())
    assert media.read_bytes() == b"original" and store.jobs()[2]["cues_path"] == "saved-cues.json"
    assert window.controller.paused_stages == {"download", "caption", "translation"} and not window.controller.running
    assert any(event["kind"] == "restored" for event in store.timeline(jobs[2]["id"]))
    window.close()


def test_restore_skips_pending_duplicates_owned_jobs_and_missing_local_media(store, tmp_path):
    store.enqueue([item("same")], DownloadSettings(), str(tmp_path))
    first = store.jobs()[0]["id"]
    store.update(first, status="cancelled", removed=1)
    store.enqueue([item("same")], DownloadSettings(), str(tmp_path))
    assert store.restore_cancelled([first]) == (0, 1)
    store.update(store.jobs()[1]["id"], status="failed")
    assert store.restore_cancelled([first], exclude=[first]) == (0, 1)
    assert store.restore_cancelled([first]) == (1, 0)
    local = tmp_path / "deleted.wav"
    local.write_bytes(b"audio")
    store.queue_captions([str(local)], DownloadSettings(), str(tmp_path))
    local_id = store.jobs()[-1]["id"]
    store.update(local_id, status="cancelled")
    local.unlink()
    assert store.restore_cancelled([local_id]) == (0, 1)


def test_missing_remote_media_restores_downloading_and_filters_clear_current_identity(app, store, tmp_path):
    store.enqueue([item("a"), item("b")], DownloadSettings(), str(tmp_path))
    first, second = store.jobs()
    store.update(first["id"], status="cancelled", stage="caption", download_status="complete", media_path=str(tmp_path / "missing.mp4"))
    store.update(second["id"], status="failed")
    window = MainWindow(store)
    window.history.selectRow(0)
    selected = window._history_job()["id"]
    other = second if selected == first["id"] else first
    window.history_filters.search.setText(other["title"])
    assert window._history_job() is None and window.selected_history_ids() == []
    assert store.restore_cancelled([first["id"]]) == (1, 0)
    restored = store.get(first["id"])
    assert restored["stage"] == "download" and restored["download_status"] == "queued" and not restored["media_path"]
    window.close()


def test_playlist_review_blocks_completion_action_and_closes_owned_fetch_safely(app, store, monkeypatch):
    monkeypatch.setattr("videodock.saved_lists_ui.WorkerProcess", FakeFetch)
    identifier = store.create_saved_list("List", source_urls=["https://example.org/list"])
    window = MainWindow(store)
    dialog = PlaylistUpdateDialog(store, identifier, window)
    window.playlist_update_dialog = dialog
    assert not window.desktop.ready()
    dialog.start_fetch()
    worker = dialog.worker
    window.close()
    assert window.closing and worker.cancel_requested
    worker.ended.emit(0)
    assert dialog.worker is None and store.saved_source(identifier) is None
    window.playlist_update_dialog = None
    window._close_when_idle()
    window.deleteLater()


def test_player_uses_original_or_captioned_output_and_literal_arguments(tmp_path, monkeypatch):
    source, output, player = [tmp_path / name for name in ("original & 中文.mp4", "captioned.mp4", "player.exe")]
    for path in (source, output, player):
        path.write_bytes(b"placeholder")
    job = {"media_path": str(source), "output": str(output), "caption_status": "complete", "settings": {"caption_mode": "burn"}}
    assert playback_path(job) == str(source.resolve())
    assert playback_path(job, True) == str(output.resolve())
    calls = []
    monkeypatch.setattr("videodock.players.QProcess.startDetached", lambda *args: calls.append(args) or (True, 42))
    open_media(str(source), str(player))
    assert calls == [(str(player), [str(source)])]
    with pytest.raises(ValueError, match="no embedded"):
        playback_path({**job, "settings": {"caption_mode": "sidecar"}}, True)
    source.unlink()
    assert playback_path(job) == str(output.resolve())
    player.unlink()
    with pytest.raises(ValueError, match="player is missing"):
        open_media(str(output), str(player))


def test_subtitle_effects_roundtrip_and_separate_background_layer(app):
    settings = DownloadSettings(caption_mode="burn", burn_outline=4, burn_outline_color="#123456", burn_shadow=3,
                                burn_shadow_color="#ABCDEF", burn_box=True, burn_box_color="#345678", burn_box_opacity=75)
    settings.validate()
    panel = SettingsPanel(settings)
    saved = panel.settings()
    assert (saved.burn_outline, saved.burn_shadow, saved.burn_box_opacity) == (4, 3, 75)
    text = ass_text([{"start": 0, "end": 1, "text": "Hello {\\an8}\n中文"}], saved)
    assert "&H00563412" in text and "&H80EFCDAB" in text and "&H40785634" in text
    assert "Dialogue: 0" in text and "Dialogue: 1" in text and "\\{\\\\an8\\}" in text
    assert ",1,4,3,2,30,30,30,1" in text
    with pytest.raises(ValueError):
        replace(settings, burn_outline=13).validate()
    with pytest.raises(ValueError):
        replace(settings, burn_box_color="red").validate()
    panel.deleteLater()


def test_subtitle_preview_preserves_text_fill_inside_a_thick_outline(app):
    from PySide6.QtGui import QImage

    panel = SettingsPanel(DownloadSettings(caption_mode="burn", burn_outline=4))
    preview = panel.translation_panel.preview
    preview.resize(640, 175)
    picture = preview.grab().toImage().convertToFormat(QImage.Format.Format_RGB32)
    # The dark canvas and black outline must leave visible white subtitle glyphs.
    assert bytes(picture.constBits()).count(b"\xff\xff\xff") > 100
    panel.deleteLater()


def test_memory_placement_controls_limits_conflicts_and_ui_roundtrip(app):
    settings = DownloadSettings(gpu_layers=3, ram_budget_mb=4096)
    panel = SettingsPanel(settings)
    assert placement_key(panel.settings()) == placement_key(settings)
    gpu, args = llama_placement("cuda", {"gpu_layers": 3})
    assert gpu == "cuda" and args[args.index("-ngl") + 1] == "3"
    assert llama_placement("cuda", {"gpu_layers": 0})[0] == "cpu"
    _, args = llama_placement("cuda", {"vram_budget_mb": 2048}, free_mb=8192)
    assert args[-2:] == ["--fit-target", "6208"]
    with pytest.raises(ValueError, match="free NVIDIA"):
        llama_placement("cuda", {"vram_budget_mb": 1024})
    budgets = tensor_memory(8 * 1024**3, 16 * 1024**3, {"vram_budget_mb": 2048, "ram_budget_mb": 4096})
    assert budgets == {0: 2 * 1024**3, "cpu": 4 * 1024**3}
    with pytest.raises(ValueError, match="requires automatic"):
        replace(settings, vram_budget_mb=2048).validate()
    panel.deleteLater()


def test_resource_samples_show_unavailable_values_and_all_gpus_without_blocking(app, monkeypatch):
    monkeypatch.setattr("videodock.resources.shutil.which", lambda _: "nvidia-smi")
    monkeypatch.setattr("videodock.resources.subprocess.run", lambda *a, **k: SimpleNamespace(returncode=0,
                        stdout="0, GPU One, 45, 2048, 8192\n1, GPU Two, [N/A], [N/A], 4096\n"))
    gpus = gpu_snapshot()
    monitor = ResourceMonitor()
    monitor.display({"cpu": (100, 1000), "ram": (16 * 1024**3, 8 * 1024**3), "gpus": gpus})
    monitor.display({"cpu": (150, 1100), "ram": (16 * 1024**3, 8 * 1024**3), "gpus": gpus})
    assert "CPU 50%" in monitor.text() and "RAM 8.0/16.0" in monitor.text()
    assert "GPU 0 45%" in monitor.text() and "GPU 1 unavailable" in monitor.text()
    monitor.display({})
    assert "RAM unavailable" in monitor.text() and "GPU / VRAM unavailable" in monitor.text()
    monitor.deleteLater()
