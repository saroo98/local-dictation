import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { BackendStatusProvider } from '@/bridge/BackendStatusProvider'
import { BridgeContext } from '@/bridge/bridgeContext'
import { createMockBridge } from '@/bridge/mockBridge'
import { MicrophoneSelect } from '@/components/MicrophoneSelect'

type Levels = Record<string, number | null>

function meterBridge() {
  return {
    ...createMockBridge(),
    listMicrophones: async () => [{ id: 'desk', name: 'Desk microphone' }, { id: 'usb', name: 'USB input' }],
    getMicrophoneLevels: vi.fn(async (all: boolean): Promise<Levels> =>
      all ? { selected: 0.5, default: 0.25, desk: 1, usb: null } : { selected: 0.5 }),
  }
}

async function advance(ms = 0) {
  await act(async () => { await vi.advanceTimersByTimeAsync(ms) })
}

function visible(show: boolean) {
  Object.defineProperty(document, 'hidden', { configurable: true, value: !show })
  fireEvent(document, new Event('visibilitychange'))
}

describe('microphone input levels', () => {
  beforeEach(() => { vi.useFakeTimers() })
  afterEach(async () => {
    cleanup()
    await advance()
    vi.useRealTimers()
    vi.unstubAllGlobals()
    Reflect.deleteProperty(document, 'hidden')
  })

  it('keeps the device identifier visible and preserves the complete name for assistive technology', async () => {
    const bridge = meterBridge()
    bridge.listMicrophones = async () => [{ id: 'desk', name: 'Microphone (Studio USB)' }]
    render(<BridgeContext.Provider value={bridge}><MicrophoneSelect value="desk" activeValue="desk" onChange={vi.fn()} /></BridgeContext.Provider>)
    await advance()
    const input = screen.getByRole('combobox', { name: 'Microphone' })
    expect(input).toHaveTextContent('Studio USB')
    expect(input).toHaveAttribute('title', 'Microphone (Studio USB)')
    expect(screen.getByRole('meter')).toHaveAccessibleName('Input level for Microphone (Studio USB)')
  })

  it('separates the active driver from default and named menu inputs and releases on close', async () => {
    const bridge = meterBridge()
    render(<BridgeContext.Provider value={bridge}><MicrophoneSelect /></BridgeContext.Provider>)
    await advance()
    const trigger = screen.getByRole('combobox', { name: 'Microphone' })
    expect(bridge.getMicrophoneLevels).toHaveBeenCalledExactlyOnceWith(false)
    expect(within(trigger).getByRole('meter')).toHaveAttribute('aria-valuenow', '50')
    fireEvent.keyDown(trigger, { key: 'ArrowDown' })
    await advance(100)
    expect(bridge.getMicrophoneLevels).toHaveBeenLastCalledWith(true)
    const option = (name: string) => within(screen.getByRole('option', { name })).getByRole('meter')
    expect(option('System default')).toHaveAttribute('aria-valuenow', '25')
    expect(option('Desk microphone')).toHaveAttribute('aria-valuenow', '100')
    expect(option('USB input')).toHaveAttribute('aria-valuetext', 'Level unavailable')
    expect(option('Desk microphone')).toHaveAttribute('aria-live', 'off')
    fireEvent.keyDown(document, { key: 'Escape' })
    await advance(100)
    expect(bridge.getMicrophoneLevels).toHaveBeenLastCalledWith(false)
  })

  it('keeps updating while recording, decays, and clears a failed sample without blocking', async () => {
    const bridge = meterBridge()
    bridge.getMicrophoneLevels.mockResolvedValueOnce({ selected: 1 }).mockResolvedValueOnce({ selected: 0 })
      .mockRejectedValueOnce(new Error('Unavailable'))
    render(<BridgeContext.Provider value={bridge}><MicrophoneSelect /></BridgeContext.Provider>)
    await advance()
    const meter = screen.getByRole('meter')
    expect(meter).toHaveAttribute('aria-valuenow', '100')
    await act(async () => { await bridge.startRecording() })
    expect(screen.getByRole('combobox')).toBeDisabled()
    await advance(100)
    expect(meter).toHaveAttribute('aria-valuenow', '75')
    await advance(100)
    expect(meter).toHaveAttribute('aria-valuetext', 'Level unavailable')
    await advance(100)
    expect(meter).toHaveAttribute('aria-valuenow', '50')
  })

  it('never labels a staged microphone with the previous driver level', async () => {
    const bridge = meterBridge()
    const control = (active: string) => (
      <BridgeContext.Provider value={bridge}><MicrophoneSelect value="desk" activeValue={active} onChange={vi.fn()} /></BridgeContext.Provider>
    )
    const page = render(control(''))
    await advance(200)
    expect(screen.getByRole('meter')).toHaveAttribute('aria-valuetext', expect.stringMatching(/Save changes/))
    expect(bridge.getMicrophoneLevels).not.toHaveBeenCalled()
    page.rerender(control('desk'))
    await advance()
    expect(screen.getByRole('meter')).toHaveAttribute('aria-valuenow', '50')
  })

  it.each(['independent', 'browser-mock'])('respects microphone ownership for %s', async (owner) => {
    const bridge = meterBridge()
    const status = await bridge.getBackendStatus()
    vi.spyOn(bridge, 'getBackendStatus').mockResolvedValue({
      ...status, owned: false, health: { ...status.health!, backend_owner: owner },
    })
    render(
      <BridgeContext.Provider value={bridge}>
        <BackendStatusProvider><MicrophoneSelect /></BackendStatusProvider>
      </BridgeContext.Provider>,
    )
    await advance(250)
    expect(screen.getByRole('combobox')).toBeEnabled()
    if (owner === 'browser-mock') expect(bridge.getMicrophoneLevels).toHaveBeenCalledWith(false)
    else expect(bridge.getMicrophoneLevels).not.toHaveBeenCalled()
  })

  it('pauses offscreen unless the portalled microphone menu is open', async () => {
    const bridge = meterBridge()
    let intersect!: (visible: boolean) => void
    const disconnect = vi.fn()
    vi.stubGlobal('IntersectionObserver', class {
      constructor(callback: (entries: { isIntersecting: boolean }[]) => void) {
        intersect = (isIntersecting) => act(() => callback([{ isIntersecting }]))
      }
      observe = vi.fn()
      disconnect = disconnect
    })
    const page = render(<BridgeContext.Provider value={bridge}><MicrophoneSelect /></BridgeContext.Provider>)
    await advance(250)
    expect(bridge.getMicrophoneLevels).not.toHaveBeenCalled()
    intersect(true)
    await advance()
    intersect(false)
    await advance(250)
    expect(bridge.getMicrophoneLevels).toHaveBeenCalledExactlyOnceWith(false)
    fireEvent.keyDown(screen.getByRole('combobox'), { key: 'ArrowDown' })
    await advance()
    expect(bridge.getMicrophoneLevels).toHaveBeenLastCalledWith(true)
    fireEvent.keyDown(document, { key: 'Escape' })
    await advance(250)
    expect(bridge.getMicrophoneLevels.mock.calls).toEqual([[false], [true], [false]])
    page.unmount()
    expect(disconnect).toHaveBeenCalled()
  })

  it('stops on hide and disconnect, then resumes when the input becomes available', async () => {
    const bridge = meterBridge()
    const state = await bridge.getState()
    let publish!: Parameters<typeof bridge.onState>[0]
    bridge.onState = (listener) => {
      publish = listener
      listener(state)
      return () => {}
    }
    visible(false)
    render(<BridgeContext.Provider value={bridge}><MicrophoneSelect /></BridgeContext.Provider>)
    await advance(500)
    expect(bridge.getMicrophoneLevels).not.toHaveBeenCalled()
    visible(true)
    await advance()
    expect(bridge.getMicrophoneLevels).toHaveBeenCalledOnce()
    act(() => publish({ ...state, connected: false }))
    await advance(500)
    expect(bridge.getMicrophoneLevels).toHaveBeenCalledOnce()
    act(() => publish(state))
    await advance()
    expect(bridge.getMicrophoneLevels).toHaveBeenCalledTimes(2)
    visible(false)
    await advance(500)
    expect(bridge.getMicrophoneLevels).toHaveBeenCalledTimes(2)
  })

  it.each(['hide', 'unmount'])('queues release after a slow menu read on %s', async (action) => {
    const bridge = meterBridge()
    const page = render(<BridgeContext.Provider value={bridge}><MicrophoneSelect /></BridgeContext.Provider>)
    await advance()
    let resolve!: (levels: Levels) => void
    bridge.getMicrophoneLevels.mockImplementationOnce(() => new Promise<Levels>((done) => { resolve = done }))
    fireEvent.keyDown(screen.getByRole('combobox'), { key: 'ArrowDown' })
    await advance(1000)
    expect(bridge.getMicrophoneLevels.mock.calls).toEqual([[false], [true]])
    if (action === 'hide') visible(false)
    else page.unmount()
    resolve({ desk: 0.5 })
    await advance(1000)
    expect(bridge.getMicrophoneLevels.mock.calls).toEqual([[false], [true], [false]])
  })
})
