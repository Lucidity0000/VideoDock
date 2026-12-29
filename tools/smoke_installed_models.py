"""Check installed model selection in the packaged GUI using an isolated database."""

from __future__ import annotations

import argparse
import json
import os
import shutil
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
    parser.add_argument("--models", type=Path, default=ROOT / ".test-artifacts/model-resources/source/models")
    parser.add_argument("--engine-data", type=Path, help="Path to an isolated test profile with engines")
    args = parser.parse_args()
    version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    folder = args.app_dir.resolve() if args.app_dir else ROOT / "dist" / f"VideoDock-{version}"
    output = args.output.resolve() if args.output else ROOT / ".test-artifacts/releases" / version / "installed-ui"
    output.mkdir(parents=True, exist_ok=args.output is None)
    data = output / "appdata"
    models = args.models.resolve()
    if args.engine_data:
        from videodock import components
        source = args.engine_data.resolve() / "components" / components.storage().name
        assert (source / "active.json").is_file()
        # Copy just the lightweight receipts. This UI test never starts an inference job.
        destination = data / "components" / source.name
        for record in [source / "active.json", *source.glob("packages/*/installed.json")]:
            target = destination / record.relative_to(source)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(record, target)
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
    assert ready, "Provide at least one verified advanced model fixture."
    from videodock import components
    active = components.installed(data / "components" / components.storage().name)
    enabled = {key for key in report["resource_models"] if report["use_enabled"][key]}
    expected = {key for key in ready if not components.missing(model_spec(key), active=active)}
    assert enabled == expected, (enabled, expected)
    assert report["model_download_enabled"]
    for selection in report["selections"]:
        key = selection["used"]
        spec = model_spec(key)
        assert selection[spec["task"]] == key
        device = "cuda" if components.required(spec, cuda=True) in active else "cpu"
        assert selection["device"] == device
    print(f"Enabled {len(enabled)} of {len(ready)} models with the required engines.")


if __name__ == "__main__":
    main()
