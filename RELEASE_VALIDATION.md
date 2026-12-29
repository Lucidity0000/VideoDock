# VideoDock 0.8.0 validation

Windows x64 · CPython 3.12 · December 29, 2026 · [Run the checks](docs/development.md)

## Windows package size

The new core includes the desktop, CLI, workers, media tools and documentation. All sizes below exclude media and model weights. MiB and GiB use powers of 1,024.

| Portable folder | Size |
| --- | ---: |
| 0.7.0 Lightweight | 420.0 MiB |
| 0.7.0 Full | 6.23 GiB |
| **0.8.0 core** | **396.6 MiB** |
| Core with the optional Whisper and M2M100 CPU engine | 652.5 MiB |
| Core with all four CPU engines | 1.53 GiB |
| Core with all four NVIDIA engines | 5.49 GiB |

The local Windows installer is **124.2 MiB**. The core is 5.6% smaller than the old Lightweight folder and 93.8% smaller than Full. FFmpeg and ffprobe account for about 201 MiB and Deno for 93 MiB. Full previously included the speech, translation, alignment and GPU libraries up front. Installing only the CPU speech engine now needs an 85.8 MiB download.

The combined figures add each active package’s unpacked files once to the core. Shared NVIDIA libraries use hard links on NTFS. Allow extra room for receipts, caches, temporary archives, copies on volumes without hard links and the [models you choose](docs/captions.md#local-engines).

## Packaged memory

Five runs of [the portable benchmark](tools/benchmark_portable.py) used fresh, isolated profiles on one Windows laptop. Each row shows the median working set in MiB. The desktop was sampled four seconds after launch in Qt offscreen mode. Neither desktop scenario imported the ML libraries.

| Scenario | Median | Range |
| --- | ---: | ---: |
| Desktop with an empty queue | 90.1 MiB | 88.3–94.0 MiB |
| Desktop with 500 paused jobs | 97.0 MiB | 96.7–97.6 MiB |
| CLI downloading and converting a local MP4 to MP3, peak | 184.4 MiB | 183.5–184.6 MiB |
| CLI transcribing a recording with Whisper Base on CPU, peak | 344.9 MiB | 318.1–352.2 MiB |

An earlier three-run build check measured 89.5–90.7 MiB idle, 95.9–99.7 MiB with 500 jobs, 183.9–184.7 MiB for MP3 and 297.5–343.7 MiB for CPU transcription. The table uses only the five runs of the final executables.

The CLI runs sample the process and its children together about every 50 ms. They exclude the desktop. Summed working sets can count shared pages more than once and short peaks may fall between samples. GPU memory is separate. Larger models, concurrency and different media can change the results.

## Functional checks

The local suite passed **390 tests** with two SWIG deprecation warnings. Ruff and dependency checks passed.

- The core passed seven-page desktop, SVG, CLI, worker isolation, HTTPS initialization and local media checks. Video, MP3 conversion, Unicode paths and creator captions worked without AI engines. English and Traditional Chinese component dialogs were checked with empty, CPU and NVIDIA profiles.
- The CPU engine was downloaded, verified, installed from offline archives and removed in isolated profiles. A waiting speech job kept its ID and completed after installation. The saved model remained available after engine removal. Cancelling and retrying from the desktop completed the CPU setup, verified a staged Base model and enabled **Use**.
- A 65-second recording exercised pause, checkpoint recovery and resume. The worker shut down after 30 seconds idle and a later job started a new worker.
- On an NVIDIA GeForce RTX 5070 Ti Laptop GPU, tests disabled CPU fallback and excluded the system CUDA toolkit from PATH. Qwen GGUF transcription, forced alignment and Index 2B GGUF translation produced Traditional Chinese and Japanese subtitles, three embedded tracks and a bilingual burn-in. A separate check exercised NVIDIA Whisper and M2M100.

## Historical 0.7.0 results

The following sections describe the previous two-build release. They record earlier source performance comparisons and integration checks.

### Desktop benchmark

Five pairs of fresh processes alternated which version ran first. Both used the same Python environment, a 1280 × 850 Qt offscreen window, the SVG plugin, isolated SQLite databases, 500 synthetic jobs, 200 preview entries and disabled monitors. The baseline is a local snapshot of 0.7.0 immediately before the desktop rebuild. Each figure is a median. Window time starts after imports and application creation. Progress timing includes delivery of the event and processing Qt events. The working set covers the desktop process at the point in the benchmark described in each row.

| Operation | Previous source | Rebuild |
| --- | ---: | ---: |
| Construct and show the first window | 417.26 ms | 181.60 ms |
| Initial child widgets | 1,364 | 534 |
| Initial desktop working set | 102.4 MiB | 88.7 MiB |
| Enqueue 500 items | 614.42 ms | 50.79 ms |
| Populate the workspace | 251.16 ms | 37.13 ms |
| Refresh the workspace | 114.08 ms | 7.60 ms |
| Load 200 saved entries | 8,428.50 ms | 48.24 ms |
| Uncheck all 200 entries | 206.41 ms | 2.44 ms |
| Apply a preview filter | 48.05 ms | 5.19 ms |
| Process one progress event | 137.26 ms | 2.98 ms |
| Desktop working set with preview | 131.1 MiB | 94.1 MiB |

Repeat with `tools/benchmark_desktop.py` and the optional `--source` argument. Results depend on the machine and data. The benchmark does not measure download throughput, media conversion, inference or model memory.

A single larger run with 5,000 jobs and 2,000 preview entries used 132.8 MiB with the preview loaded. List loading took 249.54 ms and the median progress event took 2.75 ms. In a separate idle check with both resource monitors enabled, the desktop used 94.6 MiB. During 12.68 seconds after warmup it executed zero SQL statements, used 0.25 CPU seconds in the main process and left the speech and translation libraries unloaded.

### Local video transfer

Five alternating pairs of `tools/benchmark_download.py --runs 1` served a generated two-second video over localhost. The media stage took a median of 4.788 seconds before and 2.283 seconds after the change. Every run fetched the media once. The original requested the containing page twice. The rebuild reads the title, uploader and upload date during the transfer and requests the page once. These timings include local tool startup. Internet speeds, remote extraction and the separate caption stage were outside this benchmark.

Direct requests for immediate subtitle downloads retain their language check before writing media. Playlist previews and dedicated inspections remain separate actions.

### Source checks

The source snapshot passed **355 tests in 94.48 seconds** with zero failures, errors or skips and two SWIG deprecation warnings. This run used a separate source tree with the existing Python environment and media tools. Three publication tests check the documentation links, file selection, archive integrity and credential handling. Ruff, pip check and the Git whitespace check passed.

Before the publication checks were added, the 352 application tests passed twice in 115.17 and 102.21 seconds. Coverage includes SVG artwork at two display scales, English and Traditional Chinese controls, individual progress updates, offline lookup of completed tracks, model jobs across both profiles, single-pass metadata and HTTP range resume.

The final layout pass captured 102 page and dialog views and 42 additional English and Traditional Chinese window states, including 960 × 620 and 1380 × 900. Packaging and tests used Python 3.12. Both Python 3.11 and 3.12 dependency markers were checked against installed package metadata. Python 3.11 was not executed.

### Local Windows builds

The unsigned Lightweight folder is approximately 420 MiB. Full is about 6.23 GiB. These sizes include the bundled media tools and exclude model weights. The two 0.7.0 folders share user settings and queues.

- Both Windows apps passed the seven-page GUI check, SVG rendering, settings and queue actions, worker launch, local HTTP preview, Unicode paths, video and audio stream validation, creator captions with no models, CLI persistence, MP3 conversion and duplicate detection.
- A shared test database held a speech job in Lightweight. Full transcribed that job on CPU using the cached Base model. Lightweight reopened it as complete with the original media intact. Local model installation and selection stayed disabled in Lightweight even with five cached packages. Full enabled those five installed models and verified a staged translation package without another download.
- Full passed the 65-second pause and resume test. The first segment was preserved, all three segments finished, and 17 cues were exported. Additional checks covered active removal, correction and re-export while keeping existing files, and both manual and automatic handoffs between queues.
- The CPU translation check used cached M2M100 weights, generated Traditional Chinese and Japanese, checked three embedded subtitle tracks and their default flags, and burned bilingual subtitles using one source transcription. Full's inference helper reported protocol 2 and memory controls. GPU inference and additional large model inference were outside this run.

## Known limits

- The tests used isolated data, local HTTP fixtures and simulated Google Drive responses. They did not sign in to a live account, transfer files to Drive or check a live video platform.
- CPU caption and translation checks used short fixtures. Review results for the languages, speakers, media lengths and subtitle players you use. Thirty-second speech segments can affect timing and context at a cut. Qwen can repeat text on short fragments and stop decoding. A different recognizer or a [segment fallback](docs/captions.md#recover-a-caption-job) may help.
- The GPU checks covered selected models and one device. Model quality comparisons, fresh-machine installation and real sleep, hibernate or shutdown transitions were outside this validation. Automated power tests substitute the operating-system call.
- The tested portable folders were local and unsigned. See [distribution requirements](DISTRIBUTION.md) before sharing binary builds.
