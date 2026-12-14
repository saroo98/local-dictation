<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="desktop/public/branding/logo-horizontal-white.svg">
  <img src="desktop/public/branding/logo-horizontal-color.svg" alt="Local Dictation" width="420">
</picture>

**Offline voice typing for Windows. Dictate into the app you already have open.**

[![Latest stable release](https://img.shields.io/github/v/release/saroo98/local-dictation?style=flat-square&label=release&color=6554D6)](https://github.com/saroo98/local-dictation/releases/latest)
![Windows x64](https://img.shields.io/badge/Windows-x64-0078D4?style=flat-square)
![Offline inference](https://img.shields.io/badge/speech-offline-087F65?style=flat-square)
![Windows acceleration](https://img.shields.io/badge/GPU-AMD_%2B_NVIDIA-527500?style=flat-square)

[Download](#download) · [Quick start](#quick-start) · [Models](#models) · [Updates](#updates) · [Privacy](#privacy) · [Build](#build-from-source)

</div>

Press <kbd>Ctrl</kbd> + <kbd>Alt</kbd> + <kbd>D</kbd>, say a sentence, then press the shortcut again. Local Dictation transcribes your speech on your PC and tries to paste the text into the active field. You can also start and stop with one click on the floating microphone.

## Download

| Windows x64 installer | Choose this if… | Runtime |
| --- | --- | --- |
| [**CPU + AMD**](https://github.com/saroo98/local-dictation/releases/latest/download/Local-Dictation-x64-CPU.exe) | You use an AMD GPU, prefer CPU dictation or want the smallest download. | System WebView2 |
| [**NVIDIA**](https://github.com/saroo98/local-dictation/releases/latest/download/Local-Dictation-x64-NVIDIA.exe) | You have a compatible NVIDIA GPU and driver, or need the bundled browser runtime. | CUDA and fixed WebView2 |

Both include **Starter English**, a 32 MB model that works offline on CPU. Both support optional AMD acceleration. The CPU installer may need internet access to set up Microsoft WebView2. The NVIDIA installer is larger because it includes the GPU libraries and a private WebView2 runtime.

[Release notes](https://github.com/saroo98/local-dictation/releases/latest) · [SHA-256 checksums](https://github.com/saroo98/local-dictation/releases/latest/download/SHA256SUMS.txt) · [All versions](https://github.com/saroo98/local-dictation/releases)

<details>
<summary>Verify an installer before running it</summary>

The installers are unsigned. Download from this repository’s GitHub Releases and compare the result with the corresponding line in `SHA256SUMS.txt`. In PowerShell, open the download folder and run the following command, changing the filename for the NVIDIA edition.

```powershell
Get-FileHash -Algorithm SHA256 .\Local-Dictation-x64-CPU.exe
```

</details>

## Quick start

1. **Install and launch.** Allow microphone access. Use **Recording → Microphone** to select an input or follow the Windows default. Wait for **Idle**.
2. **Choose a text field.** Put the cursor in a note, document, chat or other editable field.
3. **Speak.** Click the bubble or press <kbd>Ctrl</kbd> + <kbd>Alt</kbd> + <kbd>D</kbd> to start. Repeat to finish.
4. **Check the result.** If the app shows **Ready to paste**, click the destination. You can also use **Copy last** or recover the text from **History**.

| 🎙️ Control | Action |
| --- | --- |
| Click the bubble | Start or stop recording |
| Drag the bubble | Move it to any screen edge, over the taskbar or onto another monitor |
| Window → Move bubble | Click the display preview or use arrow keys, then choose **Move bubble**. Hold Shift for larger steps. **Reset** places the bubble above the taskbar. |
| Right-click the bubble | Toggle Quick History. Click outside to dismiss it |
| Settings → Start/Stop Key | Change the global shortcut |
| History / Exports | Review the last five transcripts or export plain text and Markdown |
| Window → Hide to tray | Hide all windows while keeping dictation available |
| Tray → Quit | Exit the app and its managed backend |

Open **Recording → Microphone** and speak. The bars beside each input show which microphones pick up your voice. Choose an input to use it immediately. Its meter stays visible while you record. Other inputs are checked only while the list is open. Refresh the list after connecting a new microphone.

**Settings → Interface** changes take effect immediately. For transcription, output or shortcut changes, choose **Save changes**. Leave **Save Location** empty to use Documents.

**Previous transcript** shows the last successful result during a new recording or after an unsuccessful attempt. Check the timestamp before using **Copy previous**. In **History**, search filters the list. Export and **Clear all history** apply to every saved entry. Clearing also cancels a pending paste.

Closing the main window keeps the app running. Open Local Dictation again to restore the window, then select **Window → Show bubble** if needed.

**Settings → Interface → Floating bubble → Always on top** is on by default. The change takes effect immediately and is remembered on this PC. Turn it off to let ordinary windows cover the bubble. If the taskbar covers it, turn the option back on and select **Window → Show bubble**. Quick History opens inside the usable desktop.

## Models

| Model | Best fit | Device | Availability |
| --- | --- | --- | --- |
| **Starter English** · Moonshine Tiny | Short English messages, quick startup, limited memory | CPU or AMD DirectML | Included |
| **Balanced** · Whisper large-v3-turbo | General dictation, multiple languages and automatic detection | CPU, CUDA or AMD Vulkan | Download in Models |
| **High Accuracy** · Whisper large-v3 | Accuracy-focused transcription with more memory available | CPU, CUDA or AMD Vulkan | Download in Models |
| **Turbo Q5** · whisper.cpp | Quantized multilingual Whisper | NVIDIA CUDA or AMD Vulkan | [NVIDIA add-on](#optional-turbo-q5-for-nvidia) or AMD download |

Open **Models** to download a model or register a compatible faster-whisper/CTranslate2 folder. Use **Choose model** to open the model setting, then select a model, input language and device and save. The app checks the new model before switching.

- Fresh English profiles use Starter English when Balanced is unavailable. Upgrades keep saved choices.
- Starter English requires **English (US)**. Use **Auto** or **CPU** for CPU recognition, or **AMD GPU** for DirectML. For automatic language detection, use a multilingual model.
- With faster-whisper, **Auto** can fall back to CPU if GPU memory runs out. Explicit **CUDA** reports the error.
- Kurdish uses best-effort language detection. Recognition was poor on the tested Sorani samples.

### AMD graphics

Choose **Download for AMD** on the model card, then select the model and **AMD GPU** in Settings. Starter English uses its bundled files. The seven Whisper choices use separate Vulkan weights. Install a current AMD Windows driver with Vulkan support. Imported CTranslate2 models support CPU and NVIDIA CUDA. Use **Auto** or **CPU** on unsupported systems.

### Removing a model

Switch away from the active model first. Open **Models**, choose **Delete**, review the files listed in the red confirmation and choose **Delete model**. This includes the model's cached revisions, partial downloads and AMD weights. Other applications sharing the cache may need to download the files again. **Remove from list** preserves external folders and shared aliases. You can download Starter English again from Models.

See the [short phrase tests](docs/windows-052.md), [microphone tests](docs/windows-051.md) and [Windows 0.5.0 verification](docs/windows-050.md) for package checks and GPU coverage. Physical AMD hardware is still unverified.

### Measured performance

The [Windows tests](docs/windows-performance-040.md) used a Core i9-14900K and RTX 4060 Ti. Five launches of each 0.4.0 configuration produced these median times to recording readiness. Performance varies with hardware and cache state.

| Starter English · CPU | Balanced · CUDA | Turbo Q5 · CUDA |
| ---: | ---: | ---: |
| **0.82 s** | **1.85 s** | **0.94 s** |

On 123 recorded English clips, Turbo Q5 took a median **112 ms** versus **213 ms** for Balanced. Its word error rate was 4.19% versus 4.59%. Balanced made fewer errors on the Persian sample.

[English model selection](docs/windows-performance-030.md#why-starter-english-uses-moonshine-tiny) · [233 candidates screened](docs/audit-evidence/english-starter-screen.csv) · [Benchmark data](docs/audit-evidence/windows-performance-040.json)

## Updates

Starting with **0.4.1**, the desktop app checks GitHub for the latest stable release about once a day while the main window is visible. A new version appears in a dismissible notice and in **Help/About → Version and updates**.

- Select **Check for updates** to check immediately, even if automatic checks are off.
- Open the release, download the installer for your edition, finish any pending paste and quit from the tray before installing.
- To keep the app offline, clear **Check GitHub automatically for updates**. Local transcription works without a connection.

Older versions require a [one-time manual upgrade](#download). The app never installs an update in the background.

## Privacy

🔒 **Speech stays on your device.** The app processes microphone audio in memory. It does not upload recordings or save them as audio files. You can dictate without an account or a cloud speech service.

| Data | Where it goes |
| --- | --- |
| Settings, last five transcripts and rotating logs | `C:\local-dictation` |
| Completed text | Local history, the Windows clipboard and the destination you choose |
| Exports | Your selected folder |
| Models | Included files, a local folder, the Hugging Face cache or `%LOCALAPPDATA%\Local Dictation Models` |
| Update checks | Public GitHub release metadata. No audio, transcript, settings or account credentials are sent. |

Explicit model downloads use the network. Clipboard history and cloud sync depend on your Windows settings. Treat exported files and local history as private. The app has no telemetry or analytics integration.

## Troubleshooting

<details>
<summary>Recording is unavailable</summary>

If the speech engine stops unexpectedly, Local Dictation tries to bring it back automatically, even in the tray. If **Try again** appears, use it to reconnect. If an installation file is missing, **Get installer** opens the release page.

Check the Windows input device and microphone permissions. Select **Retry resources** after reconnecting a microphone or resolving a model problem. **Help/About → Advanced diagnostics** contains process controls and the log location. If you paused dictation there, choose **Resume dictation** on Recording.

</details>

<details>
<summary>Text did not paste</summary>

Choose an editable field. If you switched apps or copied something else, use **Copy last** or right-click the bubble to copy the saved text. Windows may prevent pasting into an elevated application.

</details>

<details>
<summary>The model failed to load or the app needs less memory</summary>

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

[Architecture](docs/architecture.md) · [Verification](docs/verification.md) · [Privacy review](docs/release-preparation.md) · [Original audit](docs/audit.md) · [Report a problem](https://github.com/saroo98/local-dictation/issues)
