# Windows performance and reliability · 0.2.0

Checked 13 December 2026 against [0.1.2 source at 7097019](https://github.com/saroo98/local-dictation/commit/70970191b8ab7e1427b2205716b0b96fe27d36a9).
The [measurement file](audit-evidence/windows-performance.json) includes individual
trials, clip hashes and installed artifact hashes. Local paths, account and
process identifiers, profiles, clipboard contents, recordings and transcripts
are excluded.

## What changed for dictation

The default Balanced model stays the same. A new process no longer extracts
1,159 Python runtime entries totalling 256,427,890 bytes on every launch. The
shell starts its backend while WebView2 initializes. The backend answers health
requests while the inference library loads, then exercises the encoder and a
single decoder step. Recording stays disabled until the model and input are
ready. A fast health reply alone does not let someone start recording.

| Measured interval | 0.1.2 | 0.2.0 | Less time |
| --- | ---: | ---: | ---: |
| Native launch to backend health, CUDA | 7,092 ms | 594 ms | 91.6% |
| Native launch to recording ready, CUDA | 8,820 ms | 2,222 ms | 74.8% |
| Backend alone to recording ready, CUDA | 4,513 ms | 1,871 ms | 58.5% |
| Backend alone to recording ready, CPU | 8,324 ms | 2,392 ms | 71.3% |
| CPU model construction and warm-up | 6,635 ms | 2,089 ms | 68.5% |
| CUDA model construction and warm-up, alternating runs | 1,669 ms | 1,523 ms | 8.8% |
| Simulated shortcut callback through first buffer | 20.62 ms | 0.049 ms | 99.8% |

Launch rows use medians of five new processes with a cached model. Both native
comparisons use the same signed WebView2 runtime. The first launch took 10.59 s
on the baseline and 7.90 s on the installed build. File verification ran
alongside the first installed launch. The staged build gave
2.46 s median and 10.46 s on its first launch. These are separate runs on one
machine without flushing the OS file cache. The endpoint is the first
recording-ready reply. Screen paint, OS key delivery and microphone hardware
latency need separate measurement.

The CPU warm-up alone fell from 4,727 ms to 53 ms. Model construction still
reads weights, and the new lazy import occurs inside the construction timing.
The shortcut test used 100 simulated 160-frame callbacks. Its 95th percentile
fell from 31.12 ms to 0.087 ms. The API worker sleeps on a queue and no longer
waits for the hidden Tk window to poll it. Visible views wait for changes to
the state revision. Hidden views suspend their subscriptions.

## Recognition and accuracy

An Intel Core i9-14900K and a GeForce RTX 4060 Ti ran the same local
[large-v3-turbo snapshot](https://huggingface.co/mobiuslabsgmbh/faster-whisper-large-v3-turbo/tree/0a363e9161cbc7ed1431c9597a8ceaf0c4f78fcf)
with English (US), beam size one, CPU int8/float32 or GPU float16. The Python
runtime was 3.12.16 with faster-whisper 1.2.1. CTranslate2 changed from 4.8.0
to 4.9.3.

| Clip duration | CPU before → after | CUDA before → after |
| --- | ---: | ---: |
| 1.84 s | 3,725 → 2,930 ms | 214 → 211 ms |
| 4.11 s | 3,715 → 3,019 ms | 235 → 230 ms |
| 10.685 s | 3,919 → 3,254 ms | 295 → 293 ms |

Microsoft Zira produced identical PCM hashes across versions. All three
synthetic clips had zero normalized word errors in every run. Each row uses
five repeat calls after an initial call per clip. CPU results use one process
per version. GPU results use the median of three process medians per version,
in old/new/new/old/old/new order. An earlier unpaired GPU run went the other
way, from 183/207/260 ms to 214/232/297 ms. The small GPU differences are
within the observed variation. No material GPU recognition speedup is established.

A separate check ran the 73 recordings in the
[LibriSpeech dummy clean validation split](https://huggingface.co/datasets/hf-internal-testing/librispeech_asr_dummy/tree/5be91486e11a2d616f4ec5db8d3fd248585ac07a/clean).
Both versions made **52 word errors across 1,169 reference words (4.45%)**.
The initial transcript comparison matched all 73 strings. A repeat with the
benchmark script measured 245.7 ms and 244.2 ms medians. A final check after
adding runtime memory recovery returned 243.5 ms and the same error count.
The scoring sums per-recording word edit distance after case folding and
removing punctuation. This is a small English regression sample. Other
languages, noisy speech, long sessions and live microphones remain unmeasured.

### Resource limits

A separate trial pinned the process to logical CPUs 30 and 31 and simulated
a reported CPU count of two. This tested the worker limit on a fast host.
Model construction and warm-up fell from 23.27 s to 4.45 s (80.9% less time).
Repeat decode times fell from 23.56/22.13/22.64 s to 16.50/16.85/17.62 s.
There was one repeat per clip and no physical low-RAM device. The unchanged
large model remains slow in this configuration.

Across three separate launches per device, the median backend working set
at readiness changed from 1,019 to 988 MiB on CPU and 717 to 724 MiB on CUDA.
Peak working sets were about 1,946 → 1,914 MiB and 1,781 → 1,779 MiB.
These numbers exclude the UI, GPU memory and the old extraction parent.
Memory and disk usage did not improve across the board.

### Experiments that did not ship as defaults

- Shortening encoder input to the speech plus padding with 2, 8 and 15 second
  minima produced 1,730, 1,018 and 116 word errors respectively. The 2 second
  variant took only 78 ms at the median and still failed the accuracy check.
  Real recordings keep the full input window.
- The tested Windows wheels rejected Flash Attention 2. GPU int8/float16
  changed individual transcripts and cost more to load. It is reserved for an
  Auto startup retry after memory exhaustion. If GPU memory runs out during
  full inference, Auto retries the entire recording on CPU. Explicit CUDA
  leaves the error visible.
- The tested shortcuts and hardware do not establish an absolute speed limit.
  An 80% reduction in every interval was not achieved.

## Reliability checks

- **Desktop and tray.** A short native drag moved the bubble 43 by 31 pixels,
  persisted the new position and did not start recording. Right-click opened
  Quick History. Hide to tray hid all three windows. A second launch reopened
  the existing main window and Show bubble restored the microphone. The
  latest transcript and copy controls fit the default 1100 × 720 client area.
  On the installed build, the bubble opened Quick History and the History
  action opened the correct page. The normal profile reached idle with
  Balanced on CUDA and an enabled Start button.
- **Clipboard.** The popup copied a Unicode sample to the Windows clipboard.
  A simulated input stream drove real CUDA recognition. Clicking a dedicated
  writable Windows field pasted the recognized phrase exactly once. The
  previous clipboard text was restored. Session, revision, focus and clipboard
  changes are covered by regression tests.
- **Lifecycle.** The managed backend exited when the test shell terminated.
  An independently launched backend survived the same test. Stale input
  streams can be reopened without reloading a healthy model.
- **Automated checks.** 231 Python, 115 frontend and 24 Rust tests passed.
  One Rust child-process fixture is invoked by its parent test. Type checking,
  lint, frontend production build, Rust formatting and Windows packaging passed.
- **Dependency checks.** npm advisories went from 16 to zero, pip-audit from
  82 reports across five packages to zero and cargo-audit from five
  vulnerabilities to zero. The final Rust lockfile still has ten maintenance
  warnings and one unsoundness warning. Five unmaintained unic crates are in
  the Windows dependency tree. The glib warning is outside the Windows tree.
  Scans cover known advisories at the time of testing.
- **Outstanding acceptance.** Physical Ctrl+Alt+D, live microphone quality,
  automatic paste across third-party editors, the Windows notification-area
  context menu, mixed-DPI displays, real GPU memory exhaustion and clean-machine
  upgrades need further testing. The shortcut listener ignores injected keys.
  Its dispatch path was exercised with simulated events.

## Installed package

The registered Evergreen runtime could not start the app on this machine.
The per-user x64 build uses a private, Microsoft-signed WebView2
159.0.4402.55 runtime. This adds about 985 MB on disk. It must be refreshed
by rebuilding, as described in [Microsoft's distribution guidance](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/distribution).
Default builds still use Evergreen. The local installer and app executables
are unsigned. The installer registered version 0.2.0. All 1,435 payload files
matched their staged SHA-256 hashes. The installer was 1.87 GB and the
installed app used 3.29 GB before adding any models. All five installed
launches reached CUDA recording readiness and cleaned up their owned backend.

## Reproducing the tests

Use separate builds of each revision with their respective dependencies and
the same cached model. Close Local Dictation first. The startup test opens
the input stream without starting a recording. The shell option terminates
each test shell to check ownership cleanup. The recognition and wake tests
use isolated profiles and synthetic inputs. Install optional psutil 7.2.2 and
pyarrow in a separate benchmark environment for memory, CPU affinity and
Parquet checks. No test downloads a speech model.

```powershell
# Run from the repository root. Set paths to the matching build and local test data.
$python = ".\.venv\Scripts\python.exe"
& $python scripts/benchmark-startup.py $desktopExe --shell --runs 5
& $python scripts/benchmark-startup.py $backendExe --device cpu --runs 5
& $python scripts/benchmark-startup.py $backendExe --device cuda --runs 3 --memory
& $python scripts/benchmark-wake.py --backend backend
& $python scripts/benchmark-recognition.py --model $modelDirectory --device cpu --runs 6
& $python scripts/benchmark-recognition.py --model $modelDirectory --device cuda --runs 6
& $python scripts/benchmark-recognition.py --model $modelDirectory --device cuda --runs 2 --librispeech $validationParquet
# Choose two logical CPUs available to this process.
& $python scripts/benchmark-recognition.py --model $modelDirectory --device cpu --cpu-pair 30 31 --runs 2
```

Use the same benchmark scripts for both revisions. Set `--backend` to the
matching Python source tree and verify the device, compute type and audio
hashes before comparing results.
