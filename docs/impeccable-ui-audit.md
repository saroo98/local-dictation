# Local Dictation · Impeccable UI audit

14 December 2026 · Windows · 11 supplied screenshots · Compact and ultrawide

## Implementation integrity verdict

**Pass for a coherent dictation interface. Significant usability work remains.** Start and Stop are easy to find. The UI is less clear about which input is live, which attempt produced the text, and what will be deleted. Those are the details a person needs to trust before copying dictated text.

**12/20 · Acceptable.** The score applies to the interface in the screenshots. This is a reviewer assessment using Impeccable’s five-part rubric. The detector supplied supporting observations. The bubble placement defect has a separate fix in 0.5.3. The remaining items below are audit recommendations.

| Dimension | Score | Deciding evidence |
| --- | ---: | --- |
| Accessibility | 2/4 | Labels, accessible status and keyboard controls are present. The selected meter, empty input boundaries and drag-only positioning need work. |
| Performance | 3/4 | Lazy main surface, visibility-aware readings and no obvious layout read/write loops. No native frame timing or assistive technology profiling in this review. |
| Theming | 3/4 | Light and dark use consistent semantic colors. Meter colors lose contrast on the focused option. |
| Responsive design | 2/4 | The main tasks fit horizontally at the minimum. Secondary actions fall below the fold. The largest layout separates navigation from the task. |
| Implementation integrity | 2/4 | A consistent shell and state model, with conflicts between the latest result, retained text, destructive scope and settings behavior. |
| **Total** | **12/20** | **Acceptable · Significant work needed** |

**17 open findings** across the supplied views. There are **0 P0 blocking, 5 P1 major, 10 P2 minor and 2 P3 polish** items. The most important changes are to protect history, distinguish previous text from the latest attempt and make input activity unmistakable. The fixed placement issue below is excluded from the open count.

## Bubble placement · images 1–3

The purple disk measures 44 px in all three captures. Its bounding box starts at x = 22 in image 2 and y = 21 in image 3. Image 1 shows roughly 22 px between the disk and taskbar. In 0.5.2, Windows supplied a work area excluding the taskbar. The app kept a 16 px inset around a 56 px window with a centered 44 px button. At 100% scaling this adds up to **16 + (56 − 44) / 2 = 22 px**. The safety margin served the popover well but restricted deliberate placement.

**Changed in 0.5.3.** The circle fills its 44 px logical window. The full monitor rectangle constrains the circle during movement and restore, including the origin and negative monitor coordinates. A circular Windows region leaves transparent corners available to the underlying app. A new default-on checkbox under **Settings → Interface & Output → Floating bubble** takes effect immediately. The setting is local to this Windows profile. The default starting position and Quick History still use the work area.

The bubble floats over the taskbar. It does not reserve a slot inside Explorer. With Always on top off, other windows can cover it. With it on, Windows can still bring its own menus or other topmost surfaces forward. See [Windows monitor bounds](https://learn.microsoft.com/en-us/windows/win32/api/winuser/ns-winuser-monitorinfo) and [window stacking](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-setwindowpos).

Implementation in [window geometry](../desktop/src-tauri/src/lib.rs#L1746), [hit testing](../desktop/src-tauri/src/windows_native.rs#L444) and [pointer handling](../desktop/src/components/dictation/FloatingBubbleSurface.tsx#L159).

## What the screenshots show

| Image | What works | What gets in the way |
| --- | --- | --- |
| 1–3 · bubble | The 44 px target and white glyph are easy to distinguish. | The old inset prevented precise placement. A crossed microphone can read as a muted device. |
| 4 · compact Recording, dark | Start is the strongest action. Model and language are visible. | Idle, a failed attempt and old text compete. The device identifier is truncated. The bottom utility buttons are cut at the fold. |
| 5 · compact History | Search is easy to reach. Timestamps align with their text. | Only about two complete entries fit. Clear looks like a harmless sibling of Export. |
| 6 · compact Models | Size, availability and sort order are visible. | Nearly the entire first screen goes to one installed model. Active status must be inferred from a disabled action and its explanation. |
| 7 · microphone list | The check mark and meters make comparison possible. | The selected row has the weakest useful meter contrast. Long, similar names become hard to distinguish after selection. |
| 8 · compact Recording, light | The red square, Stop label and state badge agree. | The old text still appears current. The disabled input selector makes it difficult to tell whether the signal is live. A still image cannot establish that the meter stopped. |
| 9 · ultrawide Recording | The 112 px record button is unambiguous. | The title starts 40 px left of the form. Blank transcript height dominates a one-line result. |
| 10 · ultrawide History | All five entries fit. | The copy targets are far from short phrases. The search and global actions appear to have the same scope. |
| 11 · ultrawide Settings | The two-column grouping is sensible and Save is visible. | Theme controls occur twice, section titles resemble labels, the default folder is blank and the shortcut uses internal syntax. |

## Type and layout decisions

**Keep Geist and the circular primary action.** The main reading size is serviceable for controls. The hierarchy needs more separation, and the words a user must proofread deserve more emphasis. The proposed sizes below are design targets in logical pixels at 100% text scale. They are not minimum accessibility requirements.

| Role | Current compact / wide | Suggested compact / wide | Reason |
| --- | --- | --- | --- |
| Page title | 16 / 20 | 18 / 22 | Establish the page before showing secondary controls. |
| Section title | 14–16 / 14–16 | 16 / 16–18 | Make each form group scannable without relying only on weight. |
| Transcript | 14 / 14, line height 24 | 16 / 17–18, line height 24–28 | Make punctuation and recognition errors easier to spot. |
| Controls and labels | 14 / 14 for most controls | 14 / 14–15 | Keep the compact form efficient. Use 13 only for secondary text. |
| Navigation and hints | 12 / 12–14 | 13 / 13–14 | Test the longest label with 125%, 150% and 200% scaling. |
| Record action | 72 / 112 diameter | Preserve both | Already the easiest control to find. |

**At 480 × 420**, give the first screen to the selected microphone, Start or Stop, the last result and its copy action. Move theme selection to Settings or one appearance menu. Put bubble and tray actions in a fully visible window menu. A scrollable list is fine. A partly visible row of buttons looks unfinished.

**At 3440 px wide**, navigation ends near x = 232 while the header, History and Settings start near x = 1285. Recording starts at x = 1325. The main problem is the **1,053 px journey** from sidebar to content. A fixed reading width is useful. Keep it and center the navigation and workspace together above about 1600 px. Start with a 200–232 px rail, a 24–40 px gap and a 1000–1120 px work area. Align Recording to the same left edge as the other pages. Cap long transcript lines near 65–75 characters. Avoid filling the spare height with empty panels.

## Major findings

Locations below use paths relative to `desktop/src` unless stated otherwise. The numbers identify the source used for this audit.

| ID | Evidence and impact | Action and acceptance check |
| --- | --- | --- |
| **P1.1** · Integrity · images 5, 10 | `pages/HistoryPage.tsx:23–38,67`, `bridge/pythonBridge.ts:244`, `backend/bubble_dictate.py:1560`. Search filters the display only. Clear writes an empty history immediately, removes the latest result and cancels pending paste. There is no ordinary undo. | **$impeccable harden**. Rename to **Clear all history**, separate it from export and confirm the full count with Cancel as default. With one match out of five, cancel must preserve all five and the pending paste. See [error prevention for stored data](https://www.w3.org/WAI/WCAG22/Understanding/error-prevention-legal-financial-data.html). |
| **P1.2** · Integrity · images 4, 8, 9 | `components/shell/StatusPill.tsx:30`, `components/dictation/RecordingStatusCard.tsx:7–19`, `pages/RecordingPage.tsx:146`. The badge reports the current state, while the card reports the last attempt and the copy button can use older text. A user can paste the wrong sentence. | **$impeccable clarify**. Keep the old text. Label it **Previous transcript** with a time and **Copy previous** during capture or after an unsuccessful attempt. Keep the failure next to the record button. A successful attempt must restore the normal label. |
| **P1.3** · Theming · image 7 | `components/MicrophoneSelect.tsx:78–92`, `components/ui/select.tsx:123`. Sampled active green `#00D492` against focused blue `#4F9EEE` gives **1.45:1**. Against the inactive segments `#6FAFEF` it is **1.20:1**. This makes the chosen input particularly hard to verify. | **$impeccable colorize**. Give the meter a stable high-contrast track in every option state. Keep the check mark. Use distinct markers for unavailable and quiet. Test active versus track at ≥3:1 in each preset and focus state. See [non-text contrast](https://www.w3.org/WAI/WCAG22/Understanding/non-text-contrast.html). |
| **P1.4** · Accessibility · images 4, 11 | `globals.css:48–76`, `components/ui/input.tsx:11`, `pages/SettingsPage.tsx:316`. The empty destination field depends on a border of `#CFD4DE` on white, **1.49:1**. The dark microphone outline is **1.69:1** against its background. Extra cues identify the microphone, while the empty field has almost none. | **$impeccable colorize**. Strengthen the input boundary token separately from card dividers. Aim for ≥3:1 where the outline identifies the control. Keep a distinct focus ring. The disabled Delete button is excluded from this finding. |
| **P1.5** · Accessibility · images 1–3 | `components/dictation/FloatingBubbleSurface.tsx:159–222`, `desktop/src-tauri/tauri.conf.json:25–40`. Placement still requires a drag. The non-activating bubble protects editor focus but cannot itself be tabbed to. Show bubble restores a position without offering a different one. | **$impeccable harden**. Add a keyboard-accessible **Move bubble** action in the main window. Offer click-to-place on a display preview and a reset to the safe corner. Verify a user can reposition it without holding a pointer down. See [dragging movements](https://www.w3.org/WAI/WCAG22/Understanding/dragging-movements.html). |

## Minor findings

| ID | Evidence and impact | Action and acceptance check |
| --- | --- | --- |
| **P2.1** · Responsive · images 4–8, 11 | `components/shell/TopBar.tsx:16–26`, `components/settings/SettingsSection.tsx:7`. A 16 px compact title and 14 px group title compete with 14 px controls. Settings in the small mock triggered Impeccable’s flat hierarchy advisory. | **$impeccable typeset**. Apply the proposed type scale. On a quick glance the page name, current action and recognized words should stand out before device metadata. |
| **P2.2** · Responsive · images 4, 7, 8 | `components/MicrophoneSelect.tsx:78–94,173–190`. The generic device prefix consumes the space that would identify similarly named inputs. A tooltip requires hovering. | **$impeccable clarify**. Lead with the distinguishing name in the closed picker. Preserve the full system name in the menu and the accessible value. Test two inputs with identical prefixes. |
| **P2.3** · Responsive · images 4, 8 | `pages/RecordingPage.tsx:146–162`. The bubble and tray actions are partially visible at the fold. The disclosure below them previews controls the desktop already has. | **$impeccable adapt**. Place the utilities in one visible menu at short heights. Move the preview to Help. At 480 × 420 keep Start, Stop and the current result reachable without scrolling past setup guidance. |
| **P2.4** · Integrity · image 6 | `components/models/ModelCard.tsx:34–45,68,91–117`. Installed and in use look alike. The active model spends scarce space explaining why Delete is unavailable. | **$impeccable distill**. Show **In use** for the active model, compact size and compatibility on one line when possible, and expose setup instructions on demand. Let users reach the model choice directly. Aim to reveal two model names at minimum height. |
| **P2.5** · Responsive · images 9–11 | `components/shell/AppShell.tsx:14–23`, `components/shell/Sidebar.tsx:12`, `pages/RecordingPage.tsx:80`. The sidebar sits over a thousand pixels from its content. Two content widths shift the Recording page. | **$impeccable layout**. Center the whole shell at ultrawide sizes and align the title, microphone and transcript. Validate 1100, 1920 and 3440 px. Preserve normal window space for long text. |
| **P2.6** · Responsive · images 9, 10 | `components/dictation/TranscriptPreview.tsx:13–28`, `components/history/HistoryRow.tsx:8–21`. One line can occupy a 202 px card. History leaves a long horizontal distance between the text and Copy. | **$impeccable layout**. Let short results fit their text. Keep the copy action in the same reading group. Allow long output to expand vertically in a readable column and test a 500-word transcript. |
| **P2.7** · Integrity · images 4–11 | `components/shell/TopBar.tsx:25–49`, `pages/SettingsPage.tsx:275–346`. Appearance controls repeat on every page. They save immediately alongside draft settings that require Save changes. The new bubble preference also applies immediately. | **$impeccable distill**. Keep one home for appearance, label the instant group **Applies immediately**, and enable Save only when a draft or recovery action exists. Distinguish pending changes before navigation. |
| **P2.8** · Integrity · image 11 | `components/settings/HotkeyInput.tsx:7–32`, `pages/SettingsPage.tsx:316–339`, `backend/bubble_dictate.py:4635`. Internal shortcut syntax leaks into the field. A blank path gives no indication that exports default to Documents. | **$impeccable clarify**. Render a familiar chord such as **Alt + A** while preserving the stored format. Show **Documents (default)** when the path is empty and tell the user how to reset a custom path. |
| **P2.9** · Accessibility · images 5, 10 | `components/history/HistoryRow.tsx:9–17`, `lib/time.ts:6`, `components/history/EmptyHistory.tsx:1`. Identical copy names and minute-only timestamps make adjacent entries hard to distinguish. Empty history and no search results use the same message. | **$impeccable clarify**. Include the day for older results. Give each copy action an accessible time and position. For no matches, offer **Reset search** without affecting stored history. |
| **P2.10** · Responsive · scaling stress test | `components/shell/TopBar.tsx:25–47`, `components/shell/Sidebar.tsx:12`. The header group cannot shrink. The test harness measured 9 px horizontal overflow at an effective width of 320 px, and 89 px at 240 px. These are simulated narrow layouts below the normal minimum. | **$impeccable adapt**. Collapse the appearance pair first. At 320 CSS px check for zero horizontal overflow, a visible status and a reachable Save action. Retest WebView2 text scaling before drawing native conclusions. See [reflow guidance](https://www.w3.org/WAI/WCAG22/Understanding/reflow.html). |

## Polish

| ID | Evidence and impact | Action and acceptance check |
| --- | --- | --- |
| **P3.1** · Integrity · images 1–3, 9–11 | `components/dictation/FloatingBubbleSurface.tsx:32–58`. The crossed microphone identifies a past no-speech result. It can also suggest the hardware is muted. | **$impeccable clarify**. Give brief outcome feedback, then restore the ready icon. Preserve the precise result in the main window. Reserve a persistent muted symbol for actual mute. |
| **P3.2** · Responsive · images 9–11 | `components/shell/Sidebar.tsx:43`. The small instruction in the bottom-left is physically separated from the command it explains. The last word sits alone. | **$impeccable polish**. Put a short right-click hint near Show bubble and keep tray instructions in Help. Recheck wrapping in both modes. |

## What to preserve

- The most important action pairs shape, color and text. The white label over the sampled blue Start button measures **5.91:1**. The white bubble glyph on its base purple measures **6.00:1**. These samples clear the [4.5:1 normal text benchmark](https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html).
- The compact rail keeps text with its icons, exposes the active page and leaves room for the main action. The 72 px record button, 44 px bubble, 36 px regular buttons and 32 px select rows suit a desktop pointer. The checkbox has a 36 px tall clickable label around its 16 px glyph. [The minimum pointer target criterion](https://www.w3.org/WAI/WCAG22/Understanding/target-size-minimum.html) accounts for the interactive area and spacing.
- Keep per-input readings, a check mark independent of color, named controls and honest failure messages. Meter values avoid continuous live announcements. History and transcript content use automatic text direction. Long text, mixed Arabic or Persian and English, and full screen-reader flows still warrant native testing.
- Keep the lazy main application and the visibility checks. `App.tsx:8–33` defers the main routes for utility windows. `components/MicrophoneSelect.tsx:12–75,126–131` serializes meter reads, waits 100 ms between completed reads, skips identical levels and stops probing hidden inputs. During a drag the bubble uses one scheduled update per animation frame plus the initial and final movement. The release build reports 95.65 kB gzip for the shared JavaScript, 45.07 kB for the main application chunk and 9.38 kB for CSS. These figures measure asset size only.

## Verification and limits

- The review used every supplied screenshot and compared its layout to the React source. The compact client area is 480 × 420. Wide captures were 3440 × 1396, 3440 × 1400 and 3389 × 1393 including the frame or crop. Color checks sampled flat pixels, excluding anti-aliased lettering. Personal screenshots, device names, history, logs and local paths are excluded from this report.
- A separate headless Chromium test used the compiled frontend with simulated data. Recording, History, Models and Settings had no horizontal overflow at 480 × 420, 1100 × 720 or 3440 × 1370. The same layouts fit at 640 and 900 px wide in a short window. Browser preview copy differs from the installed app, so the supplied native captures determine fold positions.
- Impeccable source and changed-file scans returned **zero findings**. Rendered checks on the four views at both extremes and Settings at 1100 px found a flat type scale on compact Settings and isolated final words. The largest adjacent heading step in compact Settings was 1.17×. The detector classified some small helper copy as body text. Ordinary fields are 14 px. Its mock-only words do not count as native defects. The detached sidebar tip also wraps awkwardly in the native captures.
- The automated axe checks returned zero violations in 12 baseline page and viewport combinations. That result covers the tested states only. It does not establish WCAG compliance or address destructive intent, historical context or all meter pixels. With reduced motion enabled, the interface preserved its end states. Space toggled the new checkbox. A synthetic touch drag kept recording off. After touch cancellation the next tap worked.
- Native checks covered a hidden Windows window, normal and topmost ordering, exclusion of transparent corners, geometry at 100%, 125%, 150%, 175% and 200%, monitor removal and popover placement. No live user-window interaction, physical touch test, screen reader session, real taskbar drag, auto-hide taskbar test or mixed-DPI hardware drag was performed. The old and new placements are distinguished by code and tests.

## Recommended sequence

1. **P1 · $impeccable harden** — Protect history deletion and offer a non-drag placement method.
2. **P1 · $impeccable clarify** — Tie the transcript and copy action to the correct attempt.
3. **P1 · $impeccable colorize** — Fix selected meter and input boundary contrast in both themes.
4. **P2 · $impeccable adapt** — Resolve the compact fold, device naming and scaled header.
5. **P2 · $impeccable layout** and **$impeccable typeset** — Group the ultrawide workspace and establish a clear reading hierarchy.
6. **P2 · $impeccable distill** — Simplify model comparisons and settings behavior.
7. **P3 · $impeccable polish** — Check state icons, wrapping, focus and consistency at both extremes.

These changes can be applied individually, together or in any preferred order. Re-run **$impeccable audit** after changes to compare the results.
