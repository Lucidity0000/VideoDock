"""Console entry point sharing the desktop store, lock and stage controller."""

from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import threading
from dataclasses import replace
from pathlib import Path


def parser():
    result = argparse.ArgumentParser(prog="videodock-cli", description="VideoDock command-line downloader")
    result.add_argument("--data-dir", type=Path, help="Separate app data directory (also VIDEODOCK_DATA_DIR)")
    result.add_argument("--json", action="store_true", help="Machine-readable JSON / JSON-lines progress")
    commands = result.add_subparsers(dest="command", required=True)
    from .components import VARIANTS

    components = commands.add_parser("components", help="Manage optional local engines without changing model files")
    actions = components.add_subparsers(dest="action", required=True)
    actions.add_parser("list", help="Show status and download sizes")
    actions.add_parser("clean", help="Clear unused packages and interrupted downloads")
    fetch = actions.add_parser("fetch", help="Download verified archives for offline installation")
    fetch.add_argument("key", choices=tuple(VARIANTS))
    fetch.add_argument("folder", type=Path)
    for name in ("install", "verify", "repair", "remove"):
        operation = actions.add_parser(name)
        operation.add_argument("key", choices=tuple(VARIANTS))
        if name in ("install", "repair"):
            operation.add_argument("--source", type=Path, help="Read pinned archives from this folder offline")
    preview = commands.add_parser("preview", help="Fetch video/playlist entries without queueing")
    preview.add_argument("urls", nargs="+")
    for name in ("add", "download"):
        add = commands.add_parser(name, help="Preview and queue links" if name == "add" else "Queue links and run their stages")
        add.add_argument("urls", nargs="+")
        add.add_argument("--destination", type=Path)
        add.add_argument("--format", choices=("mp4", "webm", "mp3", "m4a"))
        add.add_argument("--height", type=int)
        add.add_argument("--preset", help="Saved preset name or backup JSON path")
        add.add_argument("--allow-duplicates", action="store_true")
        add.add_argument("--no-playlist-folders", action="store_true")
        add.add_argument("--drive", action="store_true", help="Use the saved Google Drive upload configuration")
    jobs = commands.add_parser("jobs", help="List jobs and upload states")
    jobs.add_argument("--status")
    run = commands.add_parser("run", help="Run pending jobs; never downloads models automatically")
    run.add_argument("--stage", choices=("all", "download", "caption", "translation"), default="all")
    for name in ("retry", "cancel", "remove"):
        command = commands.add_parser(name, help=f"{name.capitalize()} selected jobs")
        command.add_argument("ids", nargs="+")
    preset = commands.add_parser("preset", help="Named settings presets and JSON backup/restore")
    actions = preset.add_subparsers(dest="action", required=True)
    actions.add_parser("list")
    for name in ("save", "apply", "delete"):
        actions.add_parser(name).add_argument("name")
    for name in ("export", "import"):
        actions.add_parser(name).add_argument("path", type=Path)
    drive = commands.add_parser("drive", help="Google Drive account and uploads")
    actions = drive.add_subparsers(dest="action", required=True)
    connect = actions.add_parser("connect")
    connect.add_argument("--client", type=Path, required=True, help="Google desktop OAuth client JSON")
    connect.add_argument("--folder", default="", help="Accessible folder ID; blank creates a VideoDock folder")
    connect.add_argument("--mode", choices=("backup", "destination"), default="backup")
    for name in ("status", "disconnect", "retry"):
        actions.add_parser(name)
    return result


def output(value, machine=False):
    if machine or not isinstance(value, str):
        print(json.dumps(value, ensure_ascii=False), flush=True)
    else:
        print(value, flush=True)


def inspect(urls, machine=False):
    from .engine import inspect_urls
    from .models import parse_urls
    entries, errors = [], []

    def event(value):
        if value["type"] == "item":
            entries.append(value["item"])
        elif value["type"] in {"error", "inspection_error"}:
            errors.append(value["message"])
        elif value["type"] == "warning":
            print(value["message"], file=sys.stderr)

    inspect_urls(parse_urls("\n".join(urls)), threading.Event(), event)
    for error in errors:
        print(error, file=sys.stderr)
    if not entries:
        raise ValueError("No downloadable entries found.")
    return entries, bool(errors)


def run_queue(store, stage, application, machine=False):
    from PySide6.QtCore import QTimer

    from .controller import QueueController
    from .models import PENDING

    store.recover()
    controller = QueueController(store)
    controller.message.connect(lambda msg: output({"type": "message", "message": msg}, True) if machine else print(msg))
    stages = {"download", "caption", "translation"} if stage == "all" else set() if stage == "uploads" else {stage}
    targets = [j["id"] for j in store.jobs(queue_only=True) if j["stage"] in stages and j["status"] in PENDING]
    last = None
    interrupted = False

    def stop(*_):
        nonlocal interrupted
        interrupted = True
        controller.shutdown()

    previous = signal.signal(signal.SIGINT, stop)

    def tick():
        nonlocal last
        jobs = store.job_states(targets)
        state = [(j["id"], j["stage"], j["status"], int(j["progress"])) for j in jobs if j]
        if state != last:
            if machine:
                output({"type": "progress", "jobs": state}, True)
            elif state:
                print(" | ".join(f"{identifier[:8]} {kind} {status} {progress}%" for identifier, kind, status, progress in state), flush=True)
            last = state
        owned = bool(controller.active or controller.caption_id or controller.upload_workers)
        runnable = any(j and not j["removed"] and not j["held"] and j["stage"] in stages
                       and j["status"] in (PENDING - {"waiting_model", "paused"}) for j in jobs)
        pending_upload = controller.pending_uploads()
        if not owned and (interrupted or not runnable and not pending_upload):
            controller.shutdown()
            if not controller.busy:
                application.quit()

    timer = QTimer()
    timer.setInterval(100)
    timer.timeout.connect(tick)
    timer.start()
    if stage == "uploads":
        controller.uploads_started = True
        controller.pump_uploads()
    else:
        controller.start(None if stage == "all" else stage)
    QTimer.singleShot(0, tick)
    try:
        application.exec()
    finally:
        signal.signal(signal.SIGINT, previous)
        timer.stop()
        controller.timer.stop()
    if interrupted:
        return 130
    jobs = store.job_states(targets)
    if any(j and j["stage"] in stages and j["status"] in PENDING for j in jobs):
        return 3
    return int(any(j and j["status"] in {"failed", "cancelled", "partial"} for j in jobs)
               or any(u["state"] == "failed" for u in store.uploads()))


def manage_components(args):
    from . import components
    from .component_install import change, fetch_archives
    from .processes import Cancelled

    if not components.managed():
        raise ValueError("Use the modular Windows x64 app or run setup.ps1 with Python 3.12.")
    if args.action == "list":
        rows = components.describe()
        if args.json:
            output(rows, True)
        else:
            print(f"{'Component':20} {'State':14} {'Download':>11}   Engine")
            for row in rows:
                state = "Installed" if row["installed"] else "Available"
                print(f"{row['id']:20} {state:14} {row['download_bytes'] / 2**20:7.1f} MiB   {row['title']}")
            print(f"Installed engines  {components.storage_usage() / 2**20:,.1f} MiB")
            print(f"Folder  {components.storage()}")
        return 0
    cancel = threading.Event()
    last = None

    def event(data):
        nonlocal last
        if args.json:
            output(data, True)
        elif data["type"] == "component_progress":
            percent = int(100 * data["bytes"] / data["total"])
            if (percent, data["package"]) != last:
                last = percent, data["package"]
                print(f"{percent:3}%  {data['package']}", flush=True)
        elif data["type"] == "component_check":
            print("Checking engine startup…", flush=True)
        elif data["type"] == "component_done":
            print(f"Completed {data['action']} {data['key'] or ''}".rstrip())

    previous = signal.signal(signal.SIGINT, lambda *_: cancel.set())
    try:
        if args.action == "fetch":
            fetch_archives(args.key, args.folder, cancel, event)
        else:
            change(args.action, getattr(args, "key", None), cancel, event, source=getattr(args, "source", None))
    except Cancelled:
        output({"type": "cancelled"} if args.json else "Cancelled. Install again to resume.", args.json)
        return 130
    finally:
        signal.signal(signal.SIGINT, previous)
    return 0


def main(argv=None):
    args = parser().parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    if args.data_dir:
        os.environ["VIDEODOCK_DATA_DIR"] = str(args.data_dir.resolve())
    try:
        if args.command == "components" and args.action == "list":
            return manage_components(args)
        if args.command == "preview":
            entries, errors = inspect(args.urls, args.json)
            output(entries, args.json)
            return int(errors)
        from PySide6.QtCore import QCoreApplication, QLockFile

        from . import presets
        from .dependencies import data_directory
        from .models import DownloadSettings
        from .store import Store

        application = QCoreApplication.instance() or QCoreApplication(["videodock-cli"])
        root = data_directory()
        root.mkdir(parents=True, exist_ok=True)
        lock = QLockFile(str(root / "instance.lock"))
        lock.setStaleLockTime(0)
        if not lock.tryLock(100):
            raise ValueError("VideoDock is using this data directory. Close it or choose --data-dir.")
        if args.command == "components":
            try:
                return manage_components(args)
            finally:
                lock.unlock()
        store = Store(root / "videodock.sqlite3")
        try:
            if args.command in {"add", "download"}:
                settings = DownloadSettings.from_dict(store.preference("settings", {}))
                if args.preset:
                    data = {**presets.builtin_presets(), **store.preference("settings_presets", {})}.get(args.preset)
                    data = data or presets.read_backup(args.preset)
                    settings = DownloadSettings.from_dict(presets.validate_backup(data)["settings"])
                settings = replace(settings, **{name: getattr(args, name) for name in ("format", "height") if getattr(args, name) is not None})
                settings.validate()
                from .media import check_destination
                destination = args.destination or Path(store.preference("destination", str(Path.home() / "Videos/VideoDock")))
                check_destination(destination.expanduser().resolve())
                entries, errors = inspect(args.urls, args.json)
                drive = store.preference("drive", {}) if args.drive else None
                if args.drive:
                    from .drive import validate_config
                    drive = validate_config(drive)
                added, skipped = store.enqueue(entries, settings, str(destination), playlist_folders=not args.no_playlist_folders,
                                               allow_duplicates=args.allow_duplicates, drive=drive)
                output({"added": added, "skipped": skipped}, args.json)
                if args.command == "download":
                    return max(int(errors), run_queue(store, "all", application, args.json))
                return int(errors)
            if args.command == "jobs":
                upload_states = {u["job_id"]: u["state"] for u in store.uploads()}
                output([{key: j[key] for key in ("id", "title", "stage", "status", "output", "error")}
                        | {"upload": upload_states.get(j["id"], "")}
                        for j in store.jobs() if not args.status or j["status"] == args.status], args.json)
            elif args.command == "run":
                return run_queue(store, args.stage, application, args.json)
            elif args.command in {"retry", "cancel", "remove"}:
                from .models import PENDING, TERMINAL
                for identifier in args.ids:
                    job = store.get(identifier)
                    if not job or job["status"] not in PENDING | TERMINAL:
                        raise ValueError(f"Unknown or interrupted job {identifier}; run recovery first.")
                for identifier in args.ids:
                    if args.command == "cancel":
                        job = store.get(identifier)
                        if job["status"] in PENDING:
                            store.update(identifier, status="cancelled", **{store.stage_status_field(job["stage"]): "cancelled"})
                    else:
                        getattr(store, args.command)(identifier)
                output({"action": args.command, "ids": args.ids}, args.json)
            elif args.command == "preset":
                saved = store.preference("settings_presets", {})
                choices = {**presets.builtin_presets(), **saved}
                if args.action == "list":
                    output(list(choices), args.json)
                elif args.action == "save":
                    presets.save_preset(store, args.name, presets.snapshot(store))
                elif args.action == "export":
                    presets.write_backup(args.path, presets.snapshot(store))
                elif args.action == "import":
                    presets.restore(store, presets.read_backup(args.path))
                elif args.action == "delete":
                    saved.pop(args.name, None)
                    store.set_preference("settings_presets", saved)
                elif args.action == "apply":
                    if args.name not in choices:
                        raise ValueError("Unknown preset.")
                    presets.restore(store, choices[args.name])
            elif args.command == "drive":
                from .drive import authorize, disconnect, token_path
                if args.action == "connect":
                    config = {"mode": args.mode, "client_file": str(args.client.resolve()), "folder_id": args.folder, "enabled": True}
                    import webbrowser
                    def auth_event(event):
                        if event["type"] == "drive_auth_url":
                            webbrowser.open(event["url"])
                        output(event, True)
                    config = authorize(config, threading.Event(), auth_event)
                    store.set_preference("drive", config)
                elif args.action == "disconnect":
                    disconnect()
                    store.set_preference("drive", {})
                elif args.action == "status":
                    output({"connected": token_path().is_file(), "uploads": store.uploads()}, args.json)
                elif args.action == "retry":
                    store.retry_uploads()
                    return run_queue(store, "uploads", application, args.json)
            return 0
        finally:
            store.close()
            lock.unlock()
    except KeyboardInterrupt:
        return 130
    except (OSError, ValueError, TypeError) as exc:
        print(f"VideoDock: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
