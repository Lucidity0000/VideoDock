"""Shared installation state for the model library and settings selectors."""

from PySide6.QtCore import Qt

from . import components, dependencies
from .caption_models import is_ready, model_spec
from .i18n import tr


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
            combo.setItemText(index, f"{spec['title']} · {tr(state)}")
            combo.setItemData(index, f"{state}\n{spec['bytes']:,} bytes · {spec['license']}",
                              Qt.ItemDataRole.ToolTipRole)
            combo.model().item(index).setEnabled(installed and key not in workers)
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
