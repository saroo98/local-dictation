# Windows 0.5.1 local verification

Tested on 14 December 2026 against Windows 0.5.0 (`f532b84`). All speech
here is synthetic. The original microphone audio was unavailable. This
report omits private paths, microphone identifiers, process IDs and user data.

## Starter English

With a short phrase after several seconds of silence, Moonshine Tiny could
choose its end token before producing a single word. Silero still found the
phrase. This happened above and below the quiet-input threshold. A detector
rejection and an empty decoder response previously looked identical.

The new path retries an empty result once if Silero can shorten the clip.
It joins all padded voice intervals and balances mixed levels for separated
phrases. A successful first pass returns unchanged. The diagnostic log
distinguishes input rejection from an empty decode and records whether the
retry worked, without including words or audio.

### Synthetic regression results

The CPU comparison used the bundled quantized graphs and Microsoft Zira
speech at 16 kHz. The clips were deliberately difficult, with 17.21-second
windows, long pauses and varying input levels. Exact word matches ignore
case and punctuation using the [benchmark scorer](../scripts/benchmark-recognition.py).
The counts below exclude 36 repeated placements.

| Speech cases | Count | Empty in 0.5.0 | Empty in 0.5.1 | Exact in 0.5.0 | Exact in 0.5.1 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Short phrases at 21 positions | 252 | 219 | 0 | 28 | 246 |
| Two phrases with different gaps and levels | 120 | 89 | 0 | 21 | 102 |
| Speech with white noise or hum | 120 | 94 | 1 | 26 | 105 |
| Other sentences and placements | 27 | 0 | 0 | 18 | 18 |
| **Total** | **519** | **402** | **1** | **93** | **471** |

All 117 previously nonempty transcripts stayed identical. One very faint
phrase mixed with equal-power white noise still returned empty. All 17
separate silence, white noise, hum, impulse and random-walk controls stayed
blank. These stress cases cannot estimate accuracy for a population of speakers.

### Windows executable check

The offline check synthesizes “Call me tomorrow.” with the Windows SAPI
voice used by the benchmark. Center the samples in 275,392 frames, fill
the remaining frames with zeros and scale the whole signal to RMS 0.002984.
Use 16 kHz, mono, signed 16-bit PCM. Run the packaged backend with
`--transcribe-wav` in an isolated profile using Starter English on CPU.
Use a fresh directory for each run because the command protects existing
text files.

The old executable returned no text for this case, for a louder version
and for a version with added white noise. The revised executable recovered
all three. The centered clip retained 28,160 frames in the retry. Immediate
and late speech also transcribed correctly. Silence and noise alone produced
no text file. The command bypasses microphone capture, paste and history.

## Microphone meters

The selected input reuses the recording callback. Opening the list starts
temporary probes for the other inputs. The app releases them on close, hide,
switch or timeout. The meter exchanges only numeric peaks with the desktop.
The picker also stops polling when scrolled out of view.

A loopback test ran 100 reads with a simulated default device, two distinct
signals and an unavailable device. It verified ordering, explicit closure,
timeout cleanup and an empty recording buffer. Component tests cover both
pickers, recording, accessibility, unsaved changes, visibility and disconnects.
Physical microphone response and live user speech still need confirmation.

## Automated checks

369 Python tests, 187 frontend tests and 35 Rust tests passed. The managed
process test invokes one additional Rust child fixture that is skipped when
run on its own. TypeScript, ESLint, the production frontend build and Rust
formatting checks passed.
