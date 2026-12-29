"""Measure the installed Windows app with fresh databases and isolated, optional CPU fixtures."""

# ruff: noqa: E402
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from statistics import median
from threading import Thread

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from videodock import __version__, components
from videodock.caption_models import is_ready, model_spec
from videodock.dependencies import subprocess_flags
from videodock.models import DownloadSettings
from videodock.process_resources import descendants, process_snapshot
from videodock.store import Store


def environment(profile):
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "VIDEODOCK_DATA_DIR": str(profile),
           "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"}
    env.pop("VIDEODOCK_RESOURCE_DIR", None)
    return env


def idle(app, folder, count):
    data = folder / "data"
    store = Store(data / "videodock.sqlite3")
    try:
        if count:
            items = [dict(title=f"Clip {i}", url=f"https://youtu.be/test{i}", duration=80) for i in range(count)]
            store.enqueue(items, DownloadSettings(), str(folder / "media"))
            assert len(store.jobs()) == count
    finally:
        store.close()
    output = folder / "idle.json"
    subprocess.run([app / "VideoDock.exe", "--idle-test", output], env=environment(data), cwd=folder,
                   timeout=40, check=True, **subprocess_flags())
    sample = json.loads(output.read_text(encoding="utf-8"))
    assert not sample["ai_imports"]
    return sample["ram"]


def peak(app, profile, *args):
    """Sample simultaneous working sets rather than adding unrelated historical peaks."""
    highest = 0
    with subprocess.Popen([app / "videodock-cli.exe", "--json", *args], env=environment(profile),
                          cwd=profile.parent, stdout=subprocess.DEVNULL, **subprocess_flags()) as process:
        deadline = time.monotonic() + 180
        while process.poll() is None:
            snapshot = process_snapshot()
            workers = descendants({pid: row["parent"] for pid, row in snapshot.items()}, process.pid)
            highest = max(highest, sum(snapshot.get(pid, {}).get("ram", 0) for pid in workers))
            if time.monotonic() > deadline:
                process.terminate()
                raise RuntimeError("Isolated CLI benchmark timed out.")
            time.sleep(0.05)
        if process.returncode:
            raise RuntimeError(f"Isolated CLI exited with {process.returncode}")
    return highest


def download(app, folder):
    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(source), **kwargs)

        def log_message(self, *_):
            pass

    source = folder / "fixture"
    source.mkdir()
    subprocess.run([app / "_internal/vendor/ffmpeg.exe", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                    "testsrc2=size=320x180:rate=15", "-f", "lavfi", "-i", "sine=frequency=440", "-t", "2",
                    "-c:v", "libx264", "-c:a", "aac", source / "clip.mp4"],
                   check=True, timeout=30, **subprocess_flags())
    (source / "index.html").write_text(
        '<html><head><title>Fixture</title></head><body><video src="clip.mp4"></video></body></html>',
        encoding="utf-8")
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            size = peak(app, folder / "data", "download", f"http://127.0.0.1:{server.server_port}/index.html",
                        "--destination", str(folder / "output"), "--format", "mp3")
            assert list((folder / "output").glob("*.mp3"))
            return size
        finally:
            server.shutdown()
            thread.join(timeout=2)


def caption(app, folder, engines):
    fixtures = ROOT / ".test-artifacts/local-captions"
    models = fixtures / "models"
    if not is_ready(models, model_spec("base")):
        raise ValueError("The isolated Base model fixture is required.")
    root = engines / "components" / components.storage().name
    if not components.installed(root).intersection(components.FAMILIES["cpu"]):
        raise ValueError("--engine-data needs a test profile with the speech engine installed.")
    data = folder / "data"
    library = data / "components" / root.name
    for name in components.package_names(["cpu"]):
        shutil.copytree(components.package_path(root, name), components.package_path(library, name))
    (library / "active.json").write_text(json.dumps(components.activation(["cpu"])), encoding="utf-8")
    source = folder / "speech.flac"
    shutil.copyfile(fixtures / "speech.flac", source)
    store = Store(data / "videodock.sqlite3")
    try:
        store.set_preference("model_folder", str(models))
        settings = DownloadSettings(caption_source="local", caption_mode="sidecar", caption_model="base",
                                    spoken_language="en", caption_device="cpu")
        store.queue_captions([str(source)], settings, str(folder / "subtitles"))
    finally:
        store.close()
    size = peak(app, data, "run", "--stage", "caption")
    assert list((folder / "subtitles").glob("*.srt"))
    return size


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app-dir", type=Path, default=ROOT / "dist" / f"VideoDock-{__version__}")
    parser.add_argument("--engine-data", type=Path, help="Test profile with verified speech packages for the CPU test")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--runs", type=int, default=3)
    args = parser.parse_args()
    if args.runs < 1 or sys.platform != "win32":
        parser.error("Use at least one run on Windows.")
    app = args.app_dir.resolve()
    if not (app / "VideoDock.exe").is_file():
        parser.error("Build the Windows application first.")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    tasks = {"empty": lambda root: idle(app, root, 0), "queued_500": lambda root: idle(app, root, 500),
             "cli_mp3": lambda root: download(app, root)}
    if args.engine_data:
        tasks["cli_base_cpu"] = lambda root: caption(app, root, args.engine_data.resolve())
    samples = {name: [] for name in tasks}
    for _ in range(args.runs):
        for name, task in tasks.items():
            with tempfile.TemporaryDirectory(dir=args.output.parent.resolve()) as scratch:
                value = task(Path(scratch))
                samples[name].append(value)
                print(f"{name}  {value / 2**20:.1f} MiB", flush=True)
    result = {"bytes": sum(f.stat().st_size for f in app.rglob("*") if f.is_file()),
              "working_sets": samples, "median_mib": {k: round(median(v) / 2**20, 1) for k, v in samples.items()}}
    args.output.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
