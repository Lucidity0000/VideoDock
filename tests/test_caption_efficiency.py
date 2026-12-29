import json
import threading
import wave
from pathlib import Path
from types import SimpleNamespace

import pytest

from videodock import additional_captions, captions
from videodock.caption_pipeline import export_sidecar
from videodock.models import DownloadSettings
from videodock.processes import Cancelled
from videodock.translation import TranslationEngine


@pytest.mark.parametrize("fmt", ["srt", "vtt"])
@pytest.mark.parametrize("count", [0, 2])
def test_streamed_sidecars_keep_exact_content(tmp_path, fmt, count):
    cues = [{"start": i, "end": i + 0.9, "text": f"  第一行 {i}\nNext  "} for i in range(count)]
    track = {"language": "en"}
    settings = DownloadSettings(caption_mode="sidecar", caption_format=fmt)
    export_sidecar(tmp_path / "clip.mp4", tmp_path, settings, track, cues, lambda _: None)
    path = Path(track["export_paths"][0])
    text = ("WEBVTT\n\n" if fmt == "vtt" else "") + (
        "1\n00:00:00,000 --> 00:00:00,900\n第一行 0\nNext\n\n"
        "2\n00:00:01,000 --> 00:00:01,900\n第一行 1\nNext\n\n"
        if count else ""
    )
    if fmt == "vtt":
        text = text.replace(",", ".")
    assert path.read_bytes() == (text or "\n").encode()
    assert path.with_name(path.name + ".cues.json").read_bytes() == json.dumps(
        cues, ensure_ascii=False, indent=2
    ).encode()


def test_interrupted_checkpoint_keeps_last_valid_json(tmp_path):
    path = tmp_path / "transcription.json"
    captions.atomic_json(path, {"segments": []})
    before = path.read_bytes()
    with pytest.raises(TypeError):
        captions.atomic_json(path, {"segments": ["valid", object()]})
    assert path.read_bytes() == before
    assert not path.with_name(path.name + ".tmp").exists()


def test_resuming_cached_translation_skips_writes_and_reports_progress(tmp_path):
    engine = TranslationEngine()
    cues = [{"id": str(i), "start": i, "end": i + 1, "text": "Repeated"} for i in range(18)]
    cache, writes, events = {}, [], []
    args = (cues, "en", "en", {"revision": "test"}, tmp_path, DownloadSettings(),
            threading.Event(), events.append, cache, lambda: writes.append(len(cache)))
    first = engine.translate(*args)
    assert writes == [1]
    writes.clear()
    events.clear()
    assert engine.translate(*args) == first
    assert not writes and [event["done"] for event in events] == [8, 16, 18]


def test_transcription_uses_the_prepared_clip_directly(sample_media, tmp_path, monkeypatch):
    engine = captions.CaptionEngine()
    checked = []

    def transcribe(path, **kwargs):
        with wave.open(path, "rb") as stream:
            checked.append((stream.getnchannels(), stream.getframerate(), stream.getsampwidth()))
        segment = SimpleNamespace(start=0.1, end=0.9, text="Hello.", words=[])
        return iter([segment]), SimpleNamespace(language="en")

    monkeypatch.setattr(captions, "is_ready", lambda *_: True)
    monkeypatch.setattr(captions, "run_lines", lambda *_: pytest.fail("Repeated audio conversion"))
    monkeypatch.setattr(engine, "_load", lambda *_: SimpleNamespace(transcribe=transcribe))
    settings = DownloadSettings(caption_mode="sidecar", caption_source="local")
    source = sample_media / "media.mp4"
    job = {"id": "speech", "url": source.as_uri(), "media_path": str(source),
           "destination": str(tmp_path), "settings": settings.to_dict()}
    engine.generate(job, tmp_path / "models", threading.Event(), lambda _: None)
    assert checked == [(1, 16000, 2)]
    assert not engine.alignment_segments


def test_alignment_can_cancel_after_first_cue(tmp_path, monkeypatch):
    cancel = threading.Event()
    calls = []

    class Client:
        def call(self, request):
            calls.append(request["text"])
            return [{"text": request["text"], "start_time": 0, "end_time": 0.5}]

        def close(self):
            calls.append("closed")

    monkeypatch.setattr(additional_captions, "InferenceClient", lambda *_: Client())
    monkeypatch.setattr(additional_captions, "is_ready", lambda *_: True)
    monkeypatch.setattr(additional_captions, "verify_model", lambda *_: tmp_path)
    settings = DownloadSettings(alignment_model="qwen3-forcedaligner-0.6b-full")
    cues = [{"start": i, "end": i + 1, "text": word} for i, word in enumerate(("First", "Second"))]
    with pytest.raises(Cancelled):
        additional_captions.align(captions.CaptionEngine(), cues, tmp_path / "speech.wav", tmp_path,
                                  settings, "en", cancel, lambda _: cancel.set(), 2)
    assert calls == ["First", "closed"]
