"""Parallel bounded HTTP ranges for large, hash-pinned development dependencies."""

import argparse
import hashlib
import os
import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from pathlib import Path
from urllib.request import Request, urlopen

BLOCK = 4 * 1024**2


def checked_path(path):
    """Reject redirected download paths, including Windows directory junctions."""
    if path.is_symlink() or path.resolve() != Path(os.path.abspath(path)):
        raise ValueError(f"Refusing a redirected download path: {path}")
    if path.is_file() and path.stat().st_nlink > 1:
        raise ValueError(f"Refusing a linked download file: {path}")
    return path


def cleanup_parts(target, size):
    """After verification, discard only this download's numbered chunks."""
    # Other files and locked chunks must not invalidate a verified download.
    with suppress(OSError, ValueError, RuntimeError):
        parts = checked_path(target.with_name(target.name + ".parts"))
        if not parts.is_dir():
            return
        for index in range((size + BLOCK - 1) // BLOCK):
            with suppress(OSError, ValueError, RuntimeError):
                path = checked_path(parts / str(index))
                if path.is_file():
                    path.unlink()
        parts.rmdir()  # Only succeeds when nothing else remains.


def download(url, size, sha256, target, workers=12):
    target = checked_path(Path(target))
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_file() and target.stat().st_size == size:
        with target.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() == sha256:
                cleanup_parts(target, size)
                return target
    parts = checked_path(target.with_name(target.name + ".parts"))
    parts.mkdir(exist_ok=True)
    count = (size + BLOCK - 1) // BLOCK

    def fetch(index):
        start, end = index * BLOCK, min(size, (index + 1) * BLOCK) - 1
        path = checked_path(parts / str(index))
        if path.is_file() and path.stat().st_size == end - start + 1:
            return path
        with (
            urlopen(
                Request(url, headers={"Range": f"bytes={start}-{end}", "Accept-Encoding": "identity"}),
                timeout=60,
            ) as response,
            path.open("wb") as output,
        ):
            if response.status != 206 or not response.headers.get("Content-Range", "").startswith(
                f"bytes {start}-"
            ):
                raise ValueError("Dependency server did not honor a bounded range.")
            remaining = end - start + 1
            while remaining:
                content = response.read(min(256 * 1024, remaining))
                if not content:
                    raise ValueError("Dependency range ended early.")
                output.write(content)
                remaining -= len(content)
        print(target.name, index + 1, "/", count, flush=True)
        return path

    with ThreadPoolExecutor(max_workers=workers) as pool:
        paths = list(pool.map(fetch, range(count)))
    # Interrupted transfers keep their chunks. A complete but corrupt set must
    # be fetched again because the manifest only has a whole-file digest.
    digest = hashlib.sha256()
    temp = tempfile.NamedTemporaryFile(dir=target.parent, delete=False)
    try:
        with temp:
            for path in paths:
                with path.open("rb") as source:
                    while block := source.read(256 * 1024):
                        digest.update(block)
                        temp.write(block)
        if digest.hexdigest() != sha256:
            cleanup_parts(target, size)
            raise ValueError("Pinned dependency checksum mismatch.")
        os.replace(temp.name, target)
    finally:
        Path(temp.name).unlink(missing_ok=True)
    cleanup_parts(target, size)
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("url")
    parser.add_argument("size", type=int)
    parser.add_argument("sha256")
    parser.add_argument("target")
    args = parser.parse_args()
    download(args.url, args.size, args.sha256, args.target)
