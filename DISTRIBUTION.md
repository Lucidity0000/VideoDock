# Source publication and binary redistribution

## Source repository

[VideoDock](https://github.com/Lucidity0000/VideoDock) distributes the 0.8.0 source, documentation, tests, packaging scripts, original artwork, locale catalogs and dependency declarations. [Build instructions](docs/development.md) cover local Windows folders and the separate installer workflow. The source repository does not include compiled apps, an installer or model weights.

Keep [LICENSE](LICENSE), [CREDITS.md](CREDITS.md), [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) and [CITATION.cff](CITATION.cff) with the project. The project license covers original VideoDock material. Upstream dependencies and model packages retain their own terms.

Use the [source snapshot tool](docs/development.md#prepare-a-source-snapshot) and inspect the manifest and staged changes. Keep OAuth client files, tokens, resumable sessions, personal backups, application databases, media, model weights, downloaded upstream modules and diagnostic data outside Git. The documentation screenshot shows sample entries.

## Windows binaries

The Windows core includes the desktop, CLI, isolated CPython worker, OpenCC and media tools. Optional AI dependencies are downloaded from the upstream locations in the [component catalog](videodock/component_catalog.json). Model weights have a [separate catalog](videodock/model_catalog.json). The local installer and portable folder are unsigned. Their [functional checks](RELEASE_VALIDATION.md) cover the application and workers. Review the checklist below for any binaries you distribute, including offline packages.

**Do not publish the existing bundled installer/portable folder until the following items are completed for the actual shipped files.** Adding citations alone does not meet source/notice obligations.

1. Retain complete upstream copyright, license and NOTICE texts for direct and transitive components. The current summary notice is a starting point, not a complete license bundle. The exact source versions must be derived from the built runtime, not only from the development environments.
2. Provide the complete corresponding source and build/configuration information required for the exact GPL/LGPL binaries. The Gyan FFmpeg build uses `--enable-gpl --enable-version3`, and its incorporated libraries need their own source/notice coverage. The official PyInstaller-built `yt-dlp.exe` includes GPLv3+ dependencies. Review PyAV's bundled FFmpeg libraries separately. Generic upstream homepage links do not establish correspondence to the shipped binary.
3. Retain Qt/PySide/Shiboken GPL/LGPL notices and the exact source/replacement information. Keep Qt DLLs replaceable and provide instructions to run with compatible replacements. Review every bundled Qt module: some add-ons have GPL-only licensing even if the GUI uses only a subset.
4. Review CUDA/cuBLAS/cuDNN and other proprietary redistributable terms for the exact versions and permitted files. Preserve their notices; an open-source project license does not replace NVIDIA or Microsoft redistribution terms.
5. Preserve PyInstaller's bootloader licensing exception and notices. Check the shared Python runtime, all worker dependencies, tokenizer data, OpenCC dictionaries and embedded packages. Do not include locally cached model weights, private recordings or user databases.
6. Publish the applicable licenses, source archives/build instructions, full software inventory and checksums alongside the binary assets. State the actual validation scope and known Qwen short-fragment repetition limitation from [RELEASE_VALIDATION.md](RELEASE_VALIDATION.md). Do not advertise universal transcription quality or a bug-free guarantee.

Primary licensing references:

- [FFmpeg license and legal considerations](https://ffmpeg.org/legal.html)
- [Qt's GPL/LGPL obligations](https://www.qt.io/development/open-source-lgpl-obligations)
- [Qt for Python's third-party licenses](https://doc.qt.io/qtforpython-6/licenses.html)
- [yt-dlp release licensing](https://github.com/yt-dlp/yt-dlp#licensing)
- [PyAV source/build information](https://github.com/PyAV-Org/PyAV)
- [PyInstaller license and exception](https://pyinstaller.org/en/stable/license.html)
- [NVIDIA CUDA EULA](https://docs.nvidia.com/cuda/eula/index.html)
- [NVIDIA cuDNN EULA](https://docs.nvidia.com/deeplearning/cudnn/backend/latest/reference/eula.html)

## Release assets

Check [GitHub's current release limits](https://docs.github.com/en/repositories/releasing-projects-on-github/about-releases) against the finished archives. If a compliant package exceeds the limit, document how to reconstruct and verify all parts or supply the optional runtimes separately. Keep large binaries out of Git history and publish checksums for each part and the reconstructed archive.

## GitHub Actions

[Windows checks](https://github.com/Lucidity0000/VideoDock/actions/workflows/windows.yml) run on pushes and pull requests. The manual build option validates packaging and uploads the test report only. Review the checklist against the exact files before distributing any binaries.
