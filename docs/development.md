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

Add `--workspace` to visit Queue, History and Library after loading the preview. The benchmark checks the row counts on each page. It reports the desktop working set at each checkpoint, including Python, Qt and the generated input records. These samples exclude optional worker processes. For a large collection, run the same script against both source trees and compare medians across fresh processes.

```powershell
$python = ".\.venv\Scripts\python.exe"
& $python tools/benchmark_desktop.py --jobs 20000 --preview 20000 --workspace --source ..\VideoDock-previous
& $python tools/benchmark_desktop.py --jobs 20000 --preview 20000 --workspace
```

### Desktop table performance

Three pairs of local Windows runs compared the same checkout before and after switching the main tables to Qt models. Each run used a fresh Python 3.12 process with a 1280 × 850 offscreen window. The order of the two versions alternated. Half the jobs were marked complete. The table shows medians. The last two columns sum the time to open Queue, History and Library within each run before taking the median.

| Jobs / preview entries | RAM before | RAM after | Open three pages before | Open three pages after |
| --- | ---: | ---: | ---: | ---: |
| 500 / 200 | 109.8 MiB | 98.1 MiB | 179 ms | 112 ms |
| 5,000 / 5,000 | 277.6 MiB | 128.0 MiB | 1,113 ms | 257 ms |
| 20,000 / 20,000 | 793.0 MiB | 213.5 MiB | 4,835 ms | 944 ms |

RAM was sampled after opening all three pages. For the largest case, Downloads alone with the preview loaded went from 323.0 to 140.6 MiB. Populating the queue took 785 ms before and 176 ms after. Loading the saved list took 2,314 ms before and 677 ms after. A progress event took 2.95 ms before and 3.82 ms after. Writing the initial jobs to SQLite took about 2.3 seconds in both versions. These are desktop measurements. The size of the media tools and the memory required by a running inference model are separate costs.

Run `.\.venv\Scripts\python.exe tools/benchmark_download.py --runs 5` to measure the media stage. It serves a short, generated video over the loopback interface and records elapsed time, page requests and media requests. Pass `--source <checkout>` to benchmark a different local revision with the same installed tools. See [validation results](../RELEASE_VALIDATION.md) for the measured comparisons.

To measure a local release, run `.\.venv\Scripts\python.exe tools/benchmark_portable.py --runs 3 --output .test-artifacts\memory.json`. This uses offscreen windows with isolated data and a generated clip on localhost. Add `--engine-data <test-profile>` to include CPU transcription using the cached Base and speech fixtures. The benchmark reports working sets in bytes and medians in MiB.

## Windows builds

### One portable folder

Use a clean Windows x64 CPython **3.12** distribution with an ordinary standard library and OpenSSL. The portable builder packages that interpreter for isolated worker processes. Machine-specific Python builds that rely on external data files can fail the HTTPS smoke test. This build needs the media tools and packaging dependencies. It skips all speech, GPU and model downloads.

```powershell
.\setup.ps1
.\.venv\Scripts\python.exe -m pip install pyinstaller==6.22.3
.\.venv\Scripts\python.exe tools/build_portable.py
```

Open `dist\VideoDock-0.8.0\VideoDock.exe` or `videodock-cli.exe` and keep the folder intact. The builder refuses to replace an existing destination. It validates the GUI, both command-line entry points, the worker's isolated module paths and HTTPS context, a loopback media download, conversion, creator captions and a job waiting for a missing engine. Logs are under `.test-artifacts\portable\`.

### Installer

For a fresh build with an installer, use `.\packaging\build.ps1` in place of the last command above. The script verifies the media tools, runs the portable builder, compiles a per-user installer and writes SHA-256 manifests. Use `-SkipInstaller` for the app alone or `-ISCC <path>` to select Inno Setup. If required, the script can stage a pinned compiler under `build\`. These builds are unsigned. Review [distribution requirements](../DISTRIBUTION.md) before sharing any binary.

### Source environments

Normal `setup.ps1` installs `requirements-core.txt` and marks the project environment for component management. The older `-Lightweight` option selects the same setup. To try the managed interface in an existing Python 3.12 development checkout without changing its marker, run `.\start.ps1 -Modular`.

For development with preinstalled ML packages, run `.\setup.ps1 -DeveloperRuntime`. This optional path installs `requirements.txt` and populates `.venv-inference` and native assets in `vendor`. It can use several gigabytes. The packaging workflow does not require it. Use a separate virtual environment for tests or set `$env:VIDEODOCK_COMPONENT_MODE = 'preinstalled'` while running the developer test suite with `requirements-dev.txt`.

### Developer runtime disk usage

Developer setup uses hard links for identical DLLs and Python extensions shared by `.venv-inference`, `vendor\cuda12` and the legacy `vendor\inference` helper. Each runtime keeps its original paths. File Explorer can count the same bytes more than once. On a filesystem without hard links, setup keeps independent copies.

For an existing checkout, close VideoDock and run `.\.venv\Scripts\python.exe tools\dedupe_inference.py` to see how much space can be saved. Add `--apply` to share files that match by path, size and SHA-256. Never edit a shared binary in place. Replace it with a new file, as the runtime installer does. This command leaves system toolkits, model weights and release builds untouched.

### Use an installed CUDA toolkit in a developer checkout

With the developer runtime installed, you can opt in to system CUDA for Index GGUF translation. Close VideoDock and build the optional launcher once from the repository root using MinGW-w64 GCC on Windows x64.

```powershell
gcc -O2 -Wall -o vendor\llama\videodock-system-cuda.exe tools\llama_system_cuda.c
.\start.ps1
```

For GPU jobs the source helper checks the versioned `CUDA_PATH_V13_*` folders and `CUDA_PATH` for the three runtime files pinned in `packaging/inference-runtime.lock.json`. The current match is CUDA 13.4. It verifies their SHA-256 hashes before loading them in the server process. The launcher calls the same entry point as the pinned llama.cpp b11457 executable. A missing toolkit, mismatched files or an incompatible entry point leaves the bundled server available. Set `$env:VIDEODOCK_SYSTEM_CUDA = '0'` before launching to disable this Index override for the session.

Whisper and M2M100 look for CUDA 12 cuBLAS in installed toolkits and then in `vendor\cuda12`. Qwen GGUF speech uses its CUDA 12 runtime. PyTorch models such as ARK keep the libraries shipped with PyTorch. Managed components retain their pinned libraries. No system PATH change is needed.

## Integration checks

Use the project Python for each script and a new output folder for each run. The local media server requires loopback access.

- `tools/smoke_packaged.py --app-dir <folder> --output <new-folder>` checks a portable build.
- `tools/smoke_library_features.py --output <new-folder>` exercises source review and FFmpeg subtitle effects. The optional `--memory-check` uses cached Index Q4 and ForcedAligner packages for GPU placement.
- `tools/smoke_playlist_comparisons.py --output <new-folder>` verifies both playlist comparisons with fetched and previewed entries. It checks selective edits, source snapshots and reuse of the preview without another request.

## Model checks

The isolated media, speech and translation fixtures live under `.test-artifacts/`. Only run commands that fetch models when you want those downloads. Use a fresh output directory for each check.

- `tools/smoke_captions.py --download` installs and verifies Base, checks interruption and resume, then transcribes a short test recording. `tools/smoke_translation.py --download` adds M2M100 and checks translated tracks and bilingual burn-in. Use a development environment with the preinstalled CPU dependencies for these fixture downloads.
- Prepare an isolated engine profile with `.\dist\VideoDock-0.8.0\videodock-cli.exe --data-dir .test-artifacts\engines components install cpu`. Replace `cpu` with other engine IDs when running GPU tests.
- Use `--app-dir <folder> --engine-data .test-artifacts/engines --output <new-folder>` with `tools/smoke_captions.py --offline --cpu-only`, `tools/smoke_queue_controls.py --check-release`, `tools/smoke_translation.py --cpu-only` and `tools/smoke_stage_queues.py --auto-download`. The queue test checks a 65-second recording and restarts a worker after idle release.
- `tools/smoke_profile_handoff.py --output <new-folder>` verifies that a job waiting for an engine completes with the same ID after CLI installation. It downloads the CPU engine unless you specify `--source <folder>` with the [offline archives](guide.md#manage-local-engines).
- `tools/smoke_resource_models.py --check-sources` checks pinned repositories and asset URLs. `tools/smoke_gpu_pipeline.py --app-dir <folder> --engine-data <test-profile> --models <fixture-root> --translator index-translate-2b-q4-k-m --align --without-toolkit --output <new-folder>` exercises the Qwen 4-bit speech model, Qwen aligner and Index 2B 4-bit translation model with CPU fallback disabled. It needs the corresponding verified models and NVIDIA engines.

## Architecture and dependency locks

| Area | Modules under `videodock/` |
| --- | --- |
| PySide6 desktop and navigation | `ui.py`, `shell.py`, `caption_ui.py`, `translation_ui.py` |
| SQLite migrations, scheduling and retries | `store.py`, `controller.py`, `queue_policy.py` |
| Media retrieval, conversion and publication | `engine.py`, `media.py` |
| Speech, subtitles, translation and checkpoints | `captions.py`, `caption_pipeline.py`, `subtitles.py`, `translation.py` |
| Model verification and additional inference | `caption_models.py`, `additional_captions.py`, `inference_client.py`, `inference_worker.py` |
| Worker protocol, command line and cloud uploads | `worker.py`, `cli.py`, `drive.py` |
| Optional engines | `components.py`, `component_install.py`, `component_runtime.py`, `component_ui.py` |

Media, model and component transfers use disposable workers. Captioning and translation reuse one worker until it has been idle for 30 seconds. Helper processes keep Torch, transcribe.cpp and llama.cpp separate from CTranslate2. The desktop imports none of these ML libraries. The CPython worker shares the desktop’s native standard library. Its `python._pth` restricts imports to the packaged runtime, excluding the current directory, user site and environment overrides.

[Engine pins](../videodock/component_catalog.json) identify the exact packages, sizes, HTTPS URLs and SHA-256 digests. Use `tools/lock_components.py` with Windows x64 CPython 3.12 to regenerate them deliberately and review the resulting diff. A single writer lock protects changes. Packages are staged separately, checked and activated with an atomic selection record. Model revisions and user jobs live outside this storage.

The tool versions and hashes are in `packaging/dependencies.lock.json`. Only run `tools/fetch_dependencies.py --refresh` for a deliberate update. `requirements-inference.lock.txt` and `packaging/inference-runtime.lock.json` pin the additional runtime. The model catalog uses immutable revisions. Refresh it deliberately with `tools/lock_caption_models.py`, `tools/lock_translation_model.py` or `tools/lock_resource_models.py` and review the diff.

## Prepare a source snapshot

```powershell
.\.venv\Scripts\python.exe tools/prepare_source_publication.py --output .test-artifacts/source-check
```

This prepares a ZIP, a file manifest with hashes and a copy of the allowlisted sources. Use a fresh output path for each snapshot. Inspect the files and the Git diff before publication. The check detects common credential formats and cannot identify every kind of sensitive data.
