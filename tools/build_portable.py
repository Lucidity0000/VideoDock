"""Build local Windows folders offline. Never overwrite a previous portable build."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import tomllib
import zipfile
from importlib.metadata import distribution
from importlib.util import find_spec
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
TOOLS = ("deno.exe", "ffprobe.exe", "ffmpeg.exe", "yt-dlp.exe", "ffmpeg-LICENSE")
WORKER_MODULES = """
__init__ additional_captions caption_models caption_pipeline captions component_install component_runtime
components cuda_runtime dependencies drive engine inference_client inference_worker languages media memory_policy
models processes subtitles transcription translation updater windows_job worker
""".split()


def windows_icon(path):
    """Use the desktop mark at multiple shell sizes without an image library."""
    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtGui import QGuiApplication, QIcon
    from PySide6.QtSvg import QSvgRenderer

    app = QGuiApplication.instance() or QGuiApplication(["VideoDock", "-platform", "offscreen"])
    source = str(ROOT / "videodock" / "assets" / "mark.svg")
    if not QSvgRenderer(source).isValid():
        raise RuntimeError("Cannot read the VideoDock SVG mark.")
    mark = QIcon(source)
    sizes = (16, 24, 32, 48, 64, 128, 256)
    index, images = bytearray(), bytearray()
    for size in sizes:
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        if not mark.pixmap(size, size).save(buf, "PNG"):
            raise RuntimeError("Qt could not render the VideoDock icon.")
        data = bytes(buf.data())
        offset = 6 + len(sizes) * 16 + len(images)
        index.extend(struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(data), offset))
        images.extend(data)
    path.write_bytes(struct.pack("<HHH", 0, 1, len(sizes)) + index + images)
    app.processEvents()


def run(args, log, env, *, timeout=1800):
    with log.open("w", encoding="utf-8") as stream:
        result = subprocess.run(args, cwd=ROOT, env=env, stdout=stream, stderr=subprocess.STDOUT, timeout=timeout)
    if result.returncode:
        print("\n".join(log.read_text(encoding="utf-8", errors="replace").splitlines()[-35:]), flush=True)
        raise SystemExit(f"Step exited with {result.returncode}. See {log}")


def freeze(python, work, output, args, logs, env):
    print(f"Building {work.name}...", flush=True)
    run([python, "-m", "PyInstaller", "--distpath", output, "--workpath", work, *args],
        logs / f"{work.name}.log", env)


def install_verified_folder(app, target):
    # Windows can briefly hold a just-executed image open. Never replace
    # an existing destination, including if another build wins the race.
    if target.exists():
        raise SystemExit(f"Refusing to replace {target}")
    for delay in (0.25, 0.5, 1, 2):
        try:
            app.rename(target)
            return
        except PermissionError:
            time.sleep(delay)
    shutil.copytree(app, target)


def build_environment(work):
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYINSTALLER_CONFIG_DIR": str(work / "cache"),
           "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "VIDEODOCK_DATA_DIR": str(work / "appdata")}
    # Keep unrelated OpenSSL, ICU and UCRT copies on the developer's PATH out of the release.
    windows = Path(os.environ["WINDIR"])
    base = Path(sys.base_prefix)
    env["PATH"] = os.pathsep.join(str(p) for p in
                                  (base, base / "DLLs", Path(sys.executable).parent, windows / "System32", windows))
    env.pop("VIDEODOCK_RESOURCE_DIR", None)
    env.pop("VIDEODOCK_INFERENCE_SOURCE", None)
    return env


def build_worker(target: Path):
    """Build an isolated interpreter with a closed module search path, without pip or ML."""
    base = Path(sys.base_prefix)
    # Desktop and worker use *the same* CPython build. Keep one set of native
    # modules and DLLs in _internal, with a private worker module search path.
    resources = target.parent.parent
    target.mkdir(parents=True)
    shutil.copy2(base / "LICENSE.txt", target / "LICENSE.txt")
    for name in ("python.exe", "python312.dll", "python3.dll", "vcruntime140.dll", "vcruntime140_1.dll"):
        shutil.copy2(base / name, resources / name)
    for path in (base / "DLLs").iterdir():
        if path.suffix in (".pyd", ".dll") and not path.name.startswith(("tk", "tcl", "_tk", "_test", "_ctypes_test")):
            shutil.copy2(path, resources / path.name)
    lib = base / "Lib"
    skip = {"site-packages", "test", "tkinter", "turtledemo", "idlelib", "venv", "ensurepip", "lib2to3"}
    with zipfile.ZipFile(target / "python312.zip", "w", zipfile.ZIP_DEFLATED, compresslevel=9) as bundle:
        for path in sorted(lib.iterdir()):
            if path.suffix == ".py" and path.name not in ("sitecustomize.py", "usercustomize.py"):
                bundle.write(path, path.name)
            elif path.is_dir() and path.name not in skip and (path / "__init__.py").is_file():
                for file in sorted(path.rglob("*.py")):
                    if "test" not in file.relative_to(lib).parts:
                        bundle.write(file, file.relative_to(lib))
    # Exclude site initialization, the working directory, PYTHONPATH and user-site packages.
    (resources / "python._pth").write_text(
        "vendor/worker-runtime/python312.zip\nvendor/worker-runtime\n.\n", encoding="ascii"
    )
    for module, dist in (("opencc", "opencc-python-reimplemented"), ("filelock", "filelock")):
        shutil.copytree(Path(find_spec(module).origin).parent, target / module,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        metadata = distribution(dist)
        for file in metadata.files:
            if file.parts[0].endswith(".dist-info") and file.name in ("METADATA", "LICENSE", "LICENSE.txt"):
                dest = target / file
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(metadata.locate_file(file), dest)
    source = ROOT / "videodock"
    (target / "videodock").mkdir()
    for name in [*(module + ".py" for module in WORKER_MODULES), "model_catalog.json", "component_catalog.json"]:
        shutil.copy2(source / name, target / "videodock" / name)


def freeze_desktop(work, logs, env, icon):
    freeze(sys.executable, work / "desktop", work / "output",
           ["packaging/VideoDock.spec", "--", "--app-icon", icon], logs, env)
    return work / "output" / f"VideoDock-{VERSION}"


def build(target, work, logs):
    print(f"Building VideoDock {VERSION}", flush=True)
    env = build_environment(work)
    icon = work / "VideoDock.ico"
    windows_icon(icon)
    app = freeze_desktop(work, logs, env, icon)
    build_worker(app / "_internal/vendor/worker-runtime")
    if not (app / "videodock-cli.exe").is_file():
        raise SystemExit("Console entry point missing.")
    print("Checking all seven pages, CLI and local download...", flush=True)
    run([sys.executable, "tools/smoke_packaged.py", "--app-dir", app, "--output", logs / "smoke"],
        logs / "smoke.log", env, timeout=360)
    size = sum(p.stat().st_size for p in app.rglob("*") if p.is_file())
    install_verified_folder(app, target)
    result = {"version": VERSION, "profile": "modular", "target": str(target), "bytes": size,
              "gui_cli_worker_smoke": True}
    (logs / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(f"Ready  {target / 'VideoDock.exe'}  ({size / 2**20:,.1f} MiB)", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    if sys.platform != "win32" or sys.version_info[:2] != (3, 12) or struct.calcsize("P") != 8:
        parser.error("Run this build with Windows x64 CPython 3.12.")
    dist, scratch = ROOT / "dist", ROOT / "build"
    for folder in (dist, scratch):
        if not folder.resolve().is_relative_to(ROOT):
            parser.error("The build and dist directories must live in this workspace.")
        folder.mkdir(exist_ok=True)
    target = dist / f"VideoDock-{VERSION}"
    if target.exists() or target.resolve().parent != dist.resolve():
        parser.error(f"Choose a fresh build location. The output already exists or is invalid: {target}")
    if not all((ROOT / "vendor" / name).is_file() for name in TOOLS):
        parser.error("Run setup.ps1 first to install the verified desktop tools.")
    receipts = ROOT / ".test-artifacts" / "portable"
    receipts.mkdir(exist_ok=True, parents=True)
    logs = Path(tempfile.mkdtemp(prefix="windows-", dir=receipts))
    print(f"Build log  {logs}", flush=True)
    with tempfile.TemporaryDirectory(prefix="videodock-", dir=scratch) as folder:
        build(target, Path(folder), logs)


if __name__ == "__main__":
    main()
