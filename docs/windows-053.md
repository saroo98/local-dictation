# Windows 0.5.3 local verification

14 December 2026 · Windows x64 · Local NVIDIA edition with the fixed WebView2 runtime

This build changes the desktop shell. The speech runtime and bundled models
are unchanged. The [Impeccable review](impeccable-ui-audit.md) covers the
11 supplied screenshots. It separates the placement fix from the remaining
design recommendations. Personal paths, microphone names, history, screenshots
and user audio are excluded.

## Geometry and interaction checks

| Check | Result |
| --- | --- |
| Four edges and corners | The geometry tests retained all four corners at 44, 55, 66, 77 and 88 physical pixels. |
| Taskbar and popover | A 1920 × 1080 screen with a 1032 px work area accepted a 44 px bubble at (1876, 1036). Quick History stayed inside the work area with a 16 px inset. |
| Multiple displays | Covered a negative monitor origin, the shared boundary, an unplugged display, a valid (0, 0) and the hidden Tk sentinel. |
| Native hit region | On a hidden Windows test window the center and lower interior were inside the region and the corner was outside. Bringing it forward preserved both topmost and normal window styles. |
| Settings and input | Tested default-on, switching both ways, persistence after remount, the startup command, rollback after a failed native call, drag suppression and cancellation. |
| Rendered mock | A 44 × 44 button occupied the whole webview. A synthesized Chromium touch drag left recording off. Cancellation followed by a tap started simulated recording. |

The tests did not drive the live desktop. Windows Explorer interacting with
the bubble during a physical drag, taskbar auto-hide and movement between
monitors with different scaling remain unverified on hardware. Other
topmost windows can temporarily cover the bubble.

## Regression and installation checks

- Python passed 373 tests. The frontend passed 195 tests in 24 files, type
  checking, lint and the production build. Rust passed formatting and 37
  tests. A child-process fixture is invoked by its parent test and is
  excluded from direct test discovery.
- The extracted installer passed seven prerecorded speech and silence
  controls, two longer speech checks and four short-phrase recovery cases
  with the bundled Starter English runtime. Tests used isolated data.
- Installer SHA-256 is
  `e40f13b75ff3f7f191e17ddbd1047a37545d269804d3515e6f8e1db78cb8e19c`.
  All 1,427 expected application payload files matched the build and then
  the installed files. The other six extraction entries are installer files.
- The idle 0.5.2 installation upgraded to 0.5.3. The desktop and its managed
  backend restarted. Starter English reported ready on CPU. Settings and
  history file hashes matched the pre-upgrade values.
