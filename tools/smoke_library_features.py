"""Isolated local-source review, subtitle render and optional cached-model placement checks."""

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
    parser.add_argument("--output", type=Path, default=ROOT / ".test-artifacts/features-070/smoke")
    parser.add_argument("--memory-check", action="store_true", help="Use existing verified test packages; never download models")
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    os.environ["VIDEODOCK_DATA_DIR"] = str(output / "appdata")
    from PySide6.QtWidgets import QApplication

    from videodock.caption_models import model_spec, verify_model
    from videodock.dependencies import find_binary, subprocess_flags
    from videodock.inference_client import InferenceClient
    from videodock.media import process_media
    from videodock.models import DownloadSettings
    from videodock.resources import cpu_times, gpu_snapshot, system_memory
    from videodock.saved_lists_ui import PlaylistUpdateDialog
    from videodock.store import Store
    from videodock.ui import MainWindow

    app = QApplication([])
    app.setStyle("Fusion")
    fixtures = output / "fixtures"
    fixtures.mkdir()
    ffmpeg = find_binary("ffmpeg")
    result = subprocess.run([ffmpeg, "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=navy:s=640x360:r=15",
                             "-t", "2", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(fixtures / "one.mp4")],
                            capture_output=True, timeout=30, **subprocess_flags())
    assert result.returncode == 0, result.stderr
    for name in ("two.mp4", "three.mp4"):
        shutil.copyfile(fixtures / "one.mp4", fixtures / name)

    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(fixtures), **kwargs)

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    store = Store(output / "appdata/smoke.sqlite3")
    identifier = store.create_saved_list("Review fixture", source_urls=[base + "/one.mp4", base + "/two.mp4"])
    reports = {}

    def wait_for_fetch(dialog):
        deadline = time.monotonic() + 60
        while dialog.worker and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(.02)
        assert not dialog.worker and dialog.complete, dialog.message.text()

    window = MainWindow(store)
    window.resize(1100, 680)
    window.show()
    try:
        first = PlaylistUpdateDialog(store, identifier, window)
        first.start_fetch()
        wait_for_fetch(first)
        assert len(first.items) == 2, first.items
        first.apply_changes()
        assert len(store.saved_list(identifier)["items"]) == 2
        first.deleteLater()
        store.add_saved_items(identifier, [{"url": "https://example.invalid/local-entry", "title": "Local addition"}])
        dialog = PlaylistUpdateDialog(store, identifier, window)
        dialog.urls.setPlainText(base + "/two.mp4\n" + base + "/three.mp4")
        dialog.baseline = "source"
        dialog.comparison_buttons["source"].setChecked(True)
        dialog.start_fetch()
        wait_for_fetch(dialog)
        assert dialog.entries.rowCount() == 2, dialog.summary.text()
        reports["comparison"] = dialog.summary.text()
        dialog.show()
        app.processEvents()
        dialog.grab().save(str(output / "source-review.png"))
        dialog.check_changes("removals", True)
        dialog.apply_changes()
        saved = store.saved_list(identifier)
        assert len(saved["items"]) == 3 and any(entry["title"] == "Local addition" for entry in saved["items"])
        assert len(store.saved_source(identifier)["items"]) == 2
        dialog.deleteLater()
        window.refresh_saved_lists(identifier)
        window.tabs.setCurrentWidget(window.library)
        window.library.filters.search.setText("local addition")
        assert window.library.entries.rowCount() == 1
        app.processEvents()
        window.grab().save(str(output / "library-search.png"))
        reports["playlist"] = "Real worker fetch, two-source comparison, selected removal, preserved local addition and persisted baseline passed"
        caption = fixtures / "sample.srt"
        caption.write_text("1\n00:00:00,200 --> 00:00:01,500\nEnglish caption\n繁體中文字幕\n", encoding="utf-8")
        for name, extra in (("plain", dict(burn_outline=0, burn_shadow=0)),
                            ("effects", dict(burn_outline=3, burn_outline_color="#FFFF00", burn_shadow=5,
                                             burn_shadow_color="#FF0000", burn_box=True, burn_box_color="#008040", burn_box_opacity=80))):
            work = output / name
            work.mkdir()
            settings = DownloadSettings(caption_mode="burn", burn_size=36, **extra)
            rendered = process_media(fixtures / "one.mp4", work, settings, caption, threading.Event(), lambda _: None)
            result = subprocess.run([ffmpeg, "-y", "-v", "error", "-ss", "0.6", "-i", str(rendered), "-frames:v", "1", str(work / "frame.png")],
                                    capture_output=True, timeout=30, **subprocess_flags())
            assert result.returncode == 0, result.stderr
        reports["subtitles"] = "Real FFmpeg burns from SRT with outline, shadow and independent translucent background; frames retained"
        reports["resources"] = {"cpu": cpu_times(), "ram": system_memory(), "gpus": gpu_snapshot()}
        if args.memory_check:
            root = ROOT / ".test-artifacts/model-resources/source/models"
            results = []
            for options in ({"gpu_layers": 2}, {"vram_budget_mb": 1024}):
                spec = model_spec("index-translate-2b-q4-k-m")
                cancel = threading.Event()
                path = verify_model(root, spec, cancel)
                events = []
                client = InferenceClient(spec, path, DownloadSettings(caption_device="cuda", cpu_fallback=False, **options), cancel, events.append)
                try:
                    assert client.runtime["memory_controls"]
                    if "gpu_layers" in options:
                        assert client.runtime["gpu_layers"] == 2
                    else:
                        assert client.runtime["gpu_layers"] > 0 and client.runtime["gpu_model_mb"] <= options["vram_budget_mb"], client.runtime
                    translated = client.call({"action": "translate", "text": "Good morning.", "source": "en", "target": "ja"})
                    assert translated
                    results.append({"options": options, "runtime": client.runtime, "output": translated})
                finally:
                    client.close()
            reports["memory"] = results
            spec = model_spec("qwen3-forcedaligner-0.6b-full")
            cancel = threading.Event()
            path = verify_model(root, spec, cancel)
            settings = DownloadSettings(caption_device="cuda", cpu_fallback=False, vram_budget_mb=1024, ram_budget_mb=4096)
            client = InferenceClient(spec, path, settings, cancel, lambda _: None)
            try:
                assert client.runtime["memory_controls"] and client.runtime["cpu_offload"], client.runtime
                assert 0 < client.runtime["gpu_tensor_bytes"] <= 1024 * 1024**2, client.runtime
                words = client.call({"action": "align", "audio": str(ROOT / ".test-artifacts/gpu/jfk.wav"), "language": "en",
                                     "text": "And so my fellow Americans ask not what your country can do for you ask what you can do for your country."})
                assert words
                results.append({"model": spec["id"], "runtime": client.runtime, "aligned_words": len(words)})
            finally:
                client.close()
        (output / "report.json").write_text(json.dumps(reports, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(reports, ensure_ascii=True, indent=2), flush=True)
    finally:
        server.shutdown()
        server.server_close()
        window.close()
        store.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
