# Build and test on Windows

[User guide](../README.md) · [Release checklist](publishing.md)

Use Windows x64, Python 3.12, Node.js/npm and the Rust MSVC toolchain.
For the packaged speech engine, install Visual Studio C++ build tools with
CMake and Ninja, and the [Vulkan SDK](https://vulkan.lunarg.com/sdk/home#windows).
Open a new terminal so `VULKAN_SDK` points to the installed SDK. Run setup
from the repository root.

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
`npm run dev` from `desktop/` previews the interface with synthetic data. It
cannot verify native windows, microphone input, global shortcuts or paste.

## Windows installer

The default GPU build includes pinned CUDA libraries. Install their separate
requirements from the repository root, then package from `desktop/`.

```powershell
.\.venv\Scripts\python.exe -m pip install -r backend\requirements-cuda.txt
cd desktop
npm run tauri:build
```

The installer is created under
`desktop/src-tauri/target/release/bundle/nsis`. Building does not install the app
or publish a release. Keep the backend executable and its `_internal/` directory
together with `starter-english/` and `vulkan/`. Python libraries and optional `cuda/` files
are installed once. The initial build fetches the pinned [English model](https://huggingface.co/onnx-community/moonshine-tiny-ONNX/tree/a6da1241cd305dcd64eab1edbd615f2bb9aabb95)
and license texts, then verifies each file by length and SHA-256. Subsequent
builds reuse verified files. Check the cache offline with
`.\.venv\Scripts\python.exe scripts\prepare-starter.py`. Other speech models,
user profiles and development environments are excluded.

Both editions compile the CPU worker in `scripts/tinyasr` with its own
locked Cargo dependencies. The installer includes the worker and its
source archive under `_internal/tinyasr`. Users choose language packs in
Models. For a source checkout, build the worker separately if you run
the Python backend without packaging it first.

```powershell
cargo build --release --locked --manifest-path scripts/tinyasr/Cargo.toml --target-dir build/tinyasr
```

Both installers build the Vulkan worker from hash-pinned whisper.cpp sources
using `scripts/prepare-vulkan.py`. The DirectML wheel is staged separately in
`build/directml` because it shares its Python module name with the CPU wheel.
The build checks the bundled extension against the staged copy. A driver is
only needed at runtime for the requested GPU. The AMD Whisper weights are
separate downloads and the SDK is never shipped.

The build wrapper remaps compiler source paths, checks the executables and
Python runtime files for personal build paths and keeps packaging temporary
files in ignored `build/`. It verifies the speech executable is part of the Windows x64 bundle and stages dependency notices under `_internal`.
For the CPU and AMD installer, use the same wrapper without CUDA resources.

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

Python resolution is constrained by `backend/requirements-lock.txt`. Optional
CUDA dependencies have their own lock. JavaScript and Rust dependency versions
are recorded in their lockfiles.

## Optional Turbo Q5 for NVIDIA

For a quicker multilingual option on a supported NVIDIA GPU, install the
CUDA build first. Turbo Q5 uses a separate 1.26 GB pack. It requires an
NVIDIA driver, the Microsoft Visual C++ x64 runtime and enough GPU memory.
Auto and CUDA both run it on the GPU. Select Balanced for automatic CPU
fallback. Quality varies by language. See the
[speech comparison](windows-performance-040.md#recognition).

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

## Checks

Run each group from the directory named in its comment.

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

To check the bubble after building the frontend, run the following from the
repository root with Chrome Headless Shell on your PATH.

```powershell
.\.venv\Scripts\python.exe scripts\check-bubble-edge.py chrome-headless-shell.exe
```

This renders the browser mock at eight display scales against transparent,
light and dark backgrounds. It checks symmetry, smooth shading and colour
blending at the rim. Rust tests separately check the Windows hit region and
window movement flags. A live desktop check still covers the final composition.

See [the 0.2.0 audit and benchmarks](windows-performance.md) for test
results and reproduction steps. Live microphone speech, a physical keyboard,
other display scales and clean-machine installations need separate acceptance.
See [verification by version](verification.md) for subsequent releases.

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

- [Architecture and data flow](architecture.md)
- [Baseline audit](audit.md)
- [Implementation plan](implementation-plan.md)
- [Implementation status](implementation-status.md)
- [Bubble and shortcut fixes](bubble-shortcut-fix.md)

`LOCAL_DICTATION_DATA_DIR` selects a separate data profile for isolated local
checks. Profiles share the loopback control port, so they cannot run concurrently
with an existing backend on that port.

`scripts/start-bubble.bat` launches the legacy Python interface. The shortcut
scripts manage that interface's shortcuts and should only be run when wanted.
Historical notes describe older versions and do not override current source.
