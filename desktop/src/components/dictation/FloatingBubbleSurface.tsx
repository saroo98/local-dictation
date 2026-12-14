import { AlertTriangle, Clipboard, Ellipsis, MessageSquareWarning, AudioLines, Pause, Square } from 'lucide-react'
import { useEffect, useRef, useState, type MouseEvent, type PointerEvent } from 'react'

import { useBridge } from '@/bridge/bridgeContext'
import { useRuntimeState } from '@/bridge/useRuntimeState'
import { toast } from 'sonner'
import type { AppState } from '@/bridge/types'
import { cn } from '@/lib/cn'
import {
  isTauriWindowRuntime,
  observeWindowVisibility,
  showMainWindow,
  moveBubbleWindow,
  toggleQuickPopoverWindow,
  watchCurrentWindowMoved,
  type TauriWindowPosition,
} from '@/tauri/windowControls'

const iconClasses: Record<AppState['status'], string> = {
  idle: 'bg-[#6250C8] text-white',
  recording: 'bg-destructive text-destructive-foreground',
  transcribing: 'bg-amber-500 text-amber-950',
  'paste-ready': 'bg-sky-700 text-white',
  error: 'bg-destructive text-destructive-foreground',
}

function StateIcon({ status }: { status: AppState['status'] }) {
  if (status === 'recording') return <Square className="h-5 w-5 fill-current" strokeWidth={1.8} />
  if (status === 'transcribing') return <Ellipsis className="h-5 w-5" strokeWidth={2} />
  if (status === 'paste-ready') return <Clipboard className="h-[18px] w-[18px]" strokeWidth={1.9} />
  if (status === 'error') return <AlertTriangle className="h-[18px] w-[18px]" strokeWidth={1.9} />
  return <img src="/branding/icon-white.svg" alt="" className="h-7 w-7" draggable={false} />
}

function bubbleTitle(state: AppState | null) {
  if (state?.paused) return 'Dictation paused. Right-click and choose Resume.'
  if (state?.connection_error || state?.error) return state.connection_error || state.error
  if (!state || state.loading) return 'Loading recording resources'
  if (state.transcribing) return 'Transcribing'
  if (state.recording) return 'Stop recording'
  if (state.waiting_for_target_click) return 'Click in a text field to paste. For game chat, try Shift+click and release Shift.'
  if (state.speech_unrecognized) return 'Speech detected, no transcript. Nothing was copied. Click to try again.'
  if (state.no_speech) return 'No speech detected. Click to try again.'
  return 'Start recording. Right-click to toggle Quick History.'
}

export function FloatingBubbleSurface() {
  const bridge = useBridge()
  const { state } = useRuntimeState()
  const [pending, setPending] = useState(false)
  const actionPending = useRef(false)
  const pointerStart = useRef<{ x: number; y: number; id: number } | null>(null)
  const dragFrame = useRef<number | null>(null)
  const dragStarted = useRef(false)
  const setPositionReady = useRef<((ready: boolean) => void) | null>(null)
  const canSavePosition = !!state && state.connected !== false && !state.loading && !state.settings_error
  const status = state?.connected === false || state?.loading ? 'transcribing' : state?.status ?? 'idle'
  const ResultIcon = state?.speech_unrecognized ? MessageSquareWarning : state?.no_speech ? AudioLines : null
  const [expired, setExpired] = useState(false)
  const showResult = status === 'idle' && !!ResultIcon
  if (!showResult && expired) setExpired(false)
  useEffect(() => {
    if (!showResult) return
    const timer = window.setTimeout(() => setExpired(true), 3500)
    return () => window.clearTimeout(timer)
  }, [showResult])
  const recordingDisabled = pending || !state || Boolean(state.loading || state.transcribing) || state.recording_ready === false || state.connected === false

  useEffect(() => {
    let cancelled = false
    let ready = false
    let visible = false
    let unlisten: (() => void) | undefined
    let latestPosition: TauriWindowPosition | null = null
    let writing = false
    let saveTimer: number | undefined
    let retryDelay = 1000

    function schedule(delay = 350) {
      if (saveTimer !== undefined) window.clearTimeout(saveTimer)
      if (!ready || !visible || !latestPosition || writing) return
      saveTimer = window.setTimeout(() => { saveTimer = undefined; void savePosition() }, delay)
    }

    function retry() {
      schedule(retryDelay)
      retryDelay = Math.min(retryDelay * 2, 15000)
    }

    async function savePosition() {
      if (cancelled || writing || !latestPosition) return
      const position = latestPosition
      writing = true
      try {
        await bridge.saveSettings({ bubble_position: position })
        if (latestPosition === position) latestPosition = null
      } catch {
        // Retain the latest move until a busy or disconnected backend recovers.
      } finally {
        writing = false
        if (!cancelled && latestPosition) {
          if (latestPosition === position) retry()
          else schedule()
        }
      }
    }

    // Keep the latest move while blocked. A readiness or visibility change resumes it.
    setPositionReady.current = (next) => { ready = next; schedule() }
    const stopVisibility = observeWindowVisibility((next) => { visible = next; schedule() })
    void watchCurrentWindowMoved((position: TauriWindowPosition) => {
      if (cancelled) return
      latestPosition = position
      retryDelay = 1000
      schedule()
    }).then((nextUnlisten) => {
      if (cancelled) {
        nextUnlisten()
      } else {
        unlisten = nextUnlisten
      }
    }).catch(() => undefined)

    return () => {
      cancelled = true
      setPositionReady.current = null
      stopVisibility()
      if (saveTimer !== undefined) window.clearTimeout(saveTimer)
      unlisten?.()
    }
  }, [bridge])

  useEffect(() => { setPositionReady.current?.(canSavePosition) }, [bridge, canSavePosition])

  async function changeRecording() {
    if (actionPending.current) return
    if (state?.paused) {
      await toggleQuickPopoverWindow().catch(() => showMainWindow('recording'))
      return
    }
    if (recordingDisabled) {
      if (state?.connected === false || (state?.recording_ready === false && !state.loading && !state.transcribing)) {
        await showMainWindow('help').catch(() => undefined)
      }
      return
    }
    actionPending.current = true
    setPending(true)
    try {
      if (state?.recording) await bridge.stopRecording()
      else await bridge.startRecording()
    } catch {
      // A shortcut can already have made this change since the last poll.
      const current = await bridge.getState().catch(() => null)
      if (current && (current.recording !== state?.recording || current.loading || current.transcribing)) return
      await showMainWindow('recording').catch(() => toast.error('Could not open Recording'))
    } finally { actionPending.current = false; setPending(false) }
  }

  async function togglePopover(event: MouseEvent) {
    event.preventDefault()
    try {
      await toggleQuickPopoverWindow()
    } catch {
      await showMainWindow('history').catch(() => toast.error('Could not open history'))
    }
  }

  useEffect(() => () => {
    if (dragFrame.current !== null) window.cancelAnimationFrame(dragFrame.current)
  }, [])

  function beginDrag(event: PointerEvent<HTMLButtonElement>) {
    if (event.button !== 0 || event.isPrimary === false) return
    event.currentTarget.setPointerCapture(event.pointerId)
    pointerStart.current = { x: event.clientX, y: event.clientY, id: event.pointerId }
    dragStarted.current = false
  }

  function move(grip: { x: number; y: number }, raise: boolean) {
    void moveBubbleWindow({ x: grip.x, y: grip.y }, raise).catch(() => {
      if (pointerStart.current === grip) pointerStart.current = null
      toast.error('Could not move the bubble')
    })
  }

  function maybeDrag(event: PointerEvent<HTMLButtonElement>) {
    const grip = pointerStart.current
    if (!grip || grip.id !== event.pointerId || event.buttons !== 1) return
    if (!dragStarted.current) {
      if (Math.hypot(event.clientX - grip.x, event.clientY - grip.y) < 5) return
      dragStarted.current = true
      move(grip, true)
    } else if (dragFrame.current === null) {
      // One native cursor read per frame, including when crossing a DPI boundary.
      dragFrame.current = window.requestAnimationFrame(() => {
        dragFrame.current = null
        if (pointerStart.current === grip) move(grip, false)
      })
    }
  }

  function endDrag(event: PointerEvent<HTMLButtonElement>) {
    const grip = pointerStart.current
    if (!grip || grip.id !== event.pointerId) return
    if (dragFrame.current !== null) {
      window.cancelAnimationFrame(dragFrame.current)
      dragFrame.current = null
    }
    if (dragStarted.current && event.type === 'pointerup') move(grip, false)
    pointerStart.current = null
  }

  function handleClick(event: MouseEvent<HTMLButtonElement>) {
    if (dragStarted.current) {
      event.preventDefault()
      dragStarted.current = false
      return
    }
    void changeRecording()
  }

  return (
    <main className="grid h-screen w-screen place-items-center bg-transparent" onContextMenu={(event) => void togglePopover(event)}>
      <button
        type="button"
        aria-label={state?.paused ? 'Dictation paused. Open Quick History' : 'Toggle recording'}
        aria-pressed={Boolean(state?.recording)}
        aria-disabled={!state?.paused && recordingDisabled}
        aria-busy={pending || Boolean(state?.loading || state?.transcribing)}
        title={bubbleTitle(state)}
        onPointerDown={beginDrag}
        onPointerMove={maybeDrag}
        onPointerUp={endDrag}
        onPointerCancel={endDrag}
        onLostPointerCapture={endDrag}
        onClick={handleClick}
        className={cn(
          'group grid size-full cursor-pointer touch-none place-items-center border-0 outline-none select-none hover:brightness-110 active:brightness-95 motion-safe:transition-[filter] motion-safe:duration-150',
          // Windows clips the solid fill. A second curved edge or a shrinking
          // button would expose the webview backing along the native outline.
          !isTauriWindowRuntime() && 'rounded-full',
          state?.paused ? 'bg-slate-600 text-white' : iconClasses[status],
        )}
      >
        <span className="grid size-full place-items-center rounded-full group-focus-visible:inset-ring-2 group-focus-visible:inset-ring-ring motion-safe:transition-transform motion-safe:duration-150 motion-safe:group-active:scale-95">
          {state?.paused ? <Pause className="size-4 fill-current" /> : showResult && !expired && ResultIcon ? <ResultIcon className="h-5 w-5" /> : <StateIcon status={status} />}
        </span>
      </button>
    </main>
  )
}
