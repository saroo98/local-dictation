# Local Dictation 0.5.5 on Windows

[Download](https://github.com/saroo98/local-dictation/releases/tag/v0.5.5) · [Desktop layout](impeccable-ui-054.md) · [Microphone levels](windows-051.md)

Starter English took **25.12 ms** at the median to recognise one-second English clips, down from **50.95 ms**. The decoder now computes a constant projection once and reuses it across tokens. The model, precision and thread count stayed the same.

## What changed for short messages

| Median duration in milliseconds | [0.5.4](https://github.com/saroo98/local-dictation/tree/d881e2b) | [0.5.5](https://github.com/saroo98/local-dictation/tree/967a07e) | Time saved |
| --- | ---: | ---: | ---: |
| One-second speech recognition | 50.95 | 25.12 | 50.7% |
| Fast, clear speech | 55.80 | 26.38 | 52.7% |
| Fast, quiet speech | 55.92 | 28.81 | 48.5% |
| Stop to saved text, button | 81.06 | 48.31 | 40.4% |
| Stop to saved text, shortcut | 74.85 | 43.14 | 42.4% |
| Stop to saved text, both paths | 76.95 | 44.93 | 41.6% |

### Recognition and accuracy

The test used Windows x64, an Intel Core i9-14900K, four CPU threads, the bundled Moonshine Tiny weights and ONNX Runtime 1.24.4. Each build ran one warmup pass and five timed passes over 24 Microsoft Zira phrases in three audio conditions. The runs used a fixed shuffle and alternated build order. Timing covered the transcription call, including audio checks, logging and retries.

- **360 paired timings.** All were faster in 0.5.5. The 95th percentile fell from 93.21 to 41.81 ms. Dividing the old median by the new one gives a 2.03× speedup.
- **72 one-second clips.** Both versions produced identical transcripts. 65 matched the reference words exactly. Among rapid phrases, 12 of 12 clear, 12 of 12 quiet and 8 of 12 noisy clips matched.
- **283 speech clips across the wider regression suite.** Exact matches rose from 260 to 264. A short retry with 80 ms of digital silence recovered four phrases, preserving every previously nonempty result. All 16 silence and noise controls remained blank.
- **73 full LibriSpeech recordings.** Both builds produced the same text and ran 1,674 token steps each. Median decode time dropped from 207.51 to 109.52 ms.

The synthetic clips repeat one voice across conditions. Their exact-match counts measure regression on those phrases. Accuracy varies with the speaker, microphone and background noise.

### Recording and saving

Each build ran 288 simulated sessions using the local button command and shortcut callback, real CPU inference and a temporary on-disk history. When the final packet arrived 5 ms late, 0.5.5 retained all 16,000 samples in 144 of 144 trials. The previous version retained the full sample count in 0 of 144. The table measures processing after Stop, separate from the second spent speaking.

These tests simulated microphone packets, clipboard access and window focus. Physical microphone startup, key travel and paste into another application were outside the timer. Installer compression ran in the background during part of the testing.

### Resource use

In a separate four-thread test, incremental private memory after loading rose from 86.2 to 140.45 MiB as the decoder prepared the projection up front. After 24 clear clips, memory fell from 220.8 to 144.95 MiB compared with 0.5.4. Average CPU time per clip dropped from 111.98 to 71.29 ms. These are averages of two fresh processes per build.

## Windows checks

- 382 Python tests, 202 frontend tests and 38 Rust tests passed. Type checking, lint, formatting and release compilation passed.
- The bubble region test checked 22,990 pixel positions across five sizes from 44 to 88 pixels. Headless Chromium renders showed a smooth edge at all five sizes. A visual check on a physical Windows desktop remains open.
- The NVIDIA edition was upgraded in place with settings and history preserved. The [release](https://github.com/saroo98/local-dictation/releases/tag/v0.5.5) includes SHA-256 checksums for both installers. Clean-machine installation and physical AMD GPU testing remain open.

This public summary omits machine-specific paths, profiles, raw recordings, local logs and personal data.
