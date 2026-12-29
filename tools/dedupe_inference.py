"""Share identical native files between the project's Windows inference runtimes."""

import argparse
import hashlib
import os
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def native_pairs(root):
    packages = root / ".venv-inference/Lib/site-packages"
    frozen = root / "vendor/inference/_internal"
    for target in frozen.rglob("*"):
        if target.suffix.lower() in {".dll", ".pyd"}:
            yield packages / target.relative_to(frozen), target
    for source in (packages / "nvidia").glob("*/bin/*.dll"):
        yield source, root / "vendor/cuda12" / source.name


def digest(path):
    with path.open("rb") as data:
        return hashlib.file_digest(data, "sha256").digest()


def share_file(source, target, *, apply):
    # Skip links out of the checkout, different volumes and already shared targets.
    if not source.is_file() or not target.is_file():
        return 0
    if source.resolve() != source or target.resolve() != target:
        return 0
    before, duplicate = source.stat(), target.stat()
    if (duplicate.st_nlink != 1 or before.st_dev != duplicate.st_dev
            or before.st_size != duplicate.st_size or os.path.samestat(before, duplicate)):
        return 0
    if digest(source) != digest(target):
        return 0
    if apply:
        link = target.with_name(f".videodock-{uuid.uuid4().hex}.tmp")
        link.hardlink_to(source)
        try:
            for path, expected in ((link, before), (target, duplicate)):
                current = path.stat()
                if (not os.path.samestat(current, expected) or current.st_size != expected.st_size
                        or current.st_mtime_ns != expected.st_mtime_ns):
                    return 0
            os.replace(link, target)
        finally:
            link.unlink(missing_ok=True)
    return duplicate.st_size


def dedupe(root=ROOT, *, apply=False):
    count = total = 0
    for source, target in native_pairs(root.resolve()):
        try:
            size = share_file(source, target, apply=apply)
        except OSError as exc:
            # Busy files and filesystems without hard links can keep independent copies.
            print(f"Skipped {target.name}: {exc}")
            continue
        if size:
            count += 1
            total += size
    print(f"{'Shared' if apply else 'Can share'} {count} duplicate native files ({total:,} bytes).")
    return count, total


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Replace verified duplicates with hard links")
    dedupe(apply=parser.parse_args().apply)
