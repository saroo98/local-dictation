<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="desktop/public/branding/logo-horizontal-white.svg">
  <img src="desktop/public/branding/logo-horizontal-color.svg" alt="Local Dictation" width="420">
</picture>

# Local Dictation · Offline speech to text for Windows

**Put your cursor in an email, a chat or a document. Speak. Your words land right where you’re working.**

[![Latest stable release](https://img.shields.io/github/v/release/saroo98/local-dictation?style=flat-square&label=release&color=6554D6)](https://github.com/saroo98/local-dictation/releases/latest)
![Windows x64](https://img.shields.io/badge/Windows-x64-0078D4?style=flat-square)
![Offline inference](https://img.shields.io/badge/speech-offline-087F65?style=flat-square)
[![Speech recognition models](https://img.shields.io/badge/models-Moonshine_%2B_Whisper-8B428E?style=flat-square)](#models)
![Windows acceleration](https://img.shields.io/badge/GPU-AMD_%2B_NVIDIA-527500?style=flat-square)

[**Download for CPU + AMD**](https://github.com/saroo98/local-dictation/releases/latest/download/Local-Dictation-x64-CPU.exe) · [**Download for NVIDIA**](https://github.com/saroo98/local-dictation/releases/latest/download/Local-Dictation-x64-NVIDIA.exe)

[Quick start](#quick-start) · [Models](#models) · [Benchmarks](#measured-performance) · [Updates](#updates) · [Privacy](#privacy) · [Build](#build-from-source)

</div>

**Local Dictation** brings offline voice typing to Windows. Press <kbd>Ctrl</kbd> + <kbd>Alt</kbd> + <kbd>D</kbd> to dictate, then press it again to paste into the active text field. Prefer the mouse? The floating microphone stays within reach across apps and monitors.

- ⚡ **Quick replies.** Starter English transcribed one-second clips in a median of **25 ms** on our test CPU. That’s **2.03×** the recognition speed of 0.5.4 on the [same clips](docs/windows-055.md).
- 🎙️ **Find the right mic.** Speak with the microphone list open to see live levels beside each device. The selected meter follows you into recording.
- 🔒 **Private by design.** Recognition runs on your PC. Start with the included **32 MB Moonshine Tiny** English model or choose a multilingual **Whisper** model.
- **Pick up where you left off.** Right-click the bubble for your five latest transcripts. Copy a line or export the whole history as text or Markdown.

## Download

| Windows x64 installer | Choose this if… | Runtime |
| --- | --- | --- |
| [**CPU + AMD**](https://github.com/saroo98/local-dictation/releases/latest/download/Local-Dictation-x64-CPU.exe) | You use an AMD GPU, prefer CPU dictation or want the smallest download. | System WebView2 |
| [**NVIDIA**](https://github.com/saroo98/local-dictation/releases/latest/download/Local-Dictation-x64-NVIDIA.exe) | You have a compatible NVIDIA GPU and driver, or need the bundled browser runtime. | CUDA and fixed WebView2 |

Both editions include **Starter English** for offline CPU dictation and support AMD acceleration. The CPU + AMD installer uses Microsoft WebView2 and can download it during setup. The NVIDIA edition bundles WebView2 and the CUDA libraries for compatible Whisper models.

[Release notes](https://github.com/saroo98/local-dictation/releases/latest) · [SHA-256 checksums](https://github.com/saroo98/local-dictation/releases/latest/download/SHA256SUMS.txt) · [All versions](https://github.com/saroo98/local-dictation/releases)

<details>
<summary>Verify an installer before running it</summary>

Get the installers directly from GitHub Releases. To verify these unsigned builds, compare the SHA-256 hash with the matching line in `SHA256SUMS.txt`. In PowerShell, open the download folder and run the following command, changing the filename for the NVIDIA edition.

```powershell
Get-FileHash -Algorithm SHA256 .\Local-Dictation-x64-CPU.exe
```

</details>

## Quick start

Leave the launch option checked to open Local Dictation when setup finishes. On fresh installs, the bubble and tray start at Windows sign-in. Change this in **Settings → Start with Windows**.

1. **Select your microphone.** Launch the app, allow microphone access and open **Recording → Microphone**. Speak and select the input whose meter responds.
2. **Choose a text field.** Put the cursor in a note, document, chat or other editable field.
3. **Speak.** Click the bubble or press <kbd>Ctrl</kbd> + <kbd>Alt</kbd> + <kbd>D</kbd> to start. Repeat to finish.
4. **Check the result.** If the app shows **Ready to paste**, click the destination. You can also use **Copy last** or recover the text from **History**.

| Control | Action |
| --- | --- |
| Click the bubble | Start or stop recording |
| Drag the bubble | Move it to any screen edge, over the taskbar or onto another monitor |
| Window → Move bubble | Click the display preview or use arrow keys, then choose **Move bubble**. Hold Shift for larger steps. **Reset** places the bubble above the taskbar. |
| Right-click the bubble | Toggle Quick History. Click outside to dismiss it |
| Quick History → Pause / Resume | Release the microphone and suspend dictation while keeping the model loaded. Resume when you're ready to speak again. |
| Settings → Start/Stop Key | Change the global shortcut |
| History / Exports | Review the last five transcripts or export plain text and Markdown |
| Window → Hide to tray | Hide all windows while keeping dictation available |
| Tray → Quit | Exit the app and its managed backend |

<details>
<summary>Personalise your workspace and manage saved text</summary>

**Bubble placement.** The microphone stays above other windows by default, including the taskbar. Change **Settings → Interface → Floating bubble → Always on top** to suit your workspace. Use **Window → Show bubble** to bring it back.

**Settings.** Interface and microphone changes take effect immediately. Use **Save changes** for transcription, output and keyboard shortcuts. An empty **Save Location** uses Documents. Refresh the microphone list after plugging in a new device.

**History.** During a recording, **Previous transcript** keeps the last successful result available with its timestamp. Search filters the visible list. Export and **Clear all history** apply to every saved entry. Clearing also cancels a pending paste.

**Tray.** Closing the main window keeps dictation available. Launch Local Dictation again to restore the window.

</details>

## Models

| Model | Best fit | Device | Availability |
| --- | --- | --- | --- |
| **Starter English** · Moonshine Tiny | Short English messages, quick startup, limited memory | CPU or AMD DirectML | Included |
| **TinyASR** · English + Persian, Arabic or Kurdish | Compact language packs for offline dictation | CPU | Download in Models |
| **TinyASR English Full** · FP32 | English dictation with full-precision weights | CPU | 255 MB download |
| **TinyASR Kurdish Full** · FP32 | Sorani or Kurmanji with a choice of script | CPU | 256 MB download |
| **Balanced** · Whisper large-v3-turbo | General dictation, multiple languages and automatic detection | CPU, CUDA or AMD Vulkan | Download in Models |
| **High Accuracy** · Whisper large-v3 | Accuracy-focused transcription with more memory available | CPU, CUDA or AMD Vulkan | Download in Models |
| **Turbo Q5** · whisper.cpp | Quantized multilingual Whisper | NVIDIA CUDA or AMD Vulkan | [NVIDIA add-on](#optional-turbo-q5-for-nvidia) or AMD download |

Open **Models** to download a model or register a compatible faster-whisper/CTranslate2 folder. Use **Choose model** to open the model setting, then select a model, input language and device and save. The app checks the new model before switching.

- Fresh English profiles use Starter English when Balanced is unavailable. Upgrades keep saved choices.
- Starter English requires **English (US)**. On Radeon systems **Auto** tries DirectML first. Choose **CPU** to keep recognition on the processor.
- For [TinyASR](https://github.com/dkaraush/tinyasr), download one pack, then select **Auto** or **CPU** and a language in that pack. **Auto Detect** works within the selected pack. Kurdish supports Sorani and Kurmanji.
- The **Full** packs use original 32-bit weights. Allow about 550 MB of free space while preparing each download. They use more memory and processing time than the compact packs. **English Full** stays in English even with Auto Detect.
- Both **TinyASR Kurdish** (37 MB) and **TinyASR Kurdish Full** support **Kurdish (Sorani)** for Kurdish script and **Kurdish (Kurmanji)** for Latin script. Choose the dialect in **Settings → Input Language** for short phrases. **Kurdish** lets the model choose automatically.
- With faster-whisper, **Auto** can switch to CPU when GPU memory is tight. Choose **CUDA** to keep processing on NVIDIA hardware.

### AMD graphics

Choose **Download for AMD** on the model card. On a Radeon PC, **Auto** can select those installed weights. Select **AMD GPU** to request AMD explicitly. Starter English uses its bundled files. The seven Whisper choices use separate Vulkan weights. Install a current AMD Windows driver with Vulkan support. Imported CTranslate2 models support CPU and NVIDIA CUDA.

### Removing a model

Switch away from the active model first. Open **Models**, choose **Delete**, review the files listed in the red confirmation and choose **Delete model**. This includes the model's cached revisions, partial downloads and AMD weights. Other applications sharing the cache may need to download the files again. **Remove from list** preserves external folders and shared aliases. You can download Starter English again from Models.

### Measured performance

**Starter English on CPU** · Windows x64 · Intel Core i9-14900K · median time in milliseconds

| Workload | 0.5.4 | 0.5.5 | Speedup |
| --- | ---: | ---: | ---: |
| Recognise one second of English speech | 50.95 | **25.12** | **2.03×** |
| Decode a full LibriSpeech recording | 207.51 | **109.52** | **1.89×** |
| Stop recording to saved text, simulated input | 76.95 | **44.93** | **1.71×** |

Both versions returned identical text on the 72 one-second clips and 73 LibriSpeech recordings. The first two rows time recognition. The last row includes saving history, with simulated microphone and clipboard events. Results vary with hardware and audio.

[Benchmark methods and accuracy](docs/windows-055.md) · [GPU and startup tests](docs/windows-performance-040.md) · [How we chose Starter English](docs/windows-performance-030.md#why-starter-english-uses-moonshine-tiny) · [233 candidates screened](docs/audit-evidence/english-starter-screen.csv)

## Updates

Starting with **0.4.1**, the desktop app checks GitHub for the latest stable release about once a day while the main window is visible. A new version appears in a dismissible notice and in **Help/About → Version and updates**.

- Select **Check for updates** to check immediately, even if automatic checks are off.
- From **0.6.0**, choose **Download update** in the notice or **Download** in Help/About to get the matching CPU + AMD or NVIDIA installer. **View releases** opens the notes and both editions. Finish any pending paste and quit from the tray before installing.
- To keep the app offline, clear **Check GitHub automatically for updates**. Local transcription works without a connection.

You choose when to install each update. For versions before 0.4.1, use the [latest installer](#download).

## Privacy

**Speech stays on your device.** Local Dictation processes live microphone audio in memory and saves the resulting text locally. You can start dictating offline as soon as setup is complete.

| Data | Where it goes |
| --- | --- |
| Settings, last five transcripts and rotating logs | `C:\local-dictation` |
| Completed text | Local history, the Windows clipboard and the destination you choose |
| Exports | Your selected folder |
| Models | Included files, a local folder, the Hugging Face cache or `%LOCALAPPDATA%\Local Dictation Models` |
| Update checks | GitHub receives a request for public release metadata only. |

Explicit model downloads use the network. Clipboard history and cloud sync depend on your Windows settings. Treat exported files and local history as private.

## Tips and tools

<details>
<summary>Restore recording and check microphone access</summary>

If the speech engine stops unexpectedly, Local Dictation tries to bring it back automatically, even in the tray. If **Try again** appears, use it to reconnect. If an installation file is missing, **Get installer** opens the release page.

Check the Windows input device and microphone permissions. Select **Retry resources** after reconnecting a microphone or resolving a model problem. **Help/About → Advanced diagnostics** contains process controls and the log location. If you paused dictation there, choose **Resume dictation** on Recording.

</details>

<details>
<summary>Paste a saved transcript into another app</summary>

When the bubble turns blue, click the destination. Local Dictation checks the editor, the foreground window and the clipboard before pasting. For a game or custom editor that hides its text cursor, focus the input first, then **Shift+click** inside it and release Shift promptly. This explicitly requests a paste in the focused surface. The app leaves sending the message to you.

Use **Copy last** or right-click the bubble to copy saved text when an app handles paste differently. Pausing cancels the pending paste and keeps your transcript in History.

</details>

<details>
<summary>Choose a model for a low-memory PC</summary>

Choose **Starter English** with **English (US)** and **CPU** for English. For multilingual dictation, download a smaller multilingual model and try **Auto** or **CPU**. Turbo Q5 requires either its NVIDIA pack and CUDA build or its AMD download and a compatible GPU.

</details>

### Transcribe a WAV file

The packaged backend accepts 16 kHz mono 16-bit PCM WAV files. It writes a sibling text file with the selected local model, refuses to overwrite existing text, and leaves the microphone, clipboard and history alone.

```powershell
& "$env:LOCALAPPDATA\Local Dictation\local-dictation-backend.exe" --transcribe-wav ".\speech.wav" | Out-Null
if ($LASTEXITCODE) { throw "Check the WAV format, model and output path." }
```

## Build from source

Use Windows x64, Python 3.12, Node.js/npm, Rust MSVC and Visual Studio C++ Build Tools. Run from the repository root.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements-build.txt
npm ci --prefix desktop
.\scripts\build-desktop.ps1 -CpuOnly
```

See [building and testing](docs/build.md) for development mode, CUDA, fixed WebView2 and the complete test commands. See [publishing a release](docs/publishing.md) for the version and asset names used by update checks.

### Optional Turbo Q5 for NVIDIA

Install the NVIDIA build and Microsoft Visual C++ x64 runtime first. With the build prerequisites above, run the following command in the source tree.

```powershell
.\.venv\Scripts\python.exe scripts\prepare-turbo.py --download --install
```

This installs a separate **1.26 GB** pack in `%LOCALAPPDATA%\Local Dictation Models\Turbo Q5`. Restart the app and choose **Turbo Q5** in Settings. See [add-on details and removal](docs/build.md#optional-turbo-q5-for-nvidia) for prerequisites, pinned sources and removal instructions.

## Project documentation

[Input levels](docs/windows-051.md) · [Short speech](docs/windows-052.md) · [Bubble placement](docs/windows-053.md) · [Desktop design](docs/impeccable-ui-054.md) · [Windows package tests](docs/windows-050.md)

[Architecture](docs/architecture.md) · [Verification](docs/verification.md) · [Privacy review](docs/release-preparation.md) · [Original audit](docs/audit.md) · [Report a problem](https://github.com/saroo98/local-dictation/issues)
