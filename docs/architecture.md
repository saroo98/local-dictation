# Architecture

| Location | Responsibility |
| --- | --- |
| `backend/bubble_dictate.py` | Audio, inference, state, paste, control server and legacy Tk interface |
| `backend/settings.py` | Settings validation, models, local availability and exports |
| `backend/starter.py` | Moonshine Tiny inference on CPU or AMD DirectML, DXGI adapter enumeration and long recording segmentation |
| `backend/tiny_asr.py`, `scripts/tinyasr/` | Pinned optional language packs and a separate CPU worker using the existing local speech pipe |
| `backend/turbo.py` | Optional NVIDIA worker discovery, private pipes, readiness and cleanup |
| `scripts/prepare-turbo.py`, `scripts/turbo-worker.cpp` | Pinned add-on installation and resident whisper.cpp inference |
| `scripts/prepare-starter.py` | Pinned English model staging, SHA-256 verification and licenses |
| `backend/persistence.py` | Atomic JSON replacement and explicit corrupt-file recovery |
| `backend/control_bridge.py` | JSON routing and response envelopes |
| `backend/config.py` | Audio, inference, transport and data defaults |
| `backend/icons.py` | Legacy interface icons |
| `desktop/src/bridge` | Typed bridge, browser mock and backend status |
| `desktop/src/pages` | Recording, history, models, settings, exports and help |
| `desktop/src/components/dictation` | Bubble and quick-history webview surfaces |
| `desktop/src-tauri/src/lib.rs` | Native windows, tray, process ownership and TCP proxy |
| `desktop/src-tauri/src/windows_native.rs` | Windows job ownership and utility-window activation guard |
| `scripts/build-backend-sidecar.ps1` | PyInstaller sidecar packaging |
| `scripts/build-desktop.ps1` | Installer build, compiler path remapping and executable privacy checks |

## Flow

```text
React interface -> typed bridge -> Tauri command
  -> newline JSON over 127.0.0.1:49731 -> Python router/runtime
  -> in-memory audio -> faster-whisper, Moonshine Tiny or Turbo Q5 -> transcript
  -> clipboard/paste, local history and frontend state
```

The browser substitutes a mock bridge. Native has three persistent windows:
main, bubble and quick history. Python `--api` mode uses a hidden Tk event loop
for existing scheduling and a blocking queue for shortcut dispatch. Each
shortcut carries the session and recording state it observed. A stale stop
cannot become a new start. Python-only launch retains its legacy interface.

The Windows bubble is a non-activating 44 × 44 logical pixel window with
a circular hit region. The webview retains pointer capture during a drag.
Rust uses the physical cursor and scaled grip to position the circle within
the full monitor bounds. The Window dialog also accepts a percentage
on each axis for placement on the main window's monitor. The default, Reset
and Quick History use the work area, which excludes the taskbar. Python persists the physical position,
including (0, 0). The main webview saves the always-on-top preference locally
and applies it through Tauri at startup and on change. The default is on.

## Lifecycle and state

Tauri prefers the bundled sidecar. Debug can use root `.venv` and Python source;
release requires the sidecar. Status distinguishes starting, ready, missing
and unhealthy backends. Main-window close hides the app. Quit verifies a launch
identifier and stops only its managed Windows job, which owns descendants from
process creation. Independent backends survive shell shutdown. Blocking work
runs outside short manager locks. Native single-instance handling prevents
another shell from creating an app session. Startup reserves one backend
operation after the single-instance check and before creating the webviews.

Windows waits for the managed launcher's exit, then checks that the whole job
has stopped. After a failed launch or unexpected exit the shell retries after
0.5, 2 and 8 seconds, even with the main window hidden. A healthy run of at
least a minute resets the retry budget. A manual stop or quit cancels pending
retries. A missed health check alone never causes a running process to be killed.
The Recording page offers a retry after repeated failures. Help/About keeps
the process controls and log path under Advanced diagnostics.

## Release notifications

The native main window reads the installed version from Tauri and checks
[GitHub's latest stable release](https://api.github.com/repos/saroo98/local-dictation/releases/latest).
The first automatic check is delayed by 12 seconds after the window becomes
visible. An hourly timer checks whether 24 hours have elapsed since success.
Hiding the window cancels the timer. Help/About also supports manual checks
and an opt-out. The webview stores the preference, last success time, available
version and last notified version locally. The request omits credentials and
referrer, refuses redirects and times out after ten seconds. No text, settings
or audio are included. A native command opens the fixed GitHub release or installer
URL in the default browser. Installed CUDA or fixed WebView2 resources identify
the NVIDIA edition. Installation remains a user action.

Fresh Windows installs register the quoted desktop executable with `--startup`
under the current user's Run key. Only the main window can toggle this entry.
Sign-in hides the main window. A normal upgrade can run the uninstaller first,
so the uninstall hook remembers an opt-out in the existing product key.

## Recording and transcription

Python owns recording state, settings, models and history. It starts the control
service before model/microphone initialization and exposes loading, resource
readiness and distinct failures. Settings patches are serialized; candidate
models are loaded and warmed before atomic persistence and publication. A
failed change keeps the previous model/settings. Text publication and history
persistence precede optional clipboard/paste delivery. Paste workers claim one
session and check the writable target identity, history revision and clipboard
sequence again before injection. A failed clipboard operation preserves the
text. Successful results carry a timestamp for distinguishing retained text
from a new attempt. The desktop includes the history revision shown during
clear confirmation. The backend checks it under the history lock before
writing or cancelling any pending paste. Manual copying from native views uses the Windows Unicode clipboard.

Audio driver startup overlaps model loading. The faster-whisper probe runs the feature
extractor, encoder and a single decoder step.

The visible microphone selector requests peak levels from the managed sidecar.
The selected level uses the existing capture callback. Opening the list permits
temporary input streams, serialized with driver changes and released on close
or after 1.5 seconds without a request. The callback keeps only a peak and a
timestamp. The desktop receives levels on a −72 to 0 dBFS scale, with missing
readings distinguished from measured silence. No meter audio enters history.

Auto checks DXGI vendors before attempting CUDA. On Radeon it tries DirectML
for Starter and the installed Vulkan model for Whisper. When both GPUs and
both Whisper packs are available, NVIDIA retains priority. A failed AMD
initialization can retry standard weights when available.

TinyASR downloads the selected pack and its voice activity detector into a
per-user folder. The sidecar checks pinned hashes before starting the worker.
Audio and text stay on local pipes. Each pack is independently removable.

For English Full and Kurdish Full, `backend/tiny_asr_fp32.py` verifies the
original [TinyASR checkpoints](https://huggingface.co/TelegramMessenger/TinyASR/tree/fd84d0d9d53869464859e521b7e783ddae89f056/checkpoints/float32),
configuration and tokens. It streams the inference tensors into an unquantized
TZF file and checks the final digest before replacing the local model. This
keeps the same CPU worker and avoids a training framework at runtime.
The English option restricts the multilingual checkpoint to English.
Both Kurdish packs use automatic dialect selection unless the user selects
Sorani or Kurmanji. The worker preloads the requested dialect and follows the
per-recording codes `ckb` and `kmr` when settings change. Sorani mode reserves
Latin letters for Kurmanji and reduces the blank bias in memory to retain
short utterances. Both pinned packs share the same token layout and bias.
Recheck these fields, both scripts and output hashes when changing either pack.

Normal speech keeps the trained input window and decoding options. Auto mode
can retry CUDA startup with lower-memory weights or fall back to CPU. If a
full decode exhausts GPU memory in Auto, the same audio is retried on CPU and
the candidate becomes active only after successful transcription.
Auto Detect reuses the first encoder output when detection and decoding
share the same window. Uncertain short clips keep the original detector.

When the selected model is Starter English, the sidecar opens two quantized
ONNX graphs from `starter-english/` beside the executable. The CPU worker
limit is four. The decoder cache belongs to one window of one utterance.
Clips longer than 24 seconds split at low-energy intervals. Each window
goes through the speech check before recognition. If Moonshine returns empty
after a pause, the sidecar asks Silero for unpadded voice intervals. It keeps
400 ms of context around each interval at first, then 150 ms and 80 ms only
if the previous result was empty. Overlapping context is included once.
The sidecar skips unchanged audio and stops on the first nonempty transcript.
It preserves gain for a single phrase and can balance quieter follow-up phrases.
The recording view distinguishes detected speech without a transcript from silence.
All engines can use the bundled Silero detector to recover faint speech. A fresh English
profile with no cached Balanced model can use the starter offline. The
model picker keeps previously registered custom names and paths.

Turbo Q5 only runs from its dedicated per-user add-on directory with the
app's CUDA libraries. Its private Windows worker loads one model, warms up
with synthetic silence and handles length-prefixed 16 kHz float PCM and
UTF-8 text. It has no listening socket. The app checks worker liveness before
capture. A worker lost during recording can be restarted before processing the
captured audio. A truncated response fails the operation. Switching models
releases the worker. The optional pack is excluded from both installers.

The CPU Whisper allocator retains up to 512 MiB of scratch space on machines
reporting at least 8 GiB free and under 70% memory load at startup. Otherwise
it retains the smaller 64 MiB limit. An explicit `CT2_CPU_ALLOCATOR_CACHE_MB`
overrides the choice. The starter keeps a separate decoder allocation pool.

Each webview shares one serialized state stream and pauses it while hidden.
The local bridge can wait up to 1.2 seconds for a newer state revision.
An action can refresh immediately. Utility windows omit the latest transcript
from ordinary state reads and request history only when needed.
History revisions refresh existing pages/popovers. Native visibility and
appearance events synchronize persistent windows. Browser mode uses local
storage for appearance and explicitly rejects unavailable filesystem actions.

Runtime data retains `C:\local-dictation/settings.json`, `transcript_history.json`,
`dictation_debug.log` and `logs/`. Models use a configured directory or the
Hugging Face cache. Inference receives a complete validated local snapshot,
including tokenizer and vocabulary files. Explicit downloads are separate,
deduplicated actions. JSON writes are atomic and corrupt files are preserved
until explicit recovery. Audio chunks are released before inference; rotating
logs bound disk use and do not record transcript text.

An explicit `LOCAL_DICTATION_DATA_DIR` overrides the default data profile for
isolated development. GPU builds stage pinned CUDA libraries under `build/cuda`
and package them as installed `cuda/` resources. The x64 frozen backend receives
that directory and retains DLL search handles. CPU-only builds omit these
resources. The Python runtime is installed in `_internal/` beside the backend,
eliminating repeated one-file extraction. The installer hook uses per-file
compression to keep large GPU builds within NSIS limits. The optional fixed
WebView2 runtime is separate from both Python and CUDA.

## Organization

Python modules were moved together and tests separated. Tauri retains its
conventional layout and descriptive names. The cleanup does not rewrite the
control protocol or inference engine, split the legacy runtime into speculative
modules or introduce a framework. Extract code only when a specific behavior
change benefits from it.

Commit messages, dates and ordering are preserved. The owner approved replacing
historical personal paths and Git identities before publication; commit IDs
changed. The original history is backed up privately. Earlier worktrees, caches
and copied personal data were archived outside the active source folder. `docs/history` contains older
notes and design references, not current instructions or validation results.
