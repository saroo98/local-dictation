<picture>
  <source media="(prefers-color-scheme: dark)" srcset="desktop/public/branding/logo-horizontal-white.svg">
  <img src="desktop/public/branding/logo-horizontal-color.svg" alt="Local Dictation" width="420">
</picture>

# Local Dictation: Offline Speech-to-Text for Windows

Local Dictation is a Windows desktop app for offline voice typing. Record from
a floating bubble or a keyboard shortcut, then copy the transcript or paste it
into a writable field in another app. Moonshine and Whisper run on your
computer without a cloud speech service or an app account.

**Current source is 0.4.0.** Both installer variants built from this source
include **Starter English**, a 32 MB quantized Moonshine Tiny model for
offline CPU dictation. NVIDIA users can also install [Turbo Q5](#optional-turbo-q5-for-nvidia).
See the [Windows measurements](docs/windows-performance-040.md) and
[English model comparison](docs/windows-performance-030.md).

**Published release 0.1.2** · [Download the Windows x64 installer](https://github.com/saroo98/local-dictation/releases/download/v0.1.2/Local.Dictation_0.1.2_x64-setup.exe)
or open the [release notes and SHA-256 checksum](https://github.com/saroo98/local-dictation/releases/tag/v0.1.2).
The installer includes CPU support and NVIDIA CUDA libraries, making the
download approximately 1.43 GB. That older release requires a separate model download.

## Features

- **Floating dictation bubble:** click to start or stop recording, drag to move,
  and right-click for recent transcripts and app controls.
- **Global keyboard shortcut:** Ctrl+Alt+D by default, configurable in Settings.
- **Clipboard and paste:** completed text stays available in history when
  delivery to another app fails.
- **Local AI models** include Starter English, downloadable Whisper models
  and compatible faster-whisper/CTranslate2 folders.
- **CPU and NVIDIA CUDA** support for faster-whisper includes a lower-memory CUDA retry during
  automatic startup. Auto can retry a recording on CPU if the GPU runs out
  of memory during recognition. Explicit device selection stays in effect.
- **History and exports:** keep the last five transcripts locally, copy recent
  entries, or export history as plain text or Markdown.
- **Appearance and tray:** light, dark and system themes; closing the main
  window keeps the app available from the system tray.

## Getting started

The desktop package targets Windows x64. You need a working microphone and
enough memory and disk space for your selected model. CUDA mode also needs a
compatible NVIDIA GPU and driver. CPU mode does not require an NVIDIA GPU.

1. Download and run the Windows installer, then open **Local Dictation**.
2. On a new English profile in 0.4.0, the app uses **Starter English** if
   Balanced is unavailable locally. Upgrades preserve saved choices.
   Starter requires **English (US)** and **Auto** or **CPU**.
3. For higher accuracy, other languages or language detection, open **Models**
   and download a multilingual model or add a compatible local folder.
   Select the model, language and device in **Settings**, then save.
   With faster-whisper, **Auto** permits CPU fallback. **CUDA** reports a failure if GPU loading fails.
4. Wait for recording resources to become ready. If a model or microphone fails,
   use **Retry resources** on Recording or Help/About after resolving the issue.
5. Focus the text field where you want to dictate. Click the bubble or press
   **Ctrl+Alt+D** to start, speak, then toggle again to stop and transcribe.
6. When an editable field is still focused, the app attempts automatic paste.
   Otherwise, click a writable target after transcription. You can also copy
   the completed text from Recording or History.

Right-click the bubble for quick history, Settings and tray controls. On the
Recording page, **Hide to tray** hides every app window. Reopen the app from
Start or the tray, then use **Show bubble** to bring back the microphone.
Closing the main window hides just that window. Use **Quit** in the tray to
exit the app and its owned backend. A shortcut during transcription is ignored.

### Transcribe a WAV file

The backend can write text beside a 16 kHz mono 16-bit PCM WAV file.
It uses your selected local model, leaves existing text files alone and
doesn't open the microphone, paste text or add an entry to history.

```powershell
& "$env:LOCALAPPDATA\Local Dictation\local-dictation-backend.exe" --transcribe-wav ".\speech.wav" | Out-Null
if ($LASTEXITCODE) { throw "Transcription failed. Check the file format, model and output path." }
```

## Privacy and offline use

- Microphone audio is processed in memory. The app does not save recordings as
  audio files or send them to a cloud transcription service.
- Inference uses a complete local model snapshot. Model downloads from Hugging
  Face use the network when you explicitly request them; cached models can be
  used offline.
- Settings, the last five transcripts and rotating logs live in
  `C:\local-dictation`, separate from the source and installed binaries.
- Transcript text is omitted from logs by default. Local history, clipboard
  contents and exported files still contain your text. Treat them as personal
  data when sharing files or diagnostics.
- The application has no telemetry or analytics integration. Fonts and icons
  are bundled with the desktop interface.

Private settings, transcripts, exports, credentials, model caches and generated
build output must stay out of Git. See the [privacy review and release gates](docs/release-preparation.md)
for the repository scan, approved history cleanup and its limitations.

## Build from source

Development requires Windows, Python, Node.js/npm and the Rust MSVC toolchain.
Python 3.12 is the verified development environment. Run setup from the
repository root:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements-build.txt
cd desktop
npm ci
npm run build:backend -- -CpuOnly
npm run tauri dev
```

Debug prefers a generated Python sidecar when present, otherwise the root
`.venv` and `backend/bubble_dictate.py`. Release builds require the sidecar.
`npm run dev` from `desktop/` previews the interface with synthetic data; it
cannot verify native windows, microphone input, global shortcuts or paste.

### Windows installer

The default GPU build includes pinned CUDA libraries. Install their separate
requirements from the repository root, then package from `desktop/`:

```powershell
.\.venv\Scripts\python.exe -m pip install -r backend\requirements-cuda.txt
cd desktop
npm run tauri:build
```

The installer is created under
`desktop/src-tauri/target/release/bundle/nsis`. Building does not install the app
or publish a release. Keep the backend executable and its `_internal/` directory
together with `starter-english/`. Python libraries and optional `cuda/` files
are installed once. The initial build fetches the pinned [English model](https://huggingface.co/onnx-community/moonshine-tiny-ONNX/tree/a6da1241cd305dcd64eab1edbd615f2bb9aabb95)
and license texts, then verifies each file by length and SHA-256. Subsequent
builds reuse verified files. Check the cache offline with
`.\.venv\Scripts\python.exe scripts\prepare-starter.py`. Other speech models,
user profiles and development environments are excluded.

The build wrapper remaps compiler source paths, checks the executables and
Python runtime files for personal build paths and keeps packaging temporary
files in ignored `build/`.
For a CPU-only installer, use the same wrapper without CUDA resources:

```powershell
# repository root
.\scripts\build-desktop.ps1 -CpuOnly
```

The default build uses Microsoft Evergreen WebView2. If Windows cannot load
that runtime, extract a signed x64 [Microsoft Fixed Version package](https://developer.microsoft.com/en-us/microsoft-edge/webview2/)
so that `desktop/src-tauri/binaries/WebView2/msedgewebview2.exe` exists.
Run `.\scripts\build-desktop.ps1 -FixedWebView2` from the repository root.
This adds a private browser runtime and requires rebuilding with new runtime
versions to receive fixes. See [Microsoft's distribution guidance](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/distribution).

Python resolution is constrained by `backend/requirements-lock.txt`; optional
CUDA dependencies have their own lock. JavaScript and Rust dependency versions
are recorded in their lockfiles.

### Optional Turbo Q5 for NVIDIA

For a quicker multilingual option on a supported NVIDIA GPU, install the
CUDA build first. Turbo Q5 uses a separate 1.26 GB pack. It requires an
NVIDIA driver, the Microsoft Visual C++ x64 runtime and enough GPU memory.
Auto and CUDA both run it on the GPU. Select Balanced for automatic CPU
fallback. Quality varies by language. See the
[speech comparison](docs/windows-performance-040.md#recognition).

From the source tree with Python 3.12 and Visual Studio Build Tools for
x64 C++ installed, run the following command once.

```powershell
.\.venv\Scripts\python.exe scripts\prepare-turbo.py --download --install
```

This fetches pinned [whisper.cpp libraries](https://github.com/ggml-org/whisper.cpp/releases/tag/b5907),
headers, [Whisper Turbo Q5 weights](https://huggingface.co/ggerganov/whisper.cpp/blob/5359861c739e955e79d9a303bcbc70fb988958b1/ggml-large-v3-turbo-q5_0.bin)
and license files. It verifies the inputs, compiles the worker, checks the
copy and refuses to overwrite an existing pack. Omit `--download` to use only
the verified build cache or omit `--install` to stage files without installing.
Restart the app and choose **Settings → Model → Turbo Q5**. Save with
**Auto** or **CUDA**. Your existing model remains selected until you do this.

To remove the pack, switch models and quit the app first. Move the
`%LOCALAPPDATA%\Local Dictation Models\Turbo Q5` folder out of that location.
It is separate from the app uninstaller. Use only trusted builds of the
pack because it contains native executable code.

### Checks

Run each group from the directory named in its comment:

```powershell
# backend/
..\.venv\Scripts\python.exe -B -m unittest discover -s tests

# desktop/
npm test -- --run
npm run typecheck
npm run lint
npm run build:frontend

# desktop/src-tauri/
cargo fmt --check
cargo test --locked
```

See [the 0.2.0 audit and benchmarks](docs/windows-performance.md) for test
results and reproduction steps. Live microphone speech, a physical keyboard,
other display scales and clean-machine installations need separate acceptance.
The [previous verification report](docs/verification.md) covers 0.1.2.

## Repository and architecture

```text
local-dictation/
  backend/               Python audio, inference, persistence and local bridge
    tests/               Python unit tests
  desktop/               React/TypeScript interface and tests
    src-tauri/           Rust shell, native windows, tray and Windows packaging
  scripts/               Windows launch, build and shortcut utilities
  docs/                  Architecture, audits, verification and release gates
    history/             Historical notes and design references
```

- [Architecture and data flow](docs/architecture.md)
- [Baseline audit](docs/audit.md)
- [Implementation plan](docs/implementation-plan.md)
- [Implementation status](docs/implementation-status.md)
- [Bubble and shortcut fixes](docs/bubble-shortcut-fix.md)

`LOCAL_DICTATION_DATA_DIR` selects a separate data profile for isolated local
checks. Profiles share the loopback control port, so they cannot run concurrently
with an existing backend on that port.

`scripts/start-bubble.bat` launches the legacy Python interface. The shortcut
scripts manage that interface's shortcuts and should only be run when wanted.
Historical notes describe older versions and do not override current source.
