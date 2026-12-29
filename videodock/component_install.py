"""Install pinned wheels and native runtimes into an isolated, per-user component library."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import time
import zipfile
from http.client import IncompleteRead
from pathlib import PureWindowsPath
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from filelock import FileLock, Timeout

from . import __version__
from . import components as library
from .caption_models import check_cancel
from .dependencies import packaged_worker_command, resource_directory, subprocess_flags
from .media import MIN_FREE, check_destination
from .processes import Cancelled

CHUNK = 512 * 1024


def _guard(root, path):
    """Reject a redirected target before changing any managed file or directory."""
    if not path.is_relative_to(root) or path == root or path.resolve() != path:
        raise ValueError("A component path is outside its designated storage folder.")
    return path


def _discard(root, path):
    _guard(root, path)
    if path.is_dir():
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)


def _lock(root, name):
    lockfile = _guard(root, root / name)
    if lockfile.exists() and lockfile.stat().st_nlink > 1:
        raise ValueError("Invalid components lock file.")
    return FileLock(str(lockfile), timeout=0)


def _write_json(path, value):
    tmp = _guard(path.parent, path.with_suffix(".new"))
    tmp.unlink(missing_ok=True)
    with tmp.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, ensure_ascii=False, separators=(",", ":"))
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(tmp, path)


def _digest(path, cancel):
    sha = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(CHUNK):
            check_cancel(cancel)
            sha.update(block)
    return sha.hexdigest()


def _fetch(spec, part, cancel, progress, source=None):
    expected = spec["size"]
    if source is not None:
        path = source / spec["filename"]
        if not path.is_file() or path.stat().st_size != expected or _digest(path, cancel) != spec["sha256"]:
            raise ValueError(f"Missing or invalid offline file: {path.name}")
        return path
    if part.exists() and part.stat().st_nlink > 1:
        raise ValueError("Cannot write to a linked partial download.")
    if part.exists() and part.stat().st_size > expected:
        part.unlink()
    for attempt in range(3):
        check_cancel(cancel)
        offset = part.stat().st_size if part.exists() else 0
        if offset == expected:
            break
        headers = {"User-Agent": f"VideoDock/{__version__}", "Accept-Encoding": "identity"}
        if offset:
            headers["Range"] = f"bytes={offset}-"
        try:
            with urlopen(Request(spec["url"], headers=headers), timeout=25) as response:
                if response.status == 206:
                    content_range = response.headers.get("Content-Range", "")
                    if content_range != f"bytes {offset}-{expected - 1}/{expected}":
                        raise ValueError("Component server returned an unexpected byte range.")
                elif response.status == 200:
                    offset = 0
                else:
                    raise ValueError("Component server returned an unexpected response.")
                with part.open("ab" if offset else "wb") as stream:
                    while block := response.read(CHUNK):
                        check_cancel(cancel)
                        offset += len(block)
                        if offset > expected:
                            raise ValueError("Package exceeded the expected size.")
                        stream.write(block)
                        progress(offset)
            if offset == expected:
                break
            raise OSError("Component download was interrupted.")
        except (OSError, IncompleteRead) as error:
            if attempt == 2 or (isinstance(error, HTTPError) and error.code not in (408, 429, 500, 502, 503, 504)):
                if isinstance(error, IncompleteRead):
                    raise OSError("Component download was interrupted. Retry to resume.") from error
                raise
            if cancel.wait(2**attempt):
                raise Cancelled() from error
    if not part.is_file() or part.stat().st_size != expected or _digest(part, cancel) != spec["sha256"]:
        part.unlink(missing_ok=True)
        raise ValueError(f"Download failed verification: {spec['filename']}")
    return part


def _file_name(member, wheel):
    name = member.filename
    if (member.orig_filename != name or stat.S_ISLNK(member.external_attr >> 16) or "\\" in name or ":" in name or name.startswith("/")
            or any(p in ("", ".", "..") or p.endswith((" ", ".")) or PureWindowsPath(p).is_reserved()
                   for p in name.rstrip("/").split("/"))):
        raise ValueError("Invalid archive entry.")
    if member.is_dir():
        return None
    if wheel:
        parts = name.split("/")
        if parts[0].endswith(".data"):
            if len(parts) < 3 or parts[1] not in ("purelib", "platlib"):
                return None
            name = "/".join(parts[2:])
        return name
    basename = name.split("/")[-1]
    if basename.endswith("-impl.dll") and basename != "llama-server-impl.dll":
        return None
    if basename.endswith((".dll", ".txt", ".md")) or basename in ("llama-server.exe", "LICENSE"):
        return basename
    return None


def fetch_archives(key, folder, cancel, emit):
    """Prepare an offline installation without changing this computer's engine selections."""
    if key not in library.VARIANTS:
        raise ValueError("Unknown component.")
    folder = folder.expanduser().resolve()
    folder.mkdir(parents=True, exist_ok=True)
    assets = library.catalog()["assets"]
    names = library.package_names(library.plan([], key))
    total = sum(assets[name]["size"] for name in names)
    completed = 0
    try:
        with _lock(folder, ".videodock-fetch.lock"):
            for name in names:
                check_cancel(cancel)
                spec = assets[name]
                target = _guard(folder, folder / spec["filename"])
                part = _guard(folder, folder / (".videodock-" + spec["sha256"] + ".part"))
                reporter = _reporter(emit, name, spec, completed, total)
                reporter(0)
                if target.exists():
                    if target.stat().st_size != spec["size"] or _digest(target, cancel) != spec["sha256"]:
                        raise ValueError(f"A different file already exists: {target.name}")
                else:
                    check_destination(folder, spec["size"] + MIN_FREE)
                    _fetch(spec, part, cancel, reporter)
                    check_cancel(cancel)
                    # The Windows rename fails if an unrelated file appeared during the transfer.
                    part.rename(target)
                completed += spec["size"]
                reporter(spec["size"])
    except Timeout as exc:
        raise ValueError("Another download is using this folder.") from exc
    emit({"type": "component_done", "action": "fetch", "key": key})


def _reporter(emit, name, spec, completed, total):
    last = 0.0

    def report(size):
        nonlocal last
        if size in (0, spec["size"]) or time.monotonic() - last >= 0.18:
            last = time.monotonic()
            emit({"type": "component_progress", "package": name, "bytes": completed + size, "total": total})

    return report


def _unpack(archive, spec, stage, cancel):
    wheel = spec["filename"].endswith(".whl")
    files = {}
    payload = stage / "lib"
    payload.mkdir()
    with zipfile.ZipFile(archive) as zipped:
        total = sum(m.file_size for m in zipped.infolist())
        if total > max(64 * 1024**2, 100 * spec["size"]):
            raise ValueError("Component expands beyond the allowed size.")
        check_destination(stage, total + MIN_FREE)
        for entry in zipped.infolist():
            check_cancel(cancel)
            name = _file_name(entry, wheel)
            if not name:
                continue
            target = payload / name
            target.parent.mkdir(parents=True, exist_ok=True)
            sha = hashlib.sha256()
            with zipped.open(entry) as src, target.open("xb") as dest:
                while block := src.read(CHUNK):
                    check_cancel(cancel)
                    dest.write(block)
                    sha.update(block)
            files[name] = [entry.file_size, sha.hexdigest()]
    if not files or (spec["filename"].startswith("llama-") and "cudart" not in spec["filename"]
                     and "llama-server.exe" not in files):
        raise ValueError("Component archive is incomplete.")
    _write_json(stage / "installed.json", {
        "sha256": spec["sha256"], "files": files, "bytes": sum(item[0] for item in files.values()),
    })


def _valid(folder, spec, cancel, *, deep=False):
    try:
        receipt = json.loads((folder / "installed.json").read_text(encoding="utf-8"))
        if receipt["sha256"] != spec["sha256"] or not receipt["files"]:
            return False
        payload = folder / "lib"
        for name, (size, digest) in receipt["files"].items():
            check_cancel(cancel)
            path = payload / name
            if not path.is_relative_to(payload) or ".." in path.parts or path.stat().st_size != size:
                return False
            if deep and _digest(_guard(payload, path), cancel) != digest:
                return False
        return True
    except (AttributeError, KeyError, TypeError, ValueError, OSError):
        return False


def _install_one(root, name, spec, cancel, progress, source, *, repair=False):
    dest = _guard(root, library.package_path(root, name))
    stage = _guard(root, dest.with_suffix(".new"))
    old = _guard(root, dest.with_suffix(".old"))
    if old.exists() and not dest.exists():
        os.replace(old, dest)
    if _valid(dest, spec, cancel, deep=repair):
        return
    part = _guard(root, root / "downloads" / (dest.name + ".part"))
    check_destination(root, spec["size"] + MIN_FREE if source is None else MIN_FREE)
    archive = _fetch(spec, part, cancel, progress, source)
    _discard(root, stage)
    stage.mkdir()
    try:
        _unpack(archive, spec, stage, cancel)
        check_cancel(cancel)
        _discard(root, old)
        if dest.exists():
            os.replace(dest, old)
        try:
            os.replace(stage, dest)
        except OSError:
            if old.exists() and not dest.exists():
                os.replace(old, dest)
            raise
        _discard(root, old)
        part.unlink(missing_ok=True)
    finally:
        if stage.exists():
            _discard(root, stage)


def _llama_dependencies(root, cancel, *, verify):
    """The Windows backend searches beside llama-server.exe even when PATH contains CUDA."""
    source = library.package_path(root, "llama-cudart") / "lib"
    target = library.package_path(root, "llama-cuda") / "lib"
    for name in ("cudart64_13.dll", "cublas64_13.dll", "cublasLt64_13.dll"):
        check_cancel(cancel)
        library_file = _guard(root, source / name)
        adjacent = _guard(root, target / name)
        if adjacent.is_file() and (adjacent.samefile(library_file)
                                   or _digest(adjacent, cancel) == _digest(library_file, cancel)):
            continue
        if verify:
            raise ValueError("Index CUDA libraries are missing or damaged. Choose Repair.")
        tmp = _guard(root, adjacent.with_suffix(".new"))
        tmp.unlink(missing_ok=True)
        try:
            try:
                os.link(library_file, tmp)
            except OSError:
                # Non-NTFS volumes may lack hard links.
                shutil.copyfile(library_file, tmp)
            os.replace(tmp, adjacent)
        finally:
            tmp.unlink(missing_ok=True)


def _check_engine(key, cancel, emit):
    emit({"type": "component_check", "key": key})
    resources = resource_directory()
    if library.bundled_python(resources).is_file():
        command = packaged_worker_command(resources, "videodock.component_runtime")
    else:
        command = [sys.executable, "-B", "-m", "videodock.component_runtime"]
    env = {**os.environ, "VIDEODOCK_COMPONENT_MODE": "managed",
           "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "PYTHONIOENCODING": "utf-8"}
    with subprocess.Popen([*command, key], env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                          stderr=subprocess.PIPE, **subprocess_flags()) as probe:
        deadline = time.monotonic() + 180
        try:
            while True:
                check_cancel(cancel)
                try:
                    _, errors = probe.communicate(timeout=0.25)
                    break
                except subprocess.TimeoutExpired:
                    if time.monotonic() > deadline:
                        raise ValueError("The new engine did not start in time.") from None
        finally:
            if probe.poll() is None:
                probe.kill()
                probe.communicate()
        if probe.returncode:
            detail = errors.decode("utf-8", errors="replace").strip()[-450:]
            raise ValueError(f"{library.title(key)} could not start ({probe.returncode}). {detail}")


def _prune(root, keep, *, all_unused=False, previous=()):
    """Only delete managed hash directories. Never remove the weights or supplied offline archives."""
    retained = {library.package_path(root, n).name for n in library.package_names(keep)}
    obsolete = {library.package_path(root, n).name for n in library.package_names(previous)} - retained
    for path in (root / "packages").iterdir():
        if not re.fullmatch(r"[0-9a-f]{24}(\.new|\.old)?", path.name) or path.name in retained:
            continue
        if (all_unused or path.name in obsolete) and (path.suffix or (path / "installed.json").is_file()):
            _discard(root, path)
    if all_unused:
        for path in (root / "downloads").iterdir():
            if re.fullmatch(r"[0-9a-f]{24}\.part", path.name):
                _discard(root, path)


def change(action, key, cancel, emit, *, source=None, root=None):
    """Mutate one selection under a writer lock. Publish only after every package is usable."""
    if action not in ("install", "repair", "remove", "verify", "clean"):
        raise ValueError("Unknown component operation.")
    if (action != "clean" and key not in library.VARIANTS) or (action == "clean" and key):
        raise ValueError("Unknown component.")
    live = root is None
    if live:
        if not library.managed():
            raise ValueError("Use the modular Windows x64 build to manage components.")
        root = library.storage()
    root = root.absolute()
    if root.resolve() != root:
        raise ValueError("The components folder cannot be a linked path.")
    for folder in ("packages", "downloads"):
        _guard(root, root / folder).mkdir(parents=True, exist_ok=True)
    try:
        with _lock(root, "install.lock"):
            record = library.read_active(root)
            old = record["engines"]
            if action == "clean":
                _prune(root, old, all_unused=True)
            elif action == "remove":
                selected = library.plan(old, key, remove=True)
                check_cancel(cancel)
                _write_json(root / "active.json", library.activation(selected))
                _prune(root, selected, previous=old)
            else:
                if action == "verify" and key not in old:
                    raise ValueError("Install this engine before verifying it.")
                selected = library.plan(old, key)
                assets = library.catalog()["assets"]
                names = library.package_names(library.plan([], key))
                if action == "verify" and any(record["packages"].get(n) != assets[n]["sha256"] for n in names):
                    raise ValueError("The engine version has changed. Choose Repair.")
                total = sum(assets[n]["size"] for n in names)
                done = 0
                for name in names:
                    check_cancel(cancel)
                    spec = assets[name]

                    report = _reporter(emit, name, spec, done, total)
                    report(0)
                    if action == "verify":
                        path = library.package_path(root, name)
                        if not _valid(path, spec, cancel, deep=True):
                            raise ValueError(f"Verification failed for {name}. Choose Repair.")
                    else:
                        _install_one(root, name, spec, cancel, report, source, repair=action == "repair")
                    done += spec["size"]
                    report(spec["size"])
                if key == "index-cuda":
                    _llama_dependencies(root, cancel, verify=action == "verify")
                if live:
                    if library.VARIANTS[key] in library.NEEDS_SPEECH and not set(old).intersection(library.FAMILIES["cpu"]):
                        _check_engine("cpu", cancel, emit)
                    _check_engine(key, cancel, emit)
                if action != "verify":
                    check_cancel(cancel)
                    _write_json(root / "active.json", library.activation(selected))
                    _prune(root, selected, previous=old)
    except Timeout as exc:
        raise ValueError("Another component operation is running.") from exc
    except zipfile.BadZipFile as exc:
        raise ValueError("Invalid component archive.") from exc
    emit({"type": "component_done", "action": action, "key": key})
