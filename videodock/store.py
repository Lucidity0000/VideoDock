from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

from .models import (
    ACTIVE,
    CAPTION_PENDING,
    PENDING,
    TERMINAL,
    DownloadSettings,
    canonical_url,
    download_fingerprint,
    duplicate_key,
    safe_component,
    validate_url,
)
from .queue_policy import interrupted_status


def now() -> str:
    return datetime.now(UTC).isoformat()


class Store:
    """One connection guarded by a lock; workers never write the GUI's database."""

    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.closed = False
        self.schedule_revision = 0
        self._progress_writes = 0
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA busy_timeout=5000")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS preferences (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS saved_lists (
                id TEXT PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL,
                source_urls TEXT NOT NULL, created TEXT NOT NULL, updated TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS saved_list_items (
                id TEXT PRIMARY KEY, list_id TEXT NOT NULL, position INTEGER NOT NULL,
                identity TEXT NOT NULL, data TEXT NOT NULL, UNIQUE(list_id, identity)
            );
            CREATE TABLE IF NOT EXISTS saved_list_sources (
                list_id TEXT PRIMARY KEY, source_urls TEXT NOT NULL,
                items TEXT NOT NULL, updated TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS jobs (
                sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                id TEXT UNIQUE NOT NULL, url TEXT NOT NULL, title TEXT NOT NULL,
                settings TEXT NOT NULL, destination TEXT NOT NULL,
                playlist TEXT NOT NULL DEFAULT '', playlist_index INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'queued', progress REAL NOT NULL DEFAULT 0,
                speed REAL, eta REAL, error TEXT NOT NULL DEFAULT '',
                output TEXT NOT NULL DEFAULT '', attempts INTEGER NOT NULL DEFAULT 0,
                duplicate_key TEXT NOT NULL, created TEXT NOT NULL, updated TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS jobs_status ON jobs(status, sequence);
            CREATE INDEX IF NOT EXISTS jobs_duplicate ON jobs(duplicate_key);
            CREATE TABLE IF NOT EXISTS installed_models (
                model_id TEXT NOT NULL, revision TEXT NOT NULL, path TEXT NOT NULL,
                installed TEXT NOT NULL, PRIMARY KEY(model_id,revision,path)
            );
            CREATE TABLE IF NOT EXISTS caption_tracks (
                job_id TEXT NOT NULL, language TEXT NOT NULL, role TEXT NOT NULL, data TEXT NOT NULL,
                PRIMARY KEY(job_id,language,role)
            );
            CREATE TABLE IF NOT EXISTS job_events (
                sequence INTEGER PRIMARY KEY AUTOINCREMENT, job_id TEXT NOT NULL,
                at TEXT NOT NULL, stage TEXT NOT NULL, kind TEXT NOT NULL, detail TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS events_job ON job_events(job_id,sequence);
            CREATE TABLE IF NOT EXISTS queue_schedules (
                id TEXT PRIMARY KEY, stage TEXT NOT NULL, action TEXT NOT NULL,
                due TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'pending'
            );
            CREATE TABLE IF NOT EXISTS drive_uploads (
                job_id TEXT PRIMARY KEY, config TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'waiting',
                progress REAL NOT NULL DEFAULT 0, error TEXT NOT NULL DEFAULT '',
                files TEXT NOT NULL DEFAULT '[]', updated TEXT NOT NULL
            );
        """)
        columns = {row[1] for row in self.db.execute("PRAGMA table_info(jobs)")}
        migrated = False
        for name, definition in {
            "media_path": "TEXT NOT NULL DEFAULT ''",
            "caption_status": "TEXT NOT NULL DEFAULT ''",
            "caption_paths": "TEXT NOT NULL DEFAULT '[]'",
            "cues_path": "TEXT NOT NULL DEFAULT ''",
            "processed_duration": "REAL NOT NULL DEFAULT 0",
            "caption_preview": "TEXT NOT NULL DEFAULT ''",
            "caption_language_result": "TEXT NOT NULL DEFAULT ''",
            "removed": "INTEGER NOT NULL DEFAULT 0",
            "caption_only": "INTEGER NOT NULL DEFAULT 0",
            "waiting_model_id": "TEXT NOT NULL DEFAULT ''",
            "regenerate_languages": "TEXT NOT NULL DEFAULT '[]'",
            "retry_languages": "TEXT NOT NULL DEFAULT '[]'",
            "stage": "TEXT NOT NULL DEFAULT 'download'",
            "download_status": "TEXT NOT NULL DEFAULT 'queued'",
            "translation_status": "TEXT NOT NULL DEFAULT ''",
            "held": "INTEGER NOT NULL DEFAULT 0",
            "queue_order": "INTEGER NOT NULL DEFAULT 0",
            "retry_count": "INTEGER NOT NULL DEFAULT 0",
            "retry_at": "TEXT NOT NULL DEFAULT ''",
            "uploader": "TEXT NOT NULL DEFAULT ''",
            "notes": "TEXT NOT NULL DEFAULT ''",
            "upload_date": "TEXT NOT NULL DEFAULT ''",
        }.items():
            if name not in columns:
                self.db.execute(f"ALTER TABLE jobs ADD COLUMN {name} {definition}")
                migrated = True
        self.db.execute("UPDATE jobs SET queue_order=sequence WHERE queue_order=0")
        self.db.execute("CREATE INDEX IF NOT EXISTS jobs_queue ON jobs(queue_order, sequence)")
        self.db.execute("CREATE INDEX IF NOT EXISTS jobs_ready ON jobs(status, queue_order, sequence) "
                        "WHERE held=0 AND removed=0")
        self.db.execute("CREATE INDEX IF NOT EXISTS schedules_pending ON queue_schedules(due) "
                        "WHERE state='pending'")
        if migrated or self.preference("settings_schema_version", 0) < 6:
            # New setting fields change fingerprints even for old caption-free jobs.
            # Normalize existing fingerprints so a 0.1.x queue still detects duplicates.
            for row in self.db.execute("SELECT id,url,settings,destination FROM jobs").fetchall():
                settings = DownloadSettings.from_dict(json.loads(row["settings"]))
                self.db.execute(
                    "UPDATE jobs SET duplicate_key=? WHERE id=?",
                    (duplicate_key(row["url"], settings, row["destination"], self.upload_config(row["id"])), row["id"]),
                )
            for row in self.db.execute("SELECT * FROM jobs").fetchall():
                settings = DownloadSettings.from_dict(json.loads(row["settings"]))
                paths = json.loads(row["caption_paths"])
                if not paths and settings.caption_mode != "none" and row["output"]:
                    sidecar = Path(row["output"]).with_suffix(
                        f".{settings.caption_language}.{settings.caption_format}"
                    )
                    if sidecar.is_file():
                        paths = [str(sidecar)]
                        self.db.execute(
                            "UPDATE jobs SET caption_paths=? WHERE id=?", (json.dumps(paths), row["id"])
                        )
                if not paths:
                    continue
                if self.tracks(row["id"]):
                    continue
                language = row["caption_language_result"] or settings.caption_language
                self.upsert_track(
                    row["id"],
                    {
                        "language": language,
                        "role": "source",
                        "cues_path": row["cues_path"],
                        "export_paths": paths,
                        "status": "complete",
                        "provenance": "Migrated 0.2.0 captions",
                        "model_revision": settings.model_revision,
                        "error": "",
                    },
                )
            self.set_preference("settings_schema_version", 6)
        self.db.commit()
        if "stage" not in columns:
            for job in self.jobs():
                saved_source = bool(job["cues_path"])
                postprocess = bool(job["media_path"] or job["caption_only"])
                translating = postprocess and saved_source and job["settings"].get("translate", False)
                stage = "translation" if translating else "caption" if postprocess else "download"
                status = job["status"]
                self.db.execute(
                    "UPDATE jobs SET stage=?,download_status=?,caption_status=?,translation_status=? WHERE id=?",
                    (stage, "skipped" if job["caption_only"] else "complete" if postprocess or status == "completed" else status,
                     "complete" if translating or status == "completed" and job["caption_paths"] else job["caption_status"],
                     ("complete" if status == "completed" else "queued" if status in CAPTION_PENDING else status)
                     if translating else "pending" if job["settings"].get("translate", False) else "",
                     job["id"]),
                )
                if translating and status == "caption_queued":
                    self.db.execute("UPDATE jobs SET status='translation_queued' WHERE id=?", (job["id"],))
            self.db.commit()

    def preference(self, key: str, default=None):
        with self.lock:
            row = self.db.execute("SELECT value FROM preferences WHERE key=?", (key,)).fetchone()
            return json.loads(row[0]) if row else default

    def set_preference(self, key: str, value) -> None:
        with self.lock, self.db:
            self.db.execute("INSERT INTO preferences VALUES (?,?) ON CONFLICT(key) DO UPDATE "
                            "SET value=excluded.value WHERE preferences.value != excluded.value",
                            (key, json.dumps(value)))

    @property
    def dispatch_revision(self):
        """This connection is the single writer. Progress cannot unblock a queue."""
        with self.lock:
            return self.db.total_changes - self._progress_writes

    def recover(self) -> int:
        with self.lock, self.db:
            keys = ",".join("?" for _ in ACTIVE)
            jobs = self.db.execute(
                f"SELECT id,stage,status,media_path,held,removed FROM jobs WHERE status IN ({keys})", tuple(ACTIVE)
            ).fetchall()
            for job in jobs:
                stage = job["stage"]
                if stage == "download" and job["media_path"]:
                    stage = "caption"
                status = interrupted_status(job, "queued")
                self.update(
                    job["id"], stage=stage, speed=None, eta=None,
                    status=self.queued_status(stage) if status == "queued" else status,
                    **{self.stage_status_field(stage): status},
                    error="Interrupted on last run. Ready to resume; partial files are preserved."
                    if status == "queued" else "",
                )
            return len(jobs)

    @staticmethod
    def _list_name(name: str) -> str:
        name = name.strip()
        if not name or len(name) > 160 or any(ord(c) < 32 for c in name):
            raise ValueError("Use a list name of 1–160 characters without control characters.")
        return name

    @staticmethod
    def _list_item(item: dict) -> tuple[str, str]:
        url = validate_url(item["url"])
        data = {key: item[key] for key in (
            "title", "playlist", "playlist_key", "index", "duration", "uploader", "thumbnail", "notes", "upload_date"
        ) if key in item}
        data.update(url=url, title=str(data.get("title") or url),
                    playlist=str(data.get("playlist") or ""),
                    index=max(0, int(data.get("index") or 0)),
                    duration=data.get("duration"), detailed=False)
        return canonical_url(url), json.dumps(data, ensure_ascii=False)

    def saved_lists(self, *, include_items=False) -> list[dict]:
        with self.lock:
            lists = [dict(row) for row in self.db.execute(
                "SELECT l.*, (SELECT COUNT(*) FROM saved_list_items i WHERE i.list_id=l.id) AS count "
                "FROM saved_lists l ORDER BY l.name COLLATE NOCASE,l.created,l.id"
            )]
            if include_items and lists:
                by_id = {saved["id"]: saved for saved in lists}
                for saved in lists:
                    saved["items"] = []
                for item in self.db.execute(
                    "SELECT i.* FROM saved_list_items i JOIN saved_lists l ON l.id=i.list_id "
                    "ORDER BY i.position,i.id"
                ):
                    by_id[item["list_id"]]["items"].append({"id": item["id"], **json.loads(item["data"])})
            return lists

    def _list_timestamp(self, list_id):
        """A revision must advance even when Windows returns the same clock tick."""
        instant = datetime.fromisoformat(now())
        row = self.db.execute("SELECT updated FROM saved_lists WHERE id=?", (list_id,)).fetchone()
        if row:
            previous = datetime.fromisoformat(row[0])
            if instant <= previous:
                instant = previous + timedelta(microseconds=1)
        return instant.isoformat()

    def saved_list(self, list_id: str) -> dict | None:
        with self.lock:
            row = self.db.execute("SELECT * FROM saved_lists WHERE id=?", (list_id,)).fetchone()
            if not row:
                return None
            result = dict(row)
            result["source_urls"] = json.loads(result["source_urls"])
            result["items"] = [{"id": item["id"], **json.loads(item["data"])} for item in self.db.execute(
                "SELECT * FROM saved_list_items WHERE list_id=? ORDER BY position,id", (list_id,)
            )]
            return result

    def create_saved_list(self, name: str, kind="custom", source_urls=(), items=()) -> str:
        name = self._list_name(name)
        if kind not in {"favorite", "custom"}:
            raise ValueError("Choose a favorite playlist or a custom list.")
        urls = list(dict.fromkeys(validate_url(url) for url in source_urls))
        # Validate every item before touching the database, including duplicates.
        prepared = [self._list_item(item) for item in items]
        identifier, timestamp = uuid.uuid4().hex, now()
        with self.lock, self.db:
            self.db.execute("INSERT INTO saved_lists VALUES (?,?,?,?,?,?)",
                            (identifier, name, kind, json.dumps(urls), timestamp, timestamp))
            for position, (identity, data) in enumerate(prepared):
                self.db.execute("INSERT OR IGNORE INTO saved_list_items VALUES (?,?,?,?,?)",
                                (uuid.uuid4().hex, identifier, position, identity, data))
        return identifier

    def add_saved_items(self, list_id: str, items: list[dict]) -> tuple[int, int]:
        prepared = [self._list_item(item) for item in items]
        added = 0
        with self.lock, self.db:
            if not self.db.execute("SELECT 1 FROM saved_lists WHERE id=?", (list_id,)).fetchone():
                raise ValueError("The saved list no longer exists.")
            position = self.db.execute(
                "SELECT COALESCE(MAX(position),-1)+1 FROM saved_list_items WHERE list_id=?", (list_id,)
            ).fetchone()[0]
            for identity, data in prepared:
                cursor = self.db.execute("INSERT OR IGNORE INTO saved_list_items VALUES (?,?,?,?,?)",
                                         (uuid.uuid4().hex, list_id, position, identity, data))
                added += cursor.rowcount
                position += 1
            self.db.execute("UPDATE saved_lists SET updated=? WHERE id=?", (self._list_timestamp(list_id), list_id))
        return added, len(prepared) - added

    def remove_saved_items(self, list_id: str, item_ids: list[str]) -> int:
        removed = 0
        with self.lock, self.db:
            for item_id in set(item_ids):
                removed += self.db.execute("DELETE FROM saved_list_items WHERE id=? AND list_id=?",
                                           (item_id, list_id)).rowcount
            self.db.execute("UPDATE saved_lists SET updated=? WHERE id=?", (self._list_timestamp(list_id), list_id))
        return removed

    def rename_saved_list(self, list_id: str, name: str):
        name = self._list_name(name)
        with self.lock, self.db:
            if not self.db.execute("UPDATE saved_lists SET name=?,updated=? WHERE id=?",
                                   (name, self._list_timestamp(list_id), list_id)).rowcount:
                raise ValueError("The saved list no longer exists.")

    def reorder_saved_items(self, list_id, identifiers, before=None):
        from .table_order import move_ids
        with self.lock, self.db:
            saved = self.saved_list(list_id)
            if not saved:
                raise ValueError("The saved list no longer exists.")
            order = move_ids([item["id"] for item in saved["items"]], identifiers, before)
            for position, identifier in enumerate(order):
                self.db.execute("UPDATE saved_list_items SET position=? WHERE list_id=? AND id=?", (position, list_id, identifier))
            self.db.execute("UPDATE saved_lists SET updated=? WHERE id=?", (self._list_timestamp(list_id), list_id))

    def delete_saved_list(self, list_id: str):
        with self.lock, self.db:
            self.db.execute("DELETE FROM saved_list_sources WHERE list_id=?", (list_id,))
            self.db.execute("DELETE FROM saved_list_items WHERE list_id=?", (list_id,))
            self.db.execute("DELETE FROM saved_lists WHERE id=?", (list_id,))

    def saved_source(self, list_id):
        with self.lock:
            row = self.db.execute("SELECT * FROM saved_list_sources WHERE list_id=?", (list_id,)).fetchone()
            return {**dict(row), "source_urls": json.loads(row["source_urls"]),
                    "items": json.loads(row["items"])} if row else None

    def apply_list_update(self, list_id, source_urls, items, additions, removals, *,
                          baseline="current", expected_updated, source_order=False, remember_source=True):
        """Apply a reviewed identity diff atomically; keep local edits in source-diff mode."""
        from .playlist_updates import list_diff

        urls = list(dict.fromkeys(validate_url(url) for url in source_urls))
        if remember_source and not urls:
            raise ValueError("Provide a source link before updating a list.")
        prepared = dict(self._list_item(item) for item in items)
        with self.lock:
            saved = self.saved_list(list_id)
            if not saved or saved["updated"] != expected_updated:
                raise ValueError("The saved list changed during review. Compare again before applying.")
            source = self.saved_source(list_id)
            if baseline not in {"current", "source"} or baseline == "source" and source is None:
                raise ValueError("No previous source snapshot exists. Compare with the saved list first.")
            previous = saved["items"] if baseline == "current" else source["items"]
            diff = list_diff(previous, items)
            allowed_add = {canonical_url(item["url"]) for item in diff["additions"]}
            allowed_remove = {canonical_url(item["url"]) for item in diff["removals"]}
            if not set(additions) <= allowed_add or not set(removals) <= allowed_remove:
                raise ValueError("The selected changes no longer match the reviewed comparison.")
            timestamp = self._list_timestamp(list_id)
            with self.db:
                for identity in removals:
                    self.db.execute("DELETE FROM saved_list_items WHERE list_id=? AND identity=?", (list_id, identity))
                position = self.db.execute("SELECT COALESCE(MAX(position),-1)+1 FROM saved_list_items WHERE list_id=?",
                                           (list_id,)).fetchone()[0]
                for identity, data in prepared.items():
                    if identity in additions:
                        self.db.execute("INSERT OR IGNORE INTO saved_list_items VALUES (?,?,?,?,?)",
                                        (uuid.uuid4().hex, list_id, position, identity, data))
                        position += 1
                if source_order:
                    current = self.saved_list(list_id)["items"]
                    order = list(prepared) + [canonical_url(item["url"]) for item in current
                                              if canonical_url(item["url"]) not in prepared]
                    for position, identity in enumerate(order):
                        self.db.execute("UPDATE saved_list_items SET position=? WHERE list_id=? AND identity=?",
                                        (position, list_id, identity))
                if remember_source:
                    self.db.execute("UPDATE saved_lists SET source_urls=?,updated=? WHERE id=?",
                                    (json.dumps(urls), timestamp, list_id))
                    self.db.execute("INSERT OR REPLACE INTO saved_list_sources VALUES (?,?,?,?)",
                                    (list_id, json.dumps(urls), json.dumps([json.loads(data) for data in prepared.values()]), timestamp))
                else:
                    self.db.execute("UPDATE saved_lists SET updated=? WHERE id=?", (timestamp, list_id))

    def set_saved_note(self, list_id, item_id, notes):
        with self.lock, self.db:
            row = self.db.execute("SELECT data FROM saved_list_items WHERE list_id=? AND id=?", (list_id, item_id)).fetchone()
            if not row:
                raise ValueError("The library entry no longer exists.")
            data = json.loads(row[0])
            data["notes"] = str(notes)
            self.db.execute("UPDATE saved_list_items SET data=? WHERE list_id=? AND id=?",
                            (json.dumps(data, ensure_ascii=False), list_id, item_id))
            self.db.execute("UPDATE saved_lists SET updated=? WHERE id=?", (self._list_timestamp(list_id), list_id))

    @staticmethod
    def queued_status(stage):
        return "queued" if stage == "download" else stage + "_queued"

    @staticmethod
    def stage_status_field(stage):
        return {"download": "download_status", "caption": "caption_status", "translation": "translation_status"}[stage]

    def enqueue(
        self,
        items: list[dict],
        settings: DownloadSettings,
        destination: str,
        overrides: dict[int, DownloadSettings] | None = None,
        playlist_folders: bool = True,
        allow_duplicates: bool = False,
        drive: dict | None = None,
    ) -> tuple[int, int]:
        if drive:
            from .drive import validate_config
            drive = validate_config(drive)
            if not drive.get("account_id") or not drive.get("folder_id"):
                raise ValueError("Connect Google Drive and select its destination first.")
        added = skipped = 0
        base = Path(destination).expanduser().resolve()
        drive_json = json.dumps(drive) if drive else None
        folders = {}
        profiles = {}
        overrides = overrides or {}
        with self.lock, self.db:
            for index, item in enumerate(items):
                # A playlist usually shares one immutable profile and one folder.
                current = overrides.get(index, settings)
                profile_key = id(current)
                if profile_key not in profiles:
                    current.validate()
                    pinned = self.pin_settings(current).to_dict()
                    profiles[profile_key] = pinned, json.dumps(pinned)
                profile, serialized = profiles[profile_key]
                playlist = item.get("playlist", "") if playlist_folders else ""
                if playlist not in folders:
                    folder = base / safe_component(playlist) if playlist else base
                    folders[playlist] = str(folder), str(folder.resolve()).casefold()
                destination_path, folder_key = folders[playlist]
                key = download_fingerprint(item["url"], profile, folder_key, drive)
                if not allow_duplicates:
                    matches = self.db.execute(
                        "SELECT status, output FROM jobs WHERE duplicate_key=? AND removed=0", (key,)
                    )
                    if any(row["status"] in ACTIVE | PENDING
                           or (row["status"] in {"completed", "partial"} and Path(row["output"]).is_file())
                           for row in matches):
                        skipped += 1
                        continue
                timestamp, identifier = now(), uuid.uuid4().hex
                cursor = self.db.execute(
                    """INSERT INTO jobs
                    (id, url, title, settings, destination, playlist, playlist_index, duplicate_key,
                     created, updated, translation_status, uploader, notes, upload_date)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (identifier, item["url"], item["title"], serialized, destination_path,
                     item.get("playlist", ""), item.get("index", 0), key, timestamp, timestamp,
                     "pending" if current.translate else "", str(item.get("uploader") or ""),
                     str(item.get("notes") or ""), str(item.get("upload_date") or "")),
                )
                self.db.execute("UPDATE jobs SET queue_order=sequence WHERE sequence=?", (cursor.lastrowid,))
                self.db.execute(
                    "INSERT INTO job_events(job_id,at,stage,kind,detail) VALUES (?,?,'download','queued','Added to queue')",
                    (identifier, timestamp),
                )
                if drive_json:
                    self.db.execute("INSERT INTO drive_uploads(job_id,config,updated) VALUES (?,?,?)",
                                    (identifier, drive_json, timestamp))
                added += 1
        return added, skipped

    def recover_uploads(self):
        with self.lock, self.db:
            self.db.execute(
                "UPDATE drive_uploads SET state='pending',progress=0,error='',updated=? WHERE state='uploading'",
                (now(),),
            )

    def upload_is_running(self, identifier):
        with self.lock:
            return self.db.execute(
                "SELECT 1 FROM drive_uploads WHERE job_id=? AND state='uploading'", (identifier,)
            ).fetchone() is not None

    def uploads(self, *, with_titles=False):
        query = ("SELECT u.*,j.title FROM drive_uploads u LEFT JOIN jobs j ON j.id=u.job_id ORDER BY u.updated,u.job_id"
                 if with_titles else "SELECT * FROM drive_uploads ORDER BY updated,job_id")
        with self.lock:
            return [{**dict(row), "config": json.loads(row["config"]), "files": json.loads(row["files"])}
                    for row in self.db.execute(query)]

    def has_pending_uploads(self):
        with self.lock:
            return self.db.execute(
                "SELECT 1 FROM drive_uploads u JOIN jobs j ON j.id=u.job_id "
                "WHERE u.state IN ('waiting','pending','uploading') "
                "AND j.status='completed' AND j.removed=0 LIMIT 1"
            ).fetchone() is not None

    def protected_upload_ids(self):
        """Keep active transfers and completed jobs still eligible for upload."""
        with self.lock:
            return {row[0] for row in self.db.execute(
                "SELECT u.job_id FROM drive_uploads u JOIN jobs j ON j.id=u.job_id "
                "WHERE u.state='uploading' OR "
                "(u.state IN ('waiting','pending') AND j.status='completed' AND j.removed=0)"
            )}

    def next_upload(self, exclude=()):
        with self.lock:
            excluded = set(exclude)
            for row in self.db.execute(
                "SELECT u.job_id,u.config FROM drive_uploads u JOIN jobs j ON j.id=u.job_id "
                "WHERE u.state IN ('waiting','pending') AND j.status='completed' AND j.removed=0 "
                "ORDER BY u.updated,u.job_id"
            ):
                if row["job_id"] not in excluded:
                    return self.get(row["job_id"]), json.loads(row["config"])
            return None

    def upload_config(self, job_id):
        with self.lock:
            row = self.db.execute("SELECT config FROM drive_uploads WHERE job_id=?", (job_id,)).fetchone()
            return json.loads(row[0]) if row else None

    def update_upload(self, job_id, *, state, progress=0, error="", files=None):
        if state not in {"waiting", "pending", "uploading", "completed", "failed", "cancelled"}:
            raise ValueError("Unknown upload state.")
        with self.lock, self.db:
            self.db.execute("UPDATE drive_uploads SET state=?,progress=?,error=?,updated=? WHERE job_id=?",
                            (state, progress, error, now(), job_id))
            if files is not None:
                self.db.execute("UPDATE drive_uploads SET files=? WHERE job_id=?", (json.dumps(files), job_id))

    def retry_uploads(self):
        with self.lock, self.db:
            self.db.execute("UPDATE drive_uploads SET state='pending',error='',updated=? WHERE state IN ('failed','cancelled')",
                            (now(),))

    def preview_sources(self):
        """Stream the four matching fields into the preview index, without a second row list."""
        with self.lock:
            yield from self.db.execute("SELECT url,status,output,removed FROM jobs WHERE removed=0")

    def job_states(self, identifiers):
        """Read compact state for a CLI run or a selection, even above SQLite's variable limit."""
        identifiers = list(dict.fromkeys(identifiers))
        with self.lock:
            states = {}
            for offset in range(0, len(identifiers), 500):
                group = identifiers[offset:offset + 500]
                marks = ",".join("?" for _ in group)
                for row in self.db.execute(
                    "SELECT j.id,j.stage,j.status,j.held,j.removed,j.progress,j.error,u.state AS upload_state "
                    f"FROM jobs j LEFT JOIN drive_uploads u ON u.job_id=j.id WHERE j.id IN ({marks})", group
                ):
                    states[row["id"]] = row
            return [states[key] for key in identifiers if key in states]

    def has_unfinished_jobs(self):
        with self.lock:
            states = tuple(ACTIVE | PENDING)
            marks = ",".join("?" for _ in states)
            return self.db.execute(
                f"SELECT 1 FROM jobs WHERE removed=0 AND status IN ({marks}) LIMIT 1", states
            ).fetchone() is not None

    def jobs(self, *, queue_only=False, share_profiles=False) -> list[dict]:
        # The downloads workspace needs no settings, paths or cue metadata from old successes.
        where = " WHERE j.removed=0 AND j.status NOT IN ('completed','partial')" if queue_only else ""
        with self.lock:
            tracks = {}
            for row in self.db.execute(
                "SELECT t.job_id,t.data FROM caption_tracks t JOIN jobs j ON j.id=t.job_id" + where + " ORDER BY t.rowid"
            ):
                tracks.setdefault(row["job_id"], []).append(json.loads(row["data"]))
            profiles = {} if share_profiles else None
            return [self._decode(row, tracks.get(row["id"], []), profiles)
                    for row in self.db.execute("SELECT * FROM jobs j" + where + " ORDER BY queue_order,sequence")]

    @property
    def desktop_revision(self):
        """Detect writes on this connection and commits by other connections."""
        with self.lock:
            return self.db.total_changes, self.db.execute("PRAGMA data_version").fetchone()[0]

    def desktop_jobs(self, scope="all"):
        """Read display and filter fields. Actions fetch the complete job by ID."""
        where = {
            "all": "",
            "queue": " WHERE j.removed=0 AND j.status NOT IN ('completed','partial')",
            "history": " WHERE j.status IN ('completed','partial','failed','cancelled')",
            "library": " WHERE j.status IN ('completed','partial') AND (j.output!='' OR j.media_path!='')",
        }[scope]
        with self.lock:
            tracks = {}
            for key, language in self.db.execute(
                "SELECT t.job_id,t.language FROM caption_tracks t JOIN jobs j ON j.id=t.job_id" + where
            ):
                tracks.setdefault(key, []).append({"language": language})
            cursor = self.db.execute(
                """SELECT id,sequence,url,title,settings,destination,stage,status,download_status,
                          caption_status,translation_status,held,removed,progress,speed,eta,error,
                          output,media_path,processed_duration,caption_preview,caption_language_result,
                          retry_count,retry_at,created,updated,uploader,notes,upload_date
                   FROM jobs j""" + where + " ORDER BY queue_order,sequence"
            )
            cursor.row_factory = None
            fields = tuple(column[0] for column in cursor.description)
            profiles, common = {}, {}
            jobs = []
            for row in cursor:
                job = dict(zip(fields, row, strict=True))
                profile = job["settings"]
                if profile not in profiles:
                    profiles[profile] = json.loads(profile)
                job["settings"] = profiles[profile]
                job["tracks"] = tracks.get(job["id"], ())
                for field in ("stage", "status", "download_status", "caption_status",
                              "translation_status", "destination"):
                    value = job[field]
                    job[field] = common.setdefault(value, value)
                if job["created"] == job["updated"]:
                    job["updated"] = job["created"]
                jobs.append(job)
            return jobs

    def completed_count(self):
        with self.lock:
            return self.db.execute("SELECT COUNT(*) FROM jobs WHERE status='completed'").fetchone()[0]

    def retry_candidates(self):
        with self.lock:
            return self.db.execute(
                "SELECT id,stage,retry_at FROM jobs WHERE status='retry_wait' AND held=0 AND removed=0 "
                "ORDER BY queue_order,sequence"
            ).fetchall()

    def waiting_retries(self) -> list[dict]:
        """Return complete job records for callers that need the retry details."""
        with self.lock:
            return [self._decode(row) for row in self.db.execute(
                "SELECT * FROM jobs WHERE status='retry_wait' AND held=0 AND removed=0 "
                "ORDER BY queue_order,sequence"
            )]

    def caption_candidates(self, stages):
        """Stream only as far as the first runnable job. Fetch its tracks separately."""
        if not stages:
            return
        marks = ",".join("?" for _ in stages)
        with self.lock:
            yield from self.db.execute(
                "SELECT id,stage,status,settings,cues_path,waiting_model_id,error FROM jobs "
                f"WHERE status IN (?,?,?) AND held=0 AND removed=0 AND stage IN ({marks}) "
                "ORDER BY queue_order,sequence", (*sorted(CAPTION_PENDING), *stages)
            )

    def pending_captions(self) -> list[dict]:
        with self.lock:
            return [self._decode(row) for row in self.db.execute(
                "SELECT * FROM jobs WHERE status IN (?,?,?) AND held=0 AND removed=0 "
                "ORDER BY queue_order,sequence", tuple(sorted(CAPTION_PENDING))
            )]

    def get(self, job_id: str) -> dict | None:
        with self.lock:
            row = self.db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
            return self._decode(row) if row else None

    def next_queued(self) -> dict | None:
        with self.lock:
            row = self.db.execute(
                "SELECT * FROM jobs WHERE status='queued' AND held=0 AND removed=0 ORDER BY queue_order,sequence LIMIT 1"
            ).fetchone()
            return self._decode(row) if row else None

    def _decode(self, row, tracks=None, profiles=None) -> dict:
        result = dict(row)
        settings = result["settings"]
        if profiles is None:
            result["settings"] = json.loads(settings)
        else:
            # One read-only profile per distinct JSON value in this UI snapshot only.
            if settings not in profiles:
                profiles[settings] = json.loads(settings)
            result["settings"] = profiles[settings]
        for field in ("caption_paths", "regenerate_languages", "retry_languages"):
            result[field] = [] if result[field] == "[]" else json.loads(result[field])
        result["tracks"] = self.tracks(result["id"]) if tracks is None else tracks
        return result

    def write_progress(self, job_id: str, fields: dict):
        """Progress never changes stages or logs transitions. A pending cancellation wins."""
        if not fields or not fields.keys() <= {"progress", "speed", "eta", "processed_duration", "caption_preview"}:
            raise ValueError("Unsupported progress fields")
        stamp = now()
        values = ",".join(key + "=?" for key in fields)
        with self.lock, self.db:
            updated = self.db.execute(
                f"UPDATE jobs SET {values},updated=? WHERE id=? AND status!='cancelling'",
                (*fields.values(), stamp, job_id),
            )
            self._progress_writes += updated.rowcount
            return stamp if updated.rowcount else None

    def update(self, job_id: str, **fields) -> None:
        with self.lock, self.db:
            self._update_job(job_id, fields)

    def update_jobs(self, changes):
        """Commit related state transitions and their individual timeline events together."""
        with self.lock, self.db:
            for job_id, fields in changes:
                self._update_job(job_id, dict(fields))

    def _update_job(self, job_id, fields):
        allowed = {
            "status",
            "progress",
            "speed",
            "eta",
            "error",
            "output",
            "title",
            "attempts",
            "media_path",
            "caption_status",
            "caption_paths",
            "cues_path",
            "processed_duration",
            "caption_preview",
            "caption_language_result",
            "removed",
            "caption_only",
            "waiting_model_id",
            "regenerate_languages",
            "retry_languages",
            "stage",
            "download_status",
            "translation_status",
            "held", "retry_count", "retry_at",
            "uploader", "notes", "upload_date",
        }
        if not fields.keys() <= allowed:
            raise ValueError("Unsupported job fields")
        fields["updated"] = now()
        if "caption_paths" in fields:
            fields["caption_paths"] = json.dumps(fields["caption_paths"])
        if "regenerate_languages" in fields:
            fields["regenerate_languages"] = json.dumps(fields["regenerate_languages"])
        if "retry_languages" in fields:
            fields["retry_languages"] = json.dumps(fields["retry_languages"])
        transitions = {"stage", "status", "download_status", "caption_status", "translation_status"}
        previous = None
        if transitions.intersection(fields) or fields.get("error"):
            previous = self.db.execute(
                "SELECT stage,status,download_status,caption_status,translation_status,error FROM jobs WHERE id=?",
                (job_id,),
            ).fetchone()
        self.db.execute(
            f"UPDATE jobs SET {','.join(key + '=?' for key in fields)} WHERE id=?",
            (*fields.values(), job_id),
        )
        if previous:
            changes = [f"{key}: {previous[key]} → {value}" for key, value in fields.items()
                       if key in transitions and previous[key] != value]
            if changes:
                self.add_event(job_id, "transition", "; ".join(changes), fields.get("stage", previous["stage"]))
            if fields.get("error") and fields["error"] != previous["error"]:
                self.add_event(job_id, "error", fields["error"], fields.get("stage", previous["stage"]))

    def retry(self, job_id: str) -> None:
        job = self.get(job_id)
        if job and job["status"] in {"partial", "failed", "cancelled"}:
            caption = bool(job["media_path"])
            stage = "translation" if caption and job["cues_path"] and job["settings"].get("translate") else "caption" if caption else "download"
            self.update(
                job_id,
                stage=stage,
                status=self.queued_status(stage),
                **{self.stage_status_field(stage): "queued"},
                error="",
                speed=None,
                eta=None,
                removed=0,
                held=0, retry_count=0, retry_at="",
            )
            self.add_event(job_id, "retry", "Manual retry; saved work retained")

    def restore_cancelled(self, job_ids, *, exclude=()):
        restored = skipped = 0
        with self.lock:
            for identifier in dict.fromkeys(job_ids):
                job = self.get(identifier)
                if not job or job["status"] != "cancelled" or identifier in exclude:
                    skipped += 1
                    continue
                # Use the duplicate-key index. Earlier restores in this batch
                # are already pending and must count as matches too.
                matches = self.db.execute(
                    "SELECT status FROM jobs WHERE duplicate_key=? AND removed=0", (job["duplicate_key"],)
                )
                if any(row["status"] in ACTIVE | PENDING for row in matches):
                    skipped += 1
                    continue
                if job["media_path"] and not Path(job["media_path"]).is_file():
                    if job["output"] and Path(job["output"]).is_file():
                        self.update(identifier, media_path=job["output"])
                    elif job["url"].startswith("file:"):
                        skipped += 1
                        continue
                    else:
                        self.update(identifier, media_path="")
                self.retry(identifier)
                self.add_event(identifier, "restored", "Restored cancelled history entry to queue")
                restored += 1
        return restored, skipped

    def remove(self, job_id: str) -> None:
        job = self.get(job_id)
        if job and job["status"] not in ACTIVE:
            # Keep history and all media/partial files. Removing pending work releases duplicate detection.
            self.update(
                job_id,
                removed=1,
                status="cancelled" if job["status"] in PENDING else job["status"],
                held=0, retry_at="",
                **({self.stage_status_field(job["stage"]): "cancelled"} if job["status"] in PENDING else {}),
            )

    def queue_captions(self, paths: list[str], settings: DownloadSettings, destination: str) -> int:
        settings = replace(
            settings,
            caption_source="local",
            caption_mode="sidecar" if settings.caption_mode == "none" else settings.caption_mode,
        )
        from .caption_models import model_spec

        settings = replace(settings, model_revision=model_spec(settings.caption_model)["revision"])
        if settings.alignment_model:
            settings = replace(settings, alignment_revision=model_spec(settings.alignment_model)["revision"])
        if settings.translate:
            settings = replace(
                settings, translation_revision=model_spec(settings.translation_model)["revision"]
            )
        settings = self.pin_settings(settings)
        settings.validate()
        files = [Path(path).resolve() for path in paths]
        if any(not path.is_file() for path in files):
            raise ValueError("Every imported media file must exist.")
        with self.lock, self.db:
            for path in files:
                current = settings
                if path.suffix.lower() in {
                    ".mp3",
                    ".m4a",
                    ".wav",
                    ".flac",
                    ".ogg",
                    ".aac",
                    ".opus",
                    ".wma",
                    ".aiff",
                }:
                    current = replace(settings, caption_mode="sidecar")
                identifier = uuid.uuid4().hex
                folder = str(Path(destination).resolve())
                self.db.execute(
                    """INSERT INTO jobs
                    (id,url,title,settings,destination,duplicate_key,created,updated,status,media_path,output,caption_status,caption_only)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        identifier,
                        path.as_uri(),
                        path.stem,
                        json.dumps(current.to_dict()),
                        folder,
                        duplicate_key(path.as_uri(), current, folder),
                        now(),
                        now(),
                        "caption_queued",
                        str(path),
                        str(path),
                        "queued",
                        1,
                    ),
                )
                self.update(identifier, stage="caption", download_status="skipped",
                            translation_status="pending" if current.translate else "")
                self.db.execute("UPDATE jobs SET queue_order=sequence WHERE id=?", (identifier,))
        return len(files)

    def tracks(self, job_id):
        with self.lock:
            return [
                json.loads(row[0])
                for row in self.db.execute(
                    "SELECT data FROM caption_tracks WHERE job_id=? ORDER BY rowid", (job_id,)
                )
            ]

    def upsert_track(self, job_id, track):
        with self.lock, self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO caption_tracks VALUES (?,?,?,?)",
                (job_id, track["language"], track["role"], json.dumps(track)),
            )

    def queue_subtitles(self, paths, settings, destination, media=""):
        from .caption_models import model_spec

        for value in paths:
            path = Path(value).resolve()
            if not path.is_file() or path.suffix.lower() not in {".srt", ".vtt"}:
                raise ValueError("Choose an existing SRT or VTT file.")
            current = replace(
                settings,
                caption_source="import",
                subtitle_import=str(path),
                caption_mode=settings.caption_mode if media else "sidecar",
                translation_revision=model_spec(settings.translation_model)["revision"]
                if settings.translate
                else "",
            )
            current.validate()
            current = self.pin_settings(current)
            actual = Path(media).resolve() if media else path
            if not actual.is_file():
                raise ValueError("The selected media file is missing.")
            identifier = uuid.uuid4().hex
            folder = str(Path(destination).resolve())
            with self.lock, self.db:
                self.db.execute(
                    """INSERT INTO jobs
                    (id,url,title,settings,destination,duplicate_key,created,updated,status,media_path,output,caption_status,caption_only)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        identifier,
                        actual.as_uri(),
                        path.stem,
                        json.dumps(current.to_dict()),
                        folder,
                        duplicate_key(path.as_uri(), current, folder),
                        now(),
                        now(),
                        "caption_queued",
                        str(actual),
                        str(actual),
                        "queued",
                        1,
                    ),
                )
                stage = "translation" if current.translate else "caption"
                self.update(identifier, stage=stage, status=self.queued_status(stage), download_status="skipped",
                            translation_status="queued" if current.translate else "", caption_status="imported")
                self.db.execute("UPDATE jobs SET queue_order=sequence WHERE id=?", (identifier,))
        return len(paths)

    def queue_translation(self, job, settings):
        source = next((t for t in job.get("tracks", []) if t["role"] == "source"), None)
        files = source.get("export_paths", []) if source else job["caption_paths"]
        if not files or not Path(files[-1]).is_file():
            raise ValueError("This history item has no saved source subtitles to translate.")
        language = job.get("caption_language_result") or job["settings"]["caption_language"]
        current = replace(
            settings,
            translate=True,
            translation_source_language=language
            if settings.translation_source_language == "auto"
            else settings.translation_source_language,
        )
        count = self.queue_subtitles(
            [files[-1]], current, job["destination"], job["media_path"] or job["output"]
        )
        if source and Path(source.get("cues_path") or "").is_file():
            from .caption_pipeline import checkpoint
            from .captions import atomic_text

            queued = self.jobs()[-1]
            folder = Path(queued["destination"]) / ".videodock-captions" / queued["id"]
            folder.mkdir(parents=True, exist_ok=True)
            checkpoint(
                folder,
                [],
                current.translation_source_language,
                "Saved source cues · " + source.get("provenance", ""),
            )
            atomic_text(folder / "source.json", Path(source["cues_path"]).read_text(encoding="utf-8"))
        return count

    def retry_language(self, job_id, language, overwrite_manual=False):
        job = self.get(job_id)
        if not job or job["status"] in ACTIVE | PENDING:
            raise ValueError("Wait for this caption job to finish.")
        if language not in job["settings"].get("target_languages", []):
            raise ValueError("Choose one of this job's target languages.")
        folder = Path(job["cues_path"]).parent
        manifest_path = folder / "manifest.json"
        from .captions import atomic_text

        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        for track in manifest["tracks"]:
            if track["language"] == language:
                track["status"] = "queued"
                self.update(
                    job_id,
                    regenerate_languages=[language] if overwrite_manual else [],
                    retry_languages=[language],
                )
                self.upsert_track(job_id, track)
        atomic_text(manifest_path, json.dumps(manifest, ensure_ascii=False))
        self.update(job_id, stage="translation", status="translation_queued", translation_status="queued", error="", removed=0)

    def clear_history(self, job_ids=None, *, cancelled_only=False, exclude=()):
        """Remove terminal records and track metadata; never touch saved or partial files."""
        selected = set(job_ids) if job_ids is not None else None
        with self.lock, self.db:
            excluded = set(exclude) | self.protected_upload_ids()
            identifiers = [job["id"] for job in self.db.execute("SELECT id,status FROM jobs")
                           if job["status"] in TERMINAL and job["id"] not in excluded
                           and (selected is None or job["id"] in selected)
                           and (not cancelled_only or job["status"] == "cancelled")]
            for identifier in identifiers:
                self.db.execute("DELETE FROM drive_uploads WHERE job_id=?", (identifier,))
                self.db.execute("DELETE FROM caption_tracks WHERE job_id=?", (identifier,))
                self.db.execute("DELETE FROM job_events WHERE job_id=?", (identifier,))
                self.db.execute("DELETE FROM jobs WHERE id=?", (identifier,))
            return len(identifiers)

    @staticmethod
    def pin_settings(settings):
        from .caption_models import model_spec

        fields = {}
        for model, revision in (("caption_model", "model_revision"), ("fallback_model", "fallback_revision"),
                                ("translation_model", "translation_revision"), ("alignment_model", "alignment_revision")):
            key = getattr(settings, model)
            needed = (settings.uses_local if model == "caption_model" else settings.translate
                      if model == "translation_model" else bool(key))
            fields[revision] = model_spec(key, getattr(settings, revision))["revision"] if key and needed else ""
        return replace(settings, **fields)

    def add_event(self, job_id, kind, detail, stage=None):
        with self.lock:
            nested = self.db.in_transaction
            self.db.execute(
                "INSERT INTO job_events(job_id,at,stage,kind,detail) "
                "SELECT id,?,COALESCE(?,stage),?,? FROM jobs WHERE id=?",
                (now(), stage or None, kind, str(detail), job_id),
            )
            if not nested:
                self.db.commit()

    def timeline(self, job_id):
        with self.lock:
            return [dict(row) for row in self.db.execute(
                "SELECT * FROM job_events WHERE job_id=? ORDER BY sequence", (job_id,))]

    def bulk_settings(self, job_ids, patch, *, exclude=()):
        if not patch or not patch.keys() <= DownloadSettings.__dataclass_fields__.keys():
            raise ValueError("Select at least one valid setting to apply.")
        prepared = []
        media_fields = {"format", "height", "audio_bitrate", "allow_conversion", "filename_template"}
        source_fields = {"caption_source", "caption_language", "caption_model", "model_revision", "fallback_model",
                         "fallback_revision", "spoken_language", "alignment_model", "alignment_revision",
                         "caption_line_length", "caption_max_duration", "subtitle_import", "chinese_script"}
        with self.lock:
            for identifier in dict.fromkeys(job_ids):
                job = self.get(identifier)
                if not job or job["removed"] or job["status"] not in PENDING or identifier in exclude:
                    raise ValueError("Only pending jobs without an active worker can be edited. Refresh the selection.")
                changes = dict(patch)
                current = DownloadSettings.from_dict(job["settings"])
                changed = {key for key, value in changes.items() if getattr(current, key) != value}
                if job["stage"] != "download" and changed & media_fields:
                    raise ValueError("Media settings are locked after download. Select only caption/translation fields.")
                if job["cues_path"] and changed & source_fields:
                    raise ValueError("Source captions are already saved. Generate a new caption job to change their settings.")
                for model, revision in (("caption_model", "model_revision"), ("fallback_model", "fallback_revision"),
                                        ("translation_model", "translation_revision"), ("alignment_model", "alignment_revision")):
                    if model in changed:
                        changes[revision] = ""
                settings = self.pin_settings(replace(current, **changes))
                settings.validate()
                if job["stage"] != "download" and (settings.caption_mode == "none" or settings.caption_source == "off"):
                    raise ValueError("This job has already reached caption processing. Cancel it to skip captions.")
                if job["stage"] == "translation" and not settings.translate:
                    raise ValueError("This job is in the translation queue. Cancel it to skip translation.")
                prepared.append((job, settings))
            if not prepared:
                raise ValueError("Select pending jobs first.")
            # Validate the entire selection before committing any row.
            with self.db:
                for job, settings in prepared:
                    self.db.execute("UPDATE jobs SET settings=?,duplicate_key=?,updated=?,waiting_model_id='' WHERE id=?",
                                    (json.dumps(settings.to_dict()), duplicate_key(job["url"], settings, job["destination"], self.upload_config(job["id"])),
                                     now(), job["id"]))
                    self.db.execute("INSERT INTO job_events(job_id,at,stage,kind,detail) VALUES (?,?,?,?,?)",
                                    (job["id"], now(), job["stage"], "settings", "Bulk edit: " + ", ".join(patch)))
        return len(prepared)

    def _queue_positions(self, stage):
        return self.db.execute(
            "SELECT id,status,queue_order FROM jobs "
            "WHERE stage=? AND removed=0 AND status NOT IN ('completed','partial') ORDER BY queue_order,sequence",
            (stage,),
        )

    def _write_order(self, jobs, revised):
        old = {job["id"]: job["queue_order"] for job in jobs}
        self.db.executemany(
            "UPDATE jobs SET queue_order=? WHERE id=?",
            ((slot, key) for key, slot in zip(revised, old.values(), strict=True) if old[key] != slot),
        )

    def prioritize(self, job_ids, *, stage, exclude=()):
        """Move selected pending jobs first while preserving every other job's order."""
        with self.lock, self.db:
            selected = set(job_ids)
            jobs = [job for job in self._queue_positions(stage)
                    if job["status"] in PENDING and job["id"] not in exclude]
            eligible = {job["id"] for job in jobs}
            if not selected or not selected <= eligible:
                raise ValueError("Select pending jobs in this queue to prioritize. Active jobs keep running.")
            moving = [job for job in jobs if job["id"] in selected]
            remaining = [job for job in jobs if job["id"] not in selected]
            self._write_order(jobs, (job["id"] for job in moving + remaining))
            for job in moving:
                self.db.execute("INSERT INTO job_events(job_id,at,stage,kind,detail) VALUES (?,?,?,?,?)",
                                (job["id"], now(), stage, "order", "Prioritized in queue"))

    def reorder(self, job_ids, before_id=None, *, stage, exclude=()):
        with self.lock, self.db:
            jobs = list(self._queue_positions(stage))
            order = [job["id"] for job in jobs]
            selected = set(job_ids)
            if not selected or not selected <= set(order):
                raise ValueError("Select entries in this queue to move.")
            if any(job["id"] in selected and (job["status"] not in PENDING or job["id"] in exclude) for job in jobs):
                raise ValueError("Active jobs cannot be reordered.")
            if before_id in selected:
                return
            if before_id is not None and before_id not in order:
                raise ValueError("The drop target is no longer in this queue.")
            moving = [identifier for identifier in order if identifier in selected]
            remaining = [identifier for identifier in order if identifier not in selected]
            position = remaining.index(before_id) if before_id else len(remaining)
            revised = remaining[:position] + moving + remaining[position:]
            self._write_order(jobs, revised)
            for identifier in moving:
                self.db.execute("INSERT INTO job_events(job_id,at,stage,kind,detail) VALUES (?,?,?,?,?)",
                                (identifier, now(), stage, "order", "Queue position changed"))

    def add_schedule(self, stage, action, due):
        if stage not in {"download", "caption", "translation"} or action not in {"start", "pause", "resume"}:
            raise ValueError("Choose a queue and Start, Pause or Resume.")
        if due.tzinfo is None or due <= datetime.now(UTC):
            raise ValueError("Choose a future date and time with a timezone.")
        identifier = uuid.uuid4().hex
        with self.lock, self.db:
            self.db.execute("INSERT INTO queue_schedules VALUES (?,?,?,?,'pending')",
                            (identifier, stage, action, due.astimezone(UTC).isoformat()))
            self.schedule_revision += 1
        return identifier

    def schedules(self):
        with self.lock:
            return [dict(row) for row in self.db.execute("SELECT * FROM queue_schedules ORDER BY due,id")]

    def pending_schedules(self):
        with self.lock:
            return self.db.execute(
                "SELECT * FROM queue_schedules WHERE state='pending' ORDER BY due,id"
            ).fetchall()

    def schedule_state(self, identifier, state):
        if state not in {"cancelled", "executed", "missed"}:
            raise ValueError("Invalid schedule state")
        with self.lock, self.db:
            changed = self.db.execute("UPDATE queue_schedules SET state=? WHERE id=? AND state='pending'",
                                      (state, identifier)).rowcount
            self.schedule_revision += changed
            return changed

    def register_model(self, model_id, revision, path):
        with self.lock, self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO installed_models VALUES (?,?,?,?)", (model_id, revision, path, now())
            )

    def forget_model(self, model_id, root):
        with self.lock, self.db:
            rows = self.db.execute(
                "SELECT path FROM installed_models WHERE model_id=?", (model_id,)
            ).fetchall()
            for row in rows:
                if Path(row[0]).resolve().is_relative_to(Path(root).resolve()):
                    self.db.execute("DELETE FROM installed_models WHERE path=?", (row[0],))

    def close(self) -> None:
        self.closed = True
        self.db.close()
