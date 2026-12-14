# Local Dictation · UI review

Windows 0.5.4 · 14 December 2026 · Follow-up to the [illustrated audit](impeccable-ui-audit.md)

## Score and verdict

**18/20 · Excellent**, up from **12/20** on the same five dimensions. This is a reviewer assessment using the Impeccable rubric for the supplied surfaces. The automated detector provided supporting evidence. The score covers the interface, separate from recognition accuracy or inference speed.

| Dimension | Score | Evidence |
| --- | --- | --- |
| Accessibility | 3/4 | A keyboard alternative to dragging, clearer copy targets, stronger contrast and safe initial focus. The open input menu still merits a screen reader check. |
| Performance | 3/4 | Lazy main window, visibility-aware meter sampling and bounded drag updates remain. No low-memory frame-time profile. |
| Theming | 4/4 | Stable meter and field tokens across light and dark modes in Neutral, Blue and Green. Selected and unselected inputs remain distinguishable. |
| Responsive design | 4/4 | Recording fits at minimum size with a short result. The workspace stays together at 3440 px. Narrow stress checks and a 500-word result reflow without horizontal scrolling. |
| Implementation integrity | 4/4 | History scope, previous text, active model, preference timing and bubble commands have explicit labels and tested behavior. |
| **Total** | **18/20** | **All 17 recommendations applied. Two points reserved for stronger native evidence.** |

**Pass.** The five major, ten minor and two polish items from the original review have changes and checks below. No confirmed items from that list remain open at P0, P1, P2 or P3. One additional diagnostic on the open input menu remains under review. The main action retains its circular shape and text label. The interface now separates a failed attempt from text you can still copy.

## Recording and input

**P1.2 · Prior results.** [Recording](../desktop/src/pages/RecordingPage.tsx) shows **Previous transcript**, the time of success and **Copy previous** while recording, transcribing or reporting a failed attempt with older text available. A successful result restores **Latest transcript**. No-speech feedback stays beside Start. The header reports readiness for the next attempt.

**P1.3 and P2.2 · Microphones.** The closed [picker](../desktop/src/components/MicrophoneSelect.tsx) drops the generic Microphone wrapper. Open the list for full system names, including long names that wrap. Each meter keeps the full accessible name. A dash means the reading is unavailable. Quiet inputs show empty segments, and active inputs light up. A separate check mark identifies the selection.

| Contrast pair | Before | After |
| --- | --- | --- |
| Normal signal against inactive segments on the selected row | 1.20∶1 | 5.91∶1 |
| Normal signal against its background | 1.45∶1 | 9.53∶1 |
| Weakest of the three active colors against inactive segments | — | 4.15∶1 |
| Empty destination border against a white card | 1.49∶1 | 4.31∶1 |

**P1.4 · Boundaries.** [Field and meter colors](../desktop/src/globals.css) use distinct tokens. The dark input border measures about 4.5∶1 against its card. Ratios use relative luminance of the flat colors at rest. The focus ring is separate. The signal track stays dark even over a highlighted option.

**P2.1, P2.3 and P2.6 · Reading order.** Page titles increase from 16 to 18 px in compact mode and from 20 to 22 px on larger windows. Settings groups use 16 px headings. The transcript uses 16/24 px compact and 18/28 px wide, with a 70ch maximum line width. The panel fits short text and grows vertically for long dictation. The 72 and 112 px primary actions remain. Window commands stay in the header. Help holds the preview.

## History and safety

**P1.1 · Clear all history.** The [confirmation](../desktop/src/pages/HistoryPage.tsx) states the full scope, including hidden results and pending paste. Cancel receives focus. A filtered test showed one match, the dialog counted four saved transcripts and Escape preserved all four. If the history revision changes, the confirmation becomes invalid. The [backend](../backend/bubble_dictate.py) also checks the revision under the history lock before writing.

**P2.9 and P2.6 · Find and copy.** Older entries show a date. Copy buttons have individual accessible labels with time and position. A failed search offers **Reset search**. An empty history explains where the next result will go. Rows share a narrower reading column so short text and Copy stay close.

## Window and bubble

**P1.5 · Placement without dragging.** Open **Window**, click the preview or focus it and use the arrow keys. Shift moves ten percentage points at a time. **Move bubble** applies the choice on the main window’s monitor. **Reset** returns the bubble to the safe corner. The [native placement code](../desktop/src-tauri/src/lib.rs) includes monitor offsets and reserves space for the scaled circle. Ordinary placement uses the full display, including the taskbar. Reset respects the work area.

**P3.1 and P3.2 · Feedback.** A failed attempt gives brief feedback on the bubble before its normal icon returns. Recording retains the result. The right-click hint appears beside the commands in **Window**. Tray instructions live in Help.

## Models and settings

**P2.4 · Model selection.** **In use** distinguishes the current model from other installed models. The active model has no Delete button. Setup details expand on demand. The compact view shows the first two names. **Choose model** goes to the model field in Settings.

**P2.7 and P2.8 · Saving.** Appearance and **Always on top** have one home under **Settings → Interface** and apply immediately. Save is disabled until a draft or recovery requires action. Leaving with a draft offers **Stay** first, including navigation from the tray. The shortcut uses familiar key names. **Documents (default)** explains the empty export destination, and clearing a custom path restores that default.

## Compact and ultrawide

**P2.5 · Alignment.** At 3440 px the old sidebar ended near x = 232 and content began at x = 1285 or 1325. The [centered shell](../desktop/src/components/shell/AppShell.tsx) now places the end of the rail at x = 1260 and anchors all four page titles at x = 1285. The gap from the rail edge falls from 1053 to 25 px, including the divider. Recording aligns with History and Settings.

**P2.10 · Reflow.** Recording, History, Models and Settings passed checks at 480 × 420, 1100 × 720 and 3440 × 1370. None showed horizontal overflow at 240, 320, 640 or 900 CSS px either. The two narrowest widths simulate scaling below the native minimum. Lists and forms retain vertical scrolling. A 500-word transcript wrapped at 480, 1100, 1920 and 3440 px.

## Verification and limits

- The compiled frontend ran in isolated, headless Chromium with simulated data and reduced motion. The illustrated copy uses synthetic screenshots. Original captures, private transcript text, machine paths and raw logs are excluded. No live user window was driven.
- Impeccable returned zero findings on changed source and on 12 rendered page and size combinations. The tagged axe checks reported zero violations in those baseline states and in the three new dialogs.
- **Open menu advisory.** In all six theme combinations axe reported `aria-hidden-focus` for background controls hidden by the Radix listbox. Tab, Shift+Tab, arrows and an attempted programmatic jump to navigation kept focus inside the list. Escape returned focus to the microphone selector. The warning remains visible in this review pending an assistive technology check. These tests cannot certify WCAG compliance.
- Keyboard tests covered dismissal, retained drafts, a confirmed discard, placement increments and the bubble preference. Simulated touch dragging left recording off and a tap worked after cancellation. Native tests covered placement on a scaled, offset display. Physical touch, actual taskbar stacking and cross-monitor dragging were outside this run.
- 200 frontend, 374 Python and 38 Rust tests passed. One Rust subprocess fixture is skipped as a standalone test and invoked by its parent. Type checking, lint, Rust formatting and release compilation passed.
- The built shared JavaScript, main application and CSS measured 95.83, 47.37 and 9.56 kB gzip respectively. Together they grew by 2.66 kB from the prior build. This is an asset-size comparison. No startup, memory or recognition speed improvement is inferred.

## Recommended actions

1. Verify the open microphone menu, movement preview and confirmations with Narrator and NVDA under Windows text scaling, especially focus restoration after Escape.
2. Profile UI responsiveness during live capture on a low-memory PC. Record frame times and memory with the menu both open and closed.
3. Repeat **$impeccable audit** after any follow-up fixes. Use **$impeccable polish** for any remaining focus or wrapping issues the native checks reveal.
