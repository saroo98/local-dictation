import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import { BridgeContext } from '@/bridge/bridgeContext'
import { createMockBridge } from '@/bridge/mockBridge'
import type { ModelInfo } from '@/bridge/types'
import { modelFixtures } from '@/fixtures/models'
import { defaultSettings } from '@/fixtures/settings'
import { ModelsPage } from '@/pages/ModelsPage'
import { SettingsPage } from '@/pages/SettingsPage'
import { ThemeProvider } from '@/theme/theme-provider'

const starter: ModelInfo = {
  ...modelFixtures[0], tier: 'Starter English', source_type: 'local', custom: false,
  available: true, repo_id: '', cache_dir: 'bundled-folder', size_text: '42 MB',
  description: 'Included for English-only dictation.',
}

function renderPages(model: ModelInfo | null = starter, selected = defaultSettings.model) {
  const user = userEvent.setup()
  const bridge = createMockBridge()
  const settings = { ...defaultSettings, language: 'Persian', model: selected }
  const subscribe = bridge.onState
  vi.spyOn(bridge, 'onState').mockImplementation((listener) => subscribe((state) => {
    listener({ ...state, activeModel: selected, activeLanguage: settings.language })
  }))
  vi.spyOn(bridge, 'getModels').mockResolvedValue(model ? [model, ...modelFixtures] : modelFixtures)
  vi.spyOn(bridge, 'getSettings').mockResolvedValue(settings)
  const save = vi.spyOn(bridge, 'saveSettings').mockImplementation(async (patch) => ({ ...settings, ...patch }))
  render(<BridgeContext.Provider value={bridge}><ThemeProvider><ModelsPage /><SettingsPage /></ThemeProvider></BridgeContext.Provider>)
  async function select(label: string, name: RegExp) {
    await user.click(await screen.findByLabelText(label))
    await user.click(await screen.findByRole('option', { name }))
  }
  return { user, save, select }
}

describe('optional bundled English model', () => {
  it('shows the installed model and its supplied description without cache actions', async () => {
    renderPages()
    const card = (await screen.findByText('Starter English (42 MB)')).closest<HTMLElement>('[data-testid="model-card"]')!
    expect(card).toHaveTextContent(starter.description)
    expect(card).toHaveTextContent('Installed')
    expect(card).not.toHaveTextContent(starter.cache_dir)
    expect(within(card).queryByRole('button')).not.toBeInTheDocument()
  })

  it('allows a paired model and language change while blocking an incompatible save', async () => {
    const { user, save, select } = renderPages()
    await select('Model', /Starter English/)
    const button = screen.getByRole('button', { name: 'Save changes' })
    expect(screen.getByRole('alert')).toHaveTextContent(/Starter English.*English \(US\)/)
    expect(button).toBeDisabled()
    expect(screen.getByLabelText('Model')).toBeEnabled()
    expect(screen.getByLabelText('Input Language')).toBeEnabled()
    await select('Input Language', /Auto Detect/)
    await user.click(button)
    expect(save).not.toHaveBeenCalled()
    await select('Input Language', /English \(US\)/)
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    await user.click(button)
    expect(save).toHaveBeenCalledExactlyOnceWith({ model: starter.tier, language: 'English (US)' }, { recover: true })
    await select('Input Language', /Arabic/)
    expect(button).toBeDisabled()
    await select('Model', /Balanced/)
    expect(button).toBeEnabled()
  })

  it('explains CPU use and blocks explicit CUDA only for the bundled starter', async () => {
    const { user, save, select } = renderPages(starter, starter.tier)
    await select('Input Language', /English \(US\)/)
    const button = screen.getByRole('button', { name: 'Save changes' })
    expect(screen.getByLabelText('Device')).toHaveTextContent('Auto (CPU)')
    expect(button).toBeEnabled()
    await select('Device', /^CUDA/)
    expect(screen.getByRole('alert')).toHaveTextContent(/Starter English.*Auto or CPU only/)
    await user.click(button)
    expect(save).not.toHaveBeenCalled()
    await select('Device', /CPU only/)
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    await user.click(button)
    expect(save).toHaveBeenCalledExactlyOnceWith({ language: 'English (US)', device_mode: 'cpu' }, { recover: true })
  })

  it('preserves a custom folder of the same name and its language and device options', async () => {
    const { user, save, select } = renderPages({ ...starter, custom: true, description: 'Custom multilingual model' })
    const card = (await screen.findByText('Starter English (42 MB)')).closest<HTMLElement>('[data-testid="model-card"]')!
    expect(within(card).getByRole('button', { name: 'Open folder' })).toBeEnabled()
    expect(within(card).getByRole('button', { name: 'Copy path' })).toBeEnabled()
    await select('Model', /Starter English/)
    await select('Device', /^CUDA/)
    await user.click(screen.getByRole('button', { name: 'Save changes' }))
    expect(save).toHaveBeenCalledExactlyOnceWith({ model: starter.tier, device_mode: 'cuda' }, { recover: true })
  })

  it('keeps an unavailable saved starter visible until a replacement is selected', async () => {
    const { select } = renderPages(null, starter.tier)
    expect(await screen.findByText('Starter English (unavailable)')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Save changes' })).toBeDisabled()
    await select('Model', /Balanced/)
    expect(screen.getByRole('button', { name: 'Save changes' })).toBeEnabled()
    expect(screen.queryByText(/Starter English/)).not.toBeInTheDocument()
  })

  it('allows legacy Auto Detect with Ultra Fast English', async () => {
    const { select } = renderPages()
    await select('Model', /Ultra Fast English/)
    const button = screen.getByRole('button', { name: 'Save changes' })
    expect(button).toBeDisabled()
    await select('Input Language', /Auto Detect/)
    expect(button).toBeEnabled()
  })

  it('allows unrelated edits for existing Ultra Fast English users', async () => {
    const { user, save } = renderPages(null, 'Ultra Fast English')
    await user.type(await screen.findByLabelText('Save Location'), 'output')
    await user.click(screen.getByRole('button', { name: 'Save changes' }))
    expect(save).toHaveBeenCalledExactlyOnceWith({ save_location: 'output' }, { recover: true })
  })
})
