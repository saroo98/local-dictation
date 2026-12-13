# Windows measurements and the bundled English model · 0.3.0

Tested on 13 December 2026 on Windows x64, Intel Core i9-14900K and GeForce RTX 4060 Ti.
The [individual measurements](audit-evidence/windows-performance-030.json) exclude recordings, transcripts, prompts, process IDs, machine-specific paths, profiles and clipboard contents. The [earlier report](windows-performance.md) covers the initial audit, dependency checks, fixed-language recognition, GPU fallback and constrained CPU trials.

## Startup and standby

Five fresh native processes per condition, without flushing the OS cache. The starting point was [0.1.2 at 7097019](https://github.com/saroo98/local-dictation/commit/70970191b8ab7e1427b2205716b0b96fe27d36a9). Both versions used the same signed WebView2 runtime. Each launch used an isolated profile, the model hub in offline mode and the real Windows audio driver. No microphone recording was requested. The harness waited for the backend to report recording readiness and checked that exiting the shell released its backend. Times include launch and initialization. They exclude screen paint and physical microphone latency.

| Native app | Median first health reply | Median recording ready | First run ready |
| --- | ---: | ---: | ---: |
| 0.1.2, Balanced on CUDA | 7,190 ms | 8,995 ms | 11,479 ms |
| 0.3.0, Balanced on CUDA | 375 ms | 1,896 ms | 6,824 ms |
| 0.3.0, Starter English on CPU, empty cache | 384 ms | 952 ms | 1,064 ms |

The same cached Balanced model reached readiness in **78.9% less time** (4.74× the previous speed). The first run took 40.6% less time. The 89.4% time reduction with Starter English includes a model and device change. File verification overlapped part of the Balanced series and build work overlapped the baseline. The runs are small samples from one machine. For comparison the earlier baseline median was 8,820 ms.

The Windows shell checks for a listener before spawning a new sidecar. Audio driver initialization can run alongside model construction. The loaded model remains available between utterances. In 100 simulated shortcut events, median callback-to-first-buffer time changed from 20.62 ms to 0.0375 ms with a new p95 of 0.1157 ms. This measures application dispatch with a simulated audio buffer. A physical keypress and the first live microphone sample were outside this test.

### Memory and size

Three CPU process launches per configuration using the staged Windows sidecar. Working set is measured at the ready reply. Peak covers startup through that reply. Neither includes the desktop shell, WebView2 or later recognition allocations.

| Backend | Median ready | Working set | Peak |
| --- | ---: | ---: | ---: |
| Balanced | 2,362 ms | 1,037 MB | 2,012 MB |
| Starter English | 881 ms | 188 MB | 195 MB |

The starter used 81.9% less resident memory at readiness and 90.3% less peak memory than Balanced. These are decimal MB. This machine has more resources than a low-end PC. The constrained trials below isolate CPU contention only.

The GPU installer used for this PC went from 1,868,160,499 bytes in 0.2.0 to 1,200,866,506 bytes (35.7% smaller). Installed files went from 3,289,791,848 to 2,262,996,928 bytes. The CUDA payload dropped by 1,059,956,320 bytes after removing unused cuDNN. With the reduced runtime, both the recognition test process and the installed backend loaded cuBLAS and no cuDNN. On this machine the system WebView2 runtime failed to load. Both full installers include a private 985 MB Microsoft WebView2 runtime. It needs an updated package for browser fixes.

The separate **CPU-only installer is 134,543,710 bytes** (134.5 MB) and uses system WebView2. Its NSIS manifest contains both English graphs and omits cuBLAS, cuDNN and the private browser. The staged sidecar passed the two empty-cache WAV tests. This variant was built and checked separately. It was not installed over the GPU build.

## Why Starter English uses Moonshine Tiny

The [candidate list](audit-evidence/english-starter-screen.csv) includes **233 Hugging Face repositories**. Name and automatic-speech-recognition queries returned 2,299 distinct IDs. The screen retained plausible English candidates after checking metadata, file types, sizes, language or task hints, runtime requirements and licensing information. The list includes exports and fine-tunes, with 192 distinct nonempty fingerprints of the largest recognized weight file. Fingerprints do not establish unique trained models. A repository's largest file may be much larger than the quantized files used in a build. Metadata can be incomplete.

We ran **12 candidate configurations from 11 repositories** locally, plus Balanced as a reference. The remainder received metadata checks. The selection favors short general English dictation on a CPU with usable punctuation, small download size, no extra inference engine and explicit redistribution terms. The screen cannot establish a global optimum.

| Configuration | Approx. MB | LibriSpeech errors | FLEURS errors | Combined word error |
| --- | ---: | ---: | ---: | ---: |
| Tiny Ear | 20.8 | 327 | 320 | 28.82% |
| NeMo Conformer CTC small with punctuation | 29.1 | 85 | 141 | 10.07% |
| **Moonshine Tiny quantized, shipped settings** | **32.0** | **129** | **147** | **12.29%** |
| Zipformer small with punctuation | 35.2 | 44 | 183 | 10.11% |
| Whisper tiny.en int8 | 44.0 | 126 | 127 | 11.27% |
| Whisper tiny.en hand-edited int8 | 44.0 | 128 | 121 | 11.09% |
| Whisper tiny.en book int8 | 44.0 | 170 | 206 | 16.75% |
| ACFT Whisper tiny.en dynamic | 44.0 | 132 | 178 | 13.81% |
| OLMoASR tiny.en int8 | 45.3 | 167 | 574 | 33.01% |
| Whisper base.en int8 | 79.9 | 117 | 98 | 9.58% |
| ACFT Whisper base.en dynamic | 79.9 | 229 | 87 | 14.08% |
| OLMoASR base.en int8 | 81.1 | 100 | 119 | 9.76% |
| Balanced, CUDA reference | 1,621.7 | 52 | 51 | 4.59% |

The [pinned Moonshine Tiny graphs](https://huggingface.co/onnx-community/moonshine-tiny-ONNX/tree/a6da1241cd305dcd64eab1edbd615f2bb9aabb95) run on the existing ONNX Runtime. The bundle includes configuration, tokenizer, licenses and a manifest. English Tiny is covered by section 1 of the [Moonshine license](https://github.com/moonshine-ai/moonshine/blob/d8d8fa29d05ca67441a7719e70099f9f48917a93/LICENSE). The build checks SHA-256 and size before packaging. It never executes model repository code. Existing choices, multilingual support and custom models remain available.

NeMo was smaller and more accurate on the two read-speech samples. With the [additional punctuation model](https://huggingface.co/akm9191/sherpa-onnx-online-punct-en-int8) it ended only 44 of 123 clips with punctuation. On 20 separate Windows Zira messages (197 words), Moonshine preserved sentence endings on all 20, with one word error. Whisper tiny.en got every word right on those messages but needed about 12 MB more and 2.4× the median decode time. Choose Balanced when recognition accuracy matters more than size. The starter uses English only. A saved model selection is preserved across upgrades.

| Two logical CPUs, same 20 PCM inputs | Median inference | Word errors | Clips ending in punctuation |
| --- | ---: | ---: | ---: |
| Moonshine Tiny | 166 ms | 1 | 20 |
| NeMo with punctuation | 179 ms | 5 | 6 |
| Zipformer with punctuation | 62 ms | 11 | 7 |
| Whisper tiny.en | 400 ms | 0 | 20 |
| Whisper base.en | 1,103 ms | 0 | 20 |

The five-model comparison ran sequentially on logical CPUs 4 and 6 using prototype decoders. It excludes model loading. A terminal mark counts regardless of punctuation correctness. The final integrated starter uses up to four threads. Its three synthetic clips took 118, 284 and 1,105 ms in median repeat calls, including one incorrect word in the 35-word clip. The two-CPU Moonshine prototype made 275 total read-speech errors. The shipping configuration made 276. Voice, CPU, model conversion, thread count, punctuation and gain handling can affect this ordering.

## Speech tests and safeguards

The reference sets were the 73 clean validation clips from [LibriSpeech dummy](https://huggingface.co/datasets/hf-internal-testing/librispeech_asr_dummy/tree/5be91486e11a2d616f4ec5db8d3fd248585ac07a/clean) (1,169 words) and the first 50 WAV files in archive order from [FLEURS en_us test](https://huggingface.co/datasets/google/fleurs/tree/70bb2e84b976b7e960aa89f1c648e09c59f894dd/data/en_us) (47 distinct prompts, 1,076 words). FLEURS is by [Conneau et al.](https://arxiv.org/abs/2205.12446), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). A subset was extracted locally with original audio bytes and the unnormalized third TSV field. Matching used file names. No data or reference text is redistributed. The examples are read speech from a convenience sample.

Scores sum word edit distance per clip and divide by the total reference word count. Tokenization uses Python `re.findall(r"\w+", text.casefold())`. Neither punctuation nor capitalization counts toward word error. Each prototype used a compatible runtime and front end, so the table compares configurations. It cannot isolate the effect of training alone.

The previous RMS cutoff would have discarded 30 of 50 FLEURS recordings. The app now checks faint input with the bundled [Silero detector](https://github.com/snakers4/silero-vad) before discarding it. Quiet test speech survived, and 20 synthetic noise and 10 hum probes did not trigger recognition. Windows of a long Starter recording are checked separately. For an 81.08-second sequence made by concatenating the first FLEURS clips up to at least 75 seconds, the original starter prototype made 74 errors in 179 words. The final version, with speech checks and selective level adjustment, made 28. A steadier 77.11-second LibriSpeech sequence remained at 27 errors in 186 words. These are artificial stress tests. Long speech can still be split mid-word.

### Auto Detect

On Balanced CUDA, the backend can reuse the first Whisper encoder output when detecting and decoding the same window. Short, uncertain clips retain the original detector. Each comparison used one loaded model, alternating old and new order by clip. All 145 paired transcripts matched exactly. Timings below isolate the auto-detection change. They do not apply to fixed-language recognition.

| Data | Clips | Median before | Median after | Encoder calls | Errors / words |
| --- | ---: | ---: | ---: | ---: | ---: |
| English, LibriSpeech | 73 | 385 ms | 217 ms | 146 → 73 | 52 / 1,169 |
| Persian, FLEURS | 24 | 805 ms | 514 ms | 48 → 24 | 112 / 632 |
| Arabic, FLEURS | 24 | 994 ms | 661 ms | 48 → 24 | 82 / 506 |
| Sorani Kurdish, FLEURS | 24 | 695 ms | 592 ms | 48 → 47 | 716 / 455 |

The Kurdish sample has very poor recognition. Insertions can drive word error above 100%. Only one encoder call was saved there and system load varied, so the timing difference is inconclusive. The [fixed-language tests](windows-performance.md#recognition-and-accuracy) did not establish a material improvement on GPU. A universal 80% reduction in latency, defect-free operation and a global performance optimum remain unproven.

## Verification

- 277 Python tests, 137 frontend tests and 26 Rust tests passed. The Rust suite launches its one ignored subprocess fixture from the managed-job test. Type checking, lint, frontend production build, Cargo formatting, locked Rust tests, Python dependency checks and Windows build-path checks passed.
- The full 0.3.0 installer replaced 0.2.0 in the current Windows account. All 1,433 staged files matched the installed files by SHA-256 and length. The uninstaller was the only extra file. Windows registered version 0.3.0, both shortcuts were present and the signed Microsoft runtime verified. The saved profile checksums matched. The app reopened idle with Balanced on CUDA.
- Five empty-cache launches reached Starter English on CPU offline. The installed backend also transcribed a synthetic sentence at normal and 0.001 RMS volume with both the empty cache and a cached Balanced model. All four normalized outputs were exact. Second writes were rejected and left the first file untouched. No transcript history was created.
- The native release UI was paired with an independently launched backend using simulated microphone input and actual local recognition. Quick History copied a Unicode sample, refreshed after transcription and hid all windows via Tray. Clicking a test editor delivered exactly one sentence. A second launch restored the main window. Closing the test shell preserved the independent backend and the harness restored the original clipboard.
- Separate tests cover dropped focus, stale history, silence, preserving disconnected models and CPU or GPU failure paths. Physical microphone speech and shortcuts, mixed DPI, the Windows notification-area menu itself and separate low-memory hardware were not verified. The app installer is unsigned. No GitHub release was created.

## Reproduce

Run the [build and test commands](../README.md#build-from-source) first. Close the running app for startup tests. Use Python 3.12 with the locked backend environment. The optional memory test needs psutil, and reading the LibriSpeech Parquet file needs pyarrow. A Windows English SAPI voice supplies the synthetic phrases.

```powershell
$python = ".\.venv\Scripts\python.exe"
$app = "$env:LOCALAPPDATA\Local Dictation"
& $python scripts\prepare-starter.py
& $python scripts\benchmark-startup.py "$app\local-dictation-desktop.exe" --shell --runs 5
& $python scripts\benchmark-startup.py "$app\local-dictation-desktop.exe" --shell --starter --runs 5
& $python scripts\benchmark-startup.py "$app\local-dictation-backend.exe" --device cpu --memory --runs 3
& $python scripts\benchmark-startup.py "$app\local-dictation-backend.exe" --starter --memory --runs 3
& $python scripts\benchmark-wake.py
& $python scripts\benchmark-recognition.py --starter --runs 6
```

For the read-speech tests add `--librispeech <validation.parquet> --wav-folder <folder>` to the last command. The folder should contain the WAV files and a `data.json` array with a relative `file`, reference `text` and optional `sha256` for each clip. For Whisper, replace `--starter` with `--model <local-snapshot>` and select a device. Compare timings only for matched inputs and hardware. Keep transcripts, logs, downloaded weights and private data out of Git.
