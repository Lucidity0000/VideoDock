"""Offline acceptance for the Windows component library using tiny synthetic wheel payloads."""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import threading
import zipfile
from http.client import IncompleteRead
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from filelock import FileLock

from videodock import cli, component_install, components
from videodock.caption_models import catalog, model_spec
from videodock.models import DownloadSettings
from videodock.processes import Cancelled


@pytest.fixture
def library(tmp_path, monkeypatch):
    root = tmp_path / "engines"
    offline = tmp_path / "archives"
    offline.mkdir()
    groups = {
        "cpu": ["core"], "nvidia": ["core", "cuda"],
        "index": ["translate"], "index-cuda": ["translate", "cuda"],
        "qwen": ["speak"], "qwen-cuda": ["speak", "cuda"],
        "transformers": ["tensor"], "transformers-cuda": ["tensor", "torch-cuda"],
    }
    assets = {}
    for name in dict.fromkeys(k for group in groups.values() for k in group):
        path = offline / f"{name}.whl"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr(f"{name}/__init__.py", f"version = {name!r}\n")
            archive.writestr(f"{name}.data/platlib/{name}/extra.py", "extra = 1")
            archive.writestr(f"{name}.data/scripts/script.exe", "should not be extracted")
        assets[name] = {"filename": path.name, "url": "https://example.invalid/" + path.name,
                        "size": path.stat().st_size, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
    monkeypatch.setattr(components, "catalog", lambda: {"groups": groups, "assets": assets})
    monkeypatch.setattr(components, "storage", lambda: root)
    monkeypatch.setattr(components, "managed", lambda: True)
    monkeypatch.setattr(component_install, "_check_engine", lambda *args: None)
    return root, offline


def action(library, op, key=None, cancel=None, emit=None):
    return component_install.change(op, key, cancel or threading.Event(), emit or (lambda _: None),
                                    source=library[1])


def test_pinned_catalog_has_compatible_assets_for_every_model():
    lock = components.catalog()
    groups, assets = lock["groups"], lock["assets"]
    assert set(components.VARIANTS) == set(groups)
    assert set(components.package_names(groups)) == set(assets)
    assert len(set(asset["sha256"][:24] for asset in assets.values())) == len(assets)
    for asset in assets.values():
        url = urlsplit(asset["url"])
        assert url.scheme == "https" and url.hostname in {
            "files.pythonhosted.org", "github.com", "download-r2.pytorch.org", "download.pytorch.org"
        }
        assert re.fullmatch(r"[a-f0-9]{64}", asset["sha256"])
        assert Path(asset["filename"]).name == asset["filename"] and asset["size"] > 0
        assert asset["filename"].endswith((".zip", ".whl"))
    assert sum(assets[k]["size"] for k in groups["cpu"]) < 100 * 2**20
    assert not set(groups["cpu"]).intersection(("torch", "torch-cuda", "transformers", "cuda12-runtime"))
    assert set(groups["nvidia"]) >= set(groups["cpu"])
    assert "cuda12-cublas" in set(groups["nvidia"]).intersection(groups["qwen-cuda"])
    assert "torch" not in groups["transformers-cuda"] and "torch-cuda" not in groups["transformers"]
    assert {components.family_for(row) for row in catalog()} == set(components.FAMILIES)
    for row in catalog():
        cpu, gpu = components.FAMILIES[components.family_for(row)]
        assert not components.missing(row, active={gpu})
        assert components.missing(row, DownloadSettings(caption_device="cuda", cpu_fallback=False),
                                  active={cpu}) == gpu
        assert not components.missing(row, DownloadSettings(caption_device="cuda"), active={cpu})


@pytest.mark.parametrize(("model", "family"), [
    ("base", "cpu"), ("m2m100-418m", "cpu"), ("qwen3-asr-1.7b-q4-k-m", "qwen"),
    ("index-translate-2b-q4-k-m", "index"), ("qwen3-forcedaligner-0.6b-full", "transformers"),
    ("ark-asr-0.6b-full", "transformers"), ("index-translate-9b-full", "transformers"),
])
def test_model_mapping_and_device_fallback(library, model, family):
    row = model_spec(model)
    assert components.family_for(row) == family
    action(library, "install", family)
    events = []
    settings = DownloadSettings(caption_device="cuda")
    assert components.execution_device(row, settings, events.append) == "cpu"
    assert "NVIDIA" in events[-1]["message"]
    strict = DownloadSettings(caption_device="cuda", cpu_fallback=False)
    with pytest.raises(ValueError, match="NVIDIA"):
        components.execution_device(row, strict, events.append)
    assert "NVIDIA" in components.issue(model, strict)
    assert components.issue(model, settings) == ""


def test_shared_packages_survive_switch_remove_and_clean(library):
    root, offline = library
    weights = root.parent / "models" / "weights"
    weights.parent.mkdir()
    weights.write_bytes(b"existing model")
    action(library, "install", "nvidia")
    core = components.package_path(root, "core")
    gpu = components.package_path(root, "cuda")
    assert (core / "lib/core/extra.py").is_file()
    assert not list(core.rglob("*.exe"))
    before = (core / "installed.json").stat().st_mtime_ns
    assert components.download_size("qwen-cuda") == (offline / "speak.whl").stat().st_size
    action(library, "install", "qwen-cuda")
    assert components.installed() == {"nvidia", "qwen-cuda"}
    with pytest.raises(ValueError, match="shared"):
        action(library, "remove", "nvidia")
    action(library, "install", "cpu")
    assert components.installed() == {"cpu", "qwen-cuda"}
    assert (core / "installed.json").stat().st_mtime_ns == before and gpu.is_dir()
    assert components.storage_usage() == sum(f.stat().st_size for f in (root / "packages").rglob("*.py"))
    action(library, "remove", "qwen-cuda")
    assert not gpu.exists() and core.is_dir()
    part = root / "downloads" / ("b" * 24 + ".part")
    part.write_bytes(b"unused")
    keep = part.with_name("other.part")
    keep.write_bytes(b"untouched")
    action(library, "clean")
    assert not part.exists() and keep.read_bytes() == b"untouched"
    action(library, "remove", "cpu")
    assert not components.installed()
    assert weights.read_bytes() == b"existing model" and (offline / "core.whl").is_file()


def test_complete_verification_and_selective_repair(library):
    root, offline = library
    action(library, "install", "transformers")
    assert components.installed() == {"cpu", "transformers"}
    action(library, "verify", "transformers")
    payload = components.package_path(root, "tensor") / "lib/tensor/extra.py"
    payload.write_bytes(b"x" * payload.stat().st_size)
    with pytest.raises(ValueError, match="tensor"):
        action(library, "verify", "transformers")
    (offline / "core.whl").unlink()  # An intact shared dependency needs no archive or network.
    action(library, "repair", "transformers")
    action(library, "verify", "transformers")
    assert payload.read_bytes() == b"extra = 1"
    (components.package_path(root, "core") / "installed.json").unlink()
    assert not components.installed()


def test_failed_candidate_and_bad_archive_preserve_working_engine(library, monkeypatch):
    root, offline = library
    action(library, "install", "cpu")
    record = (root / "active.json").read_bytes()
    archive = offline / "cuda.whl"
    original = archive.read_bytes()
    archive.write_bytes(b"0" * len(original))
    with pytest.raises(ValueError, match="invalid offline"):
        action(library, "install", "nvidia")
    archive.write_bytes(original)

    def failed(*args):
        raise ValueError("failed startup")

    monkeypatch.setattr(component_install, "_check_engine", failed)
    with pytest.raises(ValueError, match="failed startup"):
        action(library, "install", "nvidia")
    assert (root / "active.json").read_bytes() == record
    assert components.installed() == {"cpu"}
    assert components.package_path(root, "cuda").exists()
    action(library, "clean")
    assert not components.package_path(root, "cuda").exists()


def test_cancel_and_resume_do_not_publish_partial_engine(library):
    root, _ = library
    cancel = threading.Event()

    def pause(event):
        if event["type"] == "component_progress" and event["package"] == "speak":
            cancel.set()

    with pytest.raises(Cancelled):
        action(library, "install", "qwen", cancel, pause)
    assert not (root / "active.json").exists()
    assert components.download_size("qwen") == components.catalog()["assets"]["speak"]["size"]
    action(library, "install", "qwen")
    assert components.installed() == {"qwen", "cpu"}


def test_exclusive_lock_and_invalid_selections(library):
    root, _ = library
    action(library, "install", "cpu")
    with FileLock(str(root / "install.lock")):
        with pytest.raises(ValueError, match="Another"):
            action(library, "clean")
    for damaged in (["cpu", "nvidia"], ["unsafe"], ["cpu", "cpu"], [{"id": "cpu"}]):
        (root / "active.json").write_text(json.dumps({"engines": damaged, "packages": {}}))
        assert not components.installed()
        with pytest.raises(ValueError, match="Invalid component record"):
            action(library, "clean")


@pytest.mark.parametrize("name", ["../outside", "/escape", "C:/outside", "bad\\escape", "a//b", "a/./b",
                                  "con.txt", "foo./bar", "com1", "app.py:stream", "bad /thing"])
def test_reject_malformed_wheel_paths(name):
    with pytest.raises(ValueError, match="Invalid archive"):
        component_install._file_name(zipfile.ZipInfo(name), True)


def test_reject_symlink_entry_and_linked_partial(tmp_path):
    entry = zipfile.ZipInfo("link")
    entry.external_attr = 0o120777 << 16
    with pytest.raises(ValueError):
        component_install._file_name(entry, True)
    original = tmp_path / "important.file"
    original.write_bytes(b"abc")
    linked = tmp_path / "partial"
    try:
        os.link(original, linked)
    except OSError:
        pytest.skip("No hard link support")
    with pytest.raises(ValueError, match="linked"):
        component_install._fetch({"size": 1}, linked, threading.Event(), lambda _: None)
    assert original.read_bytes() == b"abc"


def test_http_resume_fallback_and_hash_verification(tmp_path, monkeypatch):
    data = b"verified bytes"
    path = tmp_path / "archive.part"
    spec = {"url": "https://example.invalid/fixture", "sha256": hashlib.sha256(data).hexdigest(),
            "size": len(data), "filename": "fixture.whl"}
    cancel = threading.Event()

    def fetch(content, status=206, offset=3):
        def open_url(req, timeout):
            assert req.get_header("Range") == "bytes=3-"
            file = io.BytesIO(content)
            file.status = status
            file.headers = {"Content-Range": f"bytes {offset}-{len(data) - 1}/{len(data)}"}
            return file

        monkeypatch.setattr(component_install, "urlopen", open_url)
        return component_install._fetch(spec, path, cancel, lambda _: None)

    path.write_bytes(data[:3])
    assert fetch(data[3:]).read_bytes() == data
    path.write_bytes(data[:3])
    assert fetch(data, status=200).read_bytes() == data
    path.write_bytes(data[:3])
    with pytest.raises(ValueError, match="byte range"):
        fetch(data[3:], offset=1)
    with pytest.raises(ValueError, match="verification"):
        fetch(b"x" * (len(data) - 3))
    assert not path.exists()


def test_fetch_reuses_verified_archives_without_activating_and_rejects_conflicts(app, library, monkeypatch, capsys):
    root, offline = library
    folder = root.parent / "portable cache"
    data = root.parent / "profile"
    args = ["--data-dir", str(data), "--json", "components", "fetch", "qwen", str(folder)]
    requests = []

    def download(req, timeout):
        filename = urlsplit(req.full_url).path.lstrip("/")
        requests.append(filename)
        stream = io.BytesIO((offline / filename).read_bytes())
        stream.status = 200
        return stream

    monkeypatch.setattr(component_install, "urlopen", download)
    assert cli.main(args) == 0
    assert json.loads(capsys.readouterr().out.strip().splitlines()[-1]) == {
        "type": "component_done", "action": "fetch", "key": "qwen",
    }
    assert sorted(requests) == ["core.whl", "speak.whl"]
    assert not root.exists() and not (data / "videodock.sqlite3").exists()
    assert cli.main(args) == 0
    assert len(requests) == 2
    assert cli.main([*args[:4], "install", "qwen", "--source", str(folder)]) == 0
    assert components.installed() == {"cpu", "qwen"} and len(requests) == 2
    existing = folder / "core.whl"
    existing.write_bytes(b"unrelated archive")
    with pytest.raises(ValueError, match="already exists"):
        component_install.fetch_archives("qwen", folder, threading.Event(), lambda _: None)
    assert existing.read_bytes() == b"unrelated archive" and len(requests) == 2


def test_interrupted_response_returns_retryable_error_and_keeps_partial(tmp_path, monkeypatch):
    path = tmp_path / "download.part"
    path.write_bytes(b"abc")
    attempts = []

    def broken(request, timeout):
        attempts.append(request.get_header("Range"))
        raise IncompleteRead(b"")

    cancel = threading.Event()
    monkeypatch.setattr(cancel, "wait", lambda _: False)
    monkeypatch.setattr(component_install, "urlopen", broken)
    with pytest.raises(OSError, match="Retry to resume"):
        component_install._fetch({"url": "https://example.invalid/file", "size": 10}, path, cancel, lambda _: None)
    assert attempts == ["bytes=3-"] * 3 and path.read_bytes() == b"abc"


def test_cli_offline_install_list_verify_remove_and_no_queue(app, library, capsys):
    root, offline = library
    data = root.parent / "profile"
    args = ["--data-dir", str(data), "--json", "components"]
    assert cli.main([*args, "install", "cpu", "--source", str(offline)]) == 0
    assert json.loads(capsys.readouterr().out.strip().splitlines()[-1])["type"] == "component_done"
    assert cli.main([*args, "verify", "cpu"]) == 0
    capsys.readouterr()
    assert cli.main([*args, "list"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert [r["id"] for r in rows if r["installed"]] == ["cpu"]
    assert cli.main([*args, "remove", "cpu"]) == 0
    assert cli.main([*args, "clean"]) == 0
    assert not (data / "videodock.sqlite3").exists()
