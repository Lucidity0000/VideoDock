"""Probe native application counters with owned CPU/RAM and optional CUDA children.

No models are downloaded or loaded. --gpu-python explicitly selects an existing
Torch/CUDA environment for a bounded 128 MiB allocation in a grandchild process.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--gpu-python", type=Path)
    parser.add_argument("--role", choices=("parent", "child", "gpu"), default="parent")
    args = parser.parse_args()
    output = args.output.resolve()
    stop = output / "stop"
    if args.role == "gpu":
        import torch
        if not torch.cuda.is_available():
            raise RuntimeError("The selected environment has no CUDA device.")
        tensor = torch.empty(128 * 1024**2, dtype=torch.uint8, device="cuda")
        tensor.fill_(7)
        torch.cuda.synchronize()
        (output / "gpu-ready.json").write_text(json.dumps({"pid": os.getpid(), "allocated_bytes": tensor.nbytes}))
        while not stop.exists():
            tensor.add_(1)
            torch.cuda.synchronize()
            time.sleep(.1)
        return
    from videodock.dependencies import subprocess_flags
    if args.role == "child":
        memory = bytearray(64 * 1024**2)
        grandchild = None
        try:
            if args.gpu_python:
                grandchild = subprocess.Popen([str(args.gpu_python), str(Path(__file__).resolve()),
                    "--output", str(output), "--role", "gpu"], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                    **subprocess_flags())
            (output / "child-ready.json").write_text(json.dumps({"pid": os.getpid(), "grandchild": grandchild.pid if grandchild else None}))
            while not stop.exists():
                memory[0] = (memory[0] + sum(range(20000))) % 256
                if grandchild and grandchild.poll() is not None:
                    raise RuntimeError(grandchild.stderr.read().decode("utf-8", "replace"))
                time.sleep(.005)
        finally:
            stop.touch()
            if grandchild:
                grandchild.wait(timeout=15)
        return
    output.mkdir(parents=True, exist_ok=False)
    os.environ["VIDEODOCK_DATA_DIR"] = str(output / "appdata")
    from videodock.process_resources import ProcessSampler
    from videodock.resources import cpu_times, gpu_snapshot, system_memory
    from videodock.windows_job import WindowsJob
    sampler = ProcessSampler()
    baseline = sampler.sample()
    child = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--output", str(output), "--role", "child",
                              *(["--gpu-python", str(args.gpu_python.resolve())] if args.gpu_python else [])],
                             stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, **subprocess_flags())
    lifetime = WindowsJob()
    lifetime.assign_pid(child.pid)
    samples = []
    try:
        deadline = time.monotonic() + 45
        ready = output / ("gpu-ready.json" if args.gpu_python else "child-ready.json")
        while not ready.exists() and time.monotonic() < deadline:
            if child.poll() is not None:
                raise RuntimeError(child.stderr.read().decode("utf-8", "replace"))
            time.sleep(.1)
        assert ready.exists(), "Owned resource fixture did not start."
        identities = json.loads((output / "child-ready.json").read_text())
        for _ in range(3):
            time.sleep(2)
            samples.append(sampler.sample())
        assert child.pid in samples[-1]["pids"]
        assert samples[-1]["ram"] > baseline["ram"] + 32 * 1024**2
        if args.gpu_python:
            assert identities["grandchild"] in samples[-1]["pids"]
            assert samples[-1]["vram"] is not None and samples[-1]["vram"] >= 128 * 1024**2
            assert samples[-1]["gpu"] is not None
        report = {"baseline": baseline, "samples": samples, "owned_workers": identities,
                  "system": {"cpu_times": cpu_times(), "ram": system_memory(), "gpus": gpu_snapshot()},
                  "model_downloads": False, "model_inference": False, "gpu_allocation_fixture": bool(args.gpu_python)}
    finally:
        stop.touch()
        child.wait(timeout=20)
        lifetime.close()
    time.sleep(.2)
    report["after_cleanup"] = sampler.sample()
    assert child.pid not in report["after_cleanup"]["pids"]
    (output / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({"passed": True, "report": str(output / 'report.json')}))


if __name__ == "__main__":
    main()
