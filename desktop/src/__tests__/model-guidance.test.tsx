import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import { BackendStatusProvider } from '@/bridge/BackendStatusProvider'
import { BridgeContext } from '@/bridge/bridgeContext'
import { createMockBridge } from '@/bridge/mockBridge'
import { ModelCard } from '@/components/models/ModelCard'
import { modelFixtures } from '@/fixtures/models'
import { HelpAboutPage } from '@/pages/HelpAboutPage'
import { RecordingPage } from '@/pages/RecordingPage'
import { SettingsPage } from '@/pages/SettingsPage'
import { ThemeProvider } from '@/theme/theme-provider'

describe('model guidance', () => {
  it('lists the language and device required for Starter English', () => {
    const model = { ...modelFixtures[0], tier: 'Starter English', source_type: 'local' as const, available: true }
    render(<ModelCard model={model} onCopyPath={vi.fn()} onOpenFolder={vi.fn()} onDownload={vi.fn()} />)
    expect(screen.getByTestId('model-card')).toHaveTextContent(/English \(US\).*Auto or CPU/)
  })

  it('explains how to install a missing model before switching to it', async () => {
    const user = userEvent.setup()
    const bridge = createMockBridge()
    render(<BridgeContext.Provider value={bridge}><ThemeProvider><SettingsPage /></ThemeProvider></BridgeContext.Provider>)
    await user.click(await screen.findByLabelText('Model'))
    await user.click(await screen.findByRole('option', { name: /Compact Multilingual/ }))
    expect(screen.getByText(/Download Compact Multilingual on Models/)).toBeInTheDocument()
    await user.click(screen.getByLabelText('Model'))
    await user.click(await screen.findByRole('option', { name: /Balanced/ }))
    expect(screen.queryByText(/Download Compact Multilingual/)).not.toBeInTheDocument()
  })

  it('keeps the live model in Help and hides the previous device until health catches up', async () => {
    const bridge = createMockBridge()
    const status = await bridge.getBackendStatus()
    vi.spyOn(bridge, 'getBackendStatus').mockResolvedValue({
      ...status, health: { ...status.health!, model: 'Fast', device: 'cuda' },
    })
    render(<BridgeContext.Provider value={bridge}><BackendStatusProvider><HelpAboutPage /></BackendStatusProvider></BridgeContext.Provider>)
    expect(await screen.findByText('Balanced')).toBeInTheDocument()
    expect(screen.queryByText('cuda')).not.toBeInTheDocument()
  })

  it('waits for transcription to finish before offering a recording resource retry', async () => {
    const bridge = createMockBridge()
    const state = { ...await bridge.getState(), recording_ready: false, transcribing: true }
    vi.spyOn(bridge, 'onState').mockImplementation((listener) => {
      listener(state)
      return () => {}
    })
    render(<BridgeContext.Provider value={bridge}><RecordingPage /></BridgeContext.Provider>)
    expect(await screen.findByRole('button', { name: 'Retry resources' })).toBeDisabled()
  })
})
