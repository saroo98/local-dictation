# Windows 0.5.2 local verification

Tested against 0.5.1 on 14 December 2026. All test input came from public
datasets or Windows speech synthesis. The original live audio was unavailable.
This report excludes device identifiers, private paths, logs and user content.

## Why a short phrase could produce no text

On four failed recordings, capture delivered frames and Silero detected
one speech interval. Moonshine returned empty text on both the recording
and the first retry. The app labeled every empty result as silence.

The first retry kept up to 400 ms of context on each side of the detected
speech. On a brief word the surrounding silence could be longer than the
word itself. In a controlled reproduction, the decoder selected its end
token before producing a word. Changing gain alone failed to recover the
phrase. Tighter boundaries recovered it at the original gain.

The new logic preserves a nonempty first pass or 400 ms retry. If both
are empty, it tries 150 ms and then 80 ms of context using the same
detected intervals. It skips identical input lengths and stops at the
first transcript. If no text is recovered after speech was detected, the
recording card and bubble report that outcome. The prior transcript is
preserved and there is no new clipboard write or history item.

## Short speech comparison

The CPU test used the bundled quantized graphs and the Windows ONNX Runtime
1.24.4 package. It centered 15 synthetic phrases and 36 natural speech
extracts at four recording lengths and levels. Each ran clean and with
10 dB white noise. Source datasets and attribution are listed in the
[English evaluation notes](windows-performance-030.md).

| Source | Trials | Empty in 0.5.1 | Empty in 0.5.2 |
| --- | ---: | ---: | ---: |
| Windows SAPI | 120 | 13 | 0 |
| FLEURS English | 136 | 32 | 1 |
| LibriSpeech | 152 | 28 | 0 |
| **Total** | **408** | **73** | **1** |

The 150 ms retry recovered 68 cases. The 80 ms retry recovered four more.
All 335 previously nonempty results were unchanged. All 204 clean cases
returned text. One noisy FLEURS clip still returned no text. All 16
noise-only controls stayed blank. These counts measure whether the model
returned text. A nonempty result can still contain word errors.

The separate [17.21-second stress set](windows-051.md) had no empty
transcripts in 519 speech cases, with 472 exact word matches. All 518
previously nonempty results stayed identical, and all 17 noise and silence
controls stayed blank.

## Reproduction with the Windows executable

Synthesize “One two three.” with Microsoft Zira at rate 0 and volume 100.
Use 16 kHz signed mono PCM16. Keep 500 samples on either side of the
portion above absolute amplitude 0.002. Center the phrase in each window
below and scale the full window to the indicated RMS before rounding back
to PCM16. Use the offline `--transcribe-wav` command with Starter English,
English (US) and CPU in a fresh local profile.

| Frames | RMS | 0.5.1 | 0.5.2 |
| ---: | ---: | --- | --- |
| 27,680 | 0.003181 | Empty | One, two, three. |
| 29,280 | 0.004356 | Empty | One, two, three. |
| 46,240 | 0.004720 | Empty | One, two, three. |
| 42,240 | 0.004400 | Empty | One, two, three. |

An independent test fed the same clips in 160-frame blocks through the
recording callback and asynchronous processing worker three times each.
The model matched the expected words in 0 of 12 runs before the change
and 12 of 12 afterward. The test used simulated input, clipboard and
history. Hardware and a live speaker still require a separate check.

373 Python tests, 191 frontend tests and 35 Rust tests passed. The Rust
suite runs one additional child fixture indirectly. TypeScript, ESLint,
the production frontend build and Rust formatting checks passed.
