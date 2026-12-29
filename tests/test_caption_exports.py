import json
import threading
from pathlib import Path

import pytest

from videodock import caption_pipeline
from videodock.captions import CaptionEngine, reexport
from videodock.models import DownloadSettings


@pytest.mark.parametrize("pending", [None, "queued", "translating"])
def test_retry_reports_unfinished_targets_and_accounts_for_source_language(pending):
    settings = DownloadSettings(translate=True, target_languages=("en", "fr", "ja"))
    tracks = [{"language": "en", "role": "source", "status": "complete"},
              {"language": "fr", "role": "target", "status": "complete"}]
    if pending:
        tracks.append({"language": "ja", "role": "target", "status": pending})
    status, error = caption_pipeline.translation_outcome(settings, tracks, source_cues=[{"language": "en"}])
    assert status == "partial" and error == "ja: Translation incomplete."
    tracks.append({"language": "ja", "role": "target", "status": "complete"})
    assert caption_pipeline.translation_outcome(settings, tracks) == ("complete", "")
    status, error = caption_pipeline.translation_outcome(settings, tracks, source_cues=[{"language": "fr"}])
    assert status == "partial" and error == "en: Translation incomplete."


def test_removing_only_the_final_cue_persists_the_edit(tmp_path):
    source = tmp_path / "source.srt"
    source.write_text("1\n00:00:00,000 --> 00:00:01,000\nFirst\n\n2\n00:00:02,000 --> 00:00:03,000\nLast\n",
                      encoding="utf-8")
    settings = DownloadSettings(caption_mode="sidecar", caption_source="import", subtitle_import=str(source),
                                translation_source_language="en")
    job = {"id": "trim", "settings": settings.to_dict(), "media_path": str(source),
           "destination": str(tmp_path), "url": source.as_uri()}
    events = []
    cancel = threading.Event()
    CaptionEngine().generate(job, tmp_path / "models", cancel, events.append)
    job.update(events[-1])
    cues = json.loads(Path(job["cues_path"]).read_text(encoding="utf-8"))
    assert len(cues) == 2
    reexport(job, {"en": cues[:-1]}, cancel, events.append)
    assert json.loads(Path(events[-1]["cues_path"]).read_text(encoding="utf-8")) == cues[:-1]


@pytest.mark.parametrize("fmt", ["srt", "vtt"])
def test_export_preserves_orphaned_cue_files_and_unrelated_temporary_files(tmp_path, fmt):
    settings = DownloadSettings(caption_mode="sidecar", caption_format=fmt)
    existing = tmp_path / f"clip.en.{fmt}.cues.json"
    existing.write_bytes(b"previous edits")
    temporary = tmp_path / f"clip.en (1).{fmt}.tmp"
    temporary.write_bytes(b"unrelated")
    cues = [{"start": 0, "end": 1, "text": "Updated caption"}]
    track = {"language": "en"}

    caption_pipeline.export_sidecar(tmp_path / "clip.mp4", tmp_path, settings, track, cues, lambda _: None)

    assert existing.read_bytes() == b"previous edits"
    assert temporary.read_bytes() == b"unrelated"
    assert not (tmp_path / f"clip.en.{fmt}").exists()
    sidecar = tmp_path / f"clip.en (1).{fmt}"
    assert track["export_paths"] == [str(sidecar)]
    assert "Updated caption" in sidecar.read_text(encoding="utf-8")
    assert json.loads((tmp_path / f"{sidecar.name}.cues.json").read_text(encoding="utf-8")) == cues


def test_failed_export_releases_both_reservations(tmp_path):
    previous = tmp_path / "clip.en.srt"
    previous.write_bytes(b"previous subtitles")
    settings = DownloadSettings(caption_mode="sidecar")
    cues = [{"start": 0, "end": 1, "text": "Hello", "extra": object()}]
    with pytest.raises(TypeError):
        caption_pipeline.export_sidecar(
            tmp_path / "clip.mp4", tmp_path, settings, {"language": "en"}, cues, lambda _: None
        )
    assert list(tmp_path.iterdir()) == [previous]
    assert previous.read_bytes() == b"previous subtitles"


@pytest.mark.parametrize("failed", [True, False])
def test_edit_and_single_language_retry_preserve_other_translation_outcomes(tmp_path, monkeypatch, failed):
    source = tmp_path / "clip.srt"
    source.write_text("1\n00:00:00,000 --> 00:00:01,000\nOriginal\n", encoding="utf-8")
    settings = DownloadSettings(
        caption_mode="sidecar", caption_source="import", subtitle_import=str(source),
        translation_source_language="en", translate=True, target_languages=("fr", "ja"),
    )
    job = {
        "id": "edit", "settings": settings.to_dict(), "media_path": str(source),
        "destination": str(tmp_path), "url": source.as_uri(),
    }

    def translate(self, cues, language, target, *args):
        if failed and target == "ja":
            raise ValueError("Translation unavailable")
        return [{**cue, "language": target, "text": target + " " + cue["text"]} for cue in cues]

    monkeypatch.setattr(caption_pipeline, "is_ready", lambda *_: True)
    monkeypatch.setattr(caption_pipeline.components, "issue", lambda *_: "")
    monkeypatch.setattr(caption_pipeline.TranslationEngine, "translate", translate)
    events = []
    cancel = threading.Event()
    engine = CaptionEngine()
    engine.generate(job, tmp_path / "models", cancel, events.append)
    job.update(events[-1])
    cues = json.loads(Path(job["cues_path"]).read_text(encoding="utf-8"))
    cues[0]["text"] = "Corrected"
    reexport(job, {"en": cues}, cancel, events.append)
    edited = events[-1]
    job.update(edited, retry_languages=["fr"])
    engine.generate(job, tmp_path / "models", cancel, events.append)
    retried = events[-1]

    for event, french in ((edited, "stale"), (retried, "complete")):
        tracks = {t["language"]: t for t in event["tracks"]}
        assert tracks["fr"]["status"] == french
        assert tracks["ja"]["status"] == ("failed" if failed else "stale")
        assert event["translation_status"] == ("partial" if failed else "stale")
        if failed:
            assert tracks["ja"]["error"] == "Translation unavailable"
            assert event["error"] == "ja: Translation unavailable"

    failed = False
    job.update(retried, retry_languages=["ja"])
    engine.generate(job, tmp_path / "models", cancel, events.append)
    assert events[-1]["translation_status"] == "complete"
    assert not events[-1]["error"]
