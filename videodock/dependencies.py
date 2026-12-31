from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from functools import lru_cache
from importlib.metadata import PackageNotFoundError, version
from importlib.util import find_spec
from pathlib import Path


def data_directory() -> Path:
    override = os.environ.get("ZIDO_DATA_DIR") or os.environ.get("VIDEODOCK_DATA_DIR")
    if override:
        return Path(override).expanduser().resolve()
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    current, previous = ("Zido", "VideoDock") if sys.platform in ("win32", "darwin") else ("zido", "videodock")
    # Reuse the whole profile, including its lock, model cache and saved paths.
    if not (base / current).exists() and (base / previous).is_dir():
        return base / previous
    return base / current


def database_path(root: Path) -> Path:
    current = root / "zido.sqlite3"
    previous = root / "videodock.sqlite3"
    return previous if not current.exists() and previous.is_file() else current


def resource_directory() -> Path:
    if os.environ.get("VIDEODOCK_RESOURCE_DIR"):
        return Path(os.environ["VIDEODOCK_RESOURCE_DIR"]).resolve()
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    if root.name == "worker-runtime" and (root.parent.parent / "python._pth").is_file():
        return root.parent.parent
    return root


def find_binary(name: str) -> str | None:
    suffix = ".exe" if sys.platform == "win32" else ""
    for root in [data_directory() / "bin", resource_directory() / "vendor", Path(sys.executable).parent]:
        candidate = root / (name + suffix)
        if candidate.is_file():
            return str(candidate)
    return shutil.which(name)


def subprocess_flags() -> dict:
    return {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}


@lru_cache(maxsize=4)
def _runtime_version(path, _modified_ns, _size):
    """Probe a given JS executable once per process, invalidating on replacement."""
    result = subprocess.run(
        [path, "--version"], capture_output=True, text=True, timeout=5, **subprocess_flags()
    )
    match = re.search(r"(\d+)\.(\d+)", result.stdout)
    return tuple(map(int, match.groups())) if match and result.returncode == 0 else ()


def runtime() -> tuple[str, str] | None:
    for name, minimum in [("deno", (2, 3)), ("node", (22, 0))]:
        path = find_binary(name)
        if not path:
            continue
        try:
            info = Path(path).stat()
            if _runtime_version(path, info.st_mtime_ns, info.st_size) >= minimum:
                return name, path
        except (OSError, subprocess.TimeoutExpired):
            pass
    return None


def engine_command() -> list[str]:
    updated = find_binary("yt-dlp")
    if updated:
        return [updated]
    if getattr(sys, "frozen", False):
        raise RuntimeError("Bundled yt-dlp is missing. Reinstall Zido or use Check engine update.")
    return [sys.executable, "-m", "yt_dlp"]


def packaged_worker_command(resources: Path, module="videodock.worker") -> list[str]:
    from .components import bundled_python

    host = bundled_python(resources)
    if host.is_file():
        return [str(host), "-I", "-B", "-X", "utf8", "-m", module]
    suffix = ".exe" if sys.platform == "win32" else ""
    return [str(resources / "vendor" / ("VideoDockWorker" + suffix))]


def worker_command() -> list[str]:
    if getattr(sys, "frozen", False):
        return packaged_worker_command(resource_directory())
    return [sys.executable, "-m", "videodock.worker"]


LOCAL_MODELS_NOTICE = "Run setup.ps1 or use the full build to enable local speech recognition and translation."


def local_models_available() -> bool:
    """Check the installation profile without importing any native inference libraries."""
    from . import components

    if components.managed():
        return bool(components.installed())
    if getattr(sys, "frozen", False):
        return not (resource_directory() / "LIGHTWEIGHT.txt").is_file()
    return all(find_spec(name) is not None for name in ("faster_whisper", "ctranslate2", "sentencepiece"))


def dependency_report() -> dict[str, str]:
    result = {}
    # A packaged GUI keeps ML libraries in its console worker to avoid Qt DLL conflicts.
    from . import components

    if components.managed():
        active = components.installed()
        result["Local captions"] = ", ".join(components.title(k) for k in sorted(active)) or "Optional · Models → Components"
    elif not local_models_available():
        result["Local captions"] = "Optional. Run setup.ps1 or use the full build for local speech and translation."
    elif getattr(sys, "frozen", False):
        result["Local captions"] = (
            "Bundled faster-whisper / CTranslate2 / Silero VAD (CPU INT8, optional NVIDIA CUDA 12)"
        )
    else:
        try:
            result["Local captions"] = (
                f"faster-whisper {version('faster-whisper')} / CTranslate2 {version('ctranslate2')}"
            )
        except PackageNotFoundError:
            result["Local captions"] = "Missing — install requirements.txt."
    for name in ["ffmpeg", "ffprobe"]:
        path = find_binary(name)
        result[name] = path or "Missing — place executable in vendor/ or install on PATH."
    js = runtime()
    result["JavaScript"] = f"{js[0]}: {js[1]}" if js else "Missing — install Deno 2.3+ or Node 22+."
    external = find_binary("yt-dlp")
    if external:
        result["yt-dlp"] = external
    else:
        try:
            result["yt-dlp"] = f"Python package {version('yt-dlp')}"
            result["EJS"] = version("yt-dlp-ejs")
        except PackageNotFoundError:
            result["yt-dlp / EJS"] = 'Missing — run pip install "yt-dlp[default]".'
    return result
