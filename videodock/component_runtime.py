"""Activate only the requested ABI-pinned payloads in a worker, never in the desktop."""

from __future__ import annotations

import os
import subprocess
import sys

from . import components
from .dependencies import data_directory, subprocess_flags

_dll_handles = []


def activate(family, *, candidate=None):
    """Select the active flavor, or a known candidate in an isolated installation probe."""
    if candidate:
        if candidate not in components.FAMILIES[family]:
            raise ValueError("Invalid component candidate.")
        key = candidate
    else:
        active = components.installed()
        key = next((k for k in components.FAMILIES[family] if k in active), None)
    os.environ["VIDEODOCK_COMPONENT_MODE"] = "managed"
    if not key:
        if family == "cpu":
            return  # Creator captions and existing subtitle tracks work on Core.
        raise ValueError(f"Install {components.TITLES[family]} under Models → Components.")
    # Do not leak CTranslate2's CUDA 12 DLLs into the PyTorch or llama.cpp helper.
    if family != "cpu":
        restore = os.environ.pop("VIDEODOCK_ORIGINAL_PATH", None)
        if restore is not None:
            os.environ["PATH"] = restore
    folders = []
    libraries = []
    root = components.storage()
    for name in components.package_names(components.plan([], key)):
        package = components.package_path(root, name)
        folder = package / "lib"
        if package.resolve() != package or folder.resolve() != folder or not folder.is_dir():
            raise ValueError(f"Repair {components.title(key)} under Models → Components.")
        if name.startswith("llama-"):
            libraries.append(str(folder))
        elif name.startswith(("cuda12-", "nvidia-")):
            libraries.extend(str(path) for path in (folder / "nvidia").glob("*/bin"))
        else:
            folders.append(str(folder))
    # Never execute wheel .pth files or use a shell to install modules.
    sys.path[:0] = folders
    if libraries and os.name == "nt":
        os.environ.setdefault("VIDEODOCK_ORIGINAL_PATH", os.environ.get("PATH", ""))
        os.environ["PATH"] = os.pathsep.join([*libraries, os.environ["VIDEODOCK_ORIGINAL_PATH"]])
        _dll_handles.extend(os.add_dll_directory(p) for p in libraries)
    os.environ["NUMBA_CACHE_DIR"] = str(data_directory() / "runtime-cache/numba")
    sys.dont_write_bytecode = True


def llama_server(key=None):
    cuda = key == "index-cuda" if key else "index-cuda" in components.installed()
    return components.package_path(components.storage(), "llama-cuda" if cuda else "llama-cpu") / "lib/llama-server.exe"


def probe(key):
    """Smoke-test native imports after extraction, before switching active versions."""
    family = components.VARIANTS[key]
    activate(family, candidate=key)
    if family == "cpu":
        import ctranslate2
        import sentencepiece
        from faster_whisper.vad import get_vad_model

        get_vad_model()
        sentencepiece.SentencePieceProcessor()
        ctranslate2.get_supported_compute_types("cpu")
        if key == "nvidia":
            from .translation import gpu_library_error

            if problem := gpu_library_error():
                raise ValueError(problem)
    elif family == "index":
        subprocess.run([str(llama_server(key)), "--version"], timeout=20, check=True, **subprocess_flags())
    elif family == "qwen":
        import transcribe_cpp

        if not any(str(device.device_type) == "cpu" for device in transcribe_cpp.backends()):
            raise ValueError("Qwen could not start its CPU backend.")
    else:
        import accelerate
        import torch
        from transformers import AutoProcessor, Qwen3_5ForConditionalGeneration

        if not (accelerate.__version__ and AutoProcessor and Qwen3_5ForConditionalGeneration and torch.ones(1).item()):
            raise ValueError("Transformers did not load.")


if __name__ == "__main__":
    probe(sys.argv[1])
