"""Searchable library records and shared history/library predicates."""

from datetime import datetime

STAGE_OUTCOMES = {"complete", "partial", "failed", "cancelled", "skipped", "imported", "stale"}
NO_STAGE_OUTCOME = {"", "pending", "queued"}


def library_records(store, jobs=None):
    records = []
    for job in store.jobs() if jobs is None else jobs:
        if job["status"] in {"completed", "partial"} and (job["output"] or job["media_path"]):
            records.append({**job, "record_key": "job:" + job["id"], "collection": "Saved media", "job_id": job["id"]})
    for saved in store.saved_lists(include_items=True):
        for item in saved["items"]:
            # The store returns fresh dicts. Enrich them in place while the
            # result list still holds the entire saved-list collection.
            item.update(record_key="list:" + item["id"], list_id=saved["id"], collection=saved["name"],
                        created=saved["created"], updated=saved["updated"], settings={}, status="saved", tracks=[])
            records.append(item)
    return records


def record_languages(record):
    settings = record.get("settings", {})
    values = {record.get("caption_language_result", "")}
    values.update(track.get("language", "") for track in record.get("tracks", []))
    if settings.get("caption_mode", "none") != "none":
        if settings.get("caption_source") in {"local", "fallback_creator", "fallback_auto"}:
            values.add(settings.get("spoken_language", ""))
        if settings.get("caption_source") != "local":
            values.add(settings.get("caption_language", ""))
        if settings.get("translate"):
            values.update(settings.get("target_languages", []))
    return values - {"", "auto"}


def record_models(record):
    settings = record.get("settings", {})
    values = set()
    if settings.get("caption_mode", "none") != "none":
        if settings.get("caption_source") in {"local", "fallback_creator", "fallback_auto"}:
            values.update(settings.get(key, "") for key in ("caption_model", "fallback_model"))
        values.add(settings.get("alignment_model", ""))
        if settings.get("translate"):
            values.add(settings.get("translation_model", ""))
    return values - {""}


def matches_record(record, query):
    keys = ("title", "url", "uploader", "notes", "error") if query.get("include_errors") else ("title", "url", "uploader", "notes")
    words = query.get("text", "").casefold().split()
    if words:
        text = " ".join(str(record.get(key) or "") for key in keys).casefold()
        if not all(word in text for word in words):
            return False
    if query.get("format") and query["format"] != record.get("settings", {}).get("format", ""):
        return False
    if query.get("language") and query["language"] not in record_languages(record):
        return False
    if query.get("model") and query["model"] not in record_models(record):
        return False
    result, stage = query.get("result"), query.get("stage", "status")
    actual = record.get(stage) or ""
    actual = "complete" if actual == "completed" else actual
    if result == "any_status":
        pass
    elif result == "no_result":
        if actual not in NO_STAGE_OUTCOME:
            return False
    elif result and actual != ("complete" if result == "completed" else result):
        return False
    elif not result and stage != "status" and actual not in STAGE_OUTCOMES:
        return False
    if query.get("from") or query.get("to"):
        value = str(record.get(query.get("date_field", "updated")) or "")
        try:
            date = datetime.strptime(value, "%Y%m%d").date().isoformat() if len(value) == 8 else datetime.fromisoformat(value).astimezone().date().isoformat()
        except (ValueError, OverflowError):
            return False
        if query.get("from") and date < query["from"] or query.get("to") and date > query["to"]:
            return False
    return True
