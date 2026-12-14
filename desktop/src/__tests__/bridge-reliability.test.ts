import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { defaultSettings } from '@/fixtures/settings'

const invokeMock = vi.hoisted(() => vi.fn())
vi.mock('@tauri-apps/api/core', () => ({ invoke: invokeMock, isTauri: () => false }))

import { createPythonBridge } from '@/bridge/pythonBridge'
import { createMockBridge } from '@/bridge/mockBridge'

const idle = {
  recording: false, transcribing: false, waiting_for_target_click: false,
  status: 'idle', latestTranscript: 'retained text', activeModel: 'Balanced', activeLanguage: 'English (US)',
}

function requestedArgs() {
  return invokeMock.mock.calls.map(([, params]) => JSON.parse(params.request).args)
}

describe('bridge reliability', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    invokeMock.mockReset()
    localStorage.clear()
    Object.defineProperty(document, 'hidden', { configurable: true, value: false })
  })
  afterEach(() => {
    vi.useRealTimers()
    Object.defineProperty(document, 'hidden', { configurable: true, value: false })
  })

  it('shares and serializes state polling for every subscriber', async () => {
    let resolve!: (value: string) => void
    invokeMock.mockImplementation(() => new Promise<string>((done) => { resolve = done }))
    const bridge = createPythonBridge()
    const first = vi.fn()
    const second = vi.fn()
    const off = [bridge.onState(first), bridge.onState(second)]
    try {
      await vi.advanceTimersByTimeAsync(2500)
      expect(invokeMock).toHaveBeenCalledTimes(1)
      resolve(JSON.stringify({ ok: true, data: idle }))
      await vi.advanceTimersByTimeAsync(0)
      expect(first).toHaveBeenCalledOnce()
      expect(second).toHaveBeenCalledOnce()
    } finally {
      off.forEach((unsubscribe) => unsubscribe())
    }
  })

  it('reports disconnect separately from the last successful operation and recovers', async () => {
    invokeMock.mockResolvedValueOnce(JSON.stringify({ ok: true, data: idle }))
      .mockRejectedValueOnce(new Error('Connection refused'))
      .mockResolvedValue(JSON.stringify({ ok: true, data: idle }))
    const listener = vi.fn()
    const off = createPythonBridge().onState(listener)
    try {
      await vi.advanceTimersByTimeAsync(0)
      await vi.advanceTimersByTimeAsync(750)
      expect(listener).toHaveBeenLastCalledWith(expect.objectContaining({ connected: false, latestTranscript: 'retained text' }))
      await vi.advanceTimersByTimeAsync(750)
      expect(listener).toHaveBeenLastCalledWith(expect.objectContaining({ connected: true, status: 'idle' }))
    } finally { off() }
  })

  it.each([true, false])('discards cached paste data only for a successful Clear before disconnect (ok=%s)', async (ok) => {
    const pending = { ...idle, waiting_for_target_click: true, status: 'paste-ready' }
    invokeMock.mockResolvedValueOnce(JSON.stringify({ ok: true, data: pending }))
      .mockResolvedValueOnce(JSON.stringify({ ok, data: [], error: 'Clear failed' }))
      .mockRejectedValueOnce(new Error('Connection refused'))
    const bridge = createPythonBridge()
    const listener = vi.fn()
    const off = bridge.onState(listener)
    try {
      await vi.advanceTimersByTimeAsync(0)
      if (ok) await bridge.clearHistory()
      else await expect(bridge.clearHistory()).rejects.toThrow('Clear failed')
      await vi.advanceTimersByTimeAsync(0)
      const expected = ok ? { ...idle, latestTranscript: '' } : pending
      expect(listener).toHaveBeenLastCalledWith(expect.objectContaining({ ...expected, connected: false }))
    } finally { off() }
  })

  it('clears both speech flags even if the next state read fails', async () => {
    const previous = { ...idle, no_speech: true, speech_unrecognized: true }
    invokeMock.mockResolvedValueOnce(JSON.stringify({ ok: true, data: previous }))
      .mockResolvedValueOnce(JSON.stringify({ ok: true, data: [] }))
      .mockRejectedValueOnce(new Error('Connection refused'))
    const bridge = createPythonBridge()
    const listener = vi.fn()
    const off = bridge.onState(listener)
    try {
      await vi.advanceTimersByTimeAsync(0)
      await bridge.clearHistory()
      await vi.advanceTimersByTimeAsync(0)
      expect(listener).toHaveBeenLastCalledWith(expect.objectContaining({
        connected: false, no_speech: false, speech_unrecognized: false, latestTranscript: '',
      }))
    } finally { off() }
  })

  it('immediately waits for the next change for all subscribers but backs off on unchanged replies', async () => {
    let wake!: (response: string) => void
    invokeMock.mockResolvedValueOnce(JSON.stringify({ ok: true, data: { ...idle, state_revision: 0 } }))
      .mockImplementation(() => new Promise<string>((resolve) => { wake = resolve }))
    const bridge = createPythonBridge()
    const listener = vi.fn()
    const off = [bridge.onState(listener), bridge.onState(vi.fn())]
    try {
      await vi.advanceTimersByTimeAsync(25)
      expect(requestedArgs()).toEqual([{}, { after_revision: 0 }])
      await vi.advanceTimersByTimeAsync(1000)
      expect(invokeMock).toHaveBeenCalledTimes(2)
      const recording = JSON.stringify({ ok: true, data: { ...idle, state_revision: 1, status: 'recording', recording: true } })
      wake(recording)
      await vi.advanceTimersByTimeAsync(0)
      expect(listener).toHaveBeenLastCalledWith(expect.objectContaining({ status: 'recording' }))
      expect(requestedArgs()).toEqual([{}, { after_revision: 0 }, { after_revision: 1 }])
      wake(recording)
      await vi.advanceTimersByTimeAsync(24)
      expect(invokeMock).toHaveBeenCalledTimes(3)
      await vi.advanceTimersByTimeAsync(1)
      expect(requestedArgs()).toEqual([{}, { after_revision: 0 }, { after_revision: 1 }, { after_revision: 1 }])
    } finally { off.forEach((unsubscribe) => unsubscribe()) }
  })

  it.each([true, false])('immediately follows Stop with one wait for the transcript (ack first=%s)', async (ackFirst) => {
    let wake!: (response: string) => void
    let acknowledge!: (response: string) => void
    const recording = { ...idle, state_revision: 1, status: 'recording', recording: true }
    const stopped = { ...idle, state_revision: 2, status: 'transcribing', transcribing: true }
    invokeMock.mockResolvedValueOnce(JSON.stringify({ ok: true, data: recording }))
      .mockImplementationOnce(() => new Promise<string>((resolve) => { wake = resolve }))
      .mockImplementationOnce(() => new Promise<string>((resolve) => { acknowledge = resolve }))
      .mockImplementation(() => new Promise<string>((resolve) => { wake = resolve }))
    const bridge = createPythonBridge()
    const listener = vi.fn()
    const off = bridge.onState(listener)
    try {
      await vi.advanceTimersByTimeAsync(25)
      const stop = bridge.stopRecording()
      const ack = JSON.stringify({ ok: true, data: { accepted: true, state: stopped } })
      if (ackFirst) {
        acknowledge(ack)
        await stop
        expect(invokeMock).toHaveBeenCalledTimes(3)
      }
      wake(JSON.stringify({ ok: true, data: recording }))
      await vi.advanceTimersByTimeAsync(0)
      if (!ackFirst) {
        acknowledge(ack)
        await stop
      }
      expect(requestedArgs()).toEqual([{}, { after_revision: 1 }, {}, { after_revision: 2 }])
      wake(JSON.stringify({ ok: true, data: { ...idle, state_revision: 3, latestTranscript: 'finished' } }))
      await vi.advanceTimersByTimeAsync(0)
      expect(listener.mock.calls.map(([state]) => state.status)).toEqual(['recording', 'transcribing', 'idle'])
      expect(listener).toHaveBeenLastCalledWith(expect.objectContaining({ latestTranscript: 'finished' }))
      await vi.advanceTimersByTimeAsync(25)
      expect(invokeMock).toHaveBeenCalledTimes(5)
    } finally { off() }
  })

  it('uses a fresh snapshot on show and explicit reads while an invalidated wait drains', async () => {
    let wake!: (response: string) => void
    const snapshot = JSON.stringify({ ok: true, data: { ...idle, state_revision: 3 } })
    invokeMock.mockResolvedValueOnce(snapshot)
      .mockImplementationOnce(() => new Promise<string>((resolve) => { wake = resolve }))
      .mockResolvedValue(snapshot)
    const bridge = createPythonBridge()
    const listener = vi.fn()
    const off = bridge.onState(listener)
    try {
      await vi.advanceTimersByTimeAsync(25)
      Object.defineProperty(document, 'hidden', { configurable: true, value: true })
      document.dispatchEvent(new Event('visibilitychange'))
      await vi.advanceTimersByTimeAsync(100)
      Object.defineProperty(document, 'hidden', { configurable: true, value: false })
      document.dispatchEvent(new Event('visibilitychange'))
      await vi.advanceTimersByTimeAsync(50)
      await Promise.all([bridge.getState(), bridge.getState()])
      expect(requestedArgs()).toEqual([{}, { after_revision: 3 }, {}, {}])
      wake(JSON.stringify({ ok: true, data: { ...idle, status: 'recording', state_revision: 2 } }))
      await vi.advanceTimersByTimeAsync(25)
      expect(listener).toHaveBeenCalledOnce()
      expect(requestedArgs()).toEqual([{}, { after_revision: 3 }, {}, {}, { after_revision: 3 }])
    } finally { off() }
  })

  it('backs off to plain snapshots after a failed wait or an older backend response', async () => {
    invokeMock.mockResolvedValueOnce(JSON.stringify({ ok: true, data: { ...idle, state_revision: 2 } }))
      .mockRejectedValueOnce(new Error('Connection refused'))
      .mockResolvedValue(JSON.stringify({ ok: true, data: idle }))
    const off = createPythonBridge().onState(vi.fn())
    try {
      await vi.advanceTimersByTimeAsync(25 + 749)
      expect(requestedArgs()).toEqual([{}, { after_revision: 2 }])
      await vi.advanceTimersByTimeAsync(750)
      expect(requestedArgs()).toEqual([{}, { after_revision: 2 }, {}])
      await vi.advanceTimersByTimeAsync(1)
      expect(requestedArgs()).toEqual([{}, { after_revision: 2 }, {}, {}])
    } finally { off() }
  })

  it('shares duplicate recording actions until acknowledgement and allows the next action', async () => {
    invokeMock.mockResolvedValue(JSON.stringify({ ok: true, data: { accepted: true } }))
    const bridge = createPythonBridge()
    await Promise.all([bridge.startRecording(), bridge.startRecording()])
    await bridge.stopRecording()
    await bridge.startRecording()
    expect(invokeMock.mock.calls.map(([, params]) => JSON.parse(params.request).cmd))
      .toEqual(['start-recording', 'stop-recording', 'start-recording'])
  })

  it('publishes the accepted recording snapshot without an extra round trip', async () => {
    const recording = { ...idle, recording: true, status: 'recording' }
    invokeMock.mockResolvedValueOnce(JSON.stringify({ ok: true, data: idle }))
      .mockResolvedValueOnce(JSON.stringify({ ok: true, data: { accepted: true, state: recording } }))
    const listener = vi.fn()
    const bridge = createPythonBridge()
    const off = bridge.onState(listener)
    try {
      await vi.advanceTimersByTimeAsync(0)
      await bridge.toggleRecording()
      expect(listener).toHaveBeenLastCalledWith(expect.objectContaining({ status: 'recording' }))
      expect(invokeMock).toHaveBeenCalledTimes(2)
    } finally { off() }
  })

  it('keeps a newer shortcut stop when the start acknowledgement arrives late', async () => {
    let acknowledge!: (response: string) => void
    const recording = { ...idle, state_revision: 1, recording: true, status: 'recording' }
    const stopped = { ...idle, state_revision: 2, transcribing: true, status: 'transcribing' }
    invokeMock.mockResolvedValueOnce(JSON.stringify({ ok: true, data: { ...idle, state_revision: 0 } }))
      .mockImplementationOnce(() => new Promise<string>((resolve) => { acknowledge = resolve }))
      .mockResolvedValue(JSON.stringify({ ok: true, data: stopped }))
    const bridge = createPythonBridge()
    const listener = vi.fn()
    const off = bridge.onState(listener)
    try {
      await vi.advanceTimersByTimeAsync(0)
      const start = bridge.startRecording()
      await vi.advanceTimersByTimeAsync(25)
      expect(listener).toHaveBeenLastCalledWith(expect.objectContaining(stopped))
      acknowledge(JSON.stringify({ ok: true, data: { accepted: true, state: recording } }))
      await start
      await vi.advanceTimersByTimeAsync(25)
      expect(listener.mock.calls.map(([state]) => state.status)).toEqual(['idle', 'transcribing'])
      expect(requestedArgs().at(-1)).toEqual({ after_revision: 2 })
    } finally { off() }
  })

  it('does not return a stale in-flight snapshot to a reader after an action', async () => {
    let finish!: (value: string) => void
    const recording = { ...idle, recording: true, status: 'recording' }
    invokeMock.mockImplementationOnce(() => new Promise<string>((resolve) => { finish = resolve }))
      .mockResolvedValueOnce(JSON.stringify({ ok: true, data: { accepted: true } }))
      .mockResolvedValue(JSON.stringify({ ok: true, data: recording }))
    const bridge = createPythonBridge()
    const listener = vi.fn()
    const off = bridge.onState(listener)
    try {
      await bridge.toggleRecording()
      const next = bridge.getState()
      finish(JSON.stringify({ ok: true, data: idle }))
      await expect(next).resolves.toMatchObject({ status: 'recording' })
      await vi.advanceTimersByTimeAsync(0)
      expect(listener).toHaveBeenCalledOnce()
      expect(invokeMock).toHaveBeenCalledTimes(3)
    } finally { off() }
  })

  it('pauses hidden polling and refreshes immediately when shown', async () => {
    invokeMock.mockResolvedValue(JSON.stringify({ ok: true, data: idle }))
    const off = createPythonBridge().onState(vi.fn())
    try {
      await vi.advanceTimersByTimeAsync(0)
      Object.defineProperty(document, 'hidden', { configurable: true, value: true })
      document.dispatchEvent(new Event('visibilitychange'))
      const count = invokeMock.mock.calls.length
      await vi.advanceTimersByTimeAsync(3000)
      expect(invokeMock).toHaveBeenCalledTimes(count)
      Object.defineProperty(document, 'hidden', { configurable: true, value: false })
      document.dispatchEvent(new Event('visibilitychange'))
      await vi.advanceTimersByTimeAsync(0)
      expect(invokeMock).toHaveBeenCalledTimes(count + 1)
    } finally { off() }
  })

  it('merges only edited settings fields and preserves concurrent model and position changes', async () => {
    const bridge = createMockBridge()
    await bridge.saveSettings({ bubble_position: [120, 240] })
    await bridge.addCustomModel('Custom', 'C:\\models\\custom')
    await bridge.saveSettings({ language: 'Persian', text_format: 'Markdown (.md)' })
    await expect(bridge.getSettings()).resolves.toMatchObject({
      ...defaultSettings, language: 'Persian', text_format: 'Markdown (.md)', bubble_position: [120, 240],
      custom_models: [{ name: 'Custom', source: 'C:\\models\\custom' }],
    })
  })

  it('guards recording while transcribing and increments history revision after completion', async () => {
    const bridge = createMockBridge()
    await bridge.startRecording()
    await bridge.stopRecording()
    await expect(bridge.startRecording()).rejects.toThrow(/busy|transcrib/i)
    await vi.advanceTimersByTimeAsync(1600)
    expect((await bridge.getState()).history_revision).toBe(1)
  })

  it('clears pending paste in the browser mock and leaves an active recording alone', async () => {
    const bridge = createMockBridge()
    await bridge.startRecording()
    await bridge.clearHistory()
    await expect(bridge.getState()).resolves.toMatchObject({ recording: true, status: 'recording' })
    await bridge.stopRecording()
    await vi.advanceTimersByTimeAsync(1500)
    await expect(bridge.getState()).resolves.toMatchObject({ status: 'paste-ready' })
    await bridge.clearHistory()
    await expect(bridge.getState()).resolves.toMatchObject({
      status: 'idle', latestTranscript: '', waiting_for_target_click: false, no_speech: false, speech_unrecognized: false,
    })
  })

  it('rejects unsupported browser filesystem actions and resolves custom model paths', async () => {
    const bridge = createMockBridge()
    await expect(bridge.exportHistory('txt')).rejects.toThrow(/browser|native|Tauri/i)
    await expect(bridge.openModelFolder('Fast')).rejects.toThrow(/browser|native|Tauri/i)
    await bridge.addCustomModel('Custom', 'C:\\models\\custom')
    const copy = vi.spyOn(navigator.clipboard, 'writeText').mockResolvedValue(undefined)
    await bridge.copyModelPath('Custom')
    expect(copy).toHaveBeenLastCalledWith('C:\\models\\custom')
    await expect(bridge.copyModelPath('missing')).rejects.toThrow(/unknown|not found/i)
  })
})
