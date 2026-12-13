import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { BackendStatusProvider } from '@/bridge/BackendStatusProvider'
import { BridgeContext } from '@/bridge/bridgeContext'
import { createPythonBridge } from '@/bridge/pythonBridge'
import type { AppState, BackendStatus } from '@/bridge/types'
import { useBackendStatus } from '@/bridge/useBackendStatus'
import { FloatingBubbleSurface } from '@/components/dictation/FloatingBubbleSurface'
import { QuickHistoryPopoverSurface } from '@/components/dictation/QuickHistoryPopoverSurface'

type NativeEvent = { event: string; id: number; payload: boolean | string }
type Target = { kind: string; label?: string }
const callbacks = new Map<number, (event: NativeEvent) => void>()
const subscriptions = new Map<number, { event: string; target: Target; handler: number }>()
let nextId = 0
let state: AppState
let backendStatus: BackendStatus
let visible: boolean
let reads: string[]
let stateArgs: unknown
let currentWindow: { label: string }

// Exercise the real Tauri JS API. Only its native IPC boundary is controlled.
async function invoke(command: string, args: Record<string, unknown> = {}) {
  if (command === 'plugin:event|listen') {
    const id = ++nextId
    subscriptions.set(id, args as { event: string; target: Target; handler: number })
    return id
  }
  if (command === 'plugin:event|unlisten') {
    subscriptions.delete(args.eventId as number)
    return
  }
  if (command === 'current_window_visible') return visible
  if (command === 'backend_status') { reads.push(command); return backendStatus }
  if (command === 'main_window_show') { reads.push(command); return }
  if (command === 'bridge_call') {
    const request = JSON.parse(args.request as string) as { cmd: string; args: unknown }
    reads.push(request.cmd)
    if (request.cmd === 'get-state') {
      stateArgs = request.args
      return JSON.stringify({ ok: true, data: state })
    }
    if (request.cmd === 'get-history') return JSON.stringify({ ok: true, data: [] })
    if (request.cmd === 'start-recording') {
      if (state.recording) return JSON.stringify({ ok: false, error: 'Already recording.' })
      state = { ...state, recording: true, status: 'recording' }
      return JSON.stringify({ ok: true, data: { accepted: true, state } })
    }
    if (request.cmd === 'stop-recording') {
      if (!state.recording) return JSON.stringify({ ok: false, error: 'Not recording.' })
      state = { ...state, recording: false, status: 'transcribing', transcribing: true }
      return JSON.stringify({ ok: true, data: { accepted: true, state } })
    }
  }
  throw new Error(`Unexpected native command: ${command}`)
}

function visibility(label: string, visible: boolean) {
  // Tauri 2 delivers emit_to to matching labels AND catch-all Any listeners.
  subscriptions.forEach(({ event, target, handler }, id) => {
    if (event === 'local-dictation:window-visibility' && (target.kind === 'Any' || target.label === label)) {
      callbacks.get(handler)!({ event, id, payload: visible })
    }
  })
}

function stateChanged(source: string) {
  subscriptions.forEach(({ event, handler }, id) => {
    if (event === 'local-dictation:state-changed') callbacks.get(handler)!({ event, id, payload: source })
  })
}

function Availability() {
  return <span>{useBackendStatus().backendStatus?.status}</span>
}

describe('visibility isolation through the real Tauri event API', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    callbacks.clear()
    subscriptions.clear()
    visible = true
    reads = []
    stateArgs = undefined
    nextId = 0
    state = {
      recording: false, transcribing: false, waiting_for_target_click: false,
      status: 'idle', latestTranscript: '', activeModel: 'Balanced', activeLanguage: 'English (US)',
      recording_ready: true,
    }
    backendStatus = { status: 'ready', owned: true, message: 'Ready', log_path: '' }
    vi.stubGlobal('isTauri', true)
    currentWindow = { label: 'bubble' }
    vi.stubGlobal('__TAURI_INTERNALS__', {
      metadata: { currentWindow, currentWebview: currentWindow },
      invoke,
      transformCallback(callback: (event: NativeEvent) => void) {
        const id = ++nextId
        callbacks.set(id, callback)
        return id
      },
    })
    vi.stubGlobal('__TAURI_EVENT_PLUGIN_INTERNALS__', {
      unregisterListener: (_event: string, id: number) => subscriptions.delete(id),
    })
  })
  afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.useRealTimers() })

  it.each(['bubble', 'quick-popover', 'main'])('requests transcript data only on main when polling %s', async (label) => {
    currentWindow.label = label
    const off = createPythonBridge().onState(vi.fn())
    try {
      await vi.advanceTimersByTimeAsync(0)
      expect(stateArgs).toEqual(label === 'main' ? {} : { include_transcript: false })
    } finally { off() }
  })

  it('updates immediately on a foreign action, ignoring self and hidden-window events', async () => {
    const listener = vi.fn()
    const off = createPythonBridge().onState(listener)
    try {
      await vi.advanceTimersByTimeAsync(0)
      stateChanged('bubble')
      await vi.advanceTimersByTimeAsync(0)
      expect(reads).toHaveLength(1)
      state = { ...state, recording: true, status: 'recording' }
      stateChanged('main')
      await vi.advanceTimersByTimeAsync(0)
      expect(listener).toHaveBeenLastCalledWith(expect.objectContaining({ status: 'recording' }))
      visibility('bubble', false)
      stateChanged('main')
      await vi.advanceTimersByTimeAsync(1000)
      expect(reads).toHaveLength(2)
    } finally { off() }
    expect(subscriptions.size).toBe(0)
  })

  it.each([
    ['bubble', FloatingBubbleSurface],
    ['quick-popover', QuickHistoryPopoverSurface],
  ] as const)('skips all Python reads until a hidden %s is shown', async (label, Surface) => {
    currentWindow.label = label
    visible = false
    render(<BridgeContext.Provider value={createPythonBridge()}><Surface /></BridgeContext.Provider>)
    await act(async () => { await vi.advanceTimersByTimeAsync(3000) })
    expect(reads).toEqual([])
    await act(async () => { visibility(label, true); await vi.advanceTimersByTimeAsync(0) })
    expect(reads).toEqual(Surface === FloatingBubbleSurface ? ['get-state'] : ['get-state', 'get-history'])
  })

  it('does not read state or backend status for repeated unchanged visibility on resize', async () => {
    render(<BridgeContext.Provider value={createPythonBridge()}><BackendStatusProvider><Availability /><FloatingBubbleSurface /></BackendStatusProvider></BridgeContext.Provider>)
    await act(async () => { await vi.advanceTimersByTimeAsync(0) })
    for (let step = 0; step < 20; step += 1) {
      await act(async () => { visibility('bubble', true); await vi.advanceTimersByTimeAsync(10) })
    }
    expect(reads).toEqual(['backend_status', 'get-state'])
  })

  it('finishes startup while hidden, then pauses stable backend checks', async () => {
    visible = false
    backendStatus = { ...backendStatus, status: 'starting' }
    render(<BridgeContext.Provider value={createPythonBridge()}><BackendStatusProvider><Availability /></BackendStatusProvider></BridgeContext.Provider>)
    await act(async () => { await vi.advanceTimersByTimeAsync(0) })
    expect(screen.getByText('starting')).toBeInTheDocument()
    backendStatus = { ...backendStatus, status: 'ready' }
    await act(async () => { await vi.advanceTimersByTimeAsync(250) })
    expect(screen.getByText('ready')).toBeInTheDocument()
    await act(async () => { await vi.advanceTimersByTimeAsync(10000) })
    expect(reads).toEqual(['backend_status', 'backend_status'])
  })

  it('keeps the bubble current across repeated transcription and other-window hides', async () => {
    render(<BridgeContext.Provider value={createPythonBridge()}><FloatingBubbleSurface /></BridgeContext.Provider>)
    await act(async () => { await vi.advanceTimersByTimeAsync(0) })
    const button = screen.getByRole('button', { name: 'Toggle recording' })
    for (let cycle = 0; cycle < 4; cycle += 1) {
      state = { ...state, recording: true, status: 'recording' }
      await act(async () => { await vi.advanceTimersByTimeAsync(750) })
      expect(button).toHaveAttribute('title', 'Stop recording')
      state = { ...state, recording: false, transcribing: true, status: 'transcribing' }
      await act(async () => { await vi.advanceTimersByTimeAsync(750) })
      expect(button).toHaveAttribute('title', 'Transcribing')
      visibility(cycle % 2 ? 'main' : 'quick-popover', false)
      state = { ...state, transcribing: false, status: 'idle' }
      await act(async () => { await vi.advanceTimersByTimeAsync(750) })
      expect(button).toHaveAttribute('aria-busy', 'false')
      expect(button).toHaveAttribute('aria-disabled', 'false')
      await act(async () => { fireEvent.click(button); await vi.advanceTimersByTimeAsync(0) })
      expect(button).toHaveAttribute('title', 'Stop recording')
    }
  })

  it('does not undo a shortcut or steal focus when the click uses a stale bubble state', async () => {
    render(<BridgeContext.Provider value={createPythonBridge()}><FloatingBubbleSurface /></BridgeContext.Provider>)
    await act(async () => { await vi.advanceTimersByTimeAsync(0) })
    const button = screen.getByRole('button', { name: 'Toggle recording' })
    state = { ...state, recording: true, status: 'recording' }
    await act(async () => { fireEvent.click(button); await vi.advanceTimersByTimeAsync(0) })
    expect(button).toHaveAttribute('aria-pressed', 'true')
    state = { ...state, recording: false, status: 'idle' }
    await act(async () => { fireEvent.click(button); await vi.advanceTimersByTimeAsync(0) })
    expect(button).toHaveAttribute('aria-pressed', 'false')
    expect(reads).toEqual(['get-state', 'start-recording', 'get-state', 'stop-recording', 'get-state'])
  })

  it('keeps a hidden bubble paused when a different window is shown', async () => {
    const received: AppState[] = []
    const off = createPythonBridge().onState((next) => received.push(next))
    try {
      await vi.advanceTimersByTimeAsync(0)
      visibility('bubble', false)
      state = { ...state, recording: true, status: 'recording' }
      visibility('main', true)
      await vi.advanceTimersByTimeAsync(2000)
      expect(received.at(-1)?.status).toBe('idle')
      visibility('bubble', true)
      await vi.advanceTimersByTimeAsync(0)
      expect(received.at(-1)?.status).toBe('recording')
    } finally { off() }
  })

  it('continues backend availability checks after another window is hidden', async () => {
    render(<BridgeContext.Provider value={createPythonBridge()}><BackendStatusProvider><Availability /></BackendStatusProvider></BridgeContext.Provider>)
    await act(async () => { await vi.advanceTimersByTimeAsync(0) })
    expect(screen.getByText('ready')).toBeInTheDocument()
    visibility('quick-popover', false)
    backendStatus = { ...backendStatus, status: 'not_running' }
    await act(async () => { await vi.advanceTimersByTimeAsync(5000) })
    expect(screen.getByText('not_running')).toBeInTheDocument()
  })
})
