import json
import threading
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from videodock import captions, controller, worker
from videodock.models import DownloadSettings


@pytest.fixture
def queue(app, store, tmp_path, monkeypatch):
    # Exercise normal Qt signal routing without launching a downloader.
    monkeypatch.setattr(controller.WorkerProcess, "start", lambda self: None)
    settings = DownloadSettings(retry_categories=("rate_limit",), retry_delay=3600)
    store.enqueue([{"url": "https://example.org/video", "title": "Test"}], settings, str(tmp_path))
    control = controller.QueueController(store)
    control.timer.stop()
    control.start("download")
    identifier, process = next(iter(control.active.items()))
    yield control, identifier, process
    control.pause()
    for active in list(control.active.values()):
        active._finished(1)
    control.deleteLater()


def test_manual_retry_waits_for_previous_download_to_exit(store, queue):
    control, identifier, process = queue
    process.event.emit({"type": "error", "message": "Transfer interrupted"})
    store.retry(identifier)
    control.pump()
    assert control.active[identifier] is process
    assert store.get(identifier)["attempts"] == 1
    process._finished(1)
    assert control.active[identifier] is not process
    assert store.get(identifier)["attempts"] == 2


def test_hold_and_resume_preserve_retry_deadline(store, queue):
    control, identifier, process = queue
    process.event.emit({"type": "error", "message": "HTTP Error 429"})
    process._finished(1)
    deadline = store.get(identifier)["retry_at"]
    due = datetime.fromisoformat(deadline)
    control.pause_jobs([identifier])
    control.resume_jobs([identifier])
    control.tick(due - timedelta(seconds=1))
    job = store.get(identifier)
    assert job["status"] == job["download_status"] == "retry_wait"
    assert job["retry_at"] == deadline and not control.active
    control.tick(due)
    assert identifier in control.active and store.get(identifier)["attempts"] == 2


@pytest.mark.parametrize("action, expected", [("cancel", "cancelled"), ("hold", "paused"), ("exit", "queued")])
@pytest.mark.parametrize("reported", [True, False])
def test_shutdown_preserves_job_intent(store, queue, action, expected, reported):
    control, identifier, process = queue
    if action == "cancel":
        control.cancel([identifier])
    elif action == "hold":
        control.pause_jobs([identifier])
    control.shutdown()
    if reported:
        process.event.emit({"type": "cancelled"})
    process._finished(2)
    job = store.get(identifier)
    assert job["status"] == job["download_status"] == expected
    assert not job["error"]


@pytest.mark.parametrize("stage", ["download", "caption", "translation"])
def test_recovery_does_not_restart_cancelled_or_removed_work(store, tmp_path, stage):
    store.enqueue([{"url": f"https://example.org/{i}", "title": str(i)} for i in range(3)],
                  DownloadSettings(), str(tmp_path))
    cancelled, held, removed = [job["id"] for job in store.jobs()]
    field = store.stage_status_field(stage)
    store.update(cancelled, stage=stage, status="cancelling", **{field: "cancelling"})
    store.update(held, stage=stage, status="cancelling", held=1, **{field: "cancelling"})
    # Removal persists before the worker receives its cancel signal.
    store.update(removed, stage=stage, status="preparing", removed=1, **{field: "preparing"})
    assert store.recover() == 3
    for key, expected in ((cancelled, "cancelled"), (held, "paused"), (removed, "cancelled")):
        job = store.get(key)
        assert job["status"] == job[field] == expected
        assert not job["error"]
    assert store.recover() == 0
    assert store.next_queued() is None and not store.pending_captions()


def test_late_cancel_does_not_cancel_next_caption_request(monkeypatch):
    idle = threading.Event()
    observed = []

    def controls():
        yield json.dumps({"action": "caption_service", "job": {"id": "first"}, "cues": []})
        if idle.wait(5):
            # The GUI sent cancel just before receiving the first idle event.
            yield "cancel"
            yield json.dumps({"action": "caption_service", "job": {"id": "second"}, "cues": []})

    def on_output(line, **kwargs):
        if json.loads(line)["type"] == "caption_idle":
            idle.set()

    def reexport(job, cues, cancel, emit):
        observed.append((job["id"], cancel.is_set()))

    monkeypatch.setattr(worker, "sys", SimpleNamespace(stdin=None, stdout=None, stderr=None))
    monkeypatch.setattr(worker, "WindowsJob", lambda: SimpleNamespace(assign_current=lambda: None))
    monkeypatch.setattr(worker, "control_lines", controls)
    monkeypatch.setattr(worker, "print", on_output, raising=False)
    monkeypatch.setattr(worker.components, "managed", lambda: False)
    monkeypatch.setattr(captions, "reexport", reexport)
    assert worker.main() == 0
    assert observed == [("first", False), ("second", False)]
