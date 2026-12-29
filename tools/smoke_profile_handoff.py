"""Verify a local speech job across both packaged CLIs using one isolated queue."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    from videodock import __version__
    from videodock.caption_models import is_ready, model_spec
    from videodock.dependencies import subprocess_flags
    from videodock.models import DownloadSettings
    from videodock.store import Store

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="Fresh directory for test data and reports")
    parser.add_argument("--dist", type=Path, default=ROOT / "dist")
    args = parser.parse_args()
    fixtures = ROOT / ".test-artifacts/local-captions"
    models = fixtures / "models"
    assert is_ready(models, model_spec("base")), "The offline Base fixture is required."
    fixture = fixtures / "speech.flac"
    expected = "63a4b1e4c1dc655ac70961ffbf518acd249df237e5a0152faae9a4a836949715"
    assert hashlib.sha256(fixture.read_bytes()).hexdigest() == expected
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    data = output / "profile"
    media = output / "語音.flac"
    shutil.copyfile(fixture, media)
    env = {**os.environ, "VIDEODOCK_DATA_DIR": str(data), "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"}
    env.pop("VIDEODOCK_RESOURCE_DIR", None)
    env.pop("VIDEODOCK_INFERENCE_SOURCE", None)
    db = data / "videodock.sqlite3"
    store = Store(db)
    try:
        store.set_preference("model_folder", str(models))
        settings = DownloadSettings(caption_source="local", caption_mode="sidecar", caption_model="base",
                                    caption_device="cpu", spoken_language="en")
        store.queue_captions([str(media)], settings, str(output / "subtitles"))
        identifier = store.jobs()[0]["id"]
    finally:
        store.close()

    def cli(profile, *args_list, expected_code=0):
        exe = args.dist.resolve() / f"VideoDock-{__version__}-{profile}" / "videodock-cli.exe"
        result = subprocess.run([str(exe), "--data-dir", str(data), "--json", *args_list], env=env, cwd=output,
                                check=False, timeout=180, capture_output=True, text=True, encoding="utf-8",
                                **subprocess_flags())
        assert result.returncode == expected_code, (profile, result.returncode, result.stdout, result.stderr)
        return [json.loads(line) for line in result.stdout.splitlines() if line]

    cli("Lightweight", "run", "--stage", "caption", expected_code=3)
    (waiting,) = cli("Lightweight", "jobs")[0]
    assert waiting["id"] == identifier and waiting["status"] == "waiting_model" and "full build" in waiting["error"]
    assert not (output / "subtitles").exists() or not list((output / "subtitles").rglob("*.srt"))
    cli("Full", "run", "--stage", "caption")
    (finished,) = cli("Lightweight", "jobs")[0]
    assert finished["id"] == identifier and finished["status"] == "completed", finished
    (sidecar,) = (output / "subtitles").glob("*.srt")
    assert "country" in sidecar.read_text(encoding="utf-8").lower()
    assert hashlib.sha256(media.read_bytes()).hexdigest() == expected
    (output / "report.json").write_text(json.dumps({"waiting": waiting, "completed": finished,
                                                   "media_preserved": True, "caption": sidecar.name},
                                                  indent=2, ensure_ascii=False), encoding="utf-8")
    print("Lightweight retained the job. Full completed it on CPU. Lightweight reopened the result.")


if __name__ == "__main__":
    main()
