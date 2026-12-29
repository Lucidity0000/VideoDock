# VideoDock 0.7.0 validation

Windows x64 · Python 3.12 · December 29, 2026 · [Run the checks](docs/development.md)

The rebuild keeps the existing database and worker protocols. Full includes local speech, alignment and translation. Lightweight omits those runtimes. Both portable profiles share a desktop and CLI runtime and keep the queue worker in its own directory.

## Desktop benchmark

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

## Local video transfer

Five alternating pairs of `tools/benchmark_download.py --runs 1` served a generated two-second video over localhost. The media stage took a median of 4.788 seconds before and 2.283 seconds after the change. Every run fetched the media once. The original requested the containing page twice. The rebuild reads the title, uploader and upload date during the transfer and requests the page once. These timings include local tool startup. Internet speeds, remote extraction and the separate caption stage were outside this benchmark.

Direct requests for immediate subtitle downloads retain their language check before writing media. Playlist previews and dedicated inspections remain separate actions.

## Source checks

The source snapshot passed **355 tests in 94.48 seconds** with zero failures, errors or skips and two SWIG deprecation warnings. This run used a separate source tree with the existing Python environment and media tools. Three publication tests check the documentation links, file selection, archive integrity and credential handling. Ruff, pip check and the Git whitespace check passed.

Before the publication checks were added, the 352 application tests passed twice in 115.17 and 102.21 seconds. Coverage includes SVG artwork at two display scales, English and Traditional Chinese controls, individual progress updates, offline lookup of completed tracks, model jobs across both profiles, single-pass metadata and HTTP range resume.

The final layout pass captured 102 page and dialog views and 42 additional English and Traditional Chinese window states, including 960 × 620 and 1380 × 900. Packaging and tests used Python 3.12. Both Python 3.11 and 3.12 dependency markers were checked against installed package metadata. Python 3.11 was not executed.

## Local Windows builds

The unsigned Lightweight folder is approximately 420 MiB. Full is about 6.23 GiB. These sizes include the bundled media tools and exclude model weights. The two 0.7.0 folders share user settings and queues.

- Both Windows apps passed the seven-page GUI check, SVG rendering, settings and queue actions, worker launch, local HTTP preview, Unicode paths, video and audio stream validation, creator captions with no models, CLI persistence, MP3 conversion and duplicate detection.
- A shared test database held a speech job in Lightweight. Full transcribed that job on CPU using the cached Base model. Lightweight reopened it as complete with the original media intact. Local model installation and selection stayed disabled in Lightweight even with five cached packages. Full enabled those five installed models and verified a staged translation package without another download.
- Full passed the 65-second pause and resume test. The first segment was preserved, all three segments finished, and 17 cues were exported. Additional checks covered active removal, correction and re-export while keeping existing files, and both manual and automatic handoffs between queues.
- The CPU translation check used cached M2M100 weights, generated Traditional Chinese and Japanese, checked three embedded subtitle tracks and their default flags, and burned bilingual subtitles using one source transcription. Full's inference helper reported protocol 2 and memory controls. GPU inference and additional large model inference were outside this run.

## Known limits

- The tests used isolated data, local HTTP fixtures and simulated Google Drive responses. They did not sign in to a live account, transfer files to Drive or check a live video platform.
- CPU caption and translation checks used short fixtures. Review results for the languages, speakers, media lengths and subtitle players you use. Thirty-second speech segments can affect timing and context at a cut. Qwen can repeat text on short fragments and stop decoding. A different recognizer or a [segment fallback](docs/captions.md#recover-a-caption-job) may help.
- GPU inference, additional large-model quality, fresh-machine installation and real sleep, hibernate or shutdown transitions were outside the December 29 checks. Automated power tests substitute the operating-system call.
- The tested portable folders were local and unsigned. See [distribution requirements](DISTRIBUTION.md) before sharing binary builds.
