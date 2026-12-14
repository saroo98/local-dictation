import { act, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import App from '@/App'
import { BridgeContext } from '@/bridge/bridgeContext'
import { createMockBridge } from '@/bridge/mockBridge'
import { HistoryPage } from '@/pages/HistoryPage'

describe('history page', () => {
  it('defaults to Cancel and counts every entry when search hides all but one', async () => {
    const user = userEvent.setup()
    const bridge = createMockBridge()
    const entries = await bridge.getHistory()
    const clear = vi.spyOn(bridge, 'clearHistory')
    render(<BridgeContext.Provider value={bridge}><HistoryPage /></BridgeContext.Provider>)
    await user.type(await screen.findByLabelText('Search transcripts'), 'stand-up')
    await user.click(screen.getByRole('button', { name: 'Clear all history' }))
    expect(screen.getByRole('alertdialog')).toHaveTextContent(`all ${entries.length} saved transcripts`)
    expect(screen.getByRole('button', { name: 'Cancel' })).toHaveFocus()
    await user.keyboard('{Enter}')
    expect(clear).not.toHaveBeenCalled()
    expect(await bridge.getHistory()).toEqual(entries)
    await user.type(screen.getByLabelText('Search transcripts'), 'xyz')
    await user.click(screen.getByRole('button', { name: 'Reset search' }))
    expect(screen.getAllByRole('button', { name: /Copy transcript/ })).toHaveLength(entries.length)
  })

  it('cannot confirm an old count after another transcription finishes', async () => {
    const bridge = createMockBridge()
    const state = await bridge.getState()
    let notify!: Parameters<typeof bridge.onState>[0]
    vi.spyOn(bridge, 'onState').mockImplementation((listener) => {
      notify = listener
      listener(state)
      return () => {}
    })
    const clear = vi.spyOn(bridge, 'clearHistory')
    render(<BridgeContext.Provider value={bridge}><HistoryPage /></BridgeContext.Provider>)
    await screen.findByText(/project update/i)
    await userEvent.setup().click(screen.getByText('Clear all history'))
    await act(async () => { notify({ ...state, history_revision: 1 }) })
    expect(screen.getByText('Confirm clear')).toBeDisabled()
    expect(clear).not.toHaveBeenCalled()
  })

  it('filters rows and copies transcript text', async () => {
    const user = userEvent.setup()
    const writeText = vi.spyOn(navigator.clipboard, 'writeText').mockResolvedValue(undefined)
    render(<App />)
    const nav = within(await screen.findByRole('navigation', { name: 'Main navigation' }))

    await user.click(nav.getByRole('button', { name: 'History' }))
    await user.type(screen.getByPlaceholderText(/search transcripts/i), 'stand-up')

    expect(screen.getByText(/team stand-up/i)).toBeInTheDocument()
    expect(screen.queryByText(/project update/i)).not.toBeInTheDocument()

    await user.click(screen.getAllByRole('button', { name: /copy transcript/i })[0])
    expect(writeText).toHaveBeenCalledWith('Join the team stand-up at 9 AM tomorrow.')
  })

  it('removes cleared transcripts even when the next read fails', async () => {
    const bridge = createMockBridge()
    const history = vi.spyOn(bridge, 'getHistory')
    render(<BridgeContext.Provider value={bridge}><HistoryPage /></BridgeContext.Provider>)
    expect(await screen.findByText(/project update/i)).toBeInTheDocument()
    history.mockRejectedValue(new Error('Refresh failed'))
    await userEvent.setup().click(screen.getByRole('button', { name: 'Clear all history' }))
    await userEvent.setup().click(screen.getByRole('button', { name: 'Confirm clear' }))
    expect(await screen.findByText('Refresh failed')).toBeInTheDocument()
    expect(screen.queryByText(/project update/i)).not.toBeInTheDocument()
    expect(history).toHaveBeenCalledTimes(2)
  })

  it('does not offer old copies when a restarted backend reuses the history revision', async () => {
    const bridge = createMockBridge()
    const state = await bridge.getState()
    let notify!: Parameters<typeof bridge.onState>[0]
    vi.spyOn(bridge, 'onState').mockImplementation((listener) => {
      notify = listener
      listener(state)
      return () => {}
    })
    let fail!: (error: Error) => void
    const history = vi.spyOn(bridge, 'getHistory')
    render(<BridgeContext.Provider value={bridge}><HistoryPage /></BridgeContext.Provider>)
    await screen.findByText(/project update/i)
    history.mockImplementationOnce(() => new Promise((_, reject) => { fail = reject }))
    act(() => notify({ ...state, connected: false }))
    act(() => notify(state))
    expect(history).toHaveBeenCalledTimes(2)
    expect(screen.queryByText(/project update/i)).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /copy transcript/i })).not.toBeInTheDocument()
    await act(async () => { fail(new Error('History unavailable')) })
    expect(screen.getByRole('alert')).toHaveTextContent('History unavailable')
    expect(screen.queryByRole('button', { name: /copy transcript/i })).not.toBeInTheDocument()
  })

  it('ignores a late history read from before a successful Clear without a new state snapshot', async () => {
    const bridge = createMockBridge()
    const entries = await bridge.getHistory()
    let finishRead!: (rows: typeof entries) => void
    let finishClear!: () => void
    vi.spyOn(bridge, 'getHistory').mockResolvedValueOnce(entries)
      .mockImplementationOnce(() => new Promise((resolve) => { finishRead = resolve }))
    vi.spyOn(bridge, 'clearHistory').mockImplementation(() => new Promise((resolve) => { finishClear = resolve }))
    render(<BridgeContext.Provider value={bridge}><HistoryPage /></BridgeContext.Provider>)
    await screen.findByText(/project update/i)
    await userEvent.setup().click(screen.getByRole('button', { name: 'Clear all history' }))
    await userEvent.setup().click(screen.getByRole('button', { name: 'Confirm clear' }))
    for (const hidden of [true, false]) {
      act(() => {
        Object.defineProperty(document, 'hidden', { configurable: true, value: hidden })
        document.dispatchEvent(new Event('visibilitychange'))
      })
    }
    await act(async () => { finishClear() })
    await act(async () => { finishRead(entries) })
    expect(screen.queryByText(/project update/i)).not.toBeInTheDocument()
    expect(screen.getByText(/No transcripts yet/i)).toBeInTheDocument()
  })

  it('disables exports for empty history while keeping them available for filtered-out transcripts', async () => {
    const user = userEvent.setup()
    const bridge = createMockBridge()
    render(<BridgeContext.Provider value={bridge}><HistoryPage /></BridgeContext.Provider>)
    await screen.findByText(/project update/i)
    await user.type(screen.getByLabelText('Search transcripts'), 'unmatched')
    const exports = screen.getAllByRole('button', { name: /^Export / })
    expect(exports).toHaveLength(2)
    expect(screen.queryByText(/project update/i)).not.toBeInTheDocument()
    exports.forEach((button) => expect(button).toBeEnabled())
    await user.click(screen.getByRole('button', { name: 'Clear all history' }))
    await userEvent.setup().click(screen.getByRole('button', { name: 'Confirm clear' }))
    await screen.findByText(/No transcripts yet/i)
    exports.forEach((button) => expect(button).toBeDisabled())
  })

  it.each([
    { connected: false, connection_error: 'Disconnected' },
    { connected: true, history_error: 'Corrupt history' },
  ])('does not show a loading or empty message alongside an error (%o)', async (failure) => {
    const bridge = createMockBridge()
    const state = { ...await bridge.getState(), ...failure }
    vi.spyOn(bridge, 'onState').mockImplementation((listener) => { listener(state); return () => {} })
    vi.spyOn(bridge, 'getHistory').mockResolvedValue([])
    render(<BridgeContext.Provider value={bridge}><HistoryPage /></BridgeContext.Provider>)
    expect(await screen.findByRole('alert')).toHaveTextContent(/Disconnected|Corrupt history/)
    expect(screen.queryByText(/Loading history|No transcripts match/i)).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Export TXT' })).toBeDisabled()
  })

  it('reads once when shown after hidden history changes', async () => {
    const bridge = createMockBridge()
    const history = vi.spyOn(bridge, 'getHistory')
    const hide = () => {
      Object.defineProperty(document, 'hidden', { configurable: true, value: true })
      document.dispatchEvent(new Event('visibilitychange'))
    }
    try {
      hide()
      render(<BridgeContext.Provider value={bridge}><HistoryPage /></BridgeContext.Provider>)
      await act(async () => { await bridge.clearHistory() })
      expect(history).not.toHaveBeenCalled()
      await act(async () => {
        Object.defineProperty(document, 'hidden', { configurable: true, value: false })
        document.dispatchEvent(new Event('visibilitychange'))
      })
      expect(history).toHaveBeenCalledOnce()
    } finally {
      Object.defineProperty(document, 'hidden', { configurable: true, value: false })
    }
  })
})
