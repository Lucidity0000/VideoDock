"""Exercise both comparison buttons with real source fetches and checked preview input."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True, help="A new isolated output folder")
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    os.environ["VIDEODOCK_DATA_DIR"] = str(output / "appdata")
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QFontDatabase
    from PySide6.QtWidgets import QApplication

    from videodock.dependencies import find_binary, subprocess_flags
    from videodock.models import canonical_url
    from videodock.saved_lists_ui import PlaylistUpdateDialog
    from videodock.store import Store
    from videodock.ui import MainWindow

    fixtures = output / "fixtures"
    fixtures.mkdir()
    result = subprocess.run([find_binary("ffmpeg"), "-y", "-v", "error", "-f", "lavfi", "-i",
                             "color=c=navy:s=320x180:r=15", "-t", "1", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                             str(fixtures / "one.mp4")], capture_output=True, timeout=30, **subprocess_flags())
    assert result.returncode == 0, result.stderr
    for name in ("two.mp4", "three.mp4", "four.mp4"):
        shutil.copyfile(fixtures / "one.mp4", fixtures / name)
    requests = []

    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(fixtures), **kwargs)

        def do_GET(self):
            requests.append(self.path)
            super().do_GET()

        def do_HEAD(self):
            requests.append(self.path)
            super().do_HEAD()

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    app = QApplication([])
    app.setStyle("Fusion")
    for name in ("segoeui.ttf", "msjh.ttc", "arial.ttf"):
        font = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / name
        if font.is_file():
            QFontDatabase.addApplicationFont(str(font))
    store = Store(output / "appdata/comparisons.sqlite3")
    window = MainWindow(store)
    window.resize(1100, 680)
    window.show()

    def wait(dialog):
        deadline = time.monotonic() + 60
        while dialog.worker and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(.02)
        assert dialog.worker is None and dialog.complete, dialog.message.text()

    results = []
    try:
        initial = store.create_saved_list("Initial source", source_urls=[base + "/one.mp4", base + "/two.mp4"])
        first = PlaylistUpdateDialog(store, initial, window)
        first.comparison_buttons["current"].click()
        wait(first)
        first.apply_changes()
        source_items = store.saved_source(initial)["items"]
        first.deleteLater()
        preview = [{"url": base + "/" + name, "title": name, "playlist": "", "index": index, "duration": 1}
                   for index, name in enumerate(("two.mp4", "three.mp4", "four.mp4", "one.mp4"), 1)]
        window.reset_preview()
        for item in preview:
            window._preview_event({"type": "item", "item": item})
        window.preview.item(3, 0).setCheckState(Qt.CheckState.Unchecked)
        window.preview.selectRow(3)
        incoming_urls = [item["url"] for item in window.checked_preview_items()]
        assert incoming_urls == [base + "/" + name for name in ("two.mp4", "three.mp4", "four.mp4")]
        for origin in ("links", "preview"):
            for baseline in ("current", "source"):
                identifier = store.create_saved_list(f"{origin}-{baseline}", source_urls=store.saved_list(initial)["source_urls"], items=source_items)
                store.apply_list_update(identifier, store.saved_list(initial)["source_urls"], source_items, [], [],
                                        expected_updated=store.saved_list(identifier)["updated"])
                saved = store.saved_list(identifier)
                store.set_saved_note(identifier, saved["items"][0]["id"], "Retain local notes")
                store.remove_saved_items(identifier, [saved["items"][1]["id"]])
                store.add_saved_items(identifier, [{"url": "https://example.invalid/local", "title": "Local addition"}, preview[1]])
                old_source = store.saved_source(identifier)
                dialog = PlaylistUpdateDialog(store, identifier, window, preview_items=window.checked_preview_items())
                request_count = len(requests)
                if origin == "preview":
                    dialog.use_preview_button.click()
                    dialog.comparison_buttons[baseline].click()
                    assert dialog.worker is None and len(requests) == request_count
                else:
                    dialog.urls.setPlainText("\n".join(incoming_urls))
                    dialog.comparison_buttons[baseline].click()
                    wait(dialog)
                    assert len(requests) > request_count
                dialog.show()
                app.processEvents()
                for width, height in ((900, 680), (1100, 740)):
                    dialog.resize(width, height)
                    app.processEvents()
                    assert dialog.grab().save(str(output / f"{origin}-{baseline}-{width}x{height}.png"))
                summary = dialog.summary.text()
                dialog.check_changes("removals", True)
                dialog.source_order.setChecked(True)
                dialog.apply_changes()
                expected = incoming_urls if baseline == "current" else [base + "/three.mp4", base + "/four.mp4", "https://example.invalid/local"]
                saved = store.saved_list(identifier)
                assert [canonical_url(item["url"]) for item in saved["items"]] == [canonical_url(url) for url in expected]
                if origin == "preview":
                    assert store.saved_source(identifier) == old_source
                    assert len(requests) == request_count
                else:
                    assert saved["source_urls"] == incoming_urls
                    assert len(store.saved_source(identifier)["items"]) == 3
                results.append({"input": origin, "baseline": baseline, "comparison": summary,
                                "result": [item["url"] for item in saved["items"]],
                                "http_requests": len(requests) - request_count,
                                "previous_source_preserved": store.saved_source(identifier) == old_source})
                dialog.deleteLater()
        (output / "report.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
        print(json.dumps(results, ensure_ascii=True, indent=2), flush=True)
    finally:
        server.shutdown()
        server.server_close()
        window.close()
        store.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
