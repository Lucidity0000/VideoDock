# Changelog

## Unreleased

- VideoDock is now **Zido 字動**. Use `Zido.exe` and `zido-cli.exe` on Windows or `python -m zido` from source. Existing [profiles and settings backups](docs/guide.md#persistence-and-recovery) still work.

## 0.8.0 — 2026-12-29

- Replace the Lightweight and Full Windows builds with one core. Existing queues, settings, saved media and model folders carry over.
- Add [Models → Components](docs/captions.md#local-engines) in English and Traditional Chinese. Install only the required CPU or NVIDIA engines, review download sizes, switch versions, verify, repair and remove them.
- Share pinned libraries across engines. Check the SHA-256 digest and startup of each new engine before activating it. Preserve partial downloads and let users clear unused files.
- Add [command-line management and offline installation](docs/guide.md#manage-local-engines). Keep local jobs waiting for their specific engine while other stages continue.
- Reuse loaded models across adjacent jobs and release idle workers after 30 seconds. Share Python’s native libraries between the desktop and workers.
- Add [packaged memory measurements](RELEASE_VALIDATION.md) and end-to-end CPU and GPU checks.

## 0.7.0 — 2026-12-29

This source update adds a lighter Windows setup and a redesigned desktop. See the [Windows quick start](README.md#run-on-windows) and [measured results](RELEASE_VALIDATION.md).

### Desktop and performance

- Move Downloads, Queue, Library, History, Download settings, Models and Preferences into a collapsible sidebar. Add keyboard navigation, drag-and-drop link import and English and Traditional Chinese layouts.
- Load secondary pages and diagnostics on demand, batch preview and database changes, paint progress directly in tables and skip idle queue reads. Release closed windows and ignore signals from finished workers.
- Fetch thumbnails only for the selected entry, cancel stale requests and cache at most 24 previews. Load the SVG renderer explicitly on Windows.
- Read metadata while downloading ordinary queue jobs in one yt-dlp process. Preserve language checks for immediate subtitle downloads and the selected language when browsing uninspected videos.
- Fit table columns to the viewport and retain proportions, compact rows, sorting, selection and scroll positions. Save resizable link, preview and queue panels.
- Add separate system and application resource monitors with shared asynchronous sampling, including descendant workers and Windows GPU and video memory usage.

### Queues and library

- Add a full Queue page backed by the same three stage queues. Prioritize, hold, resume or edit selected pending jobs. Keep active work, individual holds, paused stages and relative order intact.
- Combine search, playlist, stage, result and download-state filters. Keep display sorting independent from the saved execution order and identify existing or missing downloads.
- Compare saved playlists with the current list or previous source snapshot. Review selected changes, preserve local edits and reuse preview entries without another fetch.
- Add searchable Library and History notes, remembered external players and playback of original or captioned media. Restore cancelled work to the correct stage with its existing media and checkpoints.
- Add named presets, built-in defaults and validated settings-only JSON backup and restore. Apply presets to individual items or pending batches with review and stage locks.

### Captions, integrations and packaging

- Add independent subtitle outline, shadow and background controls to preview, burning and re-export. Add per-job model placement budgets and GGUF offload controls.
- Add optional Google Drive backup or destination with per-job targets, protected credentials, independent pause and retry, resumable transfers and verification. Resume from server-confirmed offsets after interruptions and retain local files.
- Add a console interface for preview, downloads, queue management, presets and Drive. It shares the desktop's settings, database and single-instance lock.
- Use PySide6 Essentials and add Lightweight setup for media and creator captions. Leave jobs requiring local models for Full while other eligible work continues. Select a compatible NumPy pin for Python 3.11.
- Build optional Windows portable profiles with a shared GUI and CLI runtime. Add repeatable benchmarks and checks for keyboard access, localization, offline caption handoffs, progress and batch operations. The repository ships source only.

## 0.6.1 — 2026-10-27

- Move the shared/custom Settings indicator from preview rows into all three queues, with current shared-value comparisons and difference tooltips.
- Add **Apply all changed** to bulk editing. Apply every edit made since the dialog opened while preserving unedited mixed values and atomic stage locks.
- Hide cancelled schedules immediately and after reopening the panel, while retaining their disabled state in local records.
- Rebuild the GUI in a separate local release; retain the verified 0.6.0 worker/native runtimes and all previous release artifacts.

## 0.6.0 — 2026-10-26

- Add atomic field-selective editing for selected pending jobs and comparisons against current shared settings.
- Add persistent per-stage date/time schedules, individual job holds, drag-and-drop queue order and timestamped job timelines.
- Add opt-in tray operation, independent completion/failure notifications and per-run sleep/hibernate/shutdown with a cancellable countdown.
- Add selected transient-failure retries with persistent bounded backoff, an explicit fallback speech model and durable 30-second transcription checkpoints shared by all speech backends.
- Preserve local 0.5.0 release artifacts and block builds from replacing an existing release target. Older distributions were privately archived and removed during the October 20 cleanup; deleted model packages are not restored.

## 0.5.0 — 2026-10-20

- Add saved, independent auto-start options for download → captioning and captioning → translation. Explicit pauses and paused startup remain respected; handoffs wait for worker cleanup and retain one inference slot.
- Add favorite playlists and custom lists on Downloads. Save checked entries or an empty list, load the saved snapshot, append checked entries from any preview, rename, remove multiple entries or delete the list. Original links remain reference information; queue/history/files are independent.
- Preserve original entry metadata/order, deduplicate videos within each list and migrate existing databases without changing queue records.
- Include the current project license, credits, citation and distribution documents in the local portable/installer builds. Full binary redistribution requirements remain incomplete.
- Validate 121 tests, Ruff, 79 source layout captures, packaged startup/list editing/model selection/download checks and real Base/M2M100 automatic and manual handoffs. Keep the existing Qwen short-fragment limitation and prior inference/compatibility limits explicit.

## 0.4.4 — 2026-10-13

- Refresh the dark theme, navigation, model cards, status colors and vector UI controls.
- Add guidance to empty preview/queue/history tables and show the checked-item count.
- Keep preview actions and a preview row accessible at 1100 × 680; expand playlist intervals with **Ranges…**.
- Display external titles/errors literally and clear stale preview details/actions on reset.
- Retain the 0.4.3 multi-selection caption fix and unchanged worker/inference runtimes.
- Validate 107 source tests, Ruff, 74 layout captures, packaged startup/navigation, installed-model selection and a real local-server download. Preserve 42 previous release artifacts and verify 14,950 reused runtime files against 0.4.3.

### Initial public source publication

- Apply MIT to original VideoDock code/assets and add upstream acknowledgments, primary research citations and citation metadata.
- Correct the distinction between yt-dlp's Unlicense source and its GPLv3+ official Windows executable.
- Exclude environments, caches, model weights, binaries, private media and databases from the repository.
- Split Windows CI into source checks and an explicit internal build option; do not publish bundled binaries until the requirements in [DISTRIBUTION.md](DISTRIBUTION.md) are completed.

The known Qwen short-fragment decoder repetition limitation remains. Functional checks do not establish broad model accuracy, fresh-VM compatibility or binary redistribution compliance. See [RELEASE_VALIDATION.md](RELEASE_VALIDATION.md).
