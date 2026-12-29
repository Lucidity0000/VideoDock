import hashlib
import io
from pathlib import Path

import pytest

from tools import download_pinned_asset as assets


@pytest.fixture
def archive(tmp_path, monkeypatch):
    monkeypatch.setattr(assets, "BLOCK", 4)
    monkeypatch.setattr(assets, "urlopen", lambda *_a, **_kw: pytest.fail("Unexpected download"))
    target = tmp_path / "archive.zip"
    parts = tmp_path / "archive.zip.parts"
    parts.mkdir()
    (parts / "0").write_bytes(b"abcd")
    (parts / "1").write_bytes(b"ef")
    return target, parts


def fetch(target):
    digest = hashlib.sha256(b"abcdef").hexdigest()
    return assets.download("https://example.invalid/archive.zip", 6, digest, target)


def test_verified_assembly_releases_chunks(archive):
    target, parts = archive
    assert fetch(target).read_bytes() == b"abcdef"
    assert not parts.exists()


def test_cache_hit_preserves_unrelated_files(archive):
    target, parts = archive
    target.write_bytes(b"abcdef")
    for name in ("2", "01", "notes"):
        (parts / name).write_bytes(b"keep")
    (parts / "extra").mkdir()
    assert fetch(target) == target
    assert {p.name for p in parts.iterdir()} == {"2", "01", "notes", "extra"}


def test_bad_checksum_retries_from_network_without_overwriting_prior_file(archive, monkeypatch):
    target, parts = archive
    target.write_bytes(b"old")
    (parts / "1").write_bytes(b"xx")
    with pytest.raises(ValueError, match="checksum"):
        fetch(target)
    assert target.read_bytes() == b"old"
    assert not parts.exists()

    def response(request, **kwargs):
        first, last = map(int, request.get_header("Range").split("=")[1].split("-"))
        stream = io.BytesIO(b"abcdef"[first:last + 1])
        stream.status = 206
        stream.headers = {"Content-Range": f"bytes {first}-{last}/6"}
        return stream

    monkeypatch.setattr(assets, "urlopen", response)
    assert fetch(target).read_bytes() == b"abcdef"
    assert not parts.exists()


def test_interrupted_transfer_preserves_completed_chunks(archive, monkeypatch):
    target, parts = archive
    (parts / "1").unlink()

    def offline(*args, **kwargs):
        raise OSError("offline")

    monkeypatch.setattr(assets, "urlopen", offline)
    with pytest.raises(OSError, match="offline"):
        fetch(target)
    assert not target.exists()
    assert (parts / "0").read_bytes() == b"abcd"


def test_cache_hit_skips_linked_chunk(archive):
    target, parts = archive
    target.write_bytes(b"abcdef")
    original = target.with_name("original")
    try:
        original.hardlink_to(parts / "0")
    except OSError:
        pytest.skip("No hard link support")
    assert fetch(target) == target
    assert (parts / "0").samefile(original)
    assert not (parts / "1").exists()


def test_redirected_parts_directory_is_not_used_or_cleaned(archive, monkeypatch):
    target, parts = archive
    # Simulate junction resolution without needing Windows symlink privileges.
    resolve = Path.resolve

    def redirected(path, *args, **kwargs):
        if path == parts:
            return parts.parent / "elsewhere"
        return resolve(path, *args, **kwargs)

    monkeypatch.setattr(Path, "resolve", redirected)
    with pytest.raises(ValueError, match="redirected"):
        fetch(target)
    target.write_bytes(b"abcdef")
    assert fetch(target) == target
    assert (parts / "0").read_bytes() == b"abcd"
    assert (parts / "1").read_bytes() == b"ef"
