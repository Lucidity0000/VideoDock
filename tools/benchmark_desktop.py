"""Time repeatable desktop operations on synthetic data, without a network or user profile."""

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path
from statistics import median
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def run(root, count, preview_count, *, workspace=False):
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    # --source can point at a release from before the rename.
    os.environ["ZIDO_DATA_DIR"] = os.environ["VIDEODOCK_DATA_DIR"] = str(root)
    from PySide6.QtGui import QFontDatabase, QImageReader
    from PySide6.QtSvg import QSvgRenderer
    from PySide6.QtWidgets import QApplication, QProgressBar, QWidget

    from videodock.models import DownloadSettings
    from videodock.process_resources import process_snapshot
    from videodock.store import Store
    from videodock.ui import MainWindow

    app = QApplication([])
    app.setStyle("Fusion")
    # Use the same Qt image plugins in both revisions, including on a clean
    # Windows PATH where Qt6Svg might otherwise load only for the new desktop.
    if not QSvgRenderer(str(ROOT / "videodock/assets/mark.svg")).isValid() or b"svg" not in QImageReader.supportedImageFormats():
        raise RuntimeError("The desktop benchmark requires the Qt SVG plugin.")
    font = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts/segoeui.ttf"
    if font.is_file():
        QFontDatabase.addApplicationFont(str(font))
    store = Store(root / "benchmark.sqlite3")
    for key in ("show_system_resources", "show_application_resources"):
        store.set_preference(key, False)
    result = {"jobs": count, "preview": preview_count}

    def measure(name, callback, repeats=1):
        samples = []
        for _ in range(repeats):
            start = perf_counter()
            value = callback()
            app.processEvents()
            samples.append((perf_counter() - start) * 1000)
        result[name + "_ms"] = round(median(samples), 2)
        return value

    def memory(name):
        ram = process_snapshot().get(os.getpid(), {}).get("ram")
        if ram:
            result[name + "_working_set_mib"] = round(ram / 2**20, 1)

    def show():
        window = MainWindow(store)
        window.controller.timer.stop()
        window.resize(1280, 850)
        window.show()
        return window

    items = [dict(title=f"Lesson {i}", index=i + 1, duration=129, playlist="Videos",
                  url=f"https://youtu.be/lesson{i}") for i in range(max(count, preview_count))]
    window = measure("first_window", show)
    result["initial_widgets"] = len(window.findChildren(QWidget))
    memory("initial")
    try:
        measure("enqueue", lambda: store.enqueue(items[:count], DownloadSettings(), str(root)))
        with store.db:
            store.db.execute("UPDATE jobs SET status='completed',download_status='complete',output='test.mp4' "
                             "WHERE sequence % 2 = 0")
        identifier = store.db.execute("SELECT id FROM jobs WHERE sequence=1").fetchone()[0]
        store.update(identifier, status="downloading", download_status="downloading")
        measure("populate", window.refresh_jobs)
        memory("populated")
        result["progress_widgets"] = len(window.findChildren(QProgressBar))
        measure("refresh", window.refresh_jobs, 5)

        saved = store.create_saved_list("Test", items=items[:preview_count])
        window.refresh_saved_lists(saved)
        measure("load_list", window.load_saved_list)
        assert len(window.checked_preview_items()) == preview_count
        measure("uncheck_all", lambda: window.select_all(False))
        assert not window.checked_preview_items()
        window.select_all(True)
        measure("preview_filter", lambda: window.preview_search.setText("lesson 7"))
        window.reset_preview_filters()
        step = iter(range(1, 12))

        def progress():
            window.controller._event(identifier, dict(type="progress", progress=next(step), speed=1048576, eta=9))

        measure("progress_event", progress, 11)
        assert store.get(identifier)["progress"] == 11
        assert window.queue.cellWidget(0, 4).value() == 11
        memory("with_preview")
        if workspace:
            measure("open_queue", lambda: window.tabs.setCurrentWidget(window.queue_page))
            assert window.queue_page.queues["download"].rowCount() == (count + 1) // 2
            measure("open_history", lambda: window.tabs.setCurrentWidget(window.history_page))
            assert window.history.rowCount() == count // 2
            measure("open_library", lambda: window.tabs.setCurrentWidget(window.library))
            assert window.library.entries.rowCount() == count // 2 + preview_count
            memory("workspace")
        measure("close", window.close)
    finally:
        store.close()
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jobs", type=int, default=500)
    parser.add_argument("--preview", type=int, default=200)
    parser.add_argument("--workspace", action="store_true", help="Also visit Queue, History and Library")
    parser.add_argument("--source", type=Path, default=ROOT, help="Benchmark this local Zido source tree")
    args = parser.parse_args()
    if min(args.jobs, args.preview) < 1:
        parser.error("Both counts must be positive.")
    if not (args.source / "videodock" / "ui.py").is_file():
        parser.error("The source directory must contain videodock/ui.py.")
    sys.path.insert(0, str(args.source.resolve()))
    os.environ["VIDEODOCK_RESOURCE_DIR"] = str(ROOT)
    with tempfile.TemporaryDirectory() as folder:
        print(json.dumps(run(Path(folder), args.jobs, args.preview, workspace=args.workspace), indent=2))
