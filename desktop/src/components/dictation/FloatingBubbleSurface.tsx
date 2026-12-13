import { AlertTriangle, Check, Clipboard, Ellipsis, MicOff, Square } from 'lucide-react'
import { useEffect, useRef, useState, type MouseEvent, type PointerEvent } from 'react'

import { useBridge } from '@/bridge/bridgeContext'
import { useRuntimeState } from '@/bridge/useRuntimeState'
import { toast } from 'sonner'
import type { AppState } from '@/bridge/types'
import { cn } from '@/lib/cn'
import {
  observeWindowVisibility,
  showMainWindow,
  showQuickPopoverWindow,
  startBubbleDrag,
  watchCurrentWindowMoved,
  type TauriWindowPosition,
} from '@/tauri/windowControls'

const iconClasses: Record<AppState['status'], string> = {
  idle: 'bg-[#6250C8] text-white',
  recording: 'bg-destructive text-destructive-foreground',
  transcribing: 'bg-amber-500 text-amber-950',
  'paste-ready': 'bg-sky-600 text-white',
  error: 'bg-destructive text-destructive-foreground',
}

function StateIcon({ status }: { status: AppState['status'] }) {
  if (status === 'recording') return <Square className="h-5 w-5 fill-current" strokeWidth={1.8} />
  if (status === 'transcribing') return <Ellipsis className="h-5 w-5" strokeWidth={2} />
  if (status === 'paste-ready') return <Clipboard className="h-[18px] w-[18px]" strokeWidth={1.9} />
  if (status === 'error') return <AlertTriangle className="h-[18px] w-[18px]" strokeWidth={1.9} />
  if (status === 'idle') return <img src="/branding/icon-white.svg" alt="" className="h-7 w-7" draggable={false} />
  return <Check className="h-5 w-5" strokeWidth={1.8} />
}

export function FloatingBubbleSurface() {
  const bridge = useBridge()
  const { state } = useRuntimeState()
  const [pending, setPending] = useState(false)
  const actionPending = useRef(false)
  const pointerStart = useRef<{ x: number; y: number } | null>(null)
  const dragStarted = useRef(false)
  const setPositionReady = useRef<((ready: boolean) => void) | null>(null)
  const canSavePosition = !!state && state.connected !== false && !state.loading && !state.settings_error
  const status = state?.connected === false ? 'error' : state?.loading ? 'transcribing' : state?.status ?? 'idle'
  const noSpeech = state?.no_speech && status === 'idle'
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
      await showMainWindow('help').catch(() => toast.error('Could not open recovery controls'))
    } finally { actionPending.current = false; setPending(false) }
  }

  async function showPopover(event: MouseEvent) {
    event.preventDefault()
    try {
      await showQuickPopoverWindow()
    } catch {
      await showMainWindow('history').catch(() => toast.error('Could not open history'))
    }
  }

  function beginDrag(event: PointerEvent<HTMLButtonElement>) {
    if (event.button !== 0) return
    event.currentTarget.setPointerCapture(event.pointerId)
    pointerStart.current = { x: event.clientX, y: event.clientY }
    // Native dragging can consume pointer-up and click. Each new press starts fresh.
    dragStarted.current = false
  }

  async function maybeDrag(event: PointerEvent<HTMLButtonElement>) {
    if (!pointerStart.current || dragStarted.current || event.buttons !== 1) return
    const grip = pointerStart.current
    const deltaX = event.clientX - grip.x
    const deltaY = event.clientY - grip.y
    if (Math.hypot(deltaX, deltaY) < 5) return

    dragStarted.current = true
    pointerStart.current = null
    if (event.currentTarget.hasPointerCapture(event.pointerId)) event.currentTarget.releasePointerCapture(event.pointerId)
    try {
      await startBubbleDrag(grip)
    } catch {
      toast.error('Could not move the bubble')
    }
  }

  function endDrag() {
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
    <main className="grid h-screen w-screen place-items-center bg-transparent p-1">
      <button
        type="button"
        aria-label="Toggle recording"
        aria-pressed={Boolean(state?.recording)}
        aria-disabled={recordingDisabled}
        aria-busy={pending || Boolean(state?.loading || state?.transcribing)}
        title={state?.connection_error || state?.error || (state?.loading ? 'Loading recording resources' : state?.transcribing ? 'Transcribing' : state?.recording ? 'Stop recording' : noSpeech ? 'No speech detected. Click to try again.' : 'Start recording. Right-click for history.')}
        onPointerDown={beginDrag}
        onPointerMove={(event) => void maybeDrag(event)}
        onPointerUp={endDrag}
        onPointerCancel={endDrag}
        onClick={handleClick}
        onContextMenu={(event) => void showPopover(event)}
        className={cn(
          'grid h-11 w-11 place-items-center rounded-full border border-white/20 shadow-2xl shadow-slate-950/25 outline-none transition hover:scale-[1.03] focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background',
          iconClasses[status],
        )}
      >
        {noSpeech ? <MicOff className="h-5 w-5" /> : <StateIcon status={status} />}
      </button>
    </main>
  )
}
