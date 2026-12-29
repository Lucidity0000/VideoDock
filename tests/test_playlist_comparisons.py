from copy import deepcopy

import pytest
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QComboBox, QDialog

from videodock.models import DownloadSettings, canonical_url
from videodock.saved_lists_ui import PlaylistUpdateDialog
from videodock.store import Store
from videodock.ui import MainWindow


def video(key, **extra):
    return {"url": f"https://youtu.be/{key}", "title": f"Video {key}", "duration": 12,
            "playlist": "Fixture", "index": 1, **extra}


class Fetch(QObject):
    event = Signal(dict)
    ended = Signal(int)
    instances = []

    def __init__(self, request, parent):
        super().__init__(parent)
        self.request = request
        self.cancel_requested = False
        self.instances.append(self)

    def start(self):
        pass

    def cancel(self):
        self.cancel_requested = True

    def finish(self, items=(), code=0, error=None):
        for item in items:
            self.event.emit({"type": "item", "item": item})
        if error:
            self.event.emit({"type": "inspection_error", "message": error})
        self.event.emit({"type": "done"})
        self.ended.emit(code)


@pytest.fixture
def fetching(monkeypatch):
    Fetch.instances = []
    monkeypatch.setattr("videodock.saved_lists_ui.WorkerProcess", Fetch)
    return Fetch


@pytest.fixture
def comparison_list(store):
    source = [video(key) for key in ("a", "b", "c", "d")]
    identifier = store.create_saved_list("Comparison fixture", source_urls=["https://example.org/old"], items=source)
    store.apply_list_update(identifier, ["https://example.org/old"], source, [], [],
                            expected_updated=store.saved_list(identifier)["updated"])
    original = store.saved_list(identifier)
    store.set_saved_note(identifier, original["items"][0]["id"], "My local notes")
    store.remove_saved_items(identifier, [entry["id"] for entry in original["items"][2:]])
    store.add_saved_items(identifier, [video("local"), video("new")])
    return identifier


def identities(store, identifier):
    return [canonical_url(item["url"]) for item in store.saved_list(identifier)["items"]]


def incoming():
    return [video("new"), video("a", notes="Do not replace my local notes"), video("c"), video("remote"),
            video("remote", url="https://www.youtube.com/watch?v=remote&list=another")]


def review_input(dialog, origin, baseline, fetching):
    if origin == "preview":
        dialog.use_preview_button.click()
        dialog.comparison_buttons[baseline].click()
        assert fetching.instances == []
    else:
        dialog.urls.setPlainText("https://example.org/new")
        dialog.comparison_buttons[baseline].click()
        worker = dialog.worker
        assert worker.request == {"action": "inspect", "urls": ["https://example.org/new"]}
        assert not dialog.apply.isEnabled()
        assert not any(button.isEnabled() for button in dialog.comparison_buttons.values())
        worker.finish(incoming())
    assert dialog.complete and dialog.apply.isEnabled() and dialog.baseline == baseline


@pytest.mark.parametrize("origin", ["links", "preview"])
@pytest.mark.parametrize("baseline", ["current", "source"])
@pytest.mark.parametrize("ordered", [False, True])
def test_all_input_and_baseline_combinations_apply_reviewed_changes(app, store, tmp_path, fetching, comparison_list,
                                                                    origin, baseline, ordered):
    identifier = comparison_list
    before, source = store.saved_list(identifier), store.saved_source(identifier)
    store.enqueue([video("queued")], DownloadSettings(), str(tmp_path))
    jobs = store.jobs()
    dialog = PlaylistUpdateDialog(store, identifier, preview_items=incoming())
    assert not dialog.findChildren(QComboBox)
    assert len(dialog.comparison_buttons) == 2
    review_input(dialog, origin, baseline, fetching)
    assert store.saved_list(identifier) == before and store.saved_source(identifier) == source
    assert dialog.entries.rowCount() == 4
    if baseline == "source":
        labels = {dialog.entries.item(row, 1).text() for row in range(dialog.entries.rowCount())}
        assert labels == {"Add", "Remove", "Already saved", "Already absent"}
        for row in range(dialog.entries.rowCount()):
            if dialog.entries.item(row, 1).text().startswith("Already"):
                assert not dialog.entries.item(row, 0).flags() & Qt.ItemFlag.ItemIsUserCheckable
    dialog.check_changes("removals", True)
    dialog.source_order.setChecked(ordered)
    dialog.apply_changes()
    if baseline == "current":
        expected = ["new", "a", "c", "remote"] if ordered else ["a", "new", "c", "remote"]
    else:
        expected = ["new", "a", "remote", "local"] if ordered else ["a", "local", "new", "remote"]
    assert identities(store, identifier) == [f"youtube:{key}" for key in expected]
    kept = next(item for item in store.saved_list(identifier)["items"] if canonical_url(item["url"]) == "youtube:a")
    assert kept["id"] == before["items"][0]["id"] and kept["notes"] == "My local notes"
    assert store.jobs() == jobs
    if origin == "preview":
        assert store.saved_source(identifier) == source
        assert store.saved_list(identifier)["source_urls"] == before["source_urls"]
    else:
        assert store.saved_list(identifier)["source_urls"] == ["https://example.org/new"]
        assert [canonical_url(item["url"]) for item in store.saved_source(identifier)["items"]] == [
            "youtube:new", "youtube:a", "youtube:c", "youtube:remote"]
    dialog.deleteLater()


@pytest.mark.parametrize("origin", ["links", "preview"])
@pytest.mark.parametrize("baseline", ["current", "source"])
def test_each_method_preserves_unchecked_removals_and_rejects_stale_review(app, store, fetching, comparison_list, origin, baseline):
    identifier = comparison_list
    dialog = PlaylistUpdateDialog(store, identifier, preview_items=incoming())
    review_input(dialog, origin, baseline, fetching)
    for row in range(dialog.entries.rowCount()):
        cell = dialog.entries.item(row, 0)
        if cell.data(Qt.ItemDataRole.UserRole)[0] == "removals":
            assert cell.checkState() == Qt.CheckState.Unchecked
    store.add_saved_items(identifier, [video("late")])
    changed, source = store.saved_list(identifier), store.saved_source(identifier)
    dialog.apply_changes()
    assert "changed during review" in dialog.message.text()
    assert store.saved_list(identifier) == changed and store.saved_source(identifier) == source
    # Clicking a comparison again explicitly reviews the latest local baseline.
    dialog.comparison_buttons[baseline].click()
    dialog.apply_changes()
    after = identities(store, identifier)
    assert all(f"youtube:{key}" in after for key in ("a", "b", "local", "new", "late", "remote"))
    assert ("youtube:c" in after) == (baseline == "current")
    assert len(fetching.instances) == (1 if origin == "links" else 0)
    dialog.deleteLater()


@pytest.mark.parametrize("origin", ["links", "preview"])
def test_switching_methods_reuses_payload_and_resets_selected_removals(app, store, fetching, comparison_list, origin):
    dialog = PlaylistUpdateDialog(store, comparison_list, preview_items=incoming())
    review_input(dialog, origin, "current", fetching)
    cached = deepcopy(dialog.items)
    dialog.check_changes("removals", True)
    dialog.comparison_buttons["source"].click()
    assert dialog.comparison_buttons["source"].isChecked() and not dialog.comparison_buttons["current"].isChecked()
    assert any(dialog.entries.item(row, 1).text() == "Already absent" for row in range(dialog.entries.rowCount()))
    dialog.comparison_buttons["current"].click()
    assert dialog.comparison_buttons["current"].isChecked() and not dialog.comparison_buttons["source"].isChecked()
    assert dialog.items == cached
    for row in range(dialog.entries.rowCount()):
        cell = dialog.entries.item(row, 0)
        if cell.data(Qt.ItemDataRole.UserRole)[0] == "removals":
            assert cell.checkState() == Qt.CheckState.Unchecked
    assert len(fetching.instances) == (1 if origin == "links" else 0)
    dialog.reject()
    dialog.deleteLater()


def test_checked_preview_can_update_a_custom_list_without_source_links(app, store, fetching, tmp_path):
    identifier = store.create_saved_list("Custom", items=[video("old")])
    dialog = PlaylistUpdateDialog(store, identifier, preview_items=[video("new")])
    assert not dialog.comparison_buttons["source"].isEnabled()
    dialog.use_preview_button.click()
    dialog.check_changes("removals", True)
    dialog.apply_changes()
    assert identities(store, identifier) == ["youtube:new"]
    assert store.saved_source(identifier) is None and store.saved_list(identifier)["source_urls"] == []
    assert fetching.instances == []
    path = tmp_path / "reopened.sqlite3"
    import sqlite3
    with sqlite3.connect(path) as copied:
        store.db.backup(copied)
    reopened = Store(path)
    assert reopened.saved_list(identifier) == store.saved_list(identifier)
    assert reopened.saved_source(identifier) is None
    reopened.close()
    dialog.deleteLater()


def test_parent_passes_checked_videos_in_preview_order_and_captures_a_copy(app, store, monkeypatch, fetching):
    identifier = store.create_saved_list("Saved", items=[video("old")])
    window = MainWindow(store)
    window.refresh_saved_lists(identifier)
    for key in ("first", "unchecked", "last"):
        window._preview_event({"type": "item", "item": video(key)})
    window.preview.item(1, 0).setCheckState(Qt.CheckState.Unchecked)
    window.preview.selectRow(1)

    def execute(dialog):
        assert [item["title"] for item in dialog.preview_items] == ["Video first", "Video last"]
        window.items[0]["title"] = "Changed after opening"
        dialog.use_preview_button.click()
        assert dialog.items[0]["title"] == "Video first"
        dialog.check_changes("removals", True)
        dialog.apply_changes()
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(PlaylistUpdateDialog, "exec", execute)
    window.update_list_button.click()
    assert identities(store, identifier) == ["youtube:first", "youtube:last"]
    assert store.saved_source(identifier) is None and fetching.instances == []
    window.close()


def test_empty_preview_is_disabled_and_invalid_preview_is_atomic(app, store, fetching):
    identifier = store.create_saved_list("Saved", items=[video("keep")])
    before = store.saved_list(identifier)
    dialog = PlaylistUpdateDialog(store, identifier)
    assert not dialog.use_preview_button.isEnabled()
    dialog.use_preview()
    assert not dialog.apply.isEnabled() and not dialog.complete
    assert fetching.instances == []
    dialog.deleteLater()
    dialog = PlaylistUpdateDialog(store, identifier, preview_items=[video("ok"), video("bad", url="file:///private")])
    dialog.use_preview_button.click()
    dialog.apply_changes()
    assert not dialog.apply.isEnabled() and not dialog.complete and store.saved_list(identifier) == before
    dialog.deleteLater()


@pytest.mark.parametrize("baseline", ["current", "source"])
def test_empty_fetched_source_requires_explicit_removals_and_remembers_empty_baseline(app, store, fetching, comparison_list, baseline):
    identifier = comparison_list
    before = identities(store, identifier)
    dialog = PlaylistUpdateDialog(store, identifier)
    dialog.comparison_buttons[baseline].click()
    dialog.worker.finish([])
    assert dialog.complete and dialog.apply.isEnabled()
    assert identities(store, identifier) == before
    dialog.check_changes("removals", True)
    dialog.apply_changes()
    assert identities(store, identifier) == ([] if baseline == "current" else ["youtube:local", "youtube:new"])
    assert store.saved_source(identifier)["items"] == []
    next_dialog = PlaylistUpdateDialog(store, identifier, preview_items=[video("fresh")])
    assert next_dialog.comparison_buttons["source"].isEnabled()
    next_dialog.use_preview_button.click()
    next_dialog.comparison_buttons["source"].click()
    assert next_dialog.entries.rowCount() == 1
    dialog.deleteLater()
    next_dialog.deleteLater()


@pytest.mark.parametrize("baseline", ["current", "source"])
@pytest.mark.parametrize("failure", ["error", "cancel", "edit", "missing_done"])
def test_fetch_failure_cannot_apply_for_either_method(app, store, fetching, comparison_list, baseline, failure):
    identifier = comparison_list
    before, source = store.saved_list(identifier), store.saved_source(identifier)
    dialog = PlaylistUpdateDialog(store, identifier, preview_items=incoming())
    dialog.comparison_buttons[baseline].click()
    worker = dialog.worker
    dialog.use_preview()
    dialog.compare("source" if baseline == "current" else "current")
    assert dialog.baseline == baseline and not dialog.complete
    if failure == "cancel":
        dialog.stop.click()
    elif failure == "edit":
        dialog.urls.setPlainText("https://example.org/changed-during-fetch")
    if failure == "missing_done":
        worker.ended.emit(0)
    else:
        worker.finish(incoming(), error="Unavailable source" if failure == "error" else None)
    assert not dialog.complete and not dialog.apply.isEnabled()
    dialog.apply_changes()
    assert store.saved_list(identifier) == before and store.saved_source(identifier) == source
    dialog.deleteLater()


@pytest.mark.parametrize("baseline", ["current", "source"])
def test_cancel_preview_review_saves_nothing(app, store, fetching, comparison_list, baseline):
    identifier = comparison_list
    before, source = store.saved_list(identifier), store.saved_source(identifier)
    dialog = PlaylistUpdateDialog(store, identifier, preview_items=incoming())
    review_input(dialog, "preview", baseline, fetching)
    dialog.check_changes("removals", True)
    dialog.reject()
    assert not dialog.complete and not dialog.apply.isEnabled()
    dialog.apply_changes()
    assert store.saved_list(identifier) == before and store.saved_source(identifier) == source
    dialog.deleteLater()


def test_switch_between_preview_and_fetched_input_uses_correct_provenance(app, store, fetching, comparison_list):
    identifier = comparison_list
    dialog = PlaylistUpdateDialog(store, identifier, preview_items=[video("preview")])
    dialog.use_preview_button.click()
    assert dialog.input_kind == "preview"
    dialog.fetch.click()
    assert not dialog.apply.isEnabled() and dialog.input_kind == "links"
    dialog.worker.finish([video("fetched")])
    assert dialog.items[0]["title"] == "Video fetched"
    dialog.use_preview_button.click()
    assert dialog.items[0]["title"] == "Video preview" and dialog.input_kind == "preview"
    source = store.saved_source(identifier)
    dialog.apply_changes()
    assert store.saved_source(identifier) == source and "youtube:preview" in identities(store, identifier)
    assert "youtube:fetched" not in identities(store, identifier)
    dialog.deleteLater()


def test_invalid_fetch_disables_an_earlier_preview_review(app, store, fetching, comparison_list):
    identifier = comparison_list
    before, source = store.saved_list(identifier), store.saved_source(identifier)
    dialog = PlaylistUpdateDialog(store, identifier, preview_items=incoming())
    dialog.urls.clear()
    dialog.use_preview_button.click()
    assert dialog.complete and dialog.apply.isEnabled()
    dialog.fetch.click()
    assert not dialog.complete and not dialog.apply.isEnabled() and fetching.instances == []
    dialog.apply_changes()
    assert store.saved_list(identifier) == before and store.saved_source(identifier) == source
    dialog.deleteLater()


@pytest.mark.parametrize("baseline", ["current", "source"])
def test_deleted_target_invalidates_both_preview_comparisons(app, store, fetching, comparison_list, baseline):
    identifier = comparison_list
    dialog = PlaylistUpdateDialog(store, identifier, preview_items=incoming())
    review_input(dialog, "preview", baseline, fetching)
    store.delete_saved_list(identifier)
    dialog.comparison_buttons[baseline].click()
    dialog.apply_changes()
    assert not dialog.complete and not dialog.apply.isEnabled()
    assert store.saved_list(identifier) is None and store.saved_source(identifier) is None
    dialog.deleteLater()


def test_missing_target_is_reported_before_opening_the_update_dialog(app, store):
    identifier = store.create_saved_list("Removed")
    window = MainWindow(store)
    window.refresh_saved_lists(identifier)
    store.delete_saved_list(identifier)
    window.update_saved_list()
    assert "no longer exists" in window.notice.text()
    assert window.playlist_update_dialog is None and not window.update_list_button.isEnabled()
    window.close()


def test_preview_apply_validation_does_not_change_source_or_partially_edit_list(store, comparison_list):
    identifier = comparison_list
    before, source = store.saved_list(identifier), store.saved_source(identifier)
    with pytest.raises(ValueError):
        store.apply_list_update(identifier, [], [video("good"), video("bad", url="file:///private")], ["youtube:good"], [],
                                remember_source=False, expected_updated=before["updated"])
    with pytest.raises(ValueError, match="selected changes"):
        store.apply_list_update(identifier, [], [video("good")], ["youtube:unknown"], [],
                                remember_source=False, expected_updated=before["updated"])
    assert store.saved_list(identifier) == before and store.saved_source(identifier) == source
