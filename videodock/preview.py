"""Identity-based preview matching, independent of table row order."""

from pathlib import Path

from .models import ACTIVE, PENDING, canonical_url


class DownloadIndex:
    """Group matches once per snapshot and stat only files referenced by this preview."""

    def __init__(self, jobs):
        # Keep one provisional state per video, not a copy of every job. An
        # active match wins even over an existing file from an earlier attempt.
        self.states = {}
        self.outputs = {}
        for job in jobs:
            if job["removed"]:
                continue
            key = canonical_url(job["url"])
            if self.states.get(key) == "In queue":
                continue
            status = job["status"]
            if status in ACTIVE or status in PENDING:
                self.states[key] = "In queue"
                self.outputs.pop(key, None)
                continue
            if status in {"completed", "partial"}:
                self.states[key] = "Missing file"
            else:
                self.states.setdefault(key, "Previous attempt")
            if job["output"]:
                self.outputs.setdefault(key, []).append(job["output"])

    def state(self, identity):
        paths = self.outputs.pop(identity, None)
        if paths and any(Path(path).is_file() for path in paths):
            self.states[identity] = "Downloaded"
        return self.states.get(identity, "New")


def existing_downloads(jobs):
    index = DownloadIndex(jobs)
    return {key: index.state(key) for key in index.states}


def matches_preview(item, query, state, selected, words=None):
    if query.get("checked") and not selected:
        return False
    if query.get("state") and query["state"] != (state or "New"):
        return False
    if query.get("playlist") and query["playlist"] != (item.get("playlist_key") or item.get("playlist")):
        return False
    if words is None:
        words = query.get("text", "").casefold().split()
    if not words:
        return True
    text = (f"{item.get('title') or ''} {item.get('url') or ''} "
            f"{item.get('uploader') or ''} {item.get('playlist') or ''}").casefold()
    return all(word in text for word in words)
