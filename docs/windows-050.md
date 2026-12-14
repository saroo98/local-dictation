# Windows 0.5.0 verification

Tested on Windows x64 with a Core i9-14900K, an RTX 4060 Ti and four Windows microphone endpoints. The two unsigned installers came from the same source and sidecar. The [release checksums](https://github.com/saroo98/local-dictation/releases/download/v0.5.0/SHA256SUMS.txt) identify the binaries.

This summary omits local paths, endpoint identifiers, process IDs, private profiles and raw logs. Test speech and editor contents were synthetic or public samples.

## Automated checks

| Check | Result |
| --- | --- |
| Python discovery | 352 passed |
| Frontend | 177 tests across 23 suites passed, TypeScript, ESLint and production build passed |
| Rust | 34 passed. One subprocess fixture is invoked by its parent test and skipped as a standalone test |
| Layout | 11 viewport sizes × 6 pages. No horizontal overflow. Settings Save was reachable at both scroll extremes. Synthetic Chromium preview from 480 × 420 to 1920 × 1080 |
| Microphones | Four real endpoints and Windows default tested via the JSON router. Switch took 17–71 ms and refresh 30–69 ms in the final hardware run. Simulated disconnect tests covered unavailable inputs |
| Deletion | Temporary caches covered multiple revisions, partial downloads, shared aliases, imported folders, symlinks and unexpected files. Separate tests covered missing ownership token, busy engine, active model, in-progress downloads and rescanning |

## Interactive checks

The test used an isolated Windows desktop build with separate app identity, port, profile, model cache and WebView2 storage. It used the actual microphone stream and substituted a fixed, locally synthesized English waveform at the recognition boundary. A disposable editor provided a visible character count. No personal dictation was used as test data.

- The 328 × 240 Quick History window opened on right-click, closed on another right-click and dismissed on an outside click. Empty and three-row views had no extra lower strip. The History shortcut closed the popup and opened the main page.
- Verified dark appearance, sticky Save and the unsaved message. The changed input persisted across Settings and Recording. Refresh retained the selected device. Start disabled input selection while recording.
- Tried an unsupported GPU selection. A first pass exposed a stale global error. After the fix the inline explanation remained in Settings and the prior model was ready for recording.
- Verified the red removal dialog and cancelled it. The active model action was disabled and the test partial download survived cancellation. Actual deletion tests used disposable directories, outside the user interface.
- The editor received a 68-character sentence once when focused before recording, once after clicking in the waiting state, and once on a click during a simulated two-second inference delay. Counts went from 17 to 85, 153, 221 and then 289 with another preselected-field test. Input automation activates its target window. The bubble test therefore exercised the waiting state, while preselected-field tests started and stopped the engine over the app's local bridge to preserve focus. An unselected destination left the text on the clipboard. Shortcut acceptance cannot prove a third-party editor accepted the text. The app avoids sending to an unverified or changed target.
- A search for one word reduced four History entries to two matches. Reviewed the Exports and Help/About pages and restarted the isolated speech engine.

- Verified tray hide, a second launch restoring the same app window, and Show bubble restoring exactly one bubble. Repeated the right-click toggle after restoration.
- The final Computer Use pass ran for 15 minutes 8 seconds with 521 window-list samples between interactions. One activation attempt failed and accessible text temporarily lagged a rendered Idle state. After reacquiring the resized window, the status and controls agreed and interaction resumed. No stall was reproduced in the engine. A subsequent manual Help/About check showed version 0.5.0 was up to date.

## Package and recognition checks

Extracted each installer and compared the app payload with its staging sources by SHA-256. The seven extra files in each archive were NSIS plugins, wizard art and the uninstaller.

| Installer | Bytes | Files compared | Mismatches |
| --- | ---: | ---: | ---: |
| CPU + AMD | 148,313,332 | 1,164 | 0 |
| NVIDIA | 1,177,225,165 | 1,427 | 0 |

The extracted engines recognized the same synthetic sentence at ordinary and quiet levels. The smaller build ran Starter English with an empty model cache. The larger build ran Starter English, Balanced CPU, Balanced CUDA and Turbo Q5 CUDA. All ten outputs matched the reference after normalization. Each refused to overwrite an existing output and wrote no recording history. These narrow checks do not estimate accuracy on arbitrary speech.

## Graphics coverage

The available GPU was NVIDIA. Physical AMD hardware remains unverified.

- With the adapter vendor check substituted in a test process, ONNX Runtime 1.24.4 profiling attributed 1,386 encoder events to DirectML and 204 to CPU across three synthetic English clips. The short and medium phrases matched. The longer one had a word substitution. The decoder runs on CPU.
- Ran the extracted Vulkan worker using its explicit test-only non-AMD option on the upstream [whisper.cpp speech sample](https://github.com/ggml-org/whisper.cpp/blob/5eaee0cc9024eb9e9a99469199920c8b7f5cb9ec/samples/jfk.wav). Both Ultra Fast English and Turbo Q5 returned speech in English and automatic language modes. Production selection rejected the NVIDIA adapter. The shipped worker SHA-256 is `18a8e1c565453bd96cfeace57a5c61ba4322029ea0c69b175f33abf7ebeabad7`.
