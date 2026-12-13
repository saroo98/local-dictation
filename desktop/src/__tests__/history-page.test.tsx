import { act, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import App from '@/App'
import { BridgeContext } from '@/bridge/bridgeContext'
import { createMockBridge } from '@/bridge/mockBridge'
import { HistoryPage } from '@/pages/HistoryPage'

describe('history page', () => {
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
    await userEvent.setup().click(screen.getByRole('button', { name: 'Clear' }))
    expect(await screen.findByText('Refresh failed')).toBeInTheDocument()
    expect(screen.queryByText(/project update/i)).not.toBeInTheDocument()
    expect(history).toHaveBeenCalledTimes(2)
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
