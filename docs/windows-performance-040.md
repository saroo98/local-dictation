# Windows performance and reliability · 0.4.0

Tested on 13 December 2026 with Windows x64, a Core i9-14900K and an RTX 4060 Ti. The [sanitized measurements](audit-evidence/windows-performance-040.json) omit account and process identifiers, paths, recordings, transcript text, profile contents and clipboard contents. The earlier reports document the [original audit](windows-performance.md) and [English starter selection](windows-performance-030.md).

## Startup

Each row covers five fresh desktop processes with an isolated profile, offline inference and a real input driver. Recording remained off. The readiness time includes backend launch, model initialization and opening the input stream. A health response alone does not enable recording. The harness terminated its own test shell and checked that the port was released. The OS file cache was left intact. The first run in each row can include extra filesystem or driver work. The 0.4.0 Balanced series ran immediately after installation, followed by Starter and Turbo. The original baseline overlapped some build activity.

| Desktop build and model | Median health | Median recording ready | First run ready |
| --- | ---: | ---: | ---: |
| 0.1.2 Balanced CUDA | 7,190 ms | 8,995 ms | 11,479 ms |
| 0.3.0 Balanced CUDA | 375 ms | 1,896 ms | 6,824 ms |
| 0.4.0 Balanced CUDA | 264 ms | 1,847 ms | 7,346 ms |
| 0.4.0 Starter English CPU, empty cache | 250 ms | 817 ms | 875 ms |
| 0.4.0 Turbo Q5 CUDA, separate pack | 251 ms | 941 ms | 1,032 ms |

With the same Balanced selection, median recording readiness took **79.5% less time** than 0.1.2 (4.87× the speed). The first launch took 36.0% less time than 0.1.2 but longer than the first 0.3.0 trial. The reductions of 90.9% for Starter and 89.5% for Turbo include changing the model or engine. These figures do not isolate weight loading. The screen paint and physical microphone delay are outside this measurement.

With only the installed backend running on CPU, the median of three runs was 2,238 ms to readiness for Balanced and 693 ms for Starter English. The corresponding working sets were 1,032 and 178 MB, with 2,005 and 185 MB startup peaks. These decimal MB figures exclude the desktop and WebView2 and are measured before actual recognition.

## Packages

The NVIDIA installer with a fixed WebView2 runtime went from 1,200,866,506 to **1,152,071,325 bytes** since 0.3.0. Installed size fell by 116,088,257 bytes to 2,146,908,671. The build omits unused CUDA variants, the separate ONNX C runtime library and optional Python screenshot tools. The CPU-only installer uses system WebView2. It went from 134,543,710 to **123,174,683 bytes**. Both packages include the tiny English model.

The optional NVIDIA add-on uses **1,259,648,738 extra bytes** including 574,041,195 bytes of weights and its own whisper.cpp libraries. Installing it increases total disk usage. It is kept outside the installer so CPU and standard GPU installations do not pay that cost. Staging verified pinned inputs and the installed copy matched all 13 files. At launch the app checks the worker digest, file names, lengths and hashes of files newer than the manifest. This avoids hashing 1.26 GB on every launch and cannot detect every possible change, such as same-size damage with a preserved timestamp. Install only from trusted sources.

## Recognition

The [English selection report](windows-performance-030.md#why-starter-english-uses-moonshine-tiny) covers the 233 Hugging Face repositories screened and the 12 configurations tested locally. The 31,960,838-byte English-only bundle still uses the same quantized Moonshine Tiny weights. The [pinned model](https://huggingface.co/onnx-community/moonshine-tiny-ONNX/tree/a6da1241cd305dcd64eab1edbd615f2bb9aabb95) was selected for small offline CPU dictation with punctuation. The comparison includes smaller and more accurate alternatives on particular tasks.

### GPU

The new Turbo Q5 option uses a local worker built against [whisper.cpp b5907](https://github.com/ggml-org/whisper.cpp/releases/tag/b5907) with [Whisper large-v3-turbo Q5_0](https://huggingface.co/ggerganov/whisper.cpp/blob/5359861c739e955e79d9a303bcbc70fb988958b1/ggml-large-v3-turbo-q5_0.bin). It keeps the model loaded between utterances. It requires an NVIDIA GPU. The existing Balanced selection uses faster-whisper and retains automatic CPU fallback. Neither installing the app nor installing the pack switches a saved model.

The preliminary whisper.cpp CLI trial compared three weight formats on 123 English clips. FP16 made 100 word errors, Q8_0 made 98 and Q5_0 made 95. Q5_0 was the smallest and fastest of the three tested. The app applies its existing speech check and level adjustment before sending audio through a private pipe. Its results below include that preprocessing.

| Recorded speech | Reference words | Balanced errors | Turbo Q5 errors | Balanced median | Turbo Q5 median |
| --- | ---: | ---: | ---: | ---: | ---: |
| English, LibriSpeech, fixed language | 1,169 | 52 | 48 | 204 ms | 106 ms |
| English, FLEURS, fixed language | 1,076 | 51 | 46 | 228 ms | 119 ms |
| English, FLEURS, Auto Detect | 527 | 27 | 24 | 228 ms | 195 ms |
| Persian, FLEURS, Auto Detect | 632 | 112 | 121 | 333 ms | 281 ms |
| Arabic, FLEURS, Auto Detect | 506 | 82 | 80 | 292 ms | 242 ms |
| Sorani, FLEURS, Auto Detect | 455 | 716 | 643 | 576 ms | 426 ms |

The fixed English rows combine to **4.59% word error for Balanced and 4.19% for Turbo Q5**. The median across all 123 clips was 213.4 ms for Balanced and 112.4 ms for Turbo Q5, a 47.3% reduction or 1.90× the speed. The Persian sample had more errors with Q5. Both systems performed poorly on Sorani. Whisper lacks a dedicated Kurdish language code here, so it uses automatic detection. Insertions can drive word error above 100%.

One loaded model per run processed the [same read-speech inputs and scoring rules](windows-performance-030.md#speech-tests-and-safeguards) as the previous report. The fixed rows use 73 and 50 clips. Auto Detect uses 24 per locale, with English drawn from the same 50. The GPU comparison ran Turbo first, then Balanced. These timings exclude capture and delivery. System load varied, including frontend checks during part of the Balanced run.

A second test used six new processes in Balanced, Turbo, Turbo, Balanced, Balanced, Turbo order. All received identical hashes for three synthetic Microsoft Zira recordings. The table gives the median of three process medians, using five repeat calls per phrase. Model timing measures construction and warm-up after importing the app and preparing speech. All 108 transcripts had zero normalized word errors.

| GPU measurement | Balanced | Turbo Q5 |
| --- | ---: | ---: |
| Model construction and warm-up | 1,627 ms | 640 ms |
| 1.84 s phrase | 177 ms | 84 ms |
| 4.11 s phrase | 195 ms | 98 ms |
| 10.69 s phrase | 247 ms | 141 ms |
| Process working set after the phrases, including children | 718 MiB | 546 MiB |

The RAM figures exclude VRAM. The speedup includes a different engine, weight precision and decoder. The same Balanced engine has no established 80% gain in fixed-language recognition. Pack compilation and installer compression overlapped some of these trials. These measurements cannot rank other GPUs or guarantee gains on first driver initialization.

### CPU

The starter now reuses allocations in the token-by-token decoder. The encoder keeps its existing memory policy. Three fresh processes per decoder ran on the same two logical CPUs with two threads. Only the starter implementation changed. Process order followed the same pattern as the GPU trial. Each phrase used a first call and four repeats.

| Starter measurement | 0.3.0 decoder | 0.4.0 decoder |
| --- | ---: | ---: |
| Construction | 571 ms | 454 ms |
| 1.84 s phrase | 57 ms | 37 ms |
| 4.11 s phrase | 139 ms | 81 ms |
| 10.69 s phrase | 422 ms | 261 ms |
| Working set after construction | 165 MiB | 163 MiB |
| Working set after all three phrases | 165 MiB | 212 MiB |
| Peak working set | 208 MiB | 229 MiB |

The two shorter clips remained exact. Each long clip still had one word error. Using the default thread limit on all 123 recorded English clips, each decoder made 129 LibriSpeech and 147 FLEURS errors (12.29% combined). Restricting CPU affinity cannot reproduce the memory, cache, storage or thermals of a low-end laptop.

For Balanced CPU inference we tested the [CTranslate2 allocator cache](https://opennmt.net/CTranslate2/environment_variables.html) with 64 and 512 MiB limits. The same four synthetic calls (short, short, medium and long) returned matching transcript hashes. Median time across those calls fell from 2,935 to 2,269 ms on eight logical CPUs and 4,112 to 2,761 ms on four. The four-CPU process retained 334 MiB more memory. The larger cache is used only if Windows reports at least 8 GiB available and under 70% load at startup. Other machines retain 64 MiB. The decision is made once and respects an explicit environment override.

## Interaction checks

- In 100 simulated shortcut callbacks, median time to ingestion of a simulated audio buffer changed from 20.62 ms in 0.1.2 to 0.040 ms. The 0.4.0 p95 was 0.084 ms. The Windows keyboard library deliberately ignores injected keystrokes. This measures app dispatch, excluding physical key delivery and real microphone latency.
- Paste now counts focus lookup time toward the click delay and still checks field identity, editability, session and clipboard sequence. In five runs with mocked 4 ms focus probes, median release-to-dispatch time changed from 359 to 45 ms. The app protects a newer copy, retries a busy clipboard and retains text if delivery fails.
- An isolated Windows release shell connected to a separate source backend with simulated microphone input and real GPU inference. Right-click opened Quick History. The Unicode copy matched, recording by bubble refreshed history, clicking a test editor delivered one sentence, Tray hid all windows and a second launch restored the main window. Closing the shell preserved the independent backend. The harness restored the prior clipboard text.
- Forcing the test worker to exit while idle disabled Start. Retry restored it. When it exited during capture, Stop remained usable and the sentence was recognized after reloading. This test exposed a temporary retry warning during automatic recovery. After fixing the warning, a repeat with the source backend and real worker passed 64 state checks during recovery and switched back to Starter English without leaving a worker running.
- A worker receiving an incomplete final UTF-8 token from the model now keeps complete characters. A truncated pipe frame still fails. The full recorded suite completed after this correction. Additional tests cover stale actions, disconnected history, release before health, monitor positioning and process ownership.

## Verification and limits

- Windows upgraded from 0.3.0 to 0.4.0. All 1,421 staged files matched by SHA-256 and length. Only the uninstaller was extra. Both shortcuts were present, the Microsoft runtime signature was valid and the settings and history checksums matched before and after opening the new app. The saved Balanced model was ready on CUDA. The CPU-only package was checked separately without replacing the installed GPU build.

- 305 backend tests, 149 frontend tests and 28 Rust tests passed. One Rust subprocess fixture is ignored by the top-level harness and launched by its parent test. Python dependency checks, TypeScript checking, lint, frontend production build, Cargo formatting and locked tests passed. Both installers passed build-path checks. The first CPU compilation ended in a Rust compiler heap-corruption error. Retrying with two build jobs completed.
- On the installed build we checked 16 kHz mono PCM WAV transcription at normal volume and 0.001 RMS in Starter English, Balanced CPU, Balanced CUDA and Turbo Q5. The sentence was exact in all eight runs. The backend refused to overwrite an existing transcript and created no history. The staged CPU-only backend passed the same two Starter cases with an empty model cache.
- Neither the Windows notification-area menu nor mixed-DPI movement, a physical hotkey, real microphone speech or a separate low-memory PC was verified. The app installer and custom worker are unsigned. The private Microsoft WebView2 runtime needs a future rebuild for browser fixes. No public release assets were uploaded.
- These tests do not demonstrate universal speed or accuracy, an 80% latency reduction in every operation, freedom from all defects or a performance ceiling. The largest improvements come from avoiding repeated extraction, reducing per-utterance work and offering a choice of engines. Changing models can change the transcript.

## Reproduction

Follow the [build instructions](../README.md#build-from-source) and [previous verification procedure](windows-performance-030.md#reproduce). For the extra GPU runs install the [optional pack](../README.md#optional-turbo-q5-for-nvidia) first. Close the app before timing startup. The two-CPU test requires psutil and two logical CPU indices available on the machine. For the old decoder comparison use the `backend/starter.py` implementation from [0.3.0](https://github.com/saroo98/local-dictation/blob/ceb8a4f65ff82a7c312b0df8a97eaca484de590a/backend/starter.py) with the other code held constant.

```powershell
$python = ".\.venv\Scripts\python.exe"
$desktop = "$env:LOCALAPPDATA\Local Dictation\local-dictation-desktop.exe"
& $python scripts\benchmark-startup.py $desktop --shell --runs 5
& $python scripts\benchmark-startup.py $desktop --shell --starter --runs 5
& $python scripts\benchmark-startup.py $desktop --shell --turbo --runs 5
& $python scripts\benchmark-recognition.py --starter --cpu-pair 4 6 --runs 5
& $python scripts\benchmark-recognition.py --turbo --device cuda --runs 6
& $python scripts\benchmark-wake.py
```

For Balanced replace `--turbo` in the recognition command with `--model <local-snapshot>`. Add `--librispeech <validation.parquet>` and `--wav-folder <corpus>` for the read-speech tests. Run each locale with `--language "Auto Detect"` for automatic detection. Only compare identical inputs and hardware. Keep raw speech, personal profiles, logs and transcripts outside Git.
