import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { BridgeContext } from '@/bridge/bridgeContext'
import { BackendStatusContext, type BackendStatusContextValue } from '@/bridge/BackendStatusContext'
import { createMockBridge } from '@/bridge/mockBridge'
import { createPythonBridge } from '@/bridge/pythonBridge'
import type { AppState, BackendStatus } from '@/bridge/types'
import { TauriBubbleController } from '@/components/dictation/TauriBubbleController'
import { FloatingBubbleSurface } from '@/components/dictation/FloatingBubbleSurface'
import { QuickHistoryPopoverSurface } from '@/components/dictation/QuickHistoryPopoverSurface'
import { ThemeProvider, useTheme } from '@/theme/theme-provider'

const invokeMock = vi.hoisted(() => vi.fn())
const emitMock = vi.hoisted(() => vi.fn(async () => undefined))
const movedMock = vi.hoisted(() => vi.fn())
const handlers = vi.hoisted(() => new Map<string, (event: { payload: unknown }) => void>())
vi.mock('@tauri-apps/api/core', () => ({ invoke: invokeMock, isTauri: () => true }))
vi.mock('@tauri-apps/api/event', () => ({
  emit: emitMock,
  listen: vi.fn(async (name: string, callback: (event: { payload: unknown }) => void) => {
    handlers.set(name, callback)
    return () => { handlers.delete(name) }
  }),
}))
vi.mock('@tauri-apps/api/window', () => ({
  getCurrentWindow: () => ({
    label: 'main',
    onMoved: movedMock,
    startDragging: vi.fn(async () => undefined),
    listen: vi.fn(async (name: string, callback: (event: { payload: unknown }) => void) => {
      handlers.set(name, callback)
      return () => { handlers.delete(name) }
    }),
  }),
}))

function context(status: BackendStatus): BackendStatusContextValue {
  return { backendStatus: status, refreshBackendStatus: async () => status, startBackend: async () => status, stopBackend: async () => status, restartBackend: async () => status }
}

function AppearanceProbe() {
  const { mode, preset, setPreset } = useTheme()
  return <><span>{mode}/{preset}</span><button onClick={() => setPreset('green')}>Green</button></>
}

describe('native frontend contracts with controlled native calls', () => {
  beforeEach(() => { invokeMock.mockReset(); emitMock.mockClear(); movedMock.mockReset(); movedMock.mockResolvedValue(() => {}); handlers.clear(); localStorage.clear() })
  afterEach(() => { vi.useRealTimers() })

  it('pauses and resumes capture through the live bridge without restarting the engine', async () => {
    invokeMock.mockResolvedValue(JSON.stringify({ ok: true, data: { accepted: true } }))
    const bridge = createPythonBridge()
    await bridge.setPaused(true)
    await bridge.setPaused(false)
    expect(invokeMock.mock.calls.map(([command, { request }]) => [command, JSON.parse(request).cmd])).toEqual([
      ['bridge_call', 'pause-dictation'], ['bridge_call', 'resume-dictation'],
    ])
  })

  it('starts no state poll in a hidden native window and refreshes on show', async () => {
    vi.useFakeTimers()
    const state = await createMockBridge().getState()
    invokeMock.mockImplementation(async (command: string) => command === 'current_window_visible' ? false : JSON.stringify({ ok: true, data: state }))
    const off = createPythonBridge().onState(vi.fn())
    try {
      await vi.advanceTimersByTimeAsync(2000)
      expect(invokeMock.mock.calls.filter(([command]) => command === 'bridge_call')).toHaveLength(0)
      handlers.get('local-dictation:window-visibility')!({ payload: true })
      await vi.advanceTimersByTimeAsync(0)
      expect(invokeMock.mock.calls.filter(([command]) => command === 'bridge_call')).toHaveLength(1)
      handlers.get('local-dictation:window-visibility')!({ payload: false })
      await vi.advanceTimersByTimeAsync(2000)
      expect(invokeMock.mock.calls.filter(([command]) => command === 'bridge_call')).toHaveLength(1)
    } finally { off() }
  })

  it('keeps a newer visibility event when the initial native query completes late', async () => {
    vi.useFakeTimers()
    let resolveVisible!: (visible: boolean) => void
    const state = await createMockBridge().getState()
    invokeMock.mockImplementation((command: string) => command === 'current_window_visible'
      ? new Promise<boolean>((resolve) => { resolveVisible = resolve })
      : Promise.resolve(JSON.stringify({ ok: true, data: state })))
    const off = createPythonBridge().onState(vi.fn())
    try {
      await vi.advanceTimersByTimeAsync(0)
      handlers.get('local-dictation:window-visibility')!({ payload: true })
      await vi.advanceTimersByTimeAsync(0)
      resolveVisible(false)
      await vi.advanceTimersByTimeAsync(751)
      expect(invokeMock.mock.calls.filter(([command]) => command === 'bridge_call')).toHaveLength(2)
    } finally { off() }
  })

  it('uses narrow picker, settings patch and resource retry command envelopes', async () => {
    const bridge = createPythonBridge()
    invokeMock.mockResolvedValueOnce('C:\\exports')
    await expect(bridge.pickExportFolder()).resolves.toBe('C:\\exports')
    expect(invokeMock).toHaveBeenLastCalledWith('pick_export_folder')
    invokeMock.mockResolvedValue(JSON.stringify({ ok: true, data: await createMockBridge().getSettings() }))
    await bridge.saveSettings({ language: 'Persian' })
    expect(JSON.parse(invokeMock.mock.calls.at(-1)![1].request)).toEqual({ cmd: 'set-settings', args: { settings: { language: 'Persian' } } })
    await bridge.saveSettings({}, { recover: true })
    expect(JSON.parse(invokeMock.mock.calls.at(-1)![1].request)).toEqual({ cmd: 'set-settings', args: { settings: {}, recover: true } })
    await bridge.retryResources()
    expect(JSON.parse(invokeMock.mock.calls.at(-1)![1].request)).toEqual({ cmd: 'retry-resources', args: {} })
  })

  it('notifies other webviews by label alone, skipping position-only saves', async () => {
    const bridge = createPythonBridge()
    invokeMock.mockResolvedValue(JSON.stringify({ ok: true, data: await createMockBridge().getSettings() }))
    await bridge.saveSettings({ bubble_position: [100, 200] })
    expect(emitMock).not.toHaveBeenCalled()
    await bridge.saveSettings({ language: 'Persian' })
    expect(emitMock).toHaveBeenCalledExactlyOnceWith('local-dictation:state-changed', 'main')
  })

  it('restores the bubble after backend readiness and retries failed settings reads', async () => {
    vi.useFakeTimers()
    const settings = { ...(await createMockBridge().getSettings()), bubble_position: [1500, 80] as [number, number] }
    const getSettings = vi.fn().mockRejectedValueOnce(new Error('Not ready yet')).mockResolvedValue(settings)
    const bridge = { ...createMockBridge(), getSettings }
    const starting: BackendStatus = { status: 'starting', owned: true, message: '', log_path: '' }
    const ui = (status: BackendStatus) => <BridgeContext.Provider value={bridge}><BackendStatusContext.Provider value={context(status)}><TauriBubbleController /></BackendStatusContext.Provider></BridgeContext.Provider>
    const { rerender } = render(ui(starting))
    expect(getSettings).not.toHaveBeenCalled()
    rerender(ui({ ...starting, status: 'ready' }))
    await act(async () => { await vi.advanceTimersByTimeAsync(0) })
    expect(invokeMock).not.toHaveBeenCalledWith('bubble_show', expect.anything())
    await act(async () => { await vi.advanceTimersByTimeAsync(1000) })
    expect(invokeMock).toHaveBeenCalledExactlyOnceWith('bubble_show', { x: 1500, y: 80, alwaysOnTop: true })
  })

  it('restores a saved normal stacking order at the exact origin', async () => {
    localStorage.setItem('local-dictation-bubble-always-on-top', 'false')
    const bridge = createMockBridge()
    const status: BackendStatus = { status: 'ready', owned: true, message: '', log_path: '' }
    await act(async () => {
      render(<BridgeContext.Provider value={bridge}><BackendStatusContext.Provider value={context(status)}><TauriBubbleController /></BackendStatusContext.Provider></BridgeContext.Provider>)
    })
    expect(invokeMock).toHaveBeenCalledWith('bubble_show', { x: 0, y: 0, alwaysOnTop: false })
  })

  it('debounces bubble moves into a position-only patch without reading settings', async () => {
    vi.useFakeTimers()
    let move!: (event: { payload: { x: number; y: number } }) => void
    movedMock.mockImplementation(async (callback) => { move = callback; return () => {} })
    const bridge = createMockBridge()
    const save = vi.spyOn(bridge, 'saveSettings')
    const read = vi.spyOn(bridge, 'getSettings')
    render(<BridgeContext.Provider value={bridge}><FloatingBubbleSurface /></BridgeContext.Provider>)
    await act(async () => { move({ payload: { x: 100, y: 200 } }); move({ payload: { x: 110, y: 220 } }); await vi.advanceTimersByTimeAsync(351) })
    expect(save).toHaveBeenCalledExactlyOnceWith({ bubble_position: [110, 220] })
    expect(read).not.toHaveBeenCalled()
  })

  it.each([{ loading: true }, { connected: false }, { settings_error: 'Unavailable' }])(
    'holds the newest move without retry timers until ready and visible (%o)', async (blocked) => {
      vi.useFakeTimers()
      const bridge = createMockBridge()
      const ready = await bridge.getState()
      let notify!: (state: AppState) => void
      vi.spyOn(bridge, 'onState').mockImplementation((listener) => {
        notify = listener
        listener({ ...ready, ...blocked })
        return () => {}
      })
      const save = vi.spyOn(bridge, 'saveSettings')
      render(<BridgeContext.Provider value={bridge}><FloatingBubbleSurface /></BridgeContext.Provider>)
      await act(async () => { await vi.advanceTimersByTimeAsync(0) })
      const move = movedMock.mock.calls[0][0]
      move({ payload: { x: 100, y: 200 } })
      move({ payload: { x: 105, y: 205 } })
      await act(async () => { await vi.advanceTimersByTimeAsync(10000) })
      expect(vi.getTimerCount()).toBe(0)
      const visibility = handlers.get('local-dictation:window-visibility')!
      visibility({ payload: false })
      await act(() => notify(ready))
      await act(async () => { await vi.advanceTimersByTimeAsync(10000) })
      expect(save).not.toHaveBeenCalled()
      expect(vi.getTimerCount()).toBe(0)
      visibility({ payload: true })
      await act(async () => { await vi.advanceTimersByTimeAsync(351) })
      expect(save).toHaveBeenCalledExactlyOnceWith({ bubble_position: [105, 205] })
    },
  )

  it('pauses a failed position save when hidden and retries on show', async () => {
    vi.useFakeTimers()
    const bridge = createMockBridge()
    const save = vi.spyOn(bridge, 'saveSettings').mockRejectedValueOnce(new Error('Busy'))
    render(<BridgeContext.Provider value={bridge}><FloatingBubbleSurface /></BridgeContext.Provider>)
    movedMock.mock.calls[0][0]({ payload: { x: 100, y: 200 } })
    await act(async () => { await vi.advanceTimersByTimeAsync(351) })
    const visibility = handlers.get('local-dictation:window-visibility')!
    visibility({ payload: false })
    await act(async () => { await vi.advanceTimersByTimeAsync(60000) })
    expect(save).toHaveBeenCalledOnce()
    expect(vi.getTimerCount()).toBe(0)
    visibility({ payload: true })
    await act(async () => { await vi.advanceTimersByTimeAsync(351) })
    expect(save).toHaveBeenCalledTimes(2)
    expect(save).toHaveBeenLastCalledWith({ bubble_position: [100, 200] })
  })

  it('repositions the popover during a drag without rereading history until the next show', async () => {
    const getHistory = vi.fn().mockResolvedValueOnce([{ text: 'Old entry', created_at: null }]).mockResolvedValue([{ text: 'New entry', created_at: null }])
    render(<BridgeContext.Provider value={{ ...createMockBridge(), getHistory }}><QuickHistoryPopoverSurface /></BridgeContext.Provider>)
    expect(await screen.findByText('Old entry')).toBeInTheDocument()
    await act(async () => {
      for (let x = 100; x <= 200; x++) {
        handlers.get('local-dictation:popover-placement')!({ payload: { tail_x: x, tail_on_top: true } })
      }
    })
    expect(getHistory).toHaveBeenCalledOnce()
    const panel = screen.getByRole('region', { name: 'Quick History' })
    expect(panel).toHaveClass('top-2.5')
    expect(panel.querySelector('svg[aria-hidden="true"].absolute')).toHaveStyle({ left: '199px' })
    await act(async () => {
      handlers.get('local-dictation:popover-placement')!({ payload: { tail_x: 200, tail_on_top: true, hide_tail: true } })
    })
    expect(panel).toHaveClass('inset-0')
    expect(panel.querySelector('svg[aria-hidden="true"].absolute')).toBeNull()
    expect(getHistory).toHaveBeenCalledOnce()
    await act(async () => { handlers.get('local-dictation:window-visibility')!({ payload: false }) })
    expect(screen.queryByText('Old entry')).not.toBeInTheDocument()
    await act(async () => { handlers.get('local-dictation:window-visibility')!({ payload: true }) })
    expect(await screen.findByText('New entry')).toBeInTheDocument()
    expect(getHistory).toHaveBeenCalledTimes(2)
  })

  it('removes cleared transcripts while a new revision loads and if that read fails', async () => {
    const bridge = createMockBridge()
    let fail!: (error: Error) => void
    vi.spyOn(bridge, 'getHistory').mockResolvedValueOnce([{ text: 'Cleared entry', created_at: null }])
      .mockImplementationOnce(() => new Promise((_, reject) => { fail = reject }))
    render(<BridgeContext.Provider value={bridge}><QuickHistoryPopoverSurface /></BridgeContext.Provider>)
    expect(await screen.findByText('Cleared entry')).toBeInTheDocument()
    await act(() => bridge.clearHistory())
    expect(screen.queryByRole('button', { name: 'Copy transcript' })).not.toBeInTheDocument()
    await act(async () => { fail(new Error('Transient read failure')) })
    expect(screen.getByRole('alert')).toHaveTextContent('Transient read failure')
    expect(screen.queryByText('Cleared entry')).not.toBeInTheDocument()
    await userEvent.setup().click(screen.getByRole('button', { name: 'Retry' }))
    expect(await screen.findByText('No recent transcripts yet')).toBeInTheDocument()
  })

  it('retains the newest bubble position after a busy settings rejection', async () => {
    vi.useFakeTimers()
    let move!: (event: { payload: { x: number; y: number } }) => void
    movedMock.mockImplementation(async (callback) => { move = callback; return () => {} })
    const bridge = createMockBridge()
    const save = vi.spyOn(bridge, 'saveSettings').mockRejectedValueOnce(new Error('Settings are busy'))
    render(<BridgeContext.Provider value={bridge}><FloatingBubbleSurface /></BridgeContext.Provider>)
    await act(async () => { move({ payload: { x: 100, y: 200 } }); await vi.advanceTimersByTimeAsync(351) })
    expect(save).toHaveBeenCalledTimes(1)
    await act(async () => { move({ payload: { x: 120, y: 230 } }); await vi.advanceTimersByTimeAsync(1400) })
    expect(save).toHaveBeenCalledTimes(2)
    expect(save).toHaveBeenLastCalledWith({ bubble_position: [120, 230] })
  })

  it('retries an unchanged position without another move or recovery permission', async () => {
    vi.useFakeTimers()
    let move!: (event: { payload: { x: number; y: number } }) => void
    movedMock.mockImplementation(async (callback) => { move = callback; return () => {} })
    const bridge = createMockBridge()
    const save = vi.spyOn(bridge, 'saveSettings').mockRejectedValueOnce(new Error('Settings are busy'))
    render(<BridgeContext.Provider value={bridge}><FloatingBubbleSurface /></BridgeContext.Provider>)
    await act(async () => { move({ payload: { x: 100, y: 200 } }); await vi.advanceTimersByTimeAsync(1400) })
    expect(save).toHaveBeenCalledTimes(2)
    expect(save).toHaveBeenLastCalledWith({ bubble_position: [100, 200] })
  })

  it('receives native appearance without re-emitting and composes a user edit with the current store', async () => {
    render(<ThemeProvider><AppearanceProbe /></ThemeProvider>)
    await act(async () => { await Promise.resolve() })
    localStorage.setItem('local-dictation-theme', JSON.stringify({ mode: 'dark', preset: 'blue' }))
    await act(async () => { handlers.get('local-dictation:appearance')!({ payload: { mode: 'system', preset: 'neutral' } }) })
    expect(screen.getByText('dark/blue')).toBeInTheDocument()
    expect(emitMock).not.toHaveBeenCalled()
    await userEvent.setup().click(screen.getByRole('button', { name: 'Green' }))
    expect(JSON.parse(localStorage.getItem('local-dictation-theme')!)).toEqual({ mode: 'dark', preset: 'green' })
    expect(emitMock).toHaveBeenCalledExactlyOnceWith('local-dictation:appearance', { mode: 'dark', preset: 'green' })
  })
})
