"""Versioned, validated settings-only backups. Accounts and queue data never travel."""

import json
from dataclasses import fields
from pathlib import Path

from .models import DownloadSettings

FORMAT = "zido-settings"
BOOLEAN_KEYS = {"playlist_folders", "auto_start_caption", "auto_start_translation", "notify_completion",
                "notify_failure", "close_to_tray", "preview_minimized", "queue_minimized",
                "show_system_resources", "show_application_resources", "sidebar_compact"}
STRING_KEYS = {"destination", "model_folder", "interface_language"}
LAYOUT_KEYS = {"preview", "history", "library", "download_download", "download_caption", "download_translation",
               "page_download", "page_caption", "page_translation", "uploads", "saved_list_editor",
               "playlist_comparison", "settings_comparison", "caption_editor"}
PREFERENCE_KEYS = BOOLEAN_KEYS | STRING_KEYS | {"concurrency", "history_sort", "preview_sort", "download_splitter", "preview_link_splitter"}
PREFERENCE_KEYS |= {"table_layout_" + key for key in LAYOUT_KEYS}


def validate_backup(value):
    if not isinstance(value, dict) or value.get("format") not in (FORMAT, "videodock-settings") or value.get("version") != 1:
        raise ValueError("Choose a Zido settings backup, version 1.")
    if set(value) - {"format", "version", "settings", "preferences"}:
        raise ValueError("Unsupported backup fields.")
    raw, preferences = value.get("settings"), value.get("preferences", {})
    if not isinstance(raw, dict) or not isinstance(preferences, dict):
        raise ValueError("Settings and preferences must be objects.")
    defaults = DownloadSettings().to_dict()
    if set(raw) - set(defaults) or set(preferences) - PREFERENCE_KEYS:
        raise ValueError("Backup contains unsupported settings or private account fields.")
    for field in fields(DownloadSettings):
        if field.name not in raw:
            continue
        expected, actual = defaults[field.name], raw[field.name]
        if isinstance(expected, tuple):
            valid = isinstance(actual, (list, tuple)) and all(isinstance(item, str) for item in actual)
        else:
            valid = type(actual) is type(expected)
        if not valid:
            raise ValueError(f"Invalid type for {field.name}.")
    settings = DownloadSettings.from_dict(raw)
    settings.validate()
    for key, val in preferences.items():
        if key in BOOLEAN_KEYS and type(val) is not bool:
            raise ValueError(f"Invalid preference: {key}")
        if key in STRING_KEYS and not isinstance(val, str):
            raise ValueError(f"Invalid preference: {key}")
        if key == "interface_language" and val not in {"en", "zh-Hant"}:
            raise ValueError("Unsupported interface language.")
        if key == "concurrency" and (type(val) is not int or not 1 <= val <= 4):
            raise ValueError("Concurrent downloads must be 1–4.")
        if key in {"history_sort", "preview_sort"} and (not isinstance(val, list) or len(val) != 2
                or type(val[0]) is not int or not 0 <= val[0] < (9 if key == "history_sort" else 6)
                or type(val[1]) is not bool):
            raise ValueError("Invalid table sorting preference.")
        if key in {"download_splitter", "preview_link_splitter"} and (not isinstance(val, list) or len(val) != 2
                or any(type(v) is not int or not 0 < v <= 10000 for v in val)):
            raise ValueError("Invalid panel sizes.")
        if key.startswith("table_layout_"):
            if not isinstance(val, dict) or set(val) - {"hidden", "order", "widths", "compact", "manual"}:
                raise ValueError("Invalid table layout.")
            for name in ("hidden", "order", "widths", "manual"):
                if name in val and (not isinstance(val[name], list) or len(val[name]) > 32
                        or any(type(v) is not int or not 0 <= v <= 3000 for v in val[name])):
                    raise ValueError("Invalid column layout.")
            if "compact" in val and type(val["compact"]) is not bool:
                raise ValueError("Invalid table density.")
    return {"format": FORMAT, "version": 1, "settings": settings.to_dict(), "preferences": preferences}


def snapshot(store, settings=None):
    return validate_backup({"format": FORMAT, "version": 1,
        "settings": settings or store.preference("settings", DownloadSettings().to_dict()),
        "preferences": {key: store.preference(key) for key in sorted(PREFERENCE_KEYS) if store.preference(key) is not None}})


def restore(store, backup):
    backup = validate_backup(backup)
    # Validate everything before writing any preference; rollback the whole batch on failure.
    with store.lock, store.db:
        for key, val in {"settings": backup["settings"], **backup["preferences"]}.items():
            store.db.execute("INSERT OR REPLACE INTO preferences VALUES (?,?)", (key, json.dumps(val)))
    return backup


def read_backup(path):
    path = Path(path)
    if path.stat().st_size > 2 * 1024 * 1024:
        raise ValueError("Settings backup is too large.")
    return validate_backup(json.loads(path.read_text(encoding="utf-8-sig")))


def write_backup(path, backup):
    data = validate_backup(backup)
    path = Path(path)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def save_preset(store, name, backup):
    name = name.strip()
    if not name or len(name) > 100 or any(ord(c) < 32 for c in name):
        raise ValueError("Use a preset name of 1–100 characters.")
    data = validate_backup(backup)
    presets = store.preference("settings_presets", {})
    presets[name] = data
    store.set_preference("settings_presets", presets)


def builtin_presets():
    return {name: validate_backup({"format": FORMAT, "version": 1, "settings": settings.to_dict()})
            for name, settings in (("Video · 1080p", DownloadSettings()),
                                   ("Audio · MP3", DownloadSettings(format="mp3")),
                                   ("Video · best available", DownloadSettings(height=0)))}
