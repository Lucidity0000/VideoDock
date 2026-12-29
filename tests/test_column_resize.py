from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QHeaderView, QTableWidgetItem

from videodock import presets
from videodock.layouts import TableLayout
from videodock.models import DownloadSettings
from videodock.ui import MainWindow
from videodock.widgets import EmptyStateTable


def make_table(app, store, *, key="resize_probe", stretch=(1,), width=860):
    view = EmptyStateTable(3, 4)
    view.setHorizontalHeaderLabels(["#", "Title", "Collection", "Status"])
    view.setSelectionBehavior(view.SelectionBehavior.SelectRows)
    view.setEditTriggers(view.EditTrigger.NoEditTriggers)
    for row in range(3):
        for column, value in enumerate((str(row), f"Video {row}", "Source playlist", "Queued")):
            cell = QTableWidgetItem(value)
            cell.setData(Qt.ItemDataRole.UserRole, f"id-{row}")
            view.setItem(row, column, cell)
    for column in stretch:
        view.horizontalHeader().setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch)
    presentation = TableLayout(view, store, key)
    view.resize(width, 240)
    view.show()
    app.processEvents()
    return view, presentation


def edge(view, column):
    header = view.horizontalHeader()
    return QPoint(header.sectionViewportPosition(column) + header.sectionSize(column) - 1, header.height() // 2)


def drag(app, view, column, delta):
    viewport = view.horizontalHeader().viewport()
    start = edge(view, column)
    QTest.mousePress(viewport, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start)
    QTest.mouseMove(viewport, start + QPoint(delta, 0), 5)
    QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start + QPoint(delta, 0))
    app.processEvents()


def test_real_divider_drag_redistributes_space_and_survives_restart(app, store):
    view, layout = make_table(app, store, stretch=(1, 2))
    header = view.horizontalHeader()
    initial = [header.sectionSize(c) for c in range(4)]
    start = edge(view, 1)
    QTest.mousePress(header.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start)
    assert [header.sectionSize(c) for c in range(4)] == initial
    QTest.mouseMove(header.viewport(), start + QPoint(-75, 0), 5)
    QTest.mouseRelease(header.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start + QPoint(-75, 0))
    app.processEvents()
    assert header.sectionSize(1) == initial[1] - 75
    assert header.sectionSize(2) == initial[2] + 75
    assert all(header.sectionSize(c) == initial[c] for c in (0, 3))
    resized = [header.sectionSize(c) for c in range(4)]
    view.resize(1000, 280)
    app.processEvents()
    assert sum(header.sectionSize(c) for c in range(4)) == view.viewport().width()
    assert header.sectionSize(1) > resized[1]
    assert store.preference("table_layout_resize_probe")["widths"] == resized
    view.close()
    restored, _ = make_table(app, store, stretch=(1, 2), width=860)
    assert [restored.columnWidth(c) for c in range(4)] == resized
    restored.close()


def test_divider_drag_after_reordering_and_hiding_stays_bounded(app, store):
    view, layout = make_table(app, store)
    header = view.horizontalHeader()
    layout.begin_resize()
    for column in range(4):
        view.setColumnWidth(column, 280)
    header.moveSection(header.visualIndex(3), 0)
    layout.collapse(2)
    view.resize(550, 230)
    app.processEvents()
    view.horizontalScrollBar().setValue(view.horizontalScrollBar().maximum())
    app.processEvents()
    before = {c: header.sectionSize(c) for c in (0, 1, 3)}
    drag(app, view, 0, -55)
    assert header.sectionSize(0) == before[0] - 55
    assert header.sectionSize(1) == before[1] + 55 and header.sectionSize(3) == before[3]
    assert header.length() == view.viewport().width()
    assert view.horizontalScrollBar().maximum() == 0
    assert view.isColumnHidden(2)
    view.close()


def test_drag_has_a_readable_minimum_and_does_not_collapse_columns(app, store):
    view, layout = make_table(app, store)
    drag(app, view, 1, -2000)
    assert view.columnWidth(1) == layout.minimum_width
    assert not view.isColumnHidden(1)
    for c in (0, 2, 3):
        layout.collapse(c)
    drag(app, view, 1, -200)
    assert view.columnWidth(1) >= 40 and not view.isColumnHidden(1)
    view.close()


def test_double_click_fits_and_collapse_is_explicit(app, store):
    view, layout = make_table(app, store)
    drag(app, view, 1, -90)
    large = view.columnWidth(1)
    QTest.mouseDClick(view.horizontalHeader().viewport(), Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier, edge(view, 1))
    app.processEvents()
    assert not view.isColumnHidden(1) and 40 <= view.columnWidth(1) < large
    fitted = view.columnWidth(1)
    layout.collapse(1)
    layout.set_visible(1, True)
    assert view.columnWidth(1) == fitted
    view.close()


def test_resizing_preserves_sort_order_selection_and_header_order(app, store):
    view, _ = make_table(app, store)
    view.setSortingEnabled(True)
    view.sortItems(1, Qt.SortOrder.DescendingOrder)
    view.selectRow(1)
    header = view.horizontalHeader()
    before = [view.item(r, 0).data(Qt.ItemDataRole.UserRole) for r in range(3)]
    selected = view.item(view.selectionModel().selectedRows()[0].row(), 0).data(Qt.ItemDataRole.UserRole)
    sorts, moves = [], []
    header.sortIndicatorChanged.connect(lambda *_: sorts.append(True))
    header.sectionMoved.connect(lambda *_: moves.append(True))
    drag(app, view, 1, -90)
    assert [view.item(r, 0).data(Qt.ItemDataRole.UserRole) for r in range(3)] == before
    assert view.item(view.selectionModel().selectedRows()[0].row(), 0).data(Qt.ItemDataRole.UserRole) == selected
    assert not sorts and not moves
    view.close()


def test_resize_writes_are_batched_and_mouse_release_flushes(app, store, monkeypatch):
    view, layout = make_table(app, store)
    writes = []
    original = store.set_preference
    monkeypatch.setattr(store, "set_preference", lambda key, value: (writes.append(key), original(key, value)))
    start = edge(view, 1)
    viewport = view.horizontalHeader().viewport()
    QTest.mousePress(viewport, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start)
    for delta in range(1, 31):
        QTest.mouseMove(viewport, start - QPoint(delta, 0))
    assert not writes
    QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start - QPoint(30, 0))
    assert writes == ["table_layout_resize_probe"]
    assert not layout.save_timer.isActive()
    view.close()


def test_last_visible_divider_is_fixed_and_legacy_overflow_fits_the_viewport(app, store):
    store.set_preference("table_layout_resize_probe", {"widths": [600, 1100, 900, 500]})
    view, layout = make_table(app, store, width=650)
    header = view.horizontalHeader()
    for width in (650, 1100, 500, 860):
        view.resize(width, 240)
        app.processEvents()
        assert header.length() == view.viewport().width()
        assert view.horizontalScrollBar().maximum() == 0
        assert all(view.columnWidth(c) >= 40 for c in range(4))
        before = [view.columnWidth(c) for c in range(4)]
        drag(app, view, 3, 250)
        assert [view.columnWidth(c) for c in range(4)] == before
    header.moveSection(header.visualIndex(3), 0)
    layout.collapse(2)
    app.processEvents()
    assert layout.visible_columns() == [3, 0, 1]
    before = [view.columnWidth(c) for c in range(4)]
    drag(app, view, 1, -80)
    assert [view.columnWidth(c) for c in range(4)] == before
    layout.fit_columns()
    assert header.length() == view.viewport().width()
    layout.restore_columns()
    assert header.length() == view.viewport().width()
    view.close()


def test_reset_restores_responsive_defaults_and_backup_carries_manual_widths(app, store):
    view, layout = make_table(app, store)
    drag(app, view, 1, -90)
    backup = presets.snapshot(store)
    # The probe is not an application table. Exercise the same public backup key.
    backup["preferences"]["table_layout_preview"] = store.preference("table_layout_resize_probe")
    assert presets.validate_backup(backup)["preferences"]["table_layout_preview"]["manual"]
    layout.reset()
    app.processEvents()
    assert view.horizontalHeader().sectionResizeMode(1) == QHeaderView.ResizeMode.Stretch
    initial = view.columnWidth(1)
    view.resize(1050, 240)
    app.processEvents()
    assert view.columnWidth(1) > initial
    assert store.preference("table_layout_resize_probe")["manual"] == []
    view.close()


def test_queue_pause_resume_selected_are_in_primary_row_and_act_on_selection(app, store, tmp_path):
    store.enqueue([{"title": "One", "url": "https://youtu.be/one"},
                   {"title": "Two", "url": "https://youtu.be/two"}], DownloadSettings(), str(tmp_path))
    window = MainWindow(store)
    page = window.queue_page
    window.tabs.setCurrentWidget(page)
    controls = [page.primary_actions.itemAt(i).widget() for i in range(page.primary_actions.count()) if page.primary_actions.itemAt(i).widget()]
    assert controls == [page.start, page.pause, page.pause_selected, page.resume_selected, page.cancel, page.retry, page.remove]
    assert "Pause selected jobs" not in page.action_buttons and "Resume selected jobs" not in page.action_buttons
    assert not page.pause_selected.isEnabled() and not page.resume_selected.isEnabled()
    page.queues["download"].selectRow(1)
    selected = window.selected_job_ids()[0]
    other = next(job["id"] for job in store.jobs() if job["id"] != selected)
    assert page.pause_selected.isEnabled()
    page.pause_selected.click()
    assert store.get(selected)["held"] and store.get(other)["status"] == "queued"
    assert page.resume_selected.isEnabled() and not page.pause_selected.isEnabled()
    page.resume_selected.click()
    assert store.get(selected)["status"] == "queued" and not store.get(selected)["held"]
    assert not window.controller.running
    window.close()


def test_queue_column_widths_survive_worker_refresh_and_window_restart(app, store, tmp_path):
    store.set_preference("show_system_resources", False)
    store.set_preference("show_application_resources", False)
    store.enqueue([{"title": "One", "url": "https://youtu.be/one"}], DownloadSettings(), str(tmp_path))
    window = MainWindow(store)
    window.tabs.setCurrentWidget(window.queue_page)
    window.show()
    app.processEvents()
    table = window.queue_page.queues["download"]
    drag(app, table, 1, -80)
    width = table.columnWidth(1)
    identifier = store.jobs()[0]["id"]
    table.selectRow(0)
    store.update(identifier, progress=45)
    window.refresh_jobs()
    assert table.columnWidth(1) == width
    assert window.selected_job_ids() == [identifier] and table.cellWidget(0, 4).value() == 45
    window.close()
    second = MainWindow(store)
    second.tabs.setCurrentWidget(second.queue_page)
    second.show()
    app.processEvents()
    assert second.queue_page.queues["download"].columnWidth(1) == width
    second.close()
