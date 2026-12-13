import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import App from '@/App'
import { BridgeContext } from '@/bridge/bridgeContext'
import { createMockBridge } from '@/bridge/mockBridge'
import { ModelsPage } from '@/pages/ModelsPage'

describe('models page', () => {
  it('switches model order and exposes mock actions', async () => {
    const user = userEvent.setup()
    render(<App />)
    const nav = within(await screen.findByRole('navigation', { name: 'Main navigation' }))

    await user.click(nav.getByRole('button', { name: 'Models' }))
    expect(screen.getAllByTestId('model-card')[0]).toHaveTextContent('Ultra Fast English')

    await user.click(screen.getByRole('button', { name: /accuracy order/i }))
    expect(screen.getAllByTestId('model-card')[0]).toHaveTextContent('High Accuracy')
    expect(screen.getByRole('button', { name: /add custom model/i })).toBeInTheDocument()
  })

  it('reorders loaded models without rescanning local files', async () => {
    const user = userEvent.setup()
    const bridge = createMockBridge()
    const getModels = vi.spyOn(bridge, 'getModels')
    render(<BridgeContext.Provider value={bridge}><ModelsPage /></BridgeContext.Provider>)
    await screen.findAllByTestId('model-card')
    await user.click(screen.getByRole('button', { name: 'Accuracy order' }))
    expect(screen.getAllByTestId('model-card')[0]).toHaveTextContent('High Accuracy')
    await user.click(screen.getByRole('button', { name: 'Speed order' }))
    expect(screen.getAllByTestId('model-card')[0]).toHaveTextContent('Ultra Fast English')
    expect(getModels).toHaveBeenCalledOnce()
  })
})
