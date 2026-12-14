import { invoke, isTauri } from '@tauri-apps/api/core'
import { getCurrentWindow } from '@tauri-apps/api/window'

export type TauriWindowPosition = [number, number]

export function isTauriWindowRuntime() {
  return isTauri()
}

const topmostKey = 'local-dictation-bubble-always-on-top'

export function bubbleAlwaysOnTop() {
  try { return localStorage.getItem(topmostKey) !== 'false' }
  catch { return true }
}

export async function setBubbleAlwaysOnTop(enabled: boolean) {
  const previous = bubbleAlwaysOnTop()
  localStorage.setItem(topmostKey, String(enabled))
  if (!isTauriWindowRuntime()) return
  try {
    await invoke('bubble_set_always_on_top', { enabled })
  } catch (error) {
    localStorage.setItem(topmostKey, String(previous))
    throw error
  }
}

export async function showBubbleWindow(position?: [number, number] | null) {
  if (!isTauriWindowRuntime()) return
  await invoke('bubble_show', {
    x: position?.[0] ?? null,
    y: position?.[1] ?? null,
    alwaysOnTop: bubbleAlwaysOnTop(),
  })
}

export async function hideBubbleWindow() {
  if (!isTauriWindowRuntime()) return
  await invoke('bubble_hide')
}

export async function toggleQuickPopoverWindow() {
  if (!isTauriWindowRuntime()) return
  await invoke('quick_popover_toggle')
}

export async function hideQuickPopoverWindow() {
  if (!isTauriWindowRuntime()) return
  await invoke('quick_popover_hide')
}

export async function showMainWindow(route?: string) {
  if (!isTauriWindowRuntime()) return
  await invoke('main_window_show', { route: route ?? null })
}

export async function hideAppToTray() {
  if (!isTauriWindowRuntime()) return
  await invoke('app_hide_to_tray')
}

export async function quitTauriApp() {
  if (!isTauriWindowRuntime()) return
  await invoke('app_quit')
}

export async function placeBubbleWindow(position?: { x: number; y: number }) {
  if (!isTauriWindowRuntime()) return
  await invoke('bubble_place', position ?? { x: null, y: null })
}

export async function restoreBubbleWindow() {
  if (!isTauriWindowRuntime()) return
  await invoke('bubble_restore')
}

export async function moveBubbleWindow(grip: { x: number; y: number }, raise: boolean) {
  if (!isTauriWindowRuntime()) return
  await invoke('bubble_drag', { ...grip, raise })
}

export async function watchCurrentWindowMoved(onMoved: (position: TauriWindowPosition) => void) {
  if (!isTauriWindowRuntime()) return () => {}
  return getCurrentWindow().onMoved(({ payload }) => {
    onMoved([payload.x, payload.y])
  })
}

const visibilityListeners = new Set<(visible: boolean) => void>()
let currentVisibility: boolean | undefined
let stopWatching: (() => void) | undefined

function watchWindowVisibility() {
  let cancelled = false
  let unlisten: (() => void) | undefined

  function publish(visible: boolean) {
    if (cancelled || currentVisibility === visible) return
    currentVisibility = visible
    visibilityListeners.forEach((listener) => listener(visible))
  }

  function readDocument() { publish(!document.hidden) }

  async function start() {
    if (isTauriWindowRuntime()) {
      try {
        // Global listeners also receive hide/show events targeted at other windows.
        unlisten = await getCurrentWindow().listen<boolean>('local-dictation:window-visibility', ({ payload }) => {
          document.removeEventListener('visibilitychange', readDocument)
          publish(payload)
        })
        if (cancelled) { unlisten(); return }
        const initial = await invoke<boolean>('current_window_visible')
        if (cancelled || currentVisibility !== undefined) return
        if (typeof initial === 'boolean') { publish(initial); return }
      } catch { /* Use DOM visibility if the native event bus or query is unavailable. */ }
    }
    if (!cancelled && currentVisibility === undefined) {
      document.addEventListener('visibilitychange', readDocument)
      readDocument()
    }
  }

  void start()
  return () => {
    cancelled = true
    unlisten?.()
    document.removeEventListener('visibilitychange', readDocument)
  }
}

export function observeWindowVisibility(onVisible: (visible: boolean) => void) {
  visibilityListeners.add(onVisible)
  if (visibilityListeners.size === 1) stopWatching = watchWindowVisibility()
  else if (currentVisibility !== undefined) onVisible(currentVisibility)
  return () => {
    visibilityListeners.delete(onVisible)
    if (visibilityListeners.size === 0) {
      stopWatching?.()
      stopWatching = undefined
      currentVisibility = undefined
    }
  }
}
