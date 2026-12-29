"""Check installed model selection in the packaged GUI using an isolated database."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

def main():
    from videodock.caption_models import is_ready, model_spec
    from videodock.models import DownloadSettings
    from videodock.store import Store

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app-dir", type=Path, help="Use this local Windows app")
    parser.add_argument("--output", type=Path, help="Fresh isolated output directory")
    parser.add_argument("--cached-only", action="store_true",
                        help="Check enabled and disabled states against the available offline fixtures")
    args = parser.parse_args()
    version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    folder = args.app_dir.resolve() if args.app_dir else ROOT / "dist" / f"VideoDock-{version}"
    output = args.output.resolve() if args.output else ROOT / ".test-artifacts/releases" / version / "installed-ui"
    output.mkdir(parents=True, exist_ok=args.output is None)
    data = output / "appdata"
    models = ROOT / ".test-artifacts/model-resources/source/models"
    store = Store(data / "videodock.sqlite3")
    try:
        store.set_preference("model_folder", str(models))
        # Selecting a translation model turns on translation. Supply a target
        # so the later comparison with the shared settings is valid.
        store.set_preference("settings", DownloadSettings(target_languages=("ja",)).to_dict())
    finally:
        store.close()
    environment = os.environ.copy()
    environment.pop("VIDEODOCK_RESOURCE_DIR", None)
    environment.update(QT_QPA_PLATFORM="offscreen", VIDEODOCK_DATA_DIR=str(data), PYTHONIOENCODING="utf-8")
    subprocess.run(
        [str(folder / "VideoDock.exe"), "--smoke-test", str(output)],
        env=environment, check=True, timeout=45,
    )
    report = json.loads((output / "report.json").read_text(encoding="utf-8"))
    ready = {key for key in report["resource_models"] if is_ready(models, model_spec(key))}
    assert len(report["resource_models"]) == 9
    if not args.cached_only:
        assert len(ready) == 9, ready
    assert {"index-translate-9b-q4-k-m", "qwen3-asr-1.7b-q4-k-m"} <= ready
    enabled = {key for key in report["resource_models"] if report["use_enabled"][key]}
    if (folder / "_internal/LIGHTWEIGHT.txt").is_file():
        assert not enabled and not report["selections"] and not report["model_download_enabled"]
        print(f"Lightweight kept all inference actions disabled with {len(ready)} shared model packages.")
        return
    assert enabled == ready, (enabled, ready)
    translation, speech = report["selections"]
    assert translation["translation"] == translation["used"] == "index-translate-9b-q4-k-m", translation
    assert speech["speech"] == speech["used"] == "qwen3-asr-1.7b-q4-k-m", speech
    assert translation["device"] == speech["device"] == "cuda", report["selections"]
    print(f"Full correctly enabled {len(ready)} installed models. Q4 translation and speech selected their model and CUDA.")


if __name__ == "__main__":
    main()
