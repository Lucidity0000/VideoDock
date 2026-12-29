"""Windows CUDA selection for preinstalled development workers only."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from . import components
from .caption_models import verify_file
from .dependencies import resource_directory


def developer_runtime():
    return os.name == "nt" and not getattr(sys, "frozen", False) and not components.managed()


def toolkit_bins(major):
    keys = sorted((k for k in os.environ if k.startswith(f"CUDA_PATH_V{major}_")), reverse=True)
    seen = set()
    for key in [*keys, "CUDA_PATH"]:
        root = Path(os.environ.get(key, ""))
        if root.is_absolute() and root not in seen:
            seen.add(root)
            yield root / "bin" / "x64" if major >= 13 else root / "bin"


def cublas12_candidates():
    """CTranslate2 loads cuBLAS 12 by name, even on hosts with a newer toolkit."""
    if developer_runtime():
        for folder in (*toolkit_bins(12), resource_directory() / "vendor/cuda12"):
            if all((folder / name).is_file() for name in ("cublas64_12.dll", "cublasLt64_12.dll")):
                yield str(folder / "cublas64_12.dll")

    # Preserve the managed worker's activated library path and custom installations.
    import ctypes.util

    yield ctypes.util.find_library("cublas64_12") or "cublas64_12.dll"


def system_cuda_launcher():
    if developer_runtime() and os.environ.get("VIDEODOCK_SYSTEM_CUDA") != "0":
        launcher = resource_directory() / "vendor/llama/videodock-system-cuda.exe"
        if launcher.is_file():
            return launcher
    return None


def index_toolkit(cancel):
    """Use only the exact runtime tested with this llama.cpp distribution."""
    lock = resource_directory() / "packaging/inference-runtime.lock.json"
    try:
        assets = json.loads(lock.read_text(encoding="utf-8"))
        files = next(asset["files"] for asset in assets if asset["id"] == "llama-cudart")
        if {f["name"] for f in files} != {"cudart64_13.dll", "cublas64_13.dll", "cublasLt64_13.dll"}:
            return None
        for folder in toolkit_bins(13):
            if all(verify_file(folder / f["name"], f, cancel) for f in files):
                return folder
    except (OSError, ValueError, KeyError, TypeError, StopIteration):
        pass
    return None
