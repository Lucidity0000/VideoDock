import pytest
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QSystemTrayIcon

from videodock.controller import WorkerProcess
from videodock.desktop import DesktopIntegration
from videodock.ui import MainWindow


@pytest.fixture
def countdown(app, store, monkeypatch):
    requested = []
    monkeypatch.setattr(DesktopIntegration, "perform", lambda self, action: requested.append(action))
    monkeypatch.setattr(DesktopIntegration, "show", lambda self: None)
    monkeypatch.setattr(QSystemTrayIcon, "isSystemTrayAvailable", lambda: False)
    monkeypatch.setattr(WorkerProcess, "start", lambda self: None)
    window = MainWindow(store)
    window.controller.timer.stop()
    desktop = window.desktop
    desktop.arm("sleep")
    desktop.queue_completed()
    yield desktop, desktop.countdown.findChild(QTimer), requested
    if window.controller.component_worker:
        window.controller.component_worker._finished(2)
    window.close()
    window.deleteLater()


def test_component_change_disarms_countdown(countdown):
    desktop, timer, requested = countdown
    desktop.window.controller.change_component("verify", "cpu")
    assert not desktop.ready()
    assert desktop.countdown is None and desktop.power_action == "none"
    assert not timer.isActive() and not requested


def test_final_tick_rechecks_for_maintenance_before_power_action(countdown):
    desktop, timer, requested = countdown
    for _ in range(59):
        timer.timeout.emit()
    assert timer.isActive()
    desktop.window.controller.maintenance = True
    timer.timeout.emit()
    assert not requested
    assert not timer.isActive() and desktop.power_action == "none"
