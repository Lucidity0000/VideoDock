# Captions and translation

[Windows setup](../README.md#run-on-windows) · [User guide](guide.md) · [Speech models](#local-captions) · [GPU settings](#additional-local-models-and-gpu) · [Translation and export](#translation-and-multilingual-subtitles)

**For creator captions**, preview a link and use **Inspect selected** to check available languages. Pick the source and exact language in **Download settings → Captions**. You can also import, edit and export existing SRT or VTT files without a local speech engine.

## Local engines

Open **Models**. Click **Set up…** beside a model to see its engine, device options and combined download estimate. Leave **Also download** checked to get the model after the engine passes its startup check. Uncheck it to install the engine alone. When the model is ready, choose **Use**. To transcribe a local recording, try **Whisper Small** on CPU, import the recording from **History** and start **Captioning**.

![Components dialog with CPU and NVIDIA choices and estimated download sizes](components.png)

**Models → Components** manages the software that runs each model. The sizes below are for a fresh installation, including shared prerequisites and excluding the model weights. The app subtracts installed packages and partial transfers when estimating a download. The installed column counts the unpacked files. Allow extra space for the archive and temporary files during setup.

| Engine | Device | CLI name | Download | Installed |
| --- | --- | --- | ---: | ---: |
| Whisper and M2M100 | CPU | `cpu` | 85.8 MiB | 255.9 MiB |
| Whisper and M2M100 | NVIDIA | `nvidia` | 616.7 MiB | 1,003.2 MiB |
| Index 4-bit GGUF | CPU | `index` | 18.5 MiB | 42.2 MiB |
| Index 4-bit GGUF | NVIDIA | `index-cuda` | 550.0 MiB | 706.1 MiB |
| Qwen 4-bit GGUF | CPU | `qwen` | 102.6 MiB | 307.7 MiB |
| Qwen 4-bit GGUF | NVIDIA | `qwen-cuda` | 898.1 MiB | 1,467.5 MiB |
| Original-weight models and alignment | CPU | `transformers` | 329.6 MiB | 1,076.0 MiB |
| Original-weight models and alignment | NVIDIA | `transformers-cuda` | 1,999.7 MiB | 3,309.0 MiB |

Qwen and Transformers share the speech engine for audio preparation. Installing either adds CPU speech if needed. Qwen and NVIDIA speech also share CUDA 12 libraries. For example, adding Qwen NVIDIA after NVIDIA speech downloads about 264.5 MiB. Index runs independently. Each engine has one active version. The NVIDIA version can run on CPU, too.

- To change devices, pick the other version and click **Switch**. VideoDock checks the replacement before activating it. Downloading the NVIDIA version still requires a compatible GPU and driver to accelerate a job.
- **Manage → Verify** checks installed files and starts the engine without a model. **Repair** replaces missing or damaged packages. Cancel a transfer and choose **Install** again to resume. **Clear unused files** discards abandoned engine packages and partial transfers.
- **Manage → Remove** keeps model files, settings, jobs and saved media. Remove Qwen and Transformers first if you want to remove the shared speech engine. Change the model folder separately under **Models**.
- Engines live under `components/win64-py312-v1` inside the [app data directory](guide.md#persistence-and-recovery). A new portable folder uses the same library. The [CLI](guide.md#command-line-interface) can prepare verified archives for offline installation.

## Local captions

### Pick a source

| Caption source | How it works |
| --- | --- |
| Off | Skip captions. |
| Creator or automatic | Use the exact YouTube language code shown by **Inspect selected**. **N/A** means no language was found. |
| Local model | Transcribe the audio using the chosen recognizer. |
| YouTube with local fallback | Use the selected language when available and transcribe locally when it is missing. |
| Imported SRT/VTT | Supply a UTF-8 subtitle file and set **Source language override**. No speech model is required. |

Each queued item keeps its settings and pinned model revision. Use **Item settings** to override a single entry in a playlist or batch.

### Choose a model

Open **Models → Speech models** for the **Recommended** list. Select **Advanced** for Whisper Base, Distil-Whisper Large v3.5 and ARK-ASR-3B. Each card describes what the model does. In **Download settings**, hover over a model to see the same guidance. You can still select installed advanced models there.

| What you want to do | Where to start |
| --- | --- |
| Caption everyday videos on a CPU | Whisper Small, or **Advanced → Whisper Base** if memory is limited |
| Process long videos quickly on an NVIDIA GPU | Whisper Large v3 Turbo |
| Transcribe Chinese speech and dialects | Qwen3-ASR-1.7B in 4-bit for lower memory use or BF16 for the original weights |
| Retry difficult multilingual speech | Whisper Large v3 or ARK-ASR-0.6B as a [failed segment fallback](#recover-a-caption-job) |
| Work exclusively in English | **Advanced → Distil-Whisper Large v3.5** |
| Translate subtitles on a CPU | M2M100 418M |
| Translate dialogue with Index | Start with 4-bit 2B for speed or 4-bit 9B for nuanced dialogue |
| Match subtitle timing to the audio | Qwen3-ForcedAligner-0.6B with an existing transcript |

On a Qwen3-ASR or Index card, choose **4-bit** or **BF16**. For Index, the original BF16 weights are marked **Advanced**. Each precision has its own size, engine requirements, installation and progress. The check mark beside a precision means its files are installed. Choosing a precision only changes the card. **Use** applies the selected package to new jobs. Existing jobs retain their model IDs and revisions.

VideoDock checks the first NVIDIA GPU reported by `nvidia-smi` when you open Models. Suggestions use total VRAM, with lighter options below 8 GiB and CPU suggestions below 4 GiB or when the GPU information is unavailable. Free memory and engine support vary. These suggestions leave your device and model selections unchanged.

### Install a speech model

Open **Models → Speech models**. Check the language coverage, license and package size. Hover over details for the revision and storage path. **Set up…** appears if the engine is missing. **Download** installs one model package and verifies each file against its SHA-256 hash. **Use** selects an installed package and opens its settings.

| Model | Coverage | Pinned package bytes | Use |
|---|---|---:|---|
| Base | Multilingual | 147,882,941 | Advanced · Smallest CPU option |
| Small | Multilingual | 486,212,372 | Default CPU preset |
| Large v3 Turbo | Multilingual | 1,621,665,983 | Fast transcription on a compatible GPU |
| Large v3 | Multilingual | 3,090,835,702 | Quality preset |
| Distil Large v3.5 | English only | 1,516,479,656 | Advanced · English recordings |

Package sizes describe disk space. Leave additional room for memory and temporary files. The storage folder is independent of the media destination. Changing the model folder selects a separate library and keeps the old one intact.

- You can cancel, resume, repair or remove a package. A package in use cannot be repaired or removed. Duplicate downloads share one transfer.
- **Waiting model** means the saved job needs an unavailable package. Select the job and click **Download required model**. Review the engine choice if prompted. VideoDock never downloads weights on launch.
- Once installed, local transcription works offline without an account, upload or API key.

### Language and processing

Choose **Spoken language** separately from the online caption code. Use `auto` for detection or a known code such as `en`, `zh` or `ja`. **Chinese caption script** can keep the original writing system or convert to Simplified or Traditional Chinese with OpenCC. This applies to downloaded captions too.

Whisper uses INT8 on CPU and FP16 on compatible NVIDIA GPUs. The NVIDIA speech engine includes CUDA 12 and cuBLAS. The pinned CTranslate2 wheel supports [native CUDA convolution](https://github.com/OpenNMT/CTranslate2/blob/master/CHANGELOG.md#v463-2026-01-06). **Use CPU if GPU is unavailable** allows fallback on missing libraries or execution errors. With fallback off, a job waits for its NVIDIA engine.

A worker processes captions while downloads continue. It reuses models across adjacent jobs and exits after 30 idle seconds to release memory. FFmpeg prepares temporary 16 kHz mono audio. Voice activity detection and word timestamps keep cues on the original timeline. Adjust line length and maximum cue duration under **Captions**. The queue shows processed duration and recent text.

## Import and correct captions

1. Choose **History → Import media…** for an existing recording. For saved downloads, select multiple rows with Ctrl or Shift and click **Generate captions**. Each item keeps its destination. Missing and unfinished files are skipped.
2. Start **Captioning**. Audio always receives a separate subtitle file. Embedding and burning create a new video. If the recognizer finds no speech, the sidecar is empty and the original stays intact.
3. Open **History → Caption tools → Correct / re-export captions**. Edit text, start and end times or the source language of individual cues. Each language has its own tab. Readability indicators help with timing. Re-export creates new files and retains earlier versions. A `.cues.json` file stores editable text and timing.

## Recover a caption job

**Retry selected** resumes captions using existing media. Completed 30-second speech segments are saved. After a restart the worker resumes at the first incomplete segment. Changing the source file or speech settings can invalidate checkpoints. Changing export, translation or retry settings preserves completed speech.

**Download settings → Captions → Failed segment fallback** selects a second recognizer for failed segments. Install both models first. VideoDock records the model used for each segment and reports both errors when a fallback also fails. Review timing near segment boundaries.

A pending job retains its source and completed tracks. Install the required engine and model, then start the stage if paused. A model that repeatedly emits the same text on a short fragment may stop with a repetition error. Review the audio and try a different recognizer or a segment fallback. See [known limits](../RELEASE_VALIDATION.md#known-limits).

## Additional local models and GPU

### Additional packages

The [model catalog](../videodock/model_catalog.json) lists immutable revisions, download sizes and SHA-256 hashes. **Models** groups packages by speech, translation and alignment.

| Model | Original BF16 weights | 4-bit Q4_K_M GGUF |
|---|---:|---:|
| Index-Translate-2B | 4,571,142,860 bytes | 1,312,171,442 bytes |
| Index-Translate-9B | 19,329,300,742 bytes | 5,780,097,395 bytes |
| ARK-ASR-0.6B | 2,620,242,346 bytes | Unavailable |
| ARK-ASR-3B | 8,143,004,837 bytes | Unavailable |
| Qwen3-ASR-1.7B | 4,087,644,754 bytes | 1,319,893,217 bytes |
| Qwen3-ForcedAligner-0.6B | 1,847,235,286 bytes | Unavailable |

The original weights use **BF16** Safetensors. The full packages include tokenizer and processor configuration and all weight shards. Verified ARK Python modules run in an isolated inference worker. For Index and Qwen GGUF, VideoDock downloads the specific Q4_K_M file and its required supporting files.

**Use** selects the recognizer, translation model or optional word aligner. The selection uses the installed engine’s device. You can change the device and fallback under **Download settings → Captions**. Additional models run in an isolated process.

ARK and Qwen process bounded speech spans. Without alignment, cue times are estimates within those spans. **Word alignment** uses Qwen3-ForcedAligner for audio and transcripts in 11 supported languages. It needs both audio and text. ARK does not report a detected language, so set **Spoken language** or override the source before alignment or translation.

### Memory placement

**Download settings → Captions → Model memory placement** saves limits per job.

| Model type | Controls |
| --- | --- |
| Original BF16 weights | Set GPU and RAM budgets. **Automatic** can offload to RAM and disk. **GPU only** requires enough device memory. |
| Index GGUF | Set GPU layers explicitly (0 uses CPU) or leave layers on automatic to use a VRAM budget. |
| Whisper, M2M100 and Qwen GGUF | Choose a device. Their runtimes do not expose these placement budgets. |

The budgets cover model weights. Kernels, temporary tensors and caches use additional memory. Automatic placement reserves some free memory for the runtime. With 12 GB of VRAM, the Index 9B Q4 package is a smaller option than the original 9B weights, which require offloading. CPU inference with original weights uses FP32 and can consume considerably more RAM.

### Monitor resources

Use **Preferences** to show system usage, VideoDock usage or both. Visible monitors share a background sample every two seconds. Hiding both stops sampling. Hover over a line for details and process IDs. The queue and timeline report the inference backend, device and any fallback or offloading.

- **System** reports whole-computer CPU and RAM. NVIDIA GPU and VRAM readings require `nvidia-smi`.
- **VideoDock** includes the desktop, workers, helpers and native GPU servers. CPU is normalized to total capacity. Summed working sets can count shared pages more than once.
- On Windows, app GPU usage shows the busiest owned WDDM engine. VRAM sums dedicated memory reported for these processes. Missing counters appear as unavailable. See Microsoft’s [GPU accounting](https://devblogs.microsoft.com/directx/gpus-in-the-task-manager/) and [process memory counters](https://learn.microsoft.com/en-us/windows/win32/api/psapi/nf-psapi-getprocessmemoryinfo).

## Translation and multilingual subtitles

1. Install a model under **Models → Translation models**. **M2M100 418M** is a 496,017,327-byte CTranslate2 INT8 package with a SentencePiece tokenizer and 100 supported languages. CPU translation works offline. CUDA requires cuBLAS.
2. Enable **Download settings → Translation → Translate subtitles**. Choose one or more targets. Optionally keep the original, add a bilingual pair and set the text order.
3. Choose the source language if necessary. Whisper detects one language for the recording. For mixed-language material, override individual cues in the editor. The source override is separate from the online caption code and spoken language.
4. Choose an output mode and start **Translating** once source cues are ready. To add languages later, set targets and choose **History → Caption tools → Translate / add languages**. This reuses saved cues and media.

M2M100 outputs generic Chinese. Choose **Chinese (Simplified) · zh-Hans** or **Chinese (Traditional) · zh-Hant** to apply OpenCC after translation. Filenames, track titles and editable records keep the full tags. MP4 uses ISO 639-2 metadata.

### Export options

| Mode | Output |
| --- | --- |
| Separate files | One SRT or VTT per language and editable cue JSON. MP3 and M4A always use sidecars. |
| Embed | Selectable MP4 `mov_text` or WebM `webvtt` tracks. Enter full tags separated by commas under **Embedded track order**. A blank **Default track language** selects the first track. |
| Burn | Render the original, a target or a bilingual pair into a new video using ASS. The original media and subtitle files stay available. |

Under **Subtitle style**, preview the font, size, color, position, outline, shadow and background box. Zero width or distance disables the outline or shadow. The background has its own color and opacity. Placement scales with video dimensions. Burn effects apply to rendered video and re-exports. Plain text tracks and sidecars retain their portable text format.

### Partial results and edits

VideoDock translates each language directly from the same source cues and timestamps. It removes overlapping rolling text and splits oversized inputs. Hitting an output limit fails the affected language. Empty cues stay empty. A **Partial** result keeps successful tracks and records the other errors.

Choose **History → Caption tools → Retry / regenerate language** for a single target. Source edits mark affected translations stale. Manual target edits are kept unless you explicitly regenerate them.

Keep `<destination>/.videodock-captions/<job-id>/` for editing and recovery. It contains source cues, track manifests and checkpoints. Reuse depends on source text and language, target, model revision and decoding settings. Speech weights are released before translation loads.

Review machine translations before use. For reproducible tests with isolated model storage, see [model checks](development.md#model-checks).
