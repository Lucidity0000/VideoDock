"""Placement policies shared with the isolated helper; no ML or Qt imports."""

PLACEMENT_FIELDS = ("gpu_offload", "gpu_layers", "vram_budget_mb", "ram_budget_mb")


def placement_options(settings):
    return {key: getattr(settings, key) for key in PLACEMENT_FIELDS}


def placement_key(settings):
    return tuple(getattr(settings, key) for key in PLACEMENT_FIELDS)


def custom_placement(settings):
    return placement_key(settings) != ("auto", -1, 0, 0)


def placement_limit(available, requested_mb, reserve):
    available = max(1, available - reserve)
    return min(available, requested_mb * 1024**2) if requested_mb else available


def tensor_memory(available_gpu, available_ram, options):
    return {0: placement_limit(available_gpu, options.get("vram_budget_mb", 0), 1536 * 1024**2),
            "cpu": placement_limit(available_ram, options.get("ram_budget_mb", 0), 3 * 1024**3)}


def cuda_free_mb():
    """Use the CUDA driver's accounting, which differs from nvidia-smi under WDDM."""
    import ctypes
    import os

    driver = ctypes.WinDLL("nvcuda.dll") if os.name == "nt" else ctypes.CDLL("libcuda.so.1")
    device, context = ctypes.c_int(), ctypes.c_void_p()
    free, total = ctypes.c_size_t(), ctypes.c_size_t()
    driver.cuInit.argtypes = [ctypes.c_uint]
    driver.cuDeviceGet.argtypes = [ctypes.POINTER(ctypes.c_int), ctypes.c_int]
    driver.cuDevicePrimaryCtxRetain.argtypes = [ctypes.POINTER(ctypes.c_void_p), ctypes.c_int]
    driver.cuCtxPushCurrent_v2.argtypes = [ctypes.c_void_p]
    driver.cuCtxPopCurrent_v2.argtypes = [ctypes.POINTER(ctypes.c_void_p)]
    driver.cuDevicePrimaryCtxRelease_v2.argtypes = [ctypes.c_int]
    driver.cuMemGetInfo_v2.argtypes = [ctypes.POINTER(ctypes.c_size_t), ctypes.POINTER(ctypes.c_size_t)]

    def check(result):
        if result:
            raise ValueError(f"Cannot query CUDA memory (driver status {result}). Use automatic memory or choose CPU.")

    check(driver.cuInit(0))
    check(driver.cuDeviceGet(ctypes.byref(device), 0))
    check(driver.cuDevicePrimaryCtxRetain(ctypes.byref(context), device))
    pushed = False
    try:
        check(driver.cuCtxPushCurrent_v2(context))
        pushed = True
        check(driver.cuMemGetInfo_v2(ctypes.byref(free), ctypes.byref(total)))
        return free.value / 1024**2
    finally:
        if pushed:
            previous = ctypes.c_void_p()
            driver.cuCtxPopCurrent_v2(ctypes.byref(previous))
        driver.cuDevicePrimaryCtxRelease_v2(device)


def llama_placement(device, options, free_mb=None):
    layers = options.get("gpu_layers", -1)
    if device == "cpu" or layers == 0:
        return "cpu", ["--device", "none", "-ngl", "0", "--fit", "off", "--no-op-offload"]
    if options.get("gpu_offload") == "gpu_only":
        return "cuda", ["--device", "CUDA0", "-ngl", "all", "--fit", "off"]
    if layers > 0:
        return "cuda", ["--device", "CUDA0", "-ngl", str(layers), "--fit", "off"]
    budget = options.get("vram_budget_mb", 0)
    if budget and free_mb is None:
        raise ValueError("Cannot read free NVIDIA VRAM to apply the placement budget. Use automatic memory or choose CPU.")
    # Reserve a small margin for changes between the probe context and the server context.
    margin = max(256, int(free_mb - budget) + 64) if budget else 1024
    return "cuda", ["--device", "CUDA0", "-ngl", "auto", "--fit", "on", "--fit-target", str(margin)]
