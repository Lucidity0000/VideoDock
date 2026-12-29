"""Parallel, hash-verified fixture downloads into the isolated test library only."""

import argparse
import os
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.download_pinned_asset import BLOCK, checked_path, cleanup_parts, download  # noqa: E402
from videodock.caption_models import (  # noqa: E402
    download_model,
    is_ready,
    model_lock,
    model_spec,
    verify_file,
    verify_model,
)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("model")
    args = parser.parse_args()
    spec = model_spec(args.model)
    root = checked_path(ROOT / ".test-artifacts/model-resources/source/models")
    cancel = threading.Event()
    with model_lock(root, spec):
        if is_ready(root, spec):
            ready = verify_model(root, spec, cancel)
            for entry in spec["files"]:
                cleanup_parts(ready / entry["name"], entry["size"])
            print("Verified cached model:", spec["id"], flush=True)
            return
        stage = checked_path(root / ".staging" / spec["id"] / spec["revision"])
        stage.mkdir(parents=True, exist_ok=True)
        for entry in spec["files"]:
            target = stage / entry["name"]
            if verify_file(target, entry, cancel):
                cleanup_parts(target, entry["size"])
                continue
            checked_path(target)
            partial = checked_path(target.with_name(target.name + ".part"))
            if partial.is_file() and partial.stat().st_size < entry["size"]:
                parts = checked_path(target.with_name(target.name + ".parts"))
                parts.mkdir(exist_ok=True)
                with partial.open("rb") as source:
                    for index in range(partial.stat().st_size // BLOCK):
                        seed = checked_path(parts / str(index))
                        data = source.read(BLOCK)
                        if not seed.is_file():
                            seed.write_bytes(data)
            elif verify_file(partial, entry, cancel):
                os.replace(partial, target)
                cleanup_parts(target, entry["size"])
                continue
            url = f"https://huggingface.co/{spec['repository']}/resolve/{spec['revision']}/{entry['name']}"
            download(url, entry["size"], entry["sha256"], target, workers=16)
            partial.unlink(missing_ok=True)
    # The production downloader performs the final complete-package verification/publication.
    download_model(root, spec["id"], cancel, print)


if __name__ == "__main__":
    main()
