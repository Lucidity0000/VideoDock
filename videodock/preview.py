"""Identity-based preview matching, independent of table row order."""

from pathlib import Path

from .models import ACTIVE, PENDING, canonical_url


class DownloadIndex:
    """Group matches once per snapshot and stat only files referenced by this preview."""

    def __init__(self, jobs):
        self.sources = {}
        self.states = {}
        for job in jobs:
            if not job["removed"]:
                self.sources.setdefault(canonical_url(job["url"]), []).append((job["status"], job["output"]))

    def state(self, identity):
        if identity not in self.states:
            matches = self.sources.get(identity, ())
            if not matches:
                return "New"
            if any(status in ACTIVE or status in PENDING for status, _ in matches):
                result = "In queue"
            elif any(output and Path(output).is_file() for _, output in matches):
                result = "Downloaded"
            elif any(status in {"completed", "partial"} for status, _ in matches):
                result = "Missing file"
            else:
                result = "Previous attempt"
            self.states[identity] = result
        return self.states[identity]


def existing_downloads(jobs):
    index = DownloadIndex(jobs)
    return {key: index.state(key) for key in index.sources}


def matches_preview(item, query, state, selected):
    words = query.get("text", "").casefold().split()
    if words:
        text = " ".join(str(item.get(key) or "") for key in ("title", "url", "uploader", "playlist")).casefold()
        if not all(word in text for word in words):
            return False
    return ((not query.get("playlist") or query["playlist"] == (item.get("playlist_key") or item.get("playlist")))
            and (not query.get("state") or query["state"] == (state or "New"))
            and (not query.get("checked") or selected))
