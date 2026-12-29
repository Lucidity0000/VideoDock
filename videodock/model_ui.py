"""Shared model guidance and installation state for the library and settings."""

from PySide6.QtCore import QObject, Qt, Signal

from . import components, dependencies
from .caption_models import is_ready, model_spec, task_models
from .i18n import tr

# Keep presentation separate from the generated, revision-pinned download manifest.
ADVANCED = frozenset({
    "base", "distil-v3.5", "ark-asr-3b-full", "index-translate-2b-full", "index-translate-9b-full",
})
PURPOSES = {
    "small": "Make everyday multilingual captions on a CPU.",
    "turbo": "Transcribe long videos quickly on an NVIDIA GPU.",
    "qwen3-asr-1.7b-q4-k-m": "Transcribe Chinese speech and dialects with a smaller download and less memory.",
    "qwen3-asr-1.7b-full": "Use the original weights for Chinese speech, dialects and multilingual recordings.",
    "large-v3": "Prioritize multilingual accuracy or retry difficult segments with word timestamps.",
    "ark-asr-0.6b-full": "Try a compact alternative to Whisper or Qwen. Set the spoken language for alignment or translation.",
    "base": "Make quick drafts on a CPU when memory or storage is limited.",
    "distil-v3.5": "Transcribe English lectures, interviews and podcasts. Choose a multilingual model for mixed speech.",
    "ark-asr-3b-full": "Try the larger ARK model for difficult speech when you have more memory.",
    "m2m100-418m": "Translate subtitles offline on a CPU with a small download.",
    "index-translate-2b-q4-k-m": "Translate everyday dialogue quickly with a compact model.",
    "index-translate-2b-full": "Translate everyday dialogue with the original 2B weights in Transformers.",
    "index-translate-9b-q4-k-m": "Translate idioms and nuanced dialogue while keeping memory use below the BF16 version.",
    "index-translate-9b-full": "Use the original 9B weights for nuanced dialogue. Allow extra GPU or system memory.",
    "qwen3-forcedaligner-0.6b-full": "Match words in an existing transcript to the audio for more precise subtitle timing.",
}


def purpose(spec):
    return tr(PURPOSES.get(spec["id"]) or spec["guidance"])


def model_choices(task, *, usable_only=False):
    """Use the same recommended-first order in the library and all four selectors."""
    choices = task_models(task, usable_only=usable_only)
    order = {key: index for index, key in enumerate(PURPOSES)}
    return sorted(choices, key=lambda s: (s["id"] in ADVANCED, order.get(s["id"], len(order))))


def choice_title(spec):
    title = spec.get("family", spec["title"])
    if spec.get("precision"):
        title += " · " + ("BF16" if spec["precision"] == "bf16" else tr("4-bit (Q4_K_M)"))
    if spec["id"] in ADVANCED:
        title += " · " + tr("Advanced")
    return title


def populate_selector(combo, task):
    for spec in model_choices(task, usable_only=True):
        combo.addItem(choice_title(spec), spec["id"])
        combo.setItemData(combo.count() - 1, purpose(spec), Qt.ItemDataRole.ToolTipRole)


class HardwareProbe(QObject):
    """Check once when the library opens, without blocking Qt or loading an ML engine."""

    finished = Signal(dict)

    def run(self):
        from .resources import resource_snapshot

        # Wait off the GUI thread if a monitor is already taking the first sample.
        self.finished.emit(resource_snapshot("system", wait=True))


def hardware_guidance(snapshot):
    """Approximate starting points, not compatibility checks or automatic device choices."""
    gpus = snapshot.get("gpus") or []
    # The inference engines use the first device, not the sum of multiple cards.
    vram = (gpus[0].get("total_mb") or 0) / 1024 if gpus else 0
    if vram >= 8:
        return (
            tr("NVIDIA · {0:.1f} GiB VRAM · Try Whisper Large v3 Turbo for speed or Qwen3-ASR BF16 for Chinese.", vram),
            tr("NVIDIA · {0:.1f} GiB VRAM · Try Index-Translate-9B in 4-bit for quality or 2B for speed.", vram),
        )
    if vram >= 4:
        return (
            tr("NVIDIA · {0:.1f} GiB VRAM · Try Whisper Large v3 Turbo or Qwen3-ASR in 4-bit.", vram),
            tr("NVIDIA · {0:.1f} GiB VRAM · Start with Index-Translate-2B in 4-bit.", vram),
        )
    memory = snapshot.get("ram")
    return (
        tr("Limited RAM · Try Whisper Base under Advanced for a smaller CPU model.")
        if memory and memory[0] < 4 * 1024**3 else tr("For CPU transcription, start with Whisper Small."),
        tr("For CPU translation, start with M2M100 418M."),
    )


def refresh_selector(combo, root, workers, states):
    combo.blockSignals(True)
    try:
        for index in range(combo.count()):
            key = combo.itemData(index)
            if not key:
                continue
            spec = model_spec(key)
            installed = is_ready(root, spec)
            state = model_state(root, spec, workers, states, installed=installed)
            combo.setItemText(index, f"{choice_title(spec)} · {tr(state)}")
            details = f"{tr(state)} · {tr('{0:,} bytes', spec['bytes'])} · {spec['license']}"
            combo.setItemData(index, f"{purpose(spec)}\n{details}", Qt.ItemDataRole.ToolTipRole)
            combo.model().item(index).setEnabled(installed and key not in workers)
        combo.setToolTip(combo.currentData(Qt.ItemDataRole.ToolTipRole) or "")
    finally:
        combo.blockSignals(False)


def model_state(root, spec, workers, states, *, installed=None):
    key = spec["id"]
    if key in workers:
        progress = states.get(key, {})
        total = progress.get("total") or spec["bytes"]
        percent = min(100, int(progress.get("bytes", 0) / total * 100))
        return f"{progress.get('state', 'Downloading…')} · {percent}%"
    if installed is None:
        installed = is_ready(root, spec)
    if installed:
        return "Installed"
    progress = states.get(key, {})
    return "Retry / resume" if progress.get("state") == "Retry / resume" else "Not downloaded"


def refresh_download(combo, status, download, root, workers, states, *, translation=False, settings=None):
    key = combo.currentData()
    download.setVisible(bool(key))
    if not key:
        status.setText(tr("Optional word alignment is off."))
        download.setEnabled(False)
        return
    if components.managed():
        missing = components.missing(model_spec(key), settings)
        if missing and key not in workers:
            family = components.VARIANTS[missing]
            title = tr(components.TITLES[family]) + (" · NVIDIA" if missing != family else "")
            status.setText(tr("Needs {0}", title))
            download.setText(tr("Set up…"))
            download.setToolTip(tr("Choose an engine and review the download size."))
            download.setEnabled(True)
            return
        download.setToolTip("")
    elif not dependencies.local_models_available():
        status.setText(tr(dependencies.LOCAL_MODELS_NOTICE))
        download.setText(tr("Requires Full"))
        download.setToolTip(tr(dependencies.LOCAL_MODELS_NOTICE))
        download.setEnabled(False)
        return
    spec = model_spec(key)
    installed = is_ready(root, spec)
    state = model_state(root, spec, workers, states, installed=installed)
    status.setText(tr('{0} · {1:,.2f} GiB · {2}', tr(state), spec['bytes'] / 1024**3, spec['license']))
    status.setToolTip(tr(states.get(key, {}).get("message", "")))
    if key in workers:
        text = "Downloading…"
    elif installed:
        text = "Installed"
    elif state == "Retry / resume":
        text = "Resume translation download" if translation else "Resume download"
    else:
        text = "Download translation model" if translation else "Download selected model"
    download.setText(tr(text))
    download.setEnabled(not installed and key not in workers)
