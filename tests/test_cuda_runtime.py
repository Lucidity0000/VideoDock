import hashlib
import json
import os
import threading
from pathlib import Path

import pytest

from videodock import cuda_runtime, inference_client, inference_worker
from videodock.processes import Cancelled


@pytest.fixture
def developer(tmp_path, monkeypatch):
    for key in list(os.environ):
        if key.startswith("CUDA_PATH") or key in {"VIDEODOCK_INFERENCE_SOURCE", "VIDEODOCK_SYSTEM_CUDA"}:
            monkeypatch.delenv(key)
    monkeypatch.setattr(cuda_runtime, "developer_runtime", lambda: True)
    monkeypatch.setattr(cuda_runtime, "resource_directory", lambda: tmp_path)
    monkeypatch.setattr(inference_client, "resource_directory", lambda: tmp_path)
    monkeypatch.setattr(inference_worker, "resource_directory", lambda: tmp_path)
    monkeypatch.setattr(cuda_runtime.components, "managed", lambda: False)
    return tmp_path


def touch(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch()
    return path


def test_cublas12_uses_matching_toolkit_then_project(developer, monkeypatch):
    import ctypes.util

    monkeypatch.setattr(ctypes.util, "find_library", lambda _: "activated")
    monkeypatch.setenv("CUDA_PATH", str(developer / "v13.5"))
    monkeypatch.setenv("CUDA_PATH_V12_9", str(developer / "v12.9"))
    system, vendor = developer / "v12.9/bin", developer / "vendor/cuda12"
    for folder in (system, vendor):
        touch(folder / "cublas64_12.dll")
    touch(vendor / "cublasLt64_12.dll")
    assert next(cuda_runtime.cublas12_candidates()) == str(vendor / "cublas64_12.dll")
    touch(system / "cublasLt64_12.dll")
    assert list(cuda_runtime.cublas12_candidates()) == [
        str(system / "cublas64_12.dll"), str(vendor / "cublas64_12.dll"), "activated",
    ]
    monkeypatch.setattr(cuda_runtime, "developer_runtime", lambda: False)
    assert list(cuda_runtime.cublas12_candidates()) == ["activated"]


def test_index_requires_all_three_exact_files_and_checks_cancellation(developer, monkeypatch):
    monkeypatch.setenv("CUDA_PATH", str(developer / "v13.5"))
    monkeypatch.setenv("CUDA_PATH_V13_4", str(developer / "v13.4"))
    monkeypatch.setenv("CUDA_PATH_V13_5", str(developer / "v13.5"))
    folder = developer / "v13.4/bin/x64"
    files = []
    for name in ("cudart64_13.dll", "cublas64_13.dll", "cublasLt64_13.dll"):
        touch(folder / name).write_bytes(b"good")
        touch(developer / "v13.5/bin/x64" / name).write_bytes(b"nope")
        files.append({"name": name, "size": 4, "sha256": hashlib.sha256(b"good").hexdigest()})
    lock = touch(developer / "packaging/inference-runtime.lock.json")
    lock.write_text(json.dumps([{"id": "llama-cudart", "files": files}]), encoding="utf-8")
    cancel = threading.Event()
    assert cuda_runtime.index_toolkit(cancel) == folder
    (folder / "cublasLt64_13.dll").write_bytes(b"nope")
    assert cuda_runtime.index_toolkit(cancel) is None
    cancel.set()
    with pytest.raises(Cancelled):
        cuda_runtime.index_toolkit(cancel)
    lock.write_text("[]", encoding="utf-8")
    assert cuda_runtime.index_toolkit(threading.Event()) is None


def test_index_launcher_is_opt_in_and_requires_source_helper(developer, monkeypatch):
    packaged = touch(developer / "vendor/inference/VideoDockInferenceWorker.exe")
    command = inference_client.inference_command
    launcher = touch(developer / "vendor/llama/videodock-system-cuda.exe")
    assert command(index_cuda=True) == [str(packaged)]
    python = touch(developer / ".venv-inference/Scripts/python.exe")
    assert command() == [str(packaged)]
    assert command(index_cuda=True) == [str(python), "-m", "videodock.inference_worker"]
    assert cuda_runtime.system_cuda_launcher() == launcher
    monkeypatch.setenv("VIDEODOCK_SYSTEM_CUDA", "0")
    assert command(index_cuda=True) == [str(packaged)]
    monkeypatch.delenv("VIDEODOCK_SYSTEM_CUDA")
    monkeypatch.setattr(cuda_runtime, "developer_runtime", lambda: False)
    assert cuda_runtime.system_cuda_launcher() is None


@pytest.mark.parametrize("device", ["cpu", "cuda"])
def test_index_retries_stock_server_on_launcher_failure(developer, monkeypatch, device):
    stock = touch(developer / "vendor/llama/llama-server.exe")
    launcher = touch(stock.with_name("videodock-system-cuda.exe"))
    touch(developer / "model.gguf")
    calls = []

    def start(server, binary, args, toolkit=None):
        calls.append((binary, toolkit))
        if binary == launcher:
            raise OSError("launcher failed")
        server.log, server.memory_log = ["offloaded 2/2 layers"], []

    monkeypatch.setattr(inference_worker, "index_toolkit", lambda cancel: Path("toolkit"))
    monkeypatch.setattr(inference_worker.GGTranslationRuntime, "_start_server", start)
    runtime = inference_worker.GGTranslationRuntime({}, developer, device, threading.Event())
    expected = [(launcher, Path("toolkit"))] if device == "cuda" else []
    assert calls == [*expected, (stock, None)]
    assert "cuda_toolkit" not in runtime.info
