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
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
RUNTIME_PYTHON = ROOT / ".venv-inference" / "Scripts" / "python.exe"
TOOLS = ("deno.exe", "ffprobe.exe", "ffmpeg.exe", "yt-dlp.exe", "ffmpeg-LICENSE")
LOCAL_ML = ("faster_whisper", "ctranslate2", "onnxruntime", "tokenizers", "av", "sentencepiece")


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
    env.pop("VIDEODOCK_RESOURCE_DIR", None)
    env.pop("VIDEODOCK_INFERENCE_SOURCE", None)
    return env


def freeze_worker(work, logs, env, icon, *, full):
    # A directory worker loads its DLLs directly. A one-file archive would unpack
    # the same dependencies to a fresh temporary directory on every queue job.
    args = ["--onedir", "--console", "--name", "VideoDockWorker", "--contents-directory", "worker-runtime",
            "--specpath", str(work), "--icon", str(icon), "--add-data", f"{ROOT / 'videodock/model_catalog.json'};videodock"]
    skipped = ["PySide6", "yt_dlp", "torch", "transformers", "transcribe_cpp"]
    if not full:
        skipped.extend(LOCAL_ML)
        skipped.extend(["huggingface_hub", "scipy", "numpy"])
    for module in skipped:
        args.extend(["--exclude-module", module])
    for module in ("opencc", *(LOCAL_ML if full else ())):
        args.extend(["--collect-all", module])
    freeze(sys.executable, work / "worker", work / "output", [*args, "run_worker.py"], logs, env)
    return work / "output" / "VideoDockWorker"


def freeze_desktop(work, logs, env, icon):
    freeze(sys.executable, work / "desktop", work / "output",
           ["packaging/VideoDock.spec", "--", "--portable", "--app-icon", icon], logs, env)
    return work / "output" / f"VideoDock-{VERSION}"


def build(profile, target, work, logs, desktop, icon):
    print(f"Building VideoDock {VERSION} ({profile})", flush=True)
    full = profile == "full"
    env = build_environment(work)
    worker = freeze_worker(work, logs, env, icon, full=full)
    app = work / "app"
    shutil.copytree(desktop, app)
    resources = app / "_internal"
    vendor = resources / "vendor"
    for name in ("VideoDockWorker.exe", "worker-runtime"):
        (worker / name).rename(vendor / name)
    if full:
        for name in ("cuda12", "llama"):
            source = ROOT / "vendor" / name
            destination = vendor / name
            destination.mkdir()
            for file in source.iterdir():
                if file.is_file() and file.suffix.lower() in {".dll", ".exe", ".txt", ".md"}:
                    shutil.copy2(file, destination / file.name)
        freeze(RUNTIME_PYTHON, work / "inference", vendor, ["packaging/VideoDockInferenceWorker.spec"], logs, env)
        executable = vendor / "inference" / "VideoDockInferenceWorker.exe"
        result = subprocess.run([executable], input='{"action":"capabilities"}' + "\n", capture_output=True,
                                text=True, encoding="utf-8", timeout=60, check=True, env=env)
        if not any(json.loads(line).get("value", {}).get("memory_controls") is True
                   for line in result.stdout.splitlines() if line.startswith("{")):
            raise SystemExit("Inference helper failed the memory controls check.")
    else:
        (resources / "LIGHTWEIGHT.txt").write_text(
            "The lightweight build omits local speech recognition and translation runtimes.\n"
            "Use the full build for those features. Both builds use the same VideoDock data.\n",
            encoding="utf-8",
        )
    if not (app / "videodock-cli.exe").is_file():
        raise SystemExit("Console entry point missing.")
    print("Checking all seven pages, CLI and local download...", flush=True)
    run([sys.executable, "tools/smoke_packaged.py", "--app-dir", app, "--output", logs / "smoke"],
        logs / "smoke.log", env, timeout=360)
    size = sum(p.stat().st_size for p in app.rglob("*") if p.is_file())
    install_verified_folder(app, target)
    result = {"version": VERSION, "profile": profile, "target": str(target), "bytes": size,
              "gui_cli_worker_smoke": True, "inference_memory_controls": full}
    (logs / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(f"Ready  {target / 'VideoDock.exe'}  ({size / 2**20:,.1f} MiB)", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=("lightweight", "full", "both"), default="full")
    options = parser.parse_args()
    if sys.platform != "win32":
        parser.error("Run this build on Windows.")
    profiles = ("lightweight", "full") if options.profile == "both" else (options.profile,)
    dist, scratch = ROOT / "dist", ROOT / "build"
    for folder in (dist, scratch):
        if not folder.resolve().is_relative_to(ROOT):
            parser.error("The build and dist directories must live in this workspace.")
        folder.mkdir(exist_ok=True)
    targets = {p: dist / f"VideoDock-{VERSION}-{p.capitalize()}" for p in profiles}
    for path in targets.values():
        if path.exists() or path.resolve().parent != dist.resolve():
            parser.error(f"Choose a fresh build location. The output already exists or is invalid: {path}")
    if not all((ROOT / "vendor" / name).is_file() for name in TOOLS):
        parser.error("Run setup.ps1 first to install the verified desktop tools.")
    if "full" in profiles and (not RUNTIME_PYTHON.is_file() or
                               not all((ROOT / "vendor" / name).is_dir() for name in ("cuda12", "llama"))):
        parser.error("Run setup.ps1 without -Lightweight to prepare the additional runtimes.")
    receipts = ROOT / ".test-artifacts" / "portable"
    receipts.mkdir(exist_ok=True, parents=True)
    logs = Path(tempfile.mkdtemp(prefix="windows-", dir=receipts))
    print(f"Build log  {logs}", flush=True)
    with tempfile.TemporaryDirectory(prefix="videodock-", dir=scratch) as folder:
        work = Path(folder)
        icon = work / "VideoDock.ico"
        windows_icon(icon)
        desktop = freeze_desktop(work, logs, build_environment(work), icon)
        for profile, path in targets.items():
            (work / profile).mkdir()
            (logs / profile).mkdir()
            build(profile, path, work / profile, logs / profile, desktop, icon)


if __name__ == "__main__":
    main()
