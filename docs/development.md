# Developing VideoDock

[Quick start](../README.md) · [Validation results](../RELEASE_VALIDATION.md) · [Distribution checklist](../DISTRIBUTION.md)

## Test a checkout

Windows x64 with Python 3.12 is the tested platform. The project declares Python 3.11 or later. Start PowerShell at the repository root. These commands create a desktop development environment and install the pinned media tools. The separate inference environment and model weights are optional for this suite.

```powershell
python -m venv .venv
$python = ".\.venv\Scripts\python.exe"
& $python -m pip install -r requirements-dev.txt
& $python tools/fetch_dependencies.py
& $python -m pip check
& $python -m ruff check .
$env:QT_QPA_PLATFORM = "offscreen"
New-Item -ItemType Directory -Force .test-artifacts/ci | Out-Null
& $python -m pytest -q --basetemp=".test-artifacts/ci/pytest-$([guid]::NewGuid())" -o cache_dir=.cache/ui-refresh
Remove-Item Env:QT_QPA_PLATFORM
```

Use a new temporary directory each time. Pytest clears an existing `--basetemp`. Close other instances that are using `vendor\` before running setup or fetching dependencies. Run tests and builds separately.

The automated acceptance suite uses an HTTP media server and real yt-dlp, FFmpeg and ffprobe. It covers all four formats, caption timing/embedding/burning, audio caption sidecars, ordering and per-item overrides, duplicate preservation, mixed-success batches, process cancellation, HTTP-range resume, restart recovery, Unicode, unavailable videos, full/unwritable destinations, and update integrity failures. Network-independent tests do not establish that a particular live YouTube video is available from a given account/network.

[Windows CI](https://github.com/Lucidity0000/VideoDock/actions/workflows/windows.yml) runs Ruff and the isolated suite on pushes and pull requests. The optional manual build runs the packaged checks and uploads a validation report. It does not publish a Windows release.

## Benchmarks

Run `.\.venv\Scripts\python.exe tools/benchmark_desktop.py` to measure 500 synthetic jobs and 200 preview entries against an isolated temporary database. Set `--jobs`, `--preview` and optionally `--source <checkout>` to compare other loads or local revisions. The measurements cover desktop operations, with monitors off and no media downloads.

Run `.\.venv\Scripts\python.exe tools/benchmark_download.py --runs 5` to measure the media stage. It serves a short, generated video over the loopback interface and records elapsed time, page requests and media requests. Pass `--source <checkout>` to benchmark a different local revision with the same installed tools. See [validation results](../RELEASE_VALIDATION.md) for the measured comparisons.

## Windows builds

### Portable folders

Run [setup](../README.md#run-on-windows) for the desired profile first. Full needs the dedicated `.venv-inference` environment and the CUDA and llama.cpp runtimes prepared by `.\setup.ps1`. Install PyInstaller into the desktop environment with `.\.venv\Scripts\python.exe -m pip install pyinstaller==6.22.3` (also pinned in `requirements-dev.txt`). With the tools and packages available locally, choose one build command.

```powershell
.\.venv\Scripts\python.exe tools/build_portable.py --profile lightweight
.\.venv\Scripts\python.exe tools/build_portable.py --profile full
.\.venv\Scripts\python.exe tools/build_portable.py --profile both
```

The builder checks the GUI, console and worker with isolated app data and an HTTP video on localhost. It refuses to replace an existing target. Look in `.test-artifacts/portable/` for build logs.

| Output in `dist/` | Included |
| --- | --- |
| `VideoDock-0.7.0-Lightweight/` | Media tools, creator captions, Library, queue, Drive and CLI |
| `VideoDock-0.7.0-Full/` | All of the above, plus speech, translation and alignment runtimes |

Keep each folder intact and launch `VideoDock.exe` or `videodock-cli.exe`. Open one copy at a time. Both profiles use the same database by default. Model weights are installed separately. These folders are unsigned. Review [distribution requirements](../DISTRIBUTION.md) before sharing a build.

### Installer

For the separate installer workflow, prepare Full and install `requirements-dev.txt`. Run `.\packaging\build.ps1` to build the inference helper, caption worker and windowed GUI with PyInstaller, then compile a per-user installer. Use `-SkipInstaller` to build just the application or `-ISCC <path>` for an existing compiler. Otherwise the script can stage a hash-verified Inno Setup compiler under `build\`. This workflow replaces worker files under `vendor\`. Use a separate checkout for packaging if the current one is in use.

## Integration checks

Use the project Python for each script and a new output folder for each run. The local media server requires loopback access.

- `tools/smoke_packaged.py --app-dir <folder> --output <new-folder>` checks a portable build.
- `tools/smoke_library_features.py --output <new-folder>` exercises source review and FFmpeg subtitle effects. The optional `--memory-check` uses cached Index Q4 and ForcedAligner packages for GPU placement.
- `tools/smoke_playlist_comparisons.py --output <new-folder>` verifies both playlist comparisons with fetched and previewed entries. It checks selective edits, source snapshots and reuse of the preview without another request.

## Model checks

Only run `--download` checks when you want to fetch the listed weights. These fixtures live under `.test-artifacts/`, separate from the application's model library.

- `tools/smoke_captions.py --download` installs and verifies Base, checks interruption and resume, then transcribes the pinned Whisper speech fixture offline. The checks cover embedding, burning and GPU fallback.
- `tools/smoke_translation.py --download` installs the translation fixture and checks English to Traditional Chinese and Japanese translation, three embedded tracks and bilingual burning from one transcription.
- For an installed Full folder, pass `--app-dir <folder> --output <new-folder>` to `tools/smoke_captions.py --offline`, `tools/smoke_queue_controls.py` or `tools/smoke_translation.py`. The captions and translation checks accept `--cpu-only`.
- With the same fixtures and a fresh output directory, `tools/smoke_stage_queues.py --auto-download` checks handoffs in Full. Use `tools/smoke_profile_handoff.py --output <new-folder>` to check a shared job across both portable CLIs.
- `tools/smoke_resource_models.py --check-sources` checks pinned repositories and asset URLs. Adding `--download` installs and verifies Index-Translate-2B Q4_K_M. After building, `--download --packaged --seed-from-source` reuses the verified partial file to check a ranged transfer through the worker.

## Architecture and dependency locks

| Area | Modules under `videodock/` |
| --- | --- |
| PySide6 desktop and navigation | `ui.py`, `shell.py`, `caption_ui.py`, `translation_ui.py` |
| SQLite migrations, scheduling and retries | `store.py`, `controller.py`, `queue_policy.py` |
| Media retrieval, conversion and publication | `engine.py`, `media.py` |
| Speech, subtitles, translation and checkpoints | `captions.py`, `caption_pipeline.py`, `subtitles.py`, `translation.py` |
| Model verification and additional inference | `caption_models.py`, `additional_captions.py`, `inference_client.py`, `inference_worker.py` |
| Worker protocol, command line and cloud uploads | `worker.py`, `cli.py`, `drive.py` |

Download and model operations use disposable workers. Captioning and translation share a persistent worker. The windowed GUI excludes the local machine-learning libraries. The Full worker includes faster-whisper, CTranslate2, PyAV and ONNX VAD. Use `VIDEODOCK_INFERENCE_SOURCE=1` to select the source inference helper for diagnostics.

The tool versions and hashes are in `packaging/dependencies.lock.json`. Only run `tools/fetch_dependencies.py --refresh` for a deliberate update. `requirements-inference.lock.txt` and `packaging/inference-runtime.lock.json` pin the additional runtime. The model catalog uses immutable revisions. Refresh it deliberately with `tools/lock_caption_models.py`, `tools/lock_translation_model.py` or `tools/lock_resource_models.py` and review the diff.

## Prepare a source snapshot

```powershell
.\.venv\Scripts\python.exe tools/prepare_source_publication.py --output .test-artifacts/source-check
```

This prepares a ZIP, a file manifest with hashes and a copy of the allowlisted sources. Use a fresh output path for each snapshot. Inspect the files and the Git diff before publication. The check detects common credential formats and cannot identify every kind of sensitive data.
