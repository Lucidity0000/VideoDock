# Zido user guide

[Windows setup](../README.md#run-on-windows) · [Queues](#queue-controls) · [Saved lists](#favorite-playlists-and-custom-lists) · [Captions](captions.md) · [Drive](#google-drive-destination-or-backup) · [CLI](#command-line-interface) · [Troubleshooting](#troubleshooting)

## Keyboard shortcuts

| Keys | Action |
| --- | --- |
| Ctrl+L | Focus the links box |
| Ctrl+O | Import a text file |
| Ctrl+Enter | Preview the links |
| Ctrl+Shift+Enter | Add checked entries to the queue |
| Ctrl+F | Focus search on Downloads, Queue, Library or History |
| Ctrl+1 through Ctrl+7 | Open a page in sidebar order |
| Ctrl+B | Collapse or expand the sidebar |
| F1 | Open the shortcuts list |

## Preview and download

1. Paste links one per line, click **Paste** to append clipboard links, or drag links or UTF-8 `.txt` files onto Downloads. Blank lines and lines starting with `#` are ignored. **Clear** empties the links and preview. Queued work stays intact.
2. Click **Preview links** and check the videos to save. To pick by playlist position, use **Ranges…** and enter an inclusive range such as `1-5, 8, 12-20`. **Select ranges** changes the checkboxes. **Add ranges** queues those entries directly with their per-item settings. Overlaps count once. Missing or private positions stay as gaps.
3. Use **Inspect selected** for resolutions and available caption languages. Open **Download settings** for shared defaults or **Item settings** for an individual entry.
4. Choose **Save to → Browse…**. **Open** shows that folder in File Explorer. Click **Add selected to queue**, select **Downloading**, then click **Start queue**. Queued items keep the settings they had when added.

### Format, resolution and captions

MP4 uses H.264 video and AAC audio. WebM uses VP8, VP9 or AV1 with Opus or Vorbis. Zido prefers compatible streams. FFmpeg converts incompatible streams when conversion is enabled.

Resolution sets a maximum. Zido selects the best source under the limit and checks unknown resolutions after download, downscaling if needed. Audio presets set the output bitrate. Transcoding cannot improve the original source quality.

Two jobs run at once by default. Change this to 1–4 in **Preferences**. Shared settings can be saved with **Save defaults**, and settings and the default destination are remembered when adding a batch. Uncheck **Remember destination** for a temporary batch location.

Caption choices distinguish creator-provided and automatic captions. The language field uses exact source codes (for example `en`, `en-orig`, or `zh-Hant`). Missing languages fail with available alternatives instead of silently omitting captions. SRT/VTT files are retained for every caption mode. Video supports embedding and optional burned captions. MP3 and M4A always save captions separately. See the [captions guide](captions.md) for offline transcription, translation and correction.

## Queue controls

Zido opens with three paused queues. **Downloading** retrieves and converts media, **Captioning** acquires or transcribes source captions, and **Translating** creates and exports additional tracks. Captioning and translating share one inference slot. Downloads run independently. Each queue shows its own progress. Downloading also shows speed and estimated time remaining.

Open **Options** beside **Save to** for playlist folders, duplicate handling and automatic handoffs. **Auto-start captioning after download** and **Auto-start translation after captioning** are initially off. Each handoff starts the whole next queue, including older pending items. Adding jobs alone never starts a queue. Explicitly pausing a stage blocks subsequent handoffs until you start it or re-enable its auto-start option.

| Action | What happens |
| --- | --- |
| **Pause queue** | Active work finishes. The queue stops starting new jobs. |
| **Hold** or **Resume** on Queue | Pause or release individual entries. Downloads and inference retain partial files and checkpoints. An incomplete speech segment can run again. Conversion and export must finish. A paused queue still needs **Start queue**. |
| **Cancel selected** | Interrupt the selected work. |
| **Retry selected** | Reuse saved progress. Resuming a partial transfer requires server support. |
| **Remove selected** | Stop active work and take the entries out of the queue. History, completed media and partial files stay on disk. The same download can be added again. |

Use **Prioritize** on the Queue page, or **Downloads → More… → Prioritize selected**, to move selected pending jobs ahead of other waiting jobs in that stage. Multiple jobs keep their existing relative order. Active jobs keep running, individually held jobs stay held, and paused queues stay paused. The order survives restart and applies even when filters hide other waiting work.

### Edit, compare and reorder

Open the expanded controls on **Queue** or **More…** on **Downloads**.

- **Edit selected pending jobs…** starts with the first job’s saved values. Check the fields to change and click **Apply**, or use **Apply all changed** for all edited fields. Every selected job must be pending. Downloaded media settings and completed caption sources are locked. The entire selection is validated before saving.
- **Compare selected with shared settings…** shows saved and current values. Hover over **Shared** or **Custom** for details. Changing defaults does not rewrite existing jobs.
- Drag pending jobs within a queue to change their execution order. Active jobs stay in place. Double-click a row or select **Job timeline…** to see changes, holds, retries, segment recovery and errors.

### Schedule a queue

**Queue schedules…** sets one-time Start, Pause or Resume actions in local time. Zido stores the times in UTC. Leave the app open or running in the tray. Schedules cannot wake the computer. Overdue actions appear as **missed** at launch. Cancelled schedules disappear from the panel and remain disabled.

**Background and completion…** controls desktop notifications and closing to the tray. The tray menu can show the window, start or pause each queue and exit. Notification delivery depends on Windows settings.

The default completion action is **Do nothing**. You can arm **Sleep**, **Hibernate** or **Shut down** for the current run. All queues and uploads must succeed. Holds, pending retries, model operations, background work or a future schedule block the action. The 60-second countdown can be cancelled. New work cancels it too. The action disarms after use, cancellation or exit. Shutdown does not force-close other apps.

### Automatic retries

**Download settings → Media → Automatic retries** selects connection/timeouts, HTTP 429 rate limits and/or HTTP 500/502/503/504 failures. Retries are off by default, bounded to 0–10 per stage and use exponential delays capped at one hour. Retry timing/counts survive restart and respect queue/job pauses. Authentication, missing/private media, disk/permission problems, model memory errors and decoder repetition require review. A manual retry resets the retry budget.

For model fallback and saved speech segments see [Recover a caption job](captions.md#recover-a-caption-job).

## Favorite playlists and custom lists

1. Preview links, check the entries to keep and open **Saved lists → Save as…**. Choose **Favorite playlist** or **Custom list**. Clear **Include checked preview entries** for an empty list.
2. **Load list** restores the local copy without a network request. Current download settings apply. Use **Inspect selected** for current formats and caption languages.
3. **Add selected** appends checked videos from any source and skips existing entries by video identity. **Edit list…** lets you rename, reorder, remove entries or delete the list. Load it again to see your edits. Queued jobs, history and files stay intact.

### Review changes before updating

Lists update only when you request it. Open **Refresh / update…** and choose how to compare the incoming videos.

| Comparison | Use it when… |
| --- | --- |
| **Compare with saved playlist** | You want the differences from the current local list. |
| **Compare with previous source** | You want to keep local additions and removals while reviewing changes upstream. This requires an earlier accepted fetch. |

Use stored or replacement links to fetch the playlist. Switch comparison modes without fetching again, or click **Fetch links** for a fresh request. To reuse the current preview, click **Use checked preview videos**. This captures checked entries in preview order without contacting the source. Reopen the dialog to capture a different selection.

Before **Apply selected changes**, inspect removals carefully, especially if some entries are unavailable. Additions start checked and removals unchecked. Changes already reflected in the list are disabled. **Use incoming order** puts retained incoming videos first and local-only entries last. Otherwise additions are appended.

An accepted fetch saves the entire incoming snapshot as the next comparison baseline, including unchecked differences. A preview-based update keeps the previous source snapshot and links. Cancelling or a failed fetch saves nothing. If the local list changes during review, compare it again before applying.

## Library, history and playback

**Library** combines saved media and list entries. **History** keeps completed, failed and cancelled jobs. Search matches every entered word across titles, URLs, uploaders and notes. **Edit notes…** keeps a list entry’s notes separate from the corresponding download. **Load saved list** opens a preview and **Show in history** finds a media job.

- **Filters…** combines inclusive dates, stage results, format, language and model. Local added and updated dates use list timestamps for list entries and job timestamps for media. Unknown values cannot match a specific filter. **Reset** clears the criteria.
- **Any recorded outcome** shows jobs with a result for the selected stage. **No result yet** includes missing, pending and queued stages. **Overall result** uses the entire job.
- Choose **System default** or **Choose player…** to remember an external player. **Play downloaded media** opens the original if available. **Play captioned video** needs an embedded or burned output. Re-export sidecar subtitles first if needed.
- **Restore cancelled to queue** resumes the appropriate stage with saved settings and checkpoints. Missing remote media returns to downloading. Missing local files, active jobs and equivalent pending jobs are skipped. Start the queue if paused.
- **Clear selected history** and **Clear cancelled history** remove terminal records. Files, subtitles, checkpoints and partial downloads stay on disk. Pending and active jobs cannot be cleared.

## Preview, queue and layout controls

**Filters keep your checkmarks.** The preview shows how many checked videos are hidden. **Add selected to queue** includes all checked videos in preview order. To queue just the current results, choose **Filters… → Select shown only** first. This checks the visible videos and unchecks the rest. **Reset** clears the filters and keeps your selection.

Preview search includes title, URL, uploader and playlist. Sorting keeps checkboxes and per-item settings attached to each entry. Range selection uses original playlist positions.

**Existing download** checks the video identity across retained jobs. It shows **New**, **In queue**, **Downloaded**, **Missing file** or **Previous attempt**. A completed duplicate is skipped only when the recorded file still exists and its settings, destination and optional Drive target also match. Explicit duplicates get numbered names. Filename templates must include `%(id)s` and cannot create folders.

The full **Queue** page and the queues on **Downloads** share jobs and controls. Each view keeps its own filters. Filtering a job out of view leaves it eligible to run.

### Resize and reorder

- Drag the dividers below the link box and the preview. **Minimize / Restore** collapses each panel independently. Sizes and collapse states survive restart.
- Right-click a table header for column visibility, **Compact rows**, fit and reset actions. Keep at least one column visible. Drag headers to reorder. Drag a divider to redistribute available width or double-click to fit contents. Hover over long values for details.
- **Reset columns** restores automatic widths. Manual proportions follow window size and are included in settings backups. Hidden columns recover their widths when restored.

| Where you drag rows | What changes |
| --- | --- |
| Preview | Order used for queueing and checked-preview comparisons |
| Queue | Persistent execution order for pending jobs |
| Library and History | Saved display order until you sort again |
| Uploads and comparisons | Display order |
| Saved-list editor | Saved entry order, keeping the source baseline |
| Cue editor | Display order. Text stays attached to the same cue and exports use timestamps. |

## Settings presets, backup and interface language

Open **Settings presets / backup…** under **Download settings** or **Preferences**. Choose a built-in preset, save a named preset or export a versioned JSON backup. To import, review the values and choose **Restore reviewed settings**. Validation happens before replacement.

| Included | Excluded |
| --- | --- |
| Current download and destination controls, including unsaved edits | Credentials, Drive configuration and player executable lists |
| Saved concurrency, handoffs, notifications, language, monitors and layout | Queued jobs, history, media and model weights |

In **Item settings** or **Edit selected pending jobs…**, **Load into editor** changes the editor only. Review the checked fields before applying. Existing stage locks still apply.

Choose **English** or **繁體中文** under **Interface language** and restart Zido. This setting is independent of spoken language, captions and translations. Technical identifiers, titles, notes and upstream error messages may keep their original text.

## Google Drive destination or backup

1. Create a **Desktop app** OAuth client with the Drive API enabled. Keep its JSON file private. See [Google’s desktop setup](https://developers.google.com/identity/protocols/oauth2/native-app).
2. Open **Google Drive…** beside **Save to** or **Preferences → Google Drive destination / backup…**. Choose the client file and connect in your browser.
3. Leave the folder ID empty to create a **Zido** folder or reuse the existing app folder, including one named **VideoDock**. A supplied folder must be accessible to the client and allow new files. The [`drive.file` scope](https://developers.google.com/workspace/drive/api/guides/api-specific-auth) limits access to existing folders.
4. Choose **Backup** to upload after saving locally, or **Destination** to use the local folder for staging. Enable automatic uploads and save. Both modes retain local files, so allow enough disk space.

Each queued job keeps its original account and folder. Uploads start after all enabled media and subtitle stages succeed. The app sends the completed media, recorded subtitles and editable cues. Missing recorded files produce an error.

### Resume an upload

**Queue** lists progress, receipts and errors. After restarting, start a queue or choose **Resume uploads**. **Pause uploads** and **Retry failed uploads** work independently of the media stages. Pending, active or failed uploads prevent automatic power actions.

After a network interruption, the app checks the [server-confirmed position](https://developers.google.com/workspace/drive/api/guides/manage-uploads) and retries with bounded delays. It retains the remote ID, verifies size and MD5 on completion and avoids overwriting unrelated files. Retrying an upload reuses existing local files.

Credentials and resumable session URLs live under the app data directory’s `private/` folder. Windows protects them with DPAPI. **Disconnect** stops transfers, removes local credentials and disables uploads for new jobs. Reconnect the original account before retrying that account’s jobs.

## Command-line interface

Run `.\.venv\Scripts\python.exe -m zido cli --help` from a checkout, `.\zido-cli.exe --help` in a portable folder or `zido-cli --help` after installing the project. Without `cli`, `python -m zido` opens the desktop.

The CLI shares the app’s settings, queue and instance lock. Close the GUI or pass `--data-dir <isolated-folder>` before the command. Use `--json` before the command for structured results and JSON-lines progress.

### Manage local engines

Run `components list` to see each engine’s name, status and remaining download size. From source, replace `.\zido-cli.exe` with `.\.venv\Scripts\python.exe -m zido cli`. See [local engines](captions.md#local-engines) for the model mapping.

```powershell
.\zido-cli.exe components list
.\zido-cli.exe components install cpu
.\zido-cli.exe components verify cpu
.\zido-cli.exe components repair cpu
```

For an offline machine, use `components fetch` on a connected computer and transfer the resulting folder. Use the same Zido version at both ends. The install checks each archive against the bundled size and SHA-256 pins. Model weights are separate. Select a model folder containing previously verified weights to use them offline.

```powershell
.\zido-cli.exe components fetch cpu "D:\Offline\Zido"
.\zido-cli.exe components install cpu --source "D:\Offline\Zido"
```

Use `components remove cpu` to remove the selected engine and `components clean` to clear unneeded packages and partial engine downloads. These operations preserve model files.

### Queue examples

Replace `VIDEO_ID` and `PLAYLIST_ID` with sources you have permission to use and choose an existing local drive. The following commands show independent examples.

```powershell
.\.venv\Scripts\python.exe -m zido cli preview "https://www.youtube.com/watch?v=VIDEO_ID"
.\.venv\Scripts\python.exe -m zido cli add "https://www.youtube.com/playlist?list=PLAYLIST_ID" --destination "D:\Videos"
.\.venv\Scripts\python.exe -m zido cli run --stage download
.\.venv\Scripts\python.exe -m zido cli --json jobs
.\.venv\Scripts\python.exe -m zido cli download "https://www.youtube.com/watch?v=VIDEO_ID" --format mp3 --destination "D:\Audio"
.\.venv\Scripts\python.exe -m zido cli preset export "settings-backup.json"
.\.venv\Scripts\python.exe -m zido cli preset import "settings-backup.json"
```

- `add` only queues jobs. `download` queues and runs pending work. `run` accepts `--stage download`, `caption`, `translation` or `all`.
- `retry`, `cancel` and `remove` accept full IDs from `jobs`. Ctrl+C stops the CLI’s workers and keeps unfinished work.
- `preset list/save/apply/delete/export/import` manages settings. Use `--preset <name-or-json>` with `add` or `download` to override the current batch.
- `drive connect --client <desktop-client.json> [--folder <id>] [--mode backup|destination]` configures Drive. Use `--drive` with `add` or `download`. The `drive` commands include `status`, `disconnect` and `retry`. Retrying uploads leaves the media stages alone.

| Exit code | Meaning |
| ---: | --- |
| 0 | Success |
| 1 | Failed or partial processing or uploads |
| 2 | Invalid input or configuration |
| 3 | A hold, missing engine or missing model can block pending work. Engines and models require an explicit installation. |
| 130 | Interrupted |

## Persistence and recovery

New Windows profiles use `%LOCALAPPDATA%\Zido\zido.sqlite3`. If you already use VideoDock, Zido reuses `%LOCALAPPDATA%\VideoDock` in place when no Zido profile exists. This keeps your queue, settings, model files and Drive connection together. Existing `videodock.sqlite3` databases and version 1 settings backups still work.

To select a profile explicitly, use `--data-dir` in the CLI or set `ZIDO_DATA_DIR`. The older `VIDEODOCK_DATA_DIR` variable still works when the new one is unset. A single-instance lock prevents two windows from operating the same queue.

Interrupted jobs return to the appropriate paused queue at launch. Holds and completed stages stay intact. Closing stops workers and preserves pending work unless close-to-tray is enabled. The app migrates existing database records automatically.

| Data | Location under the destination |
| --- | --- |
| Partial media, also kept after cancellation | `.videodock/<job-id>/` |
| Saved transcription segments | `.videodock-captions/<job-id>/transcription.json` |

Temporary caption audio is cleared on completion, failure or graceful cancellation. After a forced stop the next retry clears it. Zido checks free space and write access, validates media with ffprobe and reserves output names to preserve existing files.

## Dependencies and updates

Windows builds include FFmpeg, ffprobe, Deno, and the official yt-dlp executable (including its EJS components). Source installs also include `yt-dlp[default]` as a fallback. Tools can be supplied in `vendor/` or on PATH. Check their detected locations in **Preferences**.

**Check engine update** reads the official yt-dlp GitHub release. **Install verified update** checks the release asset's SHA-256 digest, exact size, and reported version before atomically installing it under the app data directory. The current engine is retained on any failure. Installation pauses the queue and requires active jobs to finish first. The app does not enable remote EJS script downloads.

`packaging/dependencies.lock.json` records the exact bundled release URLs and SHA-256 hashes. `python tools/fetch_dependencies.py --refresh` deliberately resolves and locks newer tool versions. See [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md) for licenses and source references.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| The launcher asks for setup | In the project folder, run one of the [setup commands](../README.md#run-on-windows). For a specific interpreter, use `.\setup.ps1 -Python "C:\Path\To\python.exe"`. |
| A tool is missing | Run `.\.venv\Scripts\python.exe -m zido --diagnose` to print detected locations. Close the app and run setup for your profile to restore the pinned tools. |
| A job stays queued | Check the selected stage, individual holds, schedules, retry time and **Job timeline…**. Review [queue controls](#queue-controls). |
| A job waits for a model | Select the job and click **Download required model**. Install the [engine](captions.md#local-engines) if prompted, then start the stage if paused. Existing media and completed tracks carry over. |
| The CLI says another instance is running | Exit Zido, including its tray icon, or use `--data-dir` before the CLI command to work with a separate database. |
| Drive refuses a folder | Leave the folder ID empty to let Zido create a folder it can access. Check [Drive setup](#google-drive-destination-or-backup) before retrying. |
