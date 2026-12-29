import sys
import threading
from datetime import UTC, datetime
from pathlib import Path

import pytest

from videodock import engine
from videodock.models import DownloadSettings
from videodock.processes import run_lines


@pytest.mark.parametrize("captions", [False, True])
def test_media_stage_reads_metadata_and_downloads_in_one_process(
    media_server, sample_media, tmp_path, monkeypatch, captions
):
    commands, events = [], []

    def record(command, *args, **kwargs):
        commands.append(command)
        run_lines(command, *args, **kwargs)

    monkeypatch.setattr(engine, "run_lines", record)
    settings = DownloadSettings(caption_mode="sidecar" if captions else "none")
    job = {"id": "single-pass", "title": "Placeholder", "url": media_server + "/index.html",
           "destination": str(tmp_path), "playlist_index": 4, "settings": settings.to_dict(),
           "split_stages": True}
    engine.download(job, threading.Event(), events.append)
    assert len(commands) == 1 and "--dump-single-json" not in commands[0]
    # The generic extractor can emit warnings about the local HTML source.
    stages = [event for event in events if event["type"] != "warning"]
    assert [event["type"] for event in stages[:4]] == ["status", "title", "metadata", "status"]
    assert stages[0]["status"] == "inspecting" and stages[3]["status"] == "downloading"
    assert "Unicode 測試" in stages[1]["title"]
    # The HTTP server exposes the file's Last-Modified date.
    uploaded = datetime.fromtimestamp((sample_media / "index.html").stat().st_mtime, UTC)
    assert stages[2] == {"type": "metadata", "uploader": "", "upload_date": uploaded.strftime("%Y%m%d")}
    assert events[-1]["type"] == ("media_ready" if captions else "completed")
    media = Path(events[-1]["output"])
    assert media.is_file() and media.name.startswith("004 - ")


def test_startup_deadline_ends_at_metadata_and_still_limits_silent_sources():
    lines = []
    command = [sys.executable, "-c", "import time; print('ready', flush=True); time.sleep(1.2); print('done')"]
    run_lines(command, threading.Event(), lines.append, timeout=1, timeout_until="ready")
    assert lines == ["ready", "done"]
    with pytest.raises(TimeoutError):
        run_lines(command, threading.Event(), lines.append, timeout=0.2, timeout_until="other")
