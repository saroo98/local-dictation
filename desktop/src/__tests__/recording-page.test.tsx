import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import App from '@/App'
import { BridgeContext } from '@/bridge/bridgeContext'
import { createMockBridge } from '@/bridge/mockBridge'
import { RecordingPage } from '@/pages/RecordingPage'

describe('recording page', () => {
  it('switches the microphone immediately and locks it during recording', async () => {
    const user = userEvent.setup()
    const bridge = createMockBridge()
    bridge.listMicrophones = async () => [{ id: 'desk', name: 'Desk microphone' }]
    const save = vi.spyOn(bridge, 'saveSettings')
    render(<BridgeContext.Provider value={bridge}><RecordingPage /></BridgeContext.Provider>)
    const input = await screen.findByRole('combobox', { name: 'Microphone' })
    await user.click(input)
    await user.click(await screen.findByRole('option', { name: 'Desk microphone' }))
    expect(save).toHaveBeenCalledExactlyOnceWith({ microphone: 'desk' })
    expect(input).toHaveTextContent('Desk microphone')
    await user.click(screen.getByRole('button', { name: 'Start recording' }))
    expect(input).toBeDisabled()
  })

  it.each([
    [undefined, 'No speech detected', 'Move closer to the microphone and try again. Nothing was copied.'],
    [true, 'Speech detected, no transcript', 'Try another phrase or a different model. Nothing was copied.'],
  ] as const)('retains the prior result for speech_unrecognized=%s', async (unrecognized, title, guidance) => {
    const bridge = createMockBridge()
    const state = { ...await bridge.getState(), no_speech: true, speech_unrecognized: unrecognized, latestTranscript: 'Previous result' }
    vi.spyOn(bridge, 'onState').mockImplementation((listener) => {
      listener(state)
      return () => {}
    })
    render(<BridgeContext.Provider value={bridge}><RecordingPage /></BridgeContext.Provider>)
    expect(await screen.findByRole('status')).toHaveTextContent(title)
    expect(screen.getByText(guidance)).toBeInTheDocument()
    expect(screen.getByText('Previous result')).toBeInTheDocument()
    expect(screen.getByText('Previous transcript')).toBeVisible()
    expect(screen.getByRole('button', { name: 'Copy previous' })).toBeEnabled()
    expect(screen.queryByText('Copy last')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Start recording' })).toBeEnabled()
  })

  it('starts mock recording from the main action', async () => {
    const user = userEvent.setup()
    render(<App />)

    await user.click(await screen.findByRole('button', { name: /start recording/i }))

    expect(await screen.findByRole('button', { name: /stop recording/i })).toBeInTheDocument()
  })

  it.each(['Start', 'Stop'])('keeps a stale %s click from reversing a shortcut action', async (action) => {
    const bridge = createMockBridge()
    const wasRecording = action === 'Stop'
    const idle = await bridge.getState()
    vi.spyOn(bridge, 'onState').mockImplementation((listener) => {
      listener({ ...idle, recording: wasRecording, status: wasRecording ? 'recording' : 'idle' })
      return () => {}
    })
    if (!wasRecording) await bridge.startRecording()
    const request = vi.spyOn(bridge, wasRecording ? 'stopRecording' : 'startRecording')
    render(<BridgeContext.Provider value={bridge}><RecordingPage /></BridgeContext.Provider>)
    await userEvent.setup().click(await screen.findByRole('button', { name: action + ' recording' }))
    expect(request).toHaveBeenCalledOnce()
    expect(await bridge.getState()).toMatchObject({ recording: !wasRecording, transcribing: false })
  })

  it('opens History through the existing route navigation', async () => {
    render(<App />)
    await userEvent.setup().click(await screen.findByRole('button', { name: 'Open History' }))
    expect(screen.getByRole('heading', { name: 'History', level: 2 })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'History' })).toHaveAttribute('aria-current', 'page')
  })

  it('waits for loading resources without reporting an initialization failure', async () => {
    const bridge = createMockBridge()
    const loading = { ...await bridge.getState(), loading: true, recording_ready: false }
    vi.spyOn(bridge, 'onState').mockImplementation((listener) => {
      listener(loading)
      return () => {}
    })
    render(<BridgeContext.Provider value={bridge}><RecordingPage /></BridgeContext.Provider>)
    expect(await screen.findByRole('status')).toHaveTextContent('Loading resources')
    expect(screen.getByRole('button', { name: 'Start recording' })).toBeDisabled()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })
})
