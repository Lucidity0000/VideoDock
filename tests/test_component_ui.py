from __future__ import annotations

from PySide6.QtCore import QObject, Signal

from videodock import caption_ui, components, controller, model_ui
from videodock.component_ui import ComponentDialog
from videodock.controller import QueueController
from videodock.models import DownloadSettings
from videodock.ui import MainWindow


def managed(monkeypatch):
    engines = set()
    monkeypatch.setattr(components, "managed", lambda: True)
    monkeypatch.setattr(components, "installed", lambda *args: frozenset(engines))
    monkeypatch.setattr(components, "read_active", lambda: {"engines": list(engines), "packages": {}})
    return engines


def test_core_allows_setup_and_keeps_existing_weights_accessible(app, store, monkeypatch):
    engines = managed(monkeypatch)
    for module in (caption_ui, model_ui):
        monkeypatch.setattr(module, "is_ready", lambda root, spec: spec["id"] == "base")
    window = MainWindow(store)
    received = []
    window.controller.component_requested.disconnect(window.setup_engine)
    window.controller.component_requested.connect(lambda key, engine: received.append((key, engine)))
    try:
        library = window.model_library
        button = library.controls["base"][2]
        assert button.isEnabled() and button.text() == "Set up…"
        assert library.controls["base"][7].isEnabled()
        assert not library.controls["base"][5].isEnabled()
        button.click()
        assert received == [("base", "cpu")] and not window.controller.model_workers
        panel = window.settings_panel
        assert panel.download_button.text() == "Set up…" and panel.download_button.isEnabled()
        engines.add("cpu")
        window.controller.models_changed.emit()
        assert library.controls["base"][5].isEnabled()
        assert not library.controls["qwen3-asr-1.7b-full"][5].isEnabled()
        assert panel.download_button.text() == "Download selected model"
        window.controller.start_model_download("base", DownloadSettings(caption_device="cuda", cpu_fallback=False))
        assert received[-1] == ("base", "nvidia")
    finally:
        window.close()


def test_component_dialog_size_choices_setup_and_cancel(app, store, monkeypatch):
    managed(monkeypatch)
    control = QueueController(store)
    control.timer.stop()
    dialog = ComponentDialog(control, model_id="small", requested="cpu")
    commands = []
    monkeypatch.setattr(control, "change_component", lambda op, key: commands.append((op, key)))
    dialog.show()
    app.processEvents()
    try:
        assert dialog.scroll.horizontalScrollBar().maximum() == 0
        assert list(dialog.rows) == ["cpu"] and dialog.include_model.isChecked()
        row = dialog.rows["cpu"]
        original = dialog.summary.text()
        dialog.include_model.setChecked(False)
        assert dialog.summary.text() != original and "MiB" in dialog.summary.text()
        row.device.setCurrentIndex(1)
        assert "NVIDIA" in row.device.currentText()
        assert dialog.summary.text() != original
        row.action.click()
        assert commands == [("install", "nvidia")] and dialog.running
        control.component_event.emit({"type": "component_progress", "package": "speech", "bytes": 1, "total": 4})
        assert dialog.progress.value() == 25
        dialog.reject()
        assert dialog.isVisible()
        control.component_event.emit({"type": "cancelled"})
        control.component_finished.emit(False)
        assert not dialog.running and row.action.isEnabled() and "resume" in dialog.status.text()
    finally:
        dialog.close()
        dialog.deleteLater()
        control.deleteLater()


def test_setup_can_start_requested_weights_only_after_success(app, store, monkeypatch):
    engines = managed(monkeypatch)
    control = QueueController(store)
    control.timer.stop()
    downloads = []
    monkeypatch.setattr(control, "change_component", lambda *_: None)
    monkeypatch.setattr(control, "start_model_download", downloads.append)
    dialog = ComponentDialog(control, model_id="base", requested="nvidia")
    assert dialog.rows["cpu"].device.count() == 1
    assert dialog.rows["cpu"].device.currentData() == "nvidia"
    dialog.rows["cpu"].action.click()
    assert not downloads
    control.component_finished.emit(False)
    assert not downloads
    dialog.rows["cpu"].action.click()
    engines.add("nvidia")
    control.component_finished.emit(True)
    assert downloads == ["base"]
    dialog.deleteLater()
    control.deleteLater()


def test_waiting_queue_resumes_only_on_matching_install(app, store, tmp_path, monkeypatch):
    engines = managed(monkeypatch)
    settings = DownloadSettings(caption_source="local", caption_mode="sidecar",
                                caption_model="base", caption_device="cuda", cpu_fallback=False)
    source = tmp_path / "media.wav"
    source.write_bytes(b"test")
    store.queue_captions([str(source)], settings, str(tmp_path))
    control = QueueController(store)
    control.timer.stop()
    started = []
    monkeypatch.setattr(controller.WorkerProcess, "start", lambda worker: started.append(worker.request))
    monkeypatch.setattr(controller, "is_ready", lambda *_: True)
    control.start("caption")
    job, = store.jobs()
    assert job["status"] == "waiting_model" and "NVIDIA" in job["error"] and not started
    engines.add("cpu")
    control.pump()
    assert not started
    control.change_component("install", "nvidia")
    assert started == [{"action": "component_change", "operation": "install", "key": "nvidia"}]
    engines.add("nvidia")
    control.component_worker.event.emit({"type": "component_done", "action": "install", "key": "nvidia"})
    control.component_worker.ended.emit(0)
    assert len(started) == 2 and started[1]["job"]["id"] == job["id"]
    assert control.caption_id == job["id"] and control.component_worker is None
    control._release_idle_caption_worker()
    assert not control._caption_closing
    control.deleteLater()


def test_idle_service_releases_before_components_change_and_cannot_restart_during_shutdown(app, store, monkeypatch):
    managed(monkeypatch)
    started = []
    control = QueueController(store)
    control.timer.stop()

    class Idle(QObject):
        ended = Signal(int)

        def __init__(self):
            super().__init__()
            self.process = self
            self.closed = False

        def closeWriteChannel(self):
            self.closed = True

    idle = Idle()
    control.caption_worker = idle
    idle.ended.connect(control._caption_ended)
    monkeypatch.setattr(controller.WorkerProcess, "start", lambda worker: started.append(worker.request))
    control.change_component("verify", "cpu")
    assert idle.closed and control.busy and not started and control._caption_closing
    control.shutdown()
    idle.ended.emit(0)
    assert not control.busy and not started
    assert control.component_result == {"type": "cancelled"}
    control.deleteLater()


def test_idle_timer_does_not_interrupt_active_job(app, store, monkeypatch):
    managed(monkeypatch)
    control = QueueController(store)
    control.timer.stop()
    worker = controller.WorkerProcess({}, control)
    control.caption_worker = worker
    control.caption_id = "busy"
    control._release_idle_caption_worker()
    assert not control._caption_closing
    control.caption_id = None
    control._release_idle_caption_worker()
    assert control._caption_closing and not control.caption_idle_timer.isActive()
    control._caption_ended(0)
    assert not control.busy and not control._caption_closing
    control.deleteLater()
