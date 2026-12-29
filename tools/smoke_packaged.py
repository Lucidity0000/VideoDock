"""Verify the actual windowed release and console worker against a local HTTP source."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import threading
import tomllib
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
DEFAULT_OUTPUT = ROOT / ".test-artifacts" / "releases" / VERSION / "packaged"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app-dir", type=Path, default=ROOT / "dist" / f"VideoDock-{VERSION}")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    environment = os.environ.copy()
    environment.pop("VIDEODOCK_RESOURCE_DIR", None)
    environment["QT_QPA_PLATFORM"] = "offscreen"
    environment["VIDEODOCK_DATA_DIR"] = str(output / "appdata")
    environment["PYTHONIOENCODING"] = "utf-8"
    gui = args.app_dir.resolve() / "VideoDock.exe"
    subprocess.run([str(gui), "--smoke-test", str(output)], env=environment, check=True, timeout=60)
    report = json.loads((output / "report.json").read_text(encoding="utf-8"))
    assert report["tabs"] == 7 and (output / "window.png").is_file()
    assert report["icons_ready"], "Missing desktop SVG icons or preview illustration"
    assert report["page_names"] == ["Downloads", "Queue", "Download settings", "Models", "Library", "History",
                                    "Settings and dependencies"]
    assert report["settings_tabs"] == ["Media", "Captions", "Translation", "Subtitle style"]
    assert report["queue_names"] == ["Downloading", "Captioning", "Translating"]
    assert report["open_destination"] == "Open" and len(report["history_sort_options"]) == 8
    assert report["history_columns"][3:6] == ["Download", "Captions", "Translation"]
    assert report["clear_history_actions"] == ["Clear selected history", "Clear cancelled history"]
    assert report["model_tabs"] == ["Speech models", "Translation models", "Alignment models"]
    assert report["saved_lists"]["remaining_entries"] == 1 and report["saved_lists"]["added_from_other_link"]
    assert report["auto_start"] == {"caption": True, "translation": True, "queues_paused": True}
    assert report["queue_controls"] == {"bulk_edit": True, "comparison": True, "job_pause_resume": True,
                                        "schedules": True, "timeline": True, "power_executed": False,
                                        "settings_in_queues": True, "apply_all_changed": True,
                                        "cancelled_schedules_hidden": True}
    assert len(report["resource_models"]) == 9
    assert set(report["speech_selector"]) == {"base", "small", "turbo", "large-v3", "distil-v3.5",
                                            "ark-asr-0.6b-full", "ark-asr-3b-full",
                                            "qwen3-asr-1.7b-full", "qwen3-asr-1.7b-q4-k-m"}
    assert not any("Missing" in value for value in report["dependencies"].values()), report
    environment["VIDEODOCK_RESOURCE_DIR"] = report["resources"]
    vendor = Path(report["resources"]) / "vendor"
    assert vendor.parent == gui.parent / "_internal"
    assert report["model_download_enabled"] and (output / "components.png").is_file()
    host = vendor.parent / "python.exe"
    assert report["worker"] == [str(host), "-I", "-B", "-X", "utf8", "-m", "videodock.worker"]
    assert not any((vendor / name).exists() for name in ("inference", "cuda12", "llama"))
    assert not (vendor.parent / "LIGHTWEIGHT.txt").exists()
    isolated = subprocess.run(
        [str(host), "-I", "-B", "-c", "import sys, ssl, importlib.util as u; "
         "assert ssl.create_default_context().check_hostname; "
         "assert sys.flags.isolated and 'site' not in sys.modules; "
         "assert all(u.find_spec(m) is None for m in ('torch', 'faster_whisper', 'numpy', 'pip')) and 'PySide6' not in sys.modules"],
        cwd=output, env=environment, capture_output=True, timeout=30,
    )
    assert isolated.returncode == 0, isolated.stderr
    cli = gui.with_name("videodock-cli.exe")
    if cli.is_file():
        result = subprocess.run([str(cli), "--json", "jobs"], env=environment, capture_output=True,
                                text=True, encoding="utf-8", timeout=30, check=True)
        assert json.loads(result.stdout), result.stdout
    media = output / "input.mp4"
    subprocess.run(
        [
            str(vendor / "ffmpeg.exe"),
            "-y",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=320x180:rate=15",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440",
            "-t",
            "1",
            "-c:v",
            "libx264",
            "-c:a",
            "aac",
            str(media),
        ],
        check=True,
        timeout=20,
    )

    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(output), **kwargs)

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        (output / "creator.vtt").write_text(
            "WEBVTT\n\n00:00:00.100 --> 00:00:00.800\nOriginal caption 測試\n", encoding="utf-8",
        )
        (output / "index.html").write_text(
            '<html><head><meta charset="utf-8"><title>機器學習基石 · Unicode preview</title></head>'
            '<body><video><source src="input.mp4" type="video/mp4">'
            '<track kind="subtitles" src="creator.vtt" srclang="en" label="English"></video></body></html>',
            encoding="utf-8",
        )
        inspection = subprocess.run(
            report["worker"],
            input=json.dumps(
                {"action": "inspect", "urls": [f"http://127.0.0.1:{server.server_port}/index.html"]},
                ensure_ascii=False,
            )
            + "\n",
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=environment,
            timeout=60,
            check=False,
        )
        previews = [json.loads(line) for line in inspection.stdout.splitlines() if line.startswith("{")]
        assert inspection.returncode == 0, (inspection.stdout, inspection.stderr)
        item = next(event["item"] for event in previews if event["type"] == "item")
        assert "機器學習基石" in item["title"], item
        request = {
            "action": "download",
            "job": {
                "id": "packaged",
                "url": f"http://127.0.0.1:{server.server_port}/input.mp4",
                "title": "機器學習基石 · Packaged smoke test",
                "destination": str(output / "下載測試"),
                "playlist_index": 0,
                "settings": {},
            },
        }
        result = subprocess.run(
            report["worker"],
            input=json.dumps(request, ensure_ascii=False) + "\n",
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=environment,
            timeout=60,
            check=False,
        )
        events = [json.loads(line) for line in result.stdout.splitlines() if line.startswith("{")]
        assert result.returncode == 0, (result.stdout, result.stderr)
        completed = next(event for event in events if event["type"] == "completed")
        assert Path(completed["output"]).is_file()
        assert Path(completed["output"]).parent == output / "下載測試"
        probe = subprocess.run(
            [str(vendor / "ffprobe.exe"), "-v", "error", "-show_entries", "stream=codec_type",
             "-of", "json", completed["output"]], check=True, capture_output=True, timeout=20,
        )
        assert {"video", "audio"} <= {s["codec_type"] for s in json.loads(probe.stdout)["streams"]}
        print("Packaged GUI, Unicode preview, Unicode destination, and actual download worker passed.")
        # Creator subtitles must work even when the local ML libraries are absent.
        caption_job = {
            **request["job"], "id": "creator",
            "url": f"http://127.0.0.1:{server.server_port}/index.html",
            "media_path": completed["output"], "output": completed["output"],
            "settings": {"caption_mode": "sidecar", "caption_source": "creator", "caption_language": "en"},
        }
        captions = subprocess.run(
            report["worker"],
            input=json.dumps({"action": "caption_service", "job": caption_job,
                              "model_folder": str(output / "no-models")}) + "\n",
            capture_output=True, text=True, encoding="utf-8", env=environment, timeout=90, check=True,
        )
        messages = [json.loads(line) for line in captions.stdout.splitlines() if line.startswith("{")]
        sidecar = next((m for m in messages if m["type"] == "completed"), None)
        assert sidecar, (messages, captions.stderr)
        assert "Original caption 測試" in Path(sidecar["caption_paths"][0]).read_text(encoding="utf-8")
        print("Packaged creator captions passed with an empty model directory.")
        if host.is_file():
            local_job = {**caption_job, "id": "needs-engine",
                         "settings": {"caption_mode": "sidecar", "caption_source": "local"}}
            result = subprocess.run(
                report["worker"],
                input=json.dumps({"action": "caption_service", "job": local_job,
                                  "model_folder": str(output / "no-models")}) + "\n",
                capture_output=True, text=True, encoding="utf-8", env=environment, timeout=30, check=True,
            )
            events = [json.loads(line) for line in result.stdout.splitlines() if line.startswith("{")]
            waiting = next(event for event in events if event["type"] == "caption_waiting")
            assert waiting["model_id"] == "small" and "Components" in waiting["message"]
            assert all(event["type"] != "error" for event in events)
            print("Core deferred local inference without requesting model files.")
        if cli.is_file():
            # Test a complete run from the installed CLI, including its own
            # resource discovery, child process and persistence across launches.
            cli_env = environment.copy()
            cli_env.pop("VIDEODOCK_RESOURCE_DIR", None)

            def invoke(*arguments):
                value = subprocess.run(
                    [str(cli), "--data-dir", str(output / "cli-data"), "--json", *arguments],
                    cwd=output, env=cli_env, capture_output=True, text=True, encoding="utf-8", timeout=100,
                )
                assert value.returncode == 0, (value.stderr, value.stdout)
                return [json.loads(line) for line in value.stdout.splitlines() if line]

            engines = invoke("components", "list")[0]
            assert len(engines) == 8 and not any(row["installed"] for row in engines)
            assert 0 < engines[0]["download_bytes"] < 100 * 2**20
            destination = output / "轉檔測試"
            arguments = (f"http://127.0.0.1:{server.server_port}/index.html",
                         "--destination", str(destination), "--format", "mp3")
            progress = invoke("download", *arguments)
            assert progress[0] == {"added": 1, "skipped": 0}
            assert any(line.get("type") == "progress" for line in progress)
            (job,) = invoke("jobs")[0]
            audio = Path(job["output"])
            assert job["status"] == "completed" and audio.parent == destination and audio.suffix == ".mp3"
            codecs = subprocess.run(
                [str(vendor / "ffprobe.exe"), "-v", "error", "-show_entries", "stream=codec_name",
                 "-of", "json", audio], check=True, capture_output=True, timeout=15,
            )
            assert any(stream["codec_name"] == "mp3" for stream in json.loads(codecs.stdout)["streams"])
            assert invoke("add", *arguments) == [{"added": 0, "skipped": 1}]
            print("Packaged CLI download, MP3 conversion, persisted queue and duplicate detection passed.")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


if __name__ == "__main__":
    main()
