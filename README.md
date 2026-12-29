# VideoDock

Preview a playlist, pick the videos you want, and save them as MP4, WebM, MP3 or M4A. VideoDock keeps your queue on disk so you can close the app and resume later. Use creator captions, transcribe your own recordings offline, or translate subtitles into several languages.

**Windows x64** · **0.7.0** · English and 繁體中文 · [What's new](CHANGELOG.md) · [User guide](docs/guide.md) · [Build and test](docs/development.md)

![VideoDock Downloads page with a sample playlist, selected entries and an active download](docs/downloads.png)

## Run on Windows

Install **64-bit Python 3.12** and open PowerShell. Clone the repository, or download and extract the [source ZIP](https://github.com/Lucidity0000/VideoDock/archive/refs/heads/main.zip) and open PowerShell in the extracted folder.

```powershell
git clone https://github.com/Lucidity0000/VideoDock.git
Set-Location VideoDock
```

Choose one setup command. **Lightweight** is the smaller starting point for downloading media.

| Profile | Run once | Features |
| --- | --- | --- |
| Lightweight | `.\setup.ps1 -Lightweight` | Video and audio, creator captions, saved lists, Library, queue, CLI and optional Google Drive uploads |
| Full | `.\setup.ps1` | Everything above plus offline transcription, word alignment and translation. Choose model downloads under **Models**. |

Start VideoDock from the project folder each time.

```powershell
.\start.ps1
```

Setup needs internet access. It creates a project-local `.venv` and installs verified media tools under `vendor\`. If Python is missing from PATH, pass `-Python` followed by the full path to `python.exe`. To add local models later, close VideoDock and run `.\setup.ps1`. Your saved queue and settings carry over.

This repository contains the source. For local portable folders and installer builds, see [Windows builds](docs/development.md#windows-builds) and [distribution notes](DISTRIBUTION.md).

## Download your first video

1. On **Downloads**, paste one link per line or drop a text file. Press **Ctrl+Enter** to preview.
2. Check the entries to keep. Use **Ranges…** for playlist positions or **Inspect selected** to see the available resolutions and caption languages.
3. Choose the format and captions in **Download settings**. Back on **Downloads**, select a folder under **Save to**.
4. Press **Ctrl+Shift+Enter** to queue the selection. Choose **Downloading** and click **Start queue**.

Queues open paused. Start **Captioning** and **Translating** separately, or turn on automatic handoffs under **Options**. Press **F1** for shortcuts.

## Find your workflow

| I want to… | Where to go |
| --- | --- |
| Update a playlist while keeping my edits | [Saved lists and comparisons](docs/guide.md#favorite-playlists-and-custom-lists) |
| Hold a job, change its order or recover a partial file | [Queue controls](docs/guide.md#queue-controls) and [recovery](docs/guide.md#persistence-and-recovery) |
| Transcribe a recording or export bilingual subtitles | [Captions and translation](docs/captions.md) |
| Back up settings or change the interface language | [Preferences](docs/guide.md#settings-presets-backup-and-interface-language) |
| Send completed files to my own Drive | [Google Drive setup](docs/guide.md#google-drive-destination-or-backup) |
| Run a batch from PowerShell | [Command-line examples](docs/guide.md#command-line-interface) |
| Troubleshoot setup or check performance | [Troubleshooting](docs/guide.md#troubleshooting) and [validation results](RELEASE_VALIDATION.md) |

## Project

VideoDock uses Python, PySide6, SQLite, yt-dlp and FFmpeg. Use it with media you are authorized to obtain and process.

Original code and artwork are under the [MIT License](LICENSE). Dependencies and model packages keep their own terms. See [credits](CREDITS.md), [third-party notices](THIRD_PARTY_NOTICES.md) and [citation metadata](CITATION.cff).

