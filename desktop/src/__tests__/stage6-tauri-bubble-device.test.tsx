import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ReactNode } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { BackendStatusProvider } from '@/bridge/BackendStatusProvider'
import { BridgeContext } from '@/bridge/bridgeContext'
import { createMockBridge } from '@/bridge/mockBridge'
import { useBackendStatus } from '@/bridge/useBackendStatus'
import type { AppState, BackendStatus, Bridge, Settings } from '@/bridge/types'
import { FloatingBubbleSurface } from '@/components/dictation/FloatingBubbleSurface'
import { QuickHistoryPopoverSurface } from '@/components/dictation/QuickHistoryPopoverSurface'
import { ModelCard } from '@/components/models/ModelCard'
import { WindowActions } from '@/components/shell/WindowActions'
import { HelpAboutPage } from '@/pages/HelpAboutPage'
import { StatusPill } from '@/components/shell/StatusPill'
import { RecordingPage } from '@/pages/RecordingPage'
import { SettingsPage } from '@/pages/SettingsPage'
import { modelFixtures } from '@/fixtures/models'
import { ThemeProvider } from '@/theme/theme-provider'

const invokeMock = vi.hoisted(() => vi.fn(async (name: string, args?: { enabled?: boolean }) =>
  name === 'windows_startup' ? (args?.enabled ?? true) : undefined))
const onMovedMock = vi.hoisted(() => vi.fn(async () => () => {}))
const listenMock = vi.hoisted(() => vi.fn(async () => () => {}))

vi.mock('@tauri-apps/api/core', () => ({
  invoke: invokeMock,
  isTauri: () => true,
}))

vi.mock('@tauri-apps/api/window', () => ({
  getCurrentWindow: () => ({
    onMoved: onMovedMock,
  }),
}))

vi.mock('@tauri-apps/api/event', () => ({
  listen: listenMock,
  emit: vi.fn(async () => undefined),
}))

const defaultSettings: Settings = {
  language: 'English (US)',
  model: 'Balanced',
  model_order: 'Speed',
  device_mode: 'auto',
  theme: 'Dark Mode',
  opacity: 100,
  text_format: 'Plain Text',
  save_location: '',
  hotkey: '<ctrl>+<alt>+d',
  bubble_position: null,
  custom_models: [],
}

const idleState: AppState = {
  recording: false,
  transcribing: false,
  waiting_for_target_click: false,
  status: 'idle',
  latestTranscript: '',
  activeModel: 'Balanced',
  activeLanguage: 'English (US)',
}

const notRunning: BackendStatus = {
  status: 'not_running',
  owned: false,
  message: 'Backend not running.',
  log_path: 'C:\\local-dictation\\dictation_debug.log',
}

const starting: BackendStatus = {
  status: 'starting',
  owned: true,
  message: 'Backend starting. The speech model may still be loading.',
  log_path: 'C:\\local-dictation\\dictation_debug.log',
  launch_kind: 'python-fallback',
  starting_seconds: 1,
}

function createBridge(overrides: Partial<Bridge> = {}): Bridge {
  return {
    getSettings: vi.fn(async () => defaultSettings),
    saveSettings: vi.fn(async (patch: Partial<Settings>) => ({ ...defaultSettings, ...patch })),
    getHistory: vi.fn(async () => [{ text: 'Recent transcript', created_at: '2026-06-16T11:39:00' }]),
    clearHistory: vi.fn(async () => undefined),
    exportHistory: vi.fn(async () => 'C:\\exports\\history.txt'),
    getModels: vi.fn(async () => modelFixtures),
    downloadModel: vi.fn(async () => undefined),
    openModelFolder: vi.fn(async () => undefined),
    copyModelPath: vi.fn(async () => undefined),
    addCustomModel: vi.fn(async () => undefined),
    getState: vi.fn(async () => idleState),
    onState: vi.fn((listener: (state: AppState) => void) => { listener(idleState); return () => {} }),
    startRecording: vi.fn(async () => undefined),
    stopRecording: vi.fn(async () => undefined),
    toggleRecording: vi.fn(async () => undefined),
    setPaused: vi.fn(async () => undefined),
    pickExportFolder: vi.fn(async () => null),
    retryResources: vi.fn(async () => undefined),
    getBackendStatus: vi.fn(async () => notRunning),
    startBackend: vi.fn(async () => starting),
    stopBackend: vi.fn(async () => notRunning),
    restartBackend: vi.fn(async () => starting),
    getBackendHealth: vi.fn(async () => {
      throw new Error('No health in this test.')
    }),
    ...overrides,
  }
}

function renderWithBridge(ui: ReactNode, bridge = createBridge()) {
  return render(
    <BridgeContext.Provider value={bridge}>
      <ThemeProvider>{ui}</ThemeProvider>
    </BridgeContext.Provider>,
  )
}

function renderWithBackendProvider(ui: ReactNode, bridge = createBridge()) {
  return render(
    <BridgeContext.Provider value={bridge}>
      <ThemeProvider>
        <BackendStatusProvider>{ui}</BackendStatusProvider>
      </ThemeProvider>
    </BridgeContext.Provider>,
  )
}

function BackendProbe() {
  const { backendStatus } = useBackendStatus()
  return <div>{backendStatus?.status ?? 'checking'}</div>
}

describe('stage 6 device and Tauri surfaces', () => {
  beforeEach(() => { vi.clearAllMocks(); localStorage.clear() })

  it('respects a stopped backend when the native shell owns startup', async () => {
    const bridge = createBridge()

    renderWithBackendProvider(<BackendProbe />, bridge)

    expect(await screen.findByText('not_running')).toBeInTheDocument()
    expect(bridge.startBackend).not.toHaveBeenCalled()
  })

  it('changes sign-in startup independently of saved speech settings', async () => {
    renderWithBridge(<SettingsPage />)
    const toggle = await screen.findByRole('checkbox', { name: /start with windows/i })
    await waitFor(() => expect(toggle).toBeChecked())
    await userEvent.click(toggle)
    expect(invokeMock).toHaveBeenCalledWith('windows_startup', { enabled: false })
    await waitFor(() => expect(toggle).not.toBeChecked())
  })

  it('renders device choices including AMD and saves the stored device value', async () => {
    const user = userEvent.setup()
    const bridge = createBridge()
    renderWithBridge(<SettingsPage />, bridge)

    await user.click(await screen.findByLabelText('Device'))
    expect(await screen.findByRole('option', { name: /AMD GPU/i })).not.toHaveAttribute('aria-disabled', 'true')
    await user.click(screen.getByRole('option', { name: /^CPU only$/i }))
    await user.click(screen.getByRole('button', { name: /save changes/i }))

    expect(bridge.saveSettings).toHaveBeenCalledWith(expect.objectContaining({ device_mode: 'cpu' }), { recover: true })
  })

  it('shows model card names with size in parentheses', () => {
    render(<ModelCard model={modelFixtures[1]} onDownload={vi.fn()} onCopyPath={vi.fn()} onOpenFolder={vi.fn()} />)

    expect(screen.getByText('Fast (464 MB)')).toBeInTheDocument()
  })

  it('keeps the antialiased disc stationary while the pressed icon scales', async () => {
    renderWithBridge(<FloatingBubbleSurface />, createBridge())
    const bubble = await screen.findByRole('button', { name: /toggle recording/i })
    expect(bubble).toHaveClass('bubble-disc', 'size-full', 'bg-[#6250C8]', 'border-0')
    expect(bubble.className).not.toMatch(/rounded|scale-|bg-transparent/)
    expect(bubble.firstElementChild).toHaveClass('motion-safe:group-active:scale-95')
  })

  it('starts recording on left-click and sends one native toggle per right-click across the bubble', async () => {
    const user = userEvent.setup()
    const bridge = createBridge()
    renderWithBridge(<FloatingBubbleSurface />, bridge)

    await user.click(await screen.findByRole('button', { name: /toggle recording/i }))
    expect(bridge.startRecording).toHaveBeenCalledOnce()
    expect(bridge.toggleRecording).not.toHaveBeenCalled()

    const bubble = screen.getByRole('button', { name: /toggle recording/i })
    await user.pointer({ keys: '[MouseRight]', target: bubble })
    await user.pointer({ keys: '[MouseRight]', target: bubble })
    expect(fireEvent.contextMenu(screen.getByRole('main'))).toBe(false)
    expect(invokeMock.mock.calls).toEqual(Array(3).fill(['quick_popover_toggle']))
    expect(bridge.startRecording).toHaveBeenCalledOnce()
  })

  it.each([
    [false, 'No speech detected. Click to try again.'],
    [true, 'Speech detected, no transcript. Nothing was copied. Click to try again.'],
  ] as const)('distinguishes speech from silence in the bubble (unrecognized=%s)', async (unrecognized, title) => {
    const bridge = createBridge({
      onState(listener) {
        listener({ ...idleState, no_speech: true, speech_unrecognized: unrecognized })
        return () => {}
      },
    })
    renderWithBridge(<FloatingBubbleSurface />, bridge)
    expect(await screen.findByRole('button', { name: 'Toggle recording' })).toHaveAttribute('title', title)
  })

  it('explains the paste target when dictation is waiting for a click', async () => {
    const bridge = createBridge({
      onState(listener) {
        listener({ ...idleState, waiting_for_target_click: true, status: 'paste-ready' })
        return () => {}
      },
    })
    renderWithBridge(<FloatingBubbleSurface />, bridge)
    expect(await screen.findByRole('button', { name: 'Toggle recording' })).toHaveAttribute('title', expect.stringMatching(/click.*paste/i))
  })

  it('Tauri bubble drag uses native window dragging instead of toggling recording', async () => {
    const bridge = createBridge()
    renderWithBridge(<FloatingBubbleSurface />, bridge)

    const bubble = await screen.findByRole('button', { name: /toggle recording/i })
    fireEvent.pointerDown(bubble, { isPrimary: true, button: 0, buttons: 1, clientX: 10, clientY: 10 })
    fireEvent.pointerMove(bubble, { buttons: 1, clientX: 24, clientY: 24 })
    fireEvent.click(bubble)

    await waitFor(() => expect(invokeMock).toHaveBeenCalledWith('bubble_drag', { x: 10, y: 10, raise: true }))
    expect(bridge.startRecording).not.toHaveBeenCalled()
    expect(bridge.toggleRecording).not.toHaveBeenCalled()
  })

  it('keeps the same grip through release, then ignores cancelled and stray moves', async () => {
    const bridge = createBridge()
    renderWithBridge(<FloatingBubbleSurface />, bridge)
    const bubble = await screen.findByRole('button', { name: /toggle recording/i })
    const press = { pointerId: 2, isPrimary: true, button: 0, buttons: 1, clientX: 11, clientY: 12 }
    fireEvent.pointerDown(bubble, press)
    fireEvent.pointerMove(bubble, { ...press, clientX: 14 })
    fireEvent.pointerMove(bubble, { ...press, clientX: 28 })
    fireEvent.pointerMove(bubble, { ...press, clientX: 31 })
    fireEvent.pointerUp(bubble, { ...press, buttons: 0 })
    fireEvent.click(bubble)
    fireEvent.pointerDown(bubble, press)
    fireEvent.pointerCancel(bubble, press)
    fireEvent.pointerMove(bubble, { ...press, clientX: 31 })
    expect(invokeMock.mock.calls.filter(([name]) => name === 'bubble_drag')).toEqual([
      ['bubble_drag', { x: 11, y: 12, raise: true }],
      ['bubble_drag', { x: 11, y: 12, raise: false }],
    ])
    expect(bridge.startRecording).not.toHaveBeenCalled()
  })

  it('changes the stacking preference immediately and remembers it independently of dictation', async () => {
    const bridge = createBridge()
    const user = userEvent.setup()
    const view = renderWithBridge(<SettingsPage />, bridge)
    const toggle = await screen.findByRole('checkbox', { name: /always on top/i })
    expect(toggle).toBeChecked()
    await user.click(toggle)
    expect(invokeMock).toHaveBeenCalledWith('bubble_set_always_on_top', { enabled: false })
    expect(toggle).not.toBeChecked()
    view.unmount()
    renderWithBridge(<SettingsPage />, bridge)
    const restored = await screen.findByRole('checkbox', { name: /always on top/i })
    expect(restored).not.toBeChecked()
    await user.click(restored)
    expect(invokeMock).toHaveBeenCalledWith('bubble_set_always_on_top', { enabled: true })
    expect(restored).toBeChecked()
    expect(bridge.saveSettings).not.toHaveBeenCalled()
  })

  it('keeps the previous preference when Windows cannot change the stacking order', async () => {
    renderWithBridge(<SettingsPage />)
    const toggle = await screen.findByRole('checkbox', { name: /always on top/i })
    invokeMock.mockRejectedValueOnce(new Error('Window not available'))
    await userEvent.setup().click(toggle)
    expect(toggle).toBeChecked()
    expect(localStorage.getItem('local-dictation-bubble-always-on-top')).toBe('true')
  })

  it('accepts the next deliberate click after a drag without pointer-up', async () => {
    const bridge = createBridge()
    renderWithBridge(<FloatingBubbleSurface />, bridge)
    const bubble = await screen.findByRole('button', { name: /toggle recording/i })
    fireEvent.pointerDown(bubble, { isPrimary: true, button: 0, buttons: 1, clientX: 10, clientY: 10 })
    fireEvent.pointerMove(bubble, { buttons: 1, clientX: 24, clientY: 24 })
    await userEvent.setup().click(bubble)
    expect(bridge.startRecording).toHaveBeenCalledOnce()
  })

  it('does not take focus to show recovery while resources are still loading', async () => {
    const bridge = createBridge({
      onState(listener) {
        listener({ ...idleState, loading: true, recording_ready: false })
        return () => {}
      },
    })
    renderWithBridge(<FloatingBubbleSurface />, bridge)
    await userEvent.setup().click(await screen.findByRole('button', { name: /toggle recording/i }))
    expect(bridge.startRecording).not.toHaveBeenCalled()
    expect(invokeMock).not.toHaveBeenCalledWith('main_window_show', expect.anything())
  })

  it('pauses from the footer and resumes without starting a recording', async () => {
    const bridge = createMockBridge()
    const user = userEvent.setup()
    renderWithBridge(<><QuickHistoryPopoverSurface /><FloatingBubbleSurface /><RecordingPage /></>, bridge)
    const pause = await screen.findByRole('button', { name: 'Pause' })
    expect(pause.previousElementSibling).toHaveTextContent('Tray')
    expect(pause.nextElementSibling).toHaveTextContent('Close')
    await user.click(pause)
    expect(await screen.findByRole('button', { name: 'Resume' })).toBeEnabled()
    expect(screen.getByRole('button', { name: 'Start recording' })).toBeDisabled()
    expect(screen.getByRole('button', { name: /Dictation paused/ })).toBeVisible()
    expect(screen.queryByText('Recording needs attention')).toBeNull()
    await user.click(screen.getByRole('button', { name: 'Resume' }))
    expect(await screen.findByRole('button', { name: 'Pause' })).toBeEnabled()
    expect(await bridge.getState()).toMatchObject({ paused: false, recording: false, recording_ready: true })
  })

  it('keeps an active recording safe from Pause', async () => {
    const bridge = createMockBridge()
    await bridge.startRecording()
    renderWithBridge(<QuickHistoryPopoverSurface />, bridge)
    expect(await screen.findByRole('button', { name: 'Pause' })).toBeDisabled()
  })

  it('React quick popover uses real history and five footer actions', async () => {
    renderWithBridge(<QuickHistoryPopoverSurface />)

    expect(await screen.findByText('Recent transcript')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /settings/i })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /history/i })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /tray/i })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /^close$/i })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /close app/i })).not.toBeInTheDocument()
  })

  it('dismisses a press on the transparent margin without dismissing presses inside Quick History', async () => {
    renderWithBridge(<QuickHistoryPopoverSurface />)
    fireEvent.pointerDown(await screen.findByText('Recent transcript'))
    expect(invokeMock).not.toHaveBeenCalledWith('quick_popover_hide')
    fireEvent.pointerDown(screen.getByRole('main'))
    expect(invokeMock).toHaveBeenCalledWith('quick_popover_hide')
  })

  it('copies full text from a truncated quick history row and confirms it inline', async () => {
    const text = 'متن محلی '.repeat(30)
    const entry = { text, created_at: null }
    renderWithBridge(<QuickHistoryPopoverSurface />, createBridge({ getHistory: async () => [entry, entry] }))
    const buttons = await screen.findAllByRole('button', { name: 'Copy transcript' })
    expect(buttons).toHaveLength(2)
    expect(screen.queryByText(text)).not.toBeInTheDocument()
    await userEvent.setup().click(buttons[1])
    expect(invokeMock).toHaveBeenCalledWith('copy_transcript', { text })
    expect(await screen.findByRole('status')).toHaveTextContent('Copied transcript')
  })

  it('React quick popover tray hides the app and close hides only the popover', async () => {
    const user = userEvent.setup()
    renderWithBridge(<QuickHistoryPopoverSurface />)

    await user.click(await screen.findByRole('button', { name: /tray/i }))
    expect(invokeMock).toHaveBeenCalledWith('app_hide_to_tray')

    await user.click(screen.getByRole('button', { name: /^close$/i }))
    expect(invokeMock).toHaveBeenCalledWith('quick_popover_hide')
    expect(invokeMock).not.toHaveBeenCalledWith('app_quit')
  })

  it('status pill shows backend startup instead of recording error while backend is starting', async () => {
    const bridge = createBridge({
      getBackendStatus: vi.fn(async () => starting),
      getState: vi.fn(async () => {
        throw new Error('get-state should not be called while starting')
      }),
    })

    renderWithBackendProvider(<StatusPill />, bridge)

    expect(await screen.findByText('Starting')).toBeInTheDocument()
    expect(screen.queryByText('Error')).not.toBeInTheDocument()
    expect(bridge.getState).not.toHaveBeenCalled()
  })

  it('can explicitly restore the bubble after hiding to the tray', async () => {
    const user = userEvent.setup()
    renderWithBridge(<WindowActions />)
    await user.click(screen.getByText('Window'))
    await user.click(screen.getByRole('button', { name: 'Hide to tray' }))
    expect(invokeMock).toHaveBeenCalledWith('app_hide_to_tray')
    await user.click(screen.getByText('Window'))
    await user.click(screen.getByRole('button', { name: 'Show bubble' }))
    expect(invokeMock).toHaveBeenCalledWith('bubble_restore')
  })

  it('supports non-drag keyboard movement and a safe reset', async () => {
    const user = userEvent.setup()
    renderWithBridge(<WindowActions />)
    await user.click(screen.getByText('Window'))
    screen.getByRole('button', { name: 'Choose bubble position' }).focus()
    await user.keyboard('{Shift>}{ArrowRight}{/Shift}{ArrowDown}')
    await user.click(screen.getByText('Move bubble'))
    expect(invokeMock).toHaveBeenCalledWith('bubble_place', { x: 100, y: 81 })
    await user.click(screen.getByText('Window'))
    await user.click(screen.getByText('Reset'))
    expect(invokeMock).toHaveBeenCalledWith('bubble_place', { x: null, y: null })
  })

  it('keeps the latest transcript accessible without reading history until preview is requested', async () => {
    const bridge = createBridge({
      getBackendStatus: async () => ({ ...starting, status: 'ready' }),
      onState: (listener) => {
        listener({ ...idleState, latestTranscript: 'Just dictated.' })
        return () => {}
      },
    })
    renderWithBridge(<RecordingPage />, bridge)
    expect(await screen.findByText('Just dictated.')).toBeVisible()
    expect(screen.getByRole('button', { name: 'Copy last' })).toBeEnabled()
    expect(bridge.getHistory).not.toHaveBeenCalled()
    renderWithBackendProvider(<HelpAboutPage />, bridge)
    await userEvent.setup().click(screen.getByText(/Floating bubble and transcript popover preview/))
    expect(await screen.findByText('Recent transcript')).toBeVisible()
    expect(bridge.getHistory).toHaveBeenCalledOnce()
  })

  it('Recording page treats backend startup as starting and does not request app state yet', async () => {
    const bridge = createBridge({
      getBackendStatus: vi.fn(async () => starting),
      getState: vi.fn(async () => {
        throw new Error('get-state should not be called while backend is starting')
      }),
      getHistory: vi.fn(async () => []),
      onState: vi.fn(() => () => {}),
    })

    renderWithBackendProvider(<RecordingPage />, bridge)

    expect(await screen.findByText('Preparing dictation…')).toBeInTheDocument()
    expect(screen.queryByText(/backend starting|backend not running/i)).not.toBeInTheDocument()
    expect(bridge.getState).not.toHaveBeenCalled()
  })
})
