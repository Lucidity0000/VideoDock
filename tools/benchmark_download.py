"""Measure media-stage latency and request counts against an isolated local video."""

import argparse
import json
import os
import subprocess
import sys
import tempfile
import threading
from collections import Counter
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from statistics import median
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]


def benchmark(folder, runs):
    from videodock import engine
    from videodock.dependencies import find_binary, subprocess_flags
    from videodock.models import DownloadSettings

    source = folder / "source"
    source.mkdir()
    (source / "index.html").write_text(
        '<title>Local benchmark</title><video src="sample.mp4"></video>', encoding="utf-8",
    )
    subprocess.run(
        [find_binary("ffmpeg"), "-v", "error", "-nostdin", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=15",
         "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-t", "2", "-c:v", "libx264", "-c:a", "aac",
         str(source / "sample.mp4")], check=True, timeout=30, **subprocess_flags(),
    )
    requests = Counter()

    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(source), **kwargs)

        def log_message(self, *_):
            pass

        def do_GET(self):
            requests[self.path] += 1
            super().do_GET()

    results = []
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        server_thread = threading.Thread(target=server.serve_forever, daemon=True)
        server_thread.start()
        try:
            for i in range(runs):
                events = []
                requests.clear()
                job = dict(id=f"sample-{i}", title="Sample", url=f"http://127.0.0.1:{server.server_port}/index.html",
                           destination=str(folder / f"download-{i}"), playlist_index=0, split_stages=True,
                           settings=DownloadSettings().to_dict())
                started = perf_counter()
                engine.download(job, threading.Event(), events.append)
                elapsed = perf_counter() - started
                assert events[-1]["type"] == "completed" and Path(events[-1]["output"]).is_file()
                results.append(dict(seconds=round(elapsed, 3), page_requests=requests["/index.html"],
                                    media_requests=requests["/sample.mp4"]))
        finally:
            server.shutdown()
            server_thread.join(timeout=2)
    return {"runs": results, "median_seconds": median(run["seconds"] for run in results)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT)
    parser.add_argument("--runs", type=int, default=3)
    args = parser.parse_args()
    if args.runs < 1 or not (args.source / "videodock" / "engine.py").is_file():
        parser.error("Choose a local Zido source tree and a positive run count.")
    sys.path.insert(0, str(args.source.resolve()))
    os.environ["VIDEODOCK_RESOURCE_DIR"] = str(ROOT)
    with tempfile.TemporaryDirectory() as folder:
        # --source can point at a release from before the rename.
        os.environ["ZIDO_DATA_DIR"] = os.environ["VIDEODOCK_DATA_DIR"] = str(Path(folder) / "data")
        print(json.dumps(benchmark(Path(folder), args.runs), indent=2))


if __name__ == "__main__":
    main()
