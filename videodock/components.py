"""Optional Windows engines. Reading the catalog never imports an AI library or starts a transfer."""

from __future__ import annotations

import json
import os
import sys
from functools import lru_cache
from importlib.util import find_spec
from pathlib import Path

from .dependencies import data_directory, resource_directory

# Each family has one active build. An accelerated build can still run on CPU.
FAMILIES = {
    "cpu": ("cpu", "nvidia"),
    "index": ("index", "index-cuda"),
    "qwen": ("qwen", "qwen-cuda"),
    "transformers": ("transformers", "transformers-cuda"),
}
TITLES = {
    "cpu": "Speech & translation",
    "index": "Index · GGUF",
    "qwen": "Qwen · GGUF",
    "transformers": "Transformers",
}
VARIANTS = {key: family for family, keys in FAMILIES.items() for key in keys}
NEEDS_SPEECH = {"qwen", "transformers"}


def bundled_python(resources: Path) -> Path:
    return resources / "python.exe"


@lru_cache(maxsize=1)
def compatible():
    import sysconfig

    return sys.platform == "win32" and sys.version_info[:2] == (3, 12) and sysconfig.get_platform() == "win-amd64"


def managed():
    """Leave earlier frozen editions and developer environments usable in place."""
    if getattr(sys, "frozen", False):
        return bundled_python(resource_directory()).is_file()
    if not compatible() or os.environ.get("VIDEODOCK_COMPONENT_MODE") == "preinstalled":
        return False
    return (os.environ.get("VIDEODOCK_COMPONENT_MODE") == "managed"
            or (Path(sys.prefix) / "python._pth").is_file()
            or (Path(sys.prefix) / "videodock-modular").is_file()
            or find_spec("faster_whisper") is None)


@lru_cache(maxsize=1)
def catalog():
    return json.loads(Path(__file__).with_name("component_catalog.json").read_text(encoding="utf-8"))


def storage():
    return data_directory() / "components" / "win64-py312-v1"


def package_path(root, name):
    return root / "packages" / catalog()["assets"][name]["sha256"][:24]


def package_names(variants):
    groups = catalog()["groups"]
    return tuple(dict.fromkeys(name for key in variants for name in groups[key]))


def activation(variants):
    return {"engines": sorted(variants),
            "packages": {name: catalog()["assets"][name]["sha256"] for name in package_names(sorted(variants))}}


def read_active(root=None):
    """Read only known engine names. Never use a path or URL from mutable app data."""
    root = root or storage()
    try:
        active = json.loads((root / "active.json").read_text(encoding="utf-8"))
        keys = active["engines"]
        if (not isinstance(keys, list) or not isinstance(active["packages"], dict)
                or any(key not in VARIANTS for key in keys)
                or len(keys) != len({VARIANTS[k] for k in keys})):
            raise ValueError
        return active
    except FileNotFoundError:
        return {"engines": [], "packages": {}}
    except (TypeError, KeyError, ValueError) as exc:
        raise ValueError("Invalid component record. Review the components folder.") from exc


def installed(root=None):
    """Read lightweight receipts only. Full file hashing is a separate, explicit operation."""
    root = root or storage()
    try:
        record = read_active(root)
        pins = record.get("packages", {})
        if not isinstance(pins, dict):
            return frozenset()
        assets = catalog()["assets"]
        keys = {key for key in record["engines"]
                if all(pins.get(name) == assets[name]["sha256"] and
                       (package_path(root, name) / "installed.json").is_file()
                       for name in catalog()["groups"][key])}
        if not keys.intersection(FAMILIES["cpu"]):
            keys = {key for key in keys if VARIANTS[key] not in NEEDS_SPEECH}
        return frozenset(keys)
    except (OSError, ValueError):
        return frozenset()


def title(key):
    family = VARIANTS[key]
    return TITLES[family] + (" · CPU" if key == family else " · NVIDIA")


def family_for(spec):
    if spec.get("format") == "GGUF":
        return "index" if spec["task"] == "translation" else "qwen"
    return "transformers" if spec.get("format") else "cpu"


def required(spec, cuda=False):
    return FAMILIES[family_for(spec)][int(cuda)]


def missing(spec, settings=None, *, active=None):
    keys = installed() if active is None else active
    strict = settings is not None and settings.caption_device == "cuda" and not settings.cpu_fallback
    cpu, gpu = FAMILIES[family_for(spec)]
    if gpu in keys or (cpu in keys and not strict):
        return ""
    return gpu if strict else cpu


def issue(model_id, settings=None, *, active=None):
    from . import dependencies
    from .caption_models import model_spec

    if not managed():
        return "" if dependencies.local_models_available() else dependencies.LOCAL_MODELS_NOTICE
    key = missing(model_spec(model_id), settings, active=active)
    return f"Install {title(key)} under Models → Components." if key else ""


def execution_device(spec, settings, emit):
    if settings.caption_device == "cuda" and managed() and required(spec, cuda=True) not in installed():
        if not settings.cpu_fallback:
            raise ValueError(f"Install {title(required(spec, cuda=True))} under Models → Components.")
        emit({"type": "warning", "message": "NVIDIA component not installed. Using CPU."})
        return "cpu"
    return settings.caption_device


def plan(keys, key, *, remove=False):
    """Return the final selections, keeping other engines and shared dependencies."""
    if key not in VARIANTS:
        raise ValueError("Unknown component.")
    family = VARIANTS[key]
    selected = set(keys)
    if remove:
        if key not in selected:
            raise ValueError("That component is not installed.")
        if family == "cpu" and any(VARIANTS[k] in NEEDS_SPEECH for k in selected):
            raise ValueError("Remove Qwen GGUF and Transformers before removing their shared speech components.")
        selected.remove(key)
    else:
        selected.difference_update(FAMILIES[family])
        selected.add(key)
        if family in NEEDS_SPEECH and not selected.intersection(FAMILIES["cpu"]):
            selected.add("cpu")
    return sorted(selected)


def download_size(key, root=None):
    root = root or storage()
    remaining = 0
    assets = catalog()["assets"]
    for name in package_names(plan([], key)):
        folder = package_path(root, name)
        if (folder / "installed.json").is_file():
            continue
        size = assets[name]["size"]
        try:
            partial = (root / "downloads" / (folder.name + ".part")).stat().st_size
            if partial < size:
                size -= partial
        except OSError:
            pass
        remaining += size
    return remaining


@lru_cache(maxsize=160)
def _package_size(path, modified, length):
    record = json.loads(path.read_text(encoding="utf-8"))
    if "bytes" in record:
        return int(record["bytes"])
    return sum(item[0] for item in record["files"].values())


def storage_usage(root=None):
    """Count each active package once. Skip model files and runtime caches."""
    root = root or storage()
    count = 0
    for name in package_names(installed(root)):
        path = package_path(root, name) / "installed.json"
        try:
            info = path.stat()
            count += _package_size(path, info.st_mtime_ns, info.st_size)
        except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError):
            continue
    return count


def describe(root=None):
    root = root or storage()
    active = installed(root)
    assets = catalog()["assets"]
    return [{"id": k, "title": title(k), "installed": k in active,
             "download_bytes": download_size(k, root),
             "total_bytes": sum(assets[n]["size"] for n in package_names(plan([], k)))}
            for k in VARIANTS]
