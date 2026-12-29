"""Identity-based playlist comparisons, independent of queue jobs and files."""

from .models import canonical_url


def list_diff(previous, current):
    old = {canonical_url(item["url"]): item for item in previous}
    new = {canonical_url(item["url"]): item for item in current}
    return {"additions": [item for key, item in new.items() if key not in old],
            "removals": [item for key, item in old.items() if key not in new],
            "unchanged": len(old.keys() & new.keys())}
