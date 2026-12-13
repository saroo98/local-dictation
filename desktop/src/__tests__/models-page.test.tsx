import { act, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import App from '@/App'
import { BridgeContext } from '@/bridge/bridgeContext'
import { createMockBridge } from '@/bridge/mockBridge'
import { modelFixtures } from '@/fixtures/models'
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

  it('offers explicit recovery after the selected model finishes downloading', async () => {
    const user = userEvent.setup()
    const bridge = createMockBridge()
    const initial = { ...await bridge.getState(), recording_ready: false }
    const selected = modelFixtures.find((model) => model.tier === initial.activeModel)!
    let publish!: Parameters<typeof bridge.onState>[0]
    vi.spyOn(bridge, 'onState').mockImplementation((listener) => {
      publish = listener
      listener(initial)
      return () => {}
    })
    vi.spyOn(bridge, 'getModels').mockResolvedValueOnce([{ ...selected, available: false }]).mockResolvedValue([selected])
    vi.spyOn(bridge, 'downloadModel').mockResolvedValue(undefined)
    const retry = vi.spyOn(bridge, 'retryResources').mockResolvedValue(undefined)
    render(<BridgeContext.Provider value={bridge}><ModelsPage /></BridgeContext.Provider>)
    const download = await screen.findByRole('button', { name: 'Download' })
    expect(screen.queryByRole('button', { name: 'Retry resources' })).not.toBeInTheDocument()
    await user.click(download)
    const button = await screen.findByRole('button', { name: 'Retry resources' })
    expect(retry).not.toHaveBeenCalled()
    await user.click(button)
    expect(retry).toHaveBeenCalledOnce()
    act(() => publish({ ...initial, loading: true }))
    expect(button).toBeDisabled()
    act(() => publish({ ...initial, error: 'Microphone disconnected' }))
    expect(screen.getByRole('alert')).toHaveTextContent('Microphone disconnected')
    expect(button).toBeEnabled()
    act(() => publish({ ...initial, recording_ready: true }))
    expect(button).not.toBeInTheDocument()
  })

  it('rechecks an offline local folder without offering to download it', async () => {
    const bridge = createMockBridge()
    const local = { ...modelFixtures[0], source_type: 'local' as const, repo_id: '', custom: true }
    vi.spyOn(bridge, 'getModels').mockResolvedValueOnce([local]).mockResolvedValue([{ ...local, available: true }])
    render(<BridgeContext.Provider value={bridge}><ModelsPage /></BridgeContext.Provider>)
    expect(await screen.findByText('Folder unavailable')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Download' })).not.toBeInTheDocument()
    await userEvent.setup().click(screen.getByRole('button', { name: 'Check folders again' }))
    expect(await screen.findByText('Installed')).toBeInTheDocument()
    expect(screen.queryByText('Folder unavailable')).not.toBeInTheDocument()
  })
})
