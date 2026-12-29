"""Read-only resource counters for this process and its complete worker tree."""

from __future__ import annotations

import os
import re
import sys
import time
from collections import defaultdict
from pathlib import Path


def descendants(parents, root):
    children = defaultdict(list)
    for pid, parent in parents.items():
        children[parent].append(pid)
    found, pending = {root}, [root]
    while pending:
        for pid in children[pending.pop()]:
            if pid not in found:
                found.add(pid)
                pending.append(pid)
    return found


def process_snapshot():
    if os.name != "nt":
        result = {}
        ticks, page = os.sysconf("SC_CLK_TCK"), os.sysconf("SC_PAGE_SIZE")
        for folder in Path("/proc").iterdir():
            if not folder.name.isdigit():
                continue
            try:
                values = (folder / "stat").read_text().rsplit(")", 1)[1].split()
                result[int(folder.name)] = {"parent": int(values[1]), "created": int(values[19]),
                    "cpu": (int(values[11]) + int(values[12])) / ticks, "ram": int(values[21]) * page}
            except (OSError, ValueError, IndexError):
                pass
        return result
    import ctypes
    from ctypes import wintypes as wt

    class Entry(ctypes.Structure):
        _fields_ = [("size", wt.DWORD), ("usage", wt.DWORD), ("pid", wt.DWORD), ("heap", ctypes.c_size_t),
                    ("module", wt.DWORD), ("threads", wt.DWORD), ("parent", wt.DWORD),
                    ("priority", wt.LONG), ("flags", wt.DWORD), ("executable", wt.WCHAR * 260)]

    class Memory(ctypes.Structure):
        _fields_ = [("size", wt.DWORD), ("faults", wt.DWORD),
                    *[(key, ctypes.c_size_t) for key in ("peak", "working", "peak_paged", "paged", "peak_nonpaged", "nonpaged", "pagefile", "peak_pagefile")]]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateToolhelp32Snapshot.argtypes = [wt.DWORD, wt.DWORD]
    kernel.CreateToolhelp32Snapshot.restype = wt.HANDLE
    kernel.Process32FirstW.argtypes = [wt.HANDLE, ctypes.POINTER(Entry)]
    kernel.Process32NextW.argtypes = [wt.HANDLE, ctypes.POINTER(Entry)]
    kernel.CloseHandle.argtypes = [wt.HANDLE]
    kernel.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
    kernel.OpenProcess.restype = wt.HANDLE
    kernel.GetProcessTimes.argtypes = [wt.HANDLE, *([ctypes.POINTER(wt.FILETIME)] * 4)]
    kernel.K32GetProcessMemoryInfo.argtypes = [wt.HANDLE, ctypes.POINTER(Memory), wt.DWORD]
    handle = kernel.CreateToolhelp32Snapshot(2, 0)
    if handle == ctypes.c_void_p(-1).value:
        raise OSError("Cannot enumerate application processes.")
    result = {}
    try:
        entry = Entry()
        entry.size = ctypes.sizeof(entry)
        more = kernel.Process32FirstW(handle, ctypes.byref(entry))
        while more:
            result[entry.pid] = {"parent": entry.parent}
            more = kernel.Process32NextW(handle, ctypes.byref(entry))
    finally:
        kernel.CloseHandle(handle)
    owned = descendants({pid: item["parent"] for pid, item in result.items()}, os.getpid())
    for pid in owned:
        process = kernel.OpenProcess(0x1000, False, pid)
        if not process:
            continue
        try:
            created, exited, system, user = (wt.FILETIME() for _ in range(4))
            if kernel.GetProcessTimes(process, ctypes.byref(created), ctypes.byref(exited), ctypes.byref(system), ctypes.byref(user)):
                def ticks(value):
                    return ((value.dwHighDateTime << 32) | value.dwLowDateTime) / 10_000_000
                result[pid].update(created=ticks(created), cpu=ticks(system) + ticks(user))
            memory = Memory()
            memory.size = ctypes.sizeof(memory)
            if kernel.K32GetProcessMemoryInfo(process, ctypes.byref(memory), memory.size):
                result[pid]["ram"] = memory.working
        finally:
            kernel.CloseHandle(process)
    return result


def aggregate_gpu(engine_rows, memory_rows, pids):
    """Busiest engine across owned processes; deduplicate PDH instance aliases."""
    engines, memories = {}, {}
    for rows, target in ((engine_rows, engines), (memory_rows, memories)):
        for name, value in rows or []:
            match = re.match(r"pid_(\d+)_(.+)", name)
            if not match or int(match[1]) not in pids:
                continue
            key = (int(match[1]), match[2].split("#", 1)[0])
            target[key] = max(target.get(key, 0), max(0, value))
    combined = defaultdict(float)
    for (_, engine), value in engines.items():
        combined[engine] += value
    return {"gpu": min(100, max(combined.values(), default=0)) if engine_rows is not None else None,
            "vram": sum(memories.values()) if memory_rows is not None else None}


class WindowsGpuCounters:
    def __init__(self):
        import ctypes
        from ctypes import wintypes as wt
        self.ct, self.wt = ctypes, wt
        self.api = ctypes.WinDLL("pdh")
        self.api.PdhOpenQueryW.argtypes = [wt.LPCWSTR, ctypes.c_size_t, ctypes.POINTER(wt.HANDLE)]
        self.api.PdhAddEnglishCounterW.argtypes = [wt.HANDLE, wt.LPCWSTR, ctypes.c_size_t, ctypes.POINTER(wt.HANDLE)]
        self.api.PdhCollectQueryData.argtypes = [wt.HANDLE]
        self.api.PdhCloseQuery.argtypes = [wt.HANDLE]
        self.api.PdhGetFormattedCounterArrayW.argtypes = [wt.HANDLE, wt.DWORD, ctypes.POINTER(wt.DWORD), ctypes.POINTER(wt.DWORD), ctypes.c_void_p]
        self.query = wt.HANDLE()
        self.handles = {}
        if self.api.PdhOpenQueryW(None, 0, ctypes.byref(self.query)):
            raise OSError("GPU process counters are unavailable.")
        for key, path in (("engine", r"\GPU Engine(*)\Utilization Percentage"), ("memory", r"\GPU Process Memory(*)\Dedicated Usage")):
            counter = wt.HANDLE()
            if not self.api.PdhAddEnglishCounterW(self.query, path, 0, ctypes.byref(counter)):
                self.handles[key] = counter

    def values(self, key):
        ct, wt = self.ct, self.wt
        counter = self.handles.get(key)
        if counter is None:
            return None

        class Value(ct.Structure):
            _fields_ = [("status", wt.DWORD), ("number", ct.c_double)]

        class Item(ct.Structure):
            _fields_ = [("name", wt.LPWSTR), ("value", Value)]

        size, count = wt.DWORD(), wt.DWORD()
        self.api.PdhGetFormattedCounterArrayW(counter, 0x200, ct.byref(size), ct.byref(count), None)
        if not size.value or size.value > 64 * 1024 * 1024:
            return None
        buffer = ct.create_string_buffer(size.value)
        if self.api.PdhGetFormattedCounterArrayW(counter, 0x200, ct.byref(size), ct.byref(count), buffer):
            return None
        items = ct.cast(buffer, ct.POINTER(Item))
        return [(items[i].name, items[i].value.number) for i in range(count.value) if items[i].value.status in (0, 1)]

    def sample(self, pids):
        if self.api.PdhCollectQueryData(self.query):
            return {"gpu": None, "vram": None}
        return aggregate_gpu(self.values("engine"), self.values("memory"), pids)

    def close(self):
        if getattr(self, "query", None):
            self.api.PdhCloseQuery(self.query)
            self.query = None

    def __del__(self):
        if not sys.is_finalizing():
            self.close()


class ProcessSampler:
    def __init__(self):
        self.previous = {}
        self.instant = None
        self.gpu_counters = None

    def sample(self):
        processes = process_snapshot()
        parents = {pid: item["parent"] for pid, item in processes.items()}
        for pid, item in processes.items():
            parent = processes.get(item["parent"], {})
            if "created" in item and "created" in parent and item["created"] < parent["created"]:
                parents[pid] = -1  # The original parent exited and its PID was reused.
        pids = descendants(parents, os.getpid())
        now = time.monotonic()
        elapsed = now - self.instant if self.instant is not None else None
        current = {pid: dict(item) for pid, item in processes.items() if pid in pids and "cpu" in item}
        delta = sum(max(0, item["cpu"] - self.previous[pid]["cpu"]) for pid, item in current.items()
                    if pid in self.previous and item.get("created") == self.previous[pid].get("created"))
        cpu = min(100, delta / elapsed / (os.cpu_count() or 1) * 100) if elapsed and current else None
        self.previous, self.instant = current, now
        memory = [item["ram"] for pid, item in processes.items() if pid in pids and "ram" in item]
        data = {"cpu": cpu, "ram": sum(memory) if memory else None, "pids": sorted(pids),
                "sampled_processes": len(current), "gpu": None, "vram": None}
        if os.name == "nt":
            try:
                if self.gpu_counters is None:
                    self.gpu_counters = WindowsGpuCounters()
                data.update(self.gpu_counters.sample(pids))
            except OSError:
                pass
        return data
