"""Small read-only system sampler; never imports an inference runtime."""

from __future__ import annotations

import atexit
import csv
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

from PySide6.QtCore import QTimer, Signal
from PySide6.QtWidgets import QLabel, QSizePolicy

from .dependencies import subprocess_flags
from .i18n import tr
from .process_resources import ProcessSampler

_snapshot_locks = {scope: threading.Lock() for scope in ("system", "application")}
_snapshot_cache = {}
_application_sampler = None
_sampling_shutdown = False
_sample_threads = set()
_thread_lock = threading.Lock()


def shutdown_resource_sampling():
    """Finish probes before PySide/Windows providers are torn down at exit."""
    global _sampling_shutdown
    _sampling_shutdown = True
    with _thread_lock:
        pending = list(_sample_threads)
    deadline = time.monotonic() + 6
    for thread in pending:
        thread.join(timeout=max(0, deadline - time.monotonic()))
    with _thread_lock:
        settled = not any(thread.is_alive() for thread in _sample_threads)
    if settled and _application_sampler is not None and _application_sampler.gpu_counters is not None:
        _application_sampler.gpu_counters.close()


atexit.register(shutdown_resource_sampling)


def resource_snapshot(scope, *, wait=False):
    """Share one bounded sampling operation across open windows of this process."""
    global _application_sampler
    lock = _snapshot_locks[scope]
    if not lock.acquire(blocking=wait):
        cached = _snapshot_cache.get(scope)
        return cached[1] if cached else {}
    try:
        cached = _snapshot_cache.get(scope)
        if cached and time.monotonic() - cached[0] < 1.5:
            return cached[1]
        if scope == "application":
            if _application_sampler is None:
                _application_sampler = ProcessSampler()
            try:
                data = _application_sampler.sample()
            except (OSError, ValueError, KeyError):
                data = {}
        else:
            data = {}
            for key, callback in (("cpu", cpu_times), ("ram", system_memory), ("gpus", gpu_snapshot)):
                try:
                    data[key] = callback()
                except (OSError, ValueError, KeyError, subprocess.TimeoutExpired):
                    data[key] = None
        _snapshot_cache[scope] = (time.monotonic(), data)
        return data
    finally:
        lock.release()


def system_memory():
    """Return physical total/available bytes without a third-party GUI dependency."""
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        class Memory(ctypes.Structure):
            _fields_ = [("length", wintypes.DWORD), ("load", wintypes.DWORD),
                        *[(name, ctypes.c_ulonglong) for name in ("total", "available", "page_total", "page_available", "virtual_total", "virtual_available", "extended")]]

        memory = Memory()
        memory.length = ctypes.sizeof(memory)
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(memory)):
            raise OSError("Cannot read system memory")
        return memory.total, memory.available
    values = {line.split(":")[0]: int(line.split()[1]) * 1024 for line in Path("/proc/meminfo").read_text().splitlines()}
    return values["MemTotal"], values["MemAvailable"]


def cpu_times():
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        idle, kernel, user = wintypes.FILETIME(), wintypes.FILETIME(), wintypes.FILETIME()
        if not ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
            raise OSError("Cannot read CPU times")
        def ticks(value):
            return (value.dwHighDateTime << 32) | value.dwLowDateTime
        return ticks(idle), ticks(kernel) + ticks(user)
    values = list(map(int, Path("/proc/stat").read_text().splitlines()[0].split()[1:9]))
    return values[3] + values[4], sum(values)


def gpu_snapshot():
    binary = shutil.which("nvidia-smi")
    if not binary and os.name == "nt":
        candidate = Path(os.environ.get("WINDIR", "C:/Windows")) / "System32/nvidia-smi.exe"
        binary = str(candidate) if candidate.is_file() else None
    if not binary:
        return []
    result = subprocess.run([binary, "--query-gpu=index,name,utilization.gpu,memory.used,memory.total", "--format=csv,noheader,nounits"],
                            capture_output=True, text=True, timeout=2, **subprocess_flags())
    if result.returncode:
        return []
    rows = []
    for row in csv.reader(result.stdout.splitlines()):
        if len(row) != 5:
            continue
        def number(value):
            try:
                return float(value)
            except ValueError:
                return None
        rows.append(dict(index=row[0].strip(), name=row[1].strip(), gpu=number(row[2]),
                         used_mb=number(row[3]), total_mb=number(row[4])))
    return rows


class ResourceMonitor(QLabel):
    sampled = Signal(dict)

    def __init__(self, parent=None, *, scope="system"):
        name = tr("System") if scope == "system" else "VideoDock"
        super().__init__(f"{name} · CPU — · RAM — · GPU — · VRAM —", parent)
        self.setObjectName("muted")
        self.scope = scope
        self.setAccessibleName(tr("Live system CPU RAM GPU and VRAM usage" if scope == "system"
                                  else "Live VideoDock CPU RAM GPU and VRAM usage"))
        self.setWordWrap(True)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.previous = None
        self.busy = False
        self.generation = 0
        self.enabled = False
        self.pending_sample = None
        self.timer = QTimer(self)
        self.timer.setInterval(2000)
        self.timer.timeout.connect(self.sample)
        self.sampled.connect(self.display)

    def showEvent(self, event):
        super().showEvent(event)
        self.enabled = True
        self.timer.start()
        self.sample()

    def hideEvent(self, event):
        self.enabled = False
        self.generation += 1
        self.timer.stop()
        super().hideEvent(event)

    def sample(self):
        if self.pending_sample is not None:
            generation, data = self.pending_sample
            self.pending_sample = None
            if self.enabled and self.generation == generation and not _sampling_shutdown:
                self.display(data)
        if self.busy or not self.isVisible() or _sampling_shutdown:
            return
        self.busy = True
        generation = self.generation
        def read():
            try:
                data = resource_snapshot(self.scope)
                if not _sampling_shutdown and self.enabled and self.generation == generation:
                    # Hand data back to the GUI timer. A Python probe thread
                    # must never create/emit Qt objects during interpreter exit.
                    self.pending_sample = (generation, data)
            finally:
                self.busy = False
        thread = threading.Thread(target=read, daemon=True)
        with _thread_lock:
            _sample_threads.difference_update(thread for thread in list(_sample_threads) if not thread.is_alive())
            _sample_threads.add(thread)
        thread.start()

    def display(self, data):
        self.busy = False
        if self.scope == "application":
            cpu = f"CPU {data['cpu']:.0f}%" if data.get("cpu") is not None else "CPU —"
            ram = f"RAM {data['ram'] / 1024**3:.2f} GiB" if data.get("ram") is not None else tr("RAM unavailable")
            gpu = f"GPU {data['gpu']:.0f}%" if data.get("gpu") is not None else tr("GPU unavailable")
            vram = f"VRAM {data['vram'] / 1024**3:.2f} GiB" if data.get("vram") is not None else tr("VRAM unavailable")
            self.setText("VideoDock · " + " · ".join((cpu, ram, gpu, vram)))
            self.setToolTip(tr("Application usage includes the GUI and all descendant workers, including speech, translation and GPU helpers. CPU is a percentage of total computer capacity. RAM sums working sets (shared pages can be counted more than once). GPU shows the busiest owned engine; VRAM is driver-reported dedicated memory. Unavailable counters are shown explicitly.")
                            + "\n" + tr("Sampled processes: {0}", data.get("sampled_processes", 0))
                            + "\nPIDs: " + ", ".join(map(str, data.get("pids", []))))
            return
        cpu = "CPU —"
        current = data.get("cpu")
        if current and self.previous:
            idle, total = current[0] - self.previous[0], current[1] - self.previous[1]
            if total > 0:
                cpu = f"CPU {max(0, min(100, 100 * (1 - idle / total))):.0f}%"
        self.previous = current
        ram = "RAM unavailable"
        if data.get("ram"):
            total, available = data["ram"]
            ram = f"RAM {(total - available) / 1024**3:.1f}/{total / 1024**3:.1f} GiB"
        gpus = data.get("gpus") or []
        values, tips = [], []
        for gpu in gpus:
            load = f"{gpu['gpu']:.0f}%" if gpu["gpu"] is not None else "unavailable"
            memory = f"{gpu['used_mb'] / 1024:.1f}/{gpu['total_mb'] / 1024:.1f} GiB" if gpu["used_mb"] is not None and gpu["total_mb"] else "unavailable"
            values.append(f"GPU {gpu['index']} {load} · VRAM {memory}")
            tips.append(gpu["name"])
        self.setText(tr("System") + " · " + " · ".join([cpu, ram, *(values or ["GPU / VRAM unavailable"])]))
        self.setToolTip(tr("System-wide usage, sampled every 2 seconds. GPU monitoring requires NVIDIA nvidia-smi.\n"
                        + self.text() + "\n" + "\n".join(tips)))
