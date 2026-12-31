# Zido 字動

**Download. Transcribe. Translate.**

Pick videos from a playlist and save them as MP4, WebM, MP3 or M4A. Zido can automatically transcribe speech offline or use the creator’s captions, then translate them into bilingual subtitles. Your queue is saved between sessions.

The name **字動** sounds like **自動** (*zì dòng*, “automatic”) in Mandarin. The first character, **字**, means a written character.

**Windows x64** · **0.8.0** · English and 繁體中文 · [What's new](CHANGELOG.md) · [User guide](docs/guide.md) · [Build and test](docs/development.md)

![Zido Downloads page with a sample playlist, selected entries and an active download](docs/downloads.png)

## Run on Windows

Install **64-bit Python 3.12** and open PowerShell. Clone the repository, or download and extract the [source ZIP](https://github.com/Lucidity0000/Zido/archive/refs/heads/main.zip) and open PowerShell in the extracted folder.

```powershell
git clone https://github.com/Lucidity0000/Zido.git
Set-Location Zido
```

Run setup once, then start the desktop.

```powershell
.\setup.ps1
.\start.ps1
```

Setup requires internet access. It creates a project-local `.venv` and puts verified media tools in `vendor\`. Use `.\setup.ps1 -Python "C:\Path\To\python.exe"` to select the interpreter. After setup, launch with `.\start.ps1`.

## One app, optional engines

The Windows core takes **396.6 MiB** on disk. The desktop used **90.1 MiB of RAM** at idle in [local tests](RELEASE_VALIDATION.md#packaged-memory).

The core handles video and audio, creator captions, subtitle imports and exports, saved lists, the library, queue, CLI and optional Drive uploads. It includes no AI models. The [Windows build](docs/development.md#windows-builds) is self-contained, including its Python runtime.

1. Open **Models** to see what each model does and get a suggestion for your hardware. For speech on a CPU, start with **Whisper Small** or choose **Advanced → Whisper Base** for a smaller download. [Compare the options](docs/captions.md#choose-a-model).
2. Choose a precision if available, then click **Set up…**. Check the engine and model sizes. Select **CPU** or **NVIDIA**, then click **Install**. Uncheck the model if you only need the engine.
3. Choose **Use** to apply a downloaded model. **Models → Components** lets you switch devices, verify, repair or remove engines independently of your model files.

Moving from VideoDock? Zido reuses your [existing profile](docs/guide.md#persistence-and-recovery) and model folder. If you’re upgrading from 0.7.0, install just the engines your existing models need. See [engine sizes and offline use](docs/captions.md#local-engines).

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

Zido uses Python, PySide6, SQLite, yt-dlp and FFmpeg. Use it with media you are authorized to obtain and process.

Original code and artwork are under the [MIT License](LICENSE). Dependencies and model packages keep their own terms. See [credits](CREDITS.md), [third-party notices](THIRD_PARTY_NOTICES.md) and [citation metadata](CITATION.cff).

