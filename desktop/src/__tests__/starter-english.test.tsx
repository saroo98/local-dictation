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

const turbo: ModelInfo = {
  ...starter, tier: 'Turbo Q5', model_name: 'turbo', size_text: '512 MB',
  cache_dir: 'turbo-folder', description: 'Local multilingual model.',
}

function renderPages(model: ModelInfo | null = starter, selected = defaultSettings.model, customModels = defaultSettings.custom_models) {
  const user = userEvent.setup()
  const bridge = createMockBridge()
  const settings = { ...defaultSettings, language: 'Persian', model: selected, custom_models: customModels }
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

it('allows Auto to use installed AMD weights without asking for another download', async () => {
  const { select } = renderPages({ ...turbo, available: false, amd_available: true, auto_amd: true })
  await select('Model', /Turbo Q5/)
  expect(screen.queryByText(/Restore the Turbo Q5/)).not.toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Save changes' })).toBeEnabled()
})

describe('TinyASR packs', () => {
  it('offers full precision only for English and Kurdish and exposes Kurdish scripts', async () => {
    const { select } = renderPages()
    await select('Model', /TinyASR English Full/)
    expect(screen.getByText(/Choose English \(US\) or Auto Detect/)).toBeInTheDocument()
    expect(screen.getAllByText(/Full precision \(FP32\)/)).toHaveLength(2)
    await select('Model', /TinyASR Kurdish Full/)
    await select('Input Language', /Sorani/)
    expect(screen.getByLabelText('Input Language')).toHaveTextContent('Kurdish (Sorani)')
    await select('Model', /TinyASR Kurdish \(/)
    expect(screen.getByLabelText('Input Language')).toHaveTextContent('Kurdish (Sorani)')
    await select('Input Language', /Kurmanji/)
    expect(screen.getByLabelText('Input Language')).toHaveTextContent('Kurdish (Kurmanji)')
    await select('Model', /Balanced/)
    expect(screen.getByText(/Choose Kurdish or another input language/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Save changes' })).toBeDisabled()
  })

  it('offers the download and guides incompatible languages before saving', async () => {
    const { select } = renderPages()
    const card = (await screen.findByText(/TinyASR Arabic \(/)).closest<HTMLElement>('[data-testid="model-card"]')!
    expect(within(card).getByRole('button', { name: 'Download' })).toBeEnabled()
    await select('Model', /TinyASR Arabic/)
    expect(screen.getByText(/Choose Arabic or Auto Detect/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Save changes' })).toBeDisabled()
  })
})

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
    expect(screen.getByRole('alert')).toHaveTextContent(/Starter English.*Auto.*CPU only or AMD GPU/)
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

describe('AMD options', () => {
  it('saves an installed AMD-only Turbo model and shows the AMD size', async () => {
    const { user, select, save } = renderPages({ ...turbo, available: false, amd_available: true, amd_size_text: '600 MB' })
    await select('Model', /Turbo Q5/)
    const button = screen.getByRole('button', { name: 'Save changes' })
    expect(button).toBeDisabled()
    expect(screen.getByRole('alert')).toHaveTextContent(/Choose AMD GPU/)
    await select('Device', /AMD GPU/)
    expect(screen.getByLabelText('Model')).toHaveTextContent('600 MB')
    await user.click(button)
    expect(save).toHaveBeenCalledExactlyOnceWith({ model: turbo.tier, device_mode: 'amd' }, { recover: true })
  })

  it('explains a missing AMD download and recovers when switching back', async () => {
    const { select } = renderPages({ ...turbo, amd_available: false })
    await select('Model', /Turbo Q5/)
    await select('Device', /AMD GPU/)
    const button = screen.getByRole('button', { name: 'Save changes' })
    expect(button).toBeDisabled()
    expect(screen.getByRole('alert')).toHaveTextContent(/Download for AMD on Models/)
    await select('Device', /CUDA \(NVIDIA/)
    expect(button).toBeEnabled()
  })

  it('keeps custom CTranslate2 models off AMD even if the device was selected first', async () => {
    const { user, select } = renderPages({ ...turbo, custom: true })
    await select('Device', /AMD GPU/)
    await select('Model', /Turbo Q5/)
    expect(screen.getByRole('button', { name: 'Save changes' })).toBeDisabled()
    expect(screen.getByRole('alert')).toHaveTextContent(/Custom models/)
    await user.click(screen.getByLabelText('Device'))
    expect(await screen.findByRole('option', { name: 'AMD GPU' })).toHaveAttribute('aria-disabled', 'true')
  })
})

describe('Turbo Q5 add-on', () => {
  it('shows the installed add-on without folder controls and uses CUDA for Auto in Persian', async () => {
    const { user, save, select } = renderPages(turbo)
    const card = (await screen.findByText('Turbo Q5 (512 MB)')).closest<HTMLElement>('[data-testid="model-card"]')!
    expect(card).toHaveTextContent('Installed')
    expect(card).toHaveTextContent('NVIDIA GPU')
    expect(card).not.toHaveTextContent(turbo.cache_dir)
    expect(within(card).queryByRole('button')).not.toBeInTheDocument()
    await select('Model', /Turbo Q5/)
    expect(screen.getByLabelText('Input Language')).toHaveTextContent('Persian')
    expect(screen.getByLabelText('Device')).toHaveTextContent('Auto (CUDA only)')
    expect(screen.getByText(/no CPU fallback/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Save changes' }))
    expect(save).toHaveBeenCalledExactlyOnceWith({ model: turbo.tier }, { recover: true })
  })

  it('blocks inherited CPU mode while allowing a switch to CUDA or another model', async () => {
    const { user, select, save } = renderPages(turbo)
    await select('Device', /CPU only/)
    await select('Model', /Turbo Q5/)
    const button = screen.getByRole('button', { name: 'Save changes' })
    expect(button).toBeDisabled()
    expect(screen.getByRole('alert')).toHaveTextContent(/NVIDIA GPU.*Auto or CUDA.*AMD GPU/)
    await select('Model', /Balanced/)
    expect(button).toBeEnabled()
    expect(screen.getByLabelText('Device')).toHaveTextContent('CPU only')
    await select('Model', /Turbo Q5/)
    await user.click(screen.getByLabelText('Device'))
    expect(await screen.findByRole('option', { name: 'CPU only' })).toHaveAttribute('aria-disabled', 'true')
    await user.click(screen.getByRole('option', { name: /^CUDA/ }))
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    await user.click(button)
    expect(save).toHaveBeenCalledExactlyOnceWith({ model: turbo.tier, device_mode: 'cuda' }, { recover: true })
  })

  it('keeps folder controls and CPU mode for a custom model with the same name', async () => {
    const { user, select, save } = renderPages({ ...turbo, custom: true })
    const card = (await screen.findByText('Turbo Q5 (512 MB)')).closest<HTMLElement>('[data-testid="model-card"]')!
    expect(within(card).getByRole('button', { name: 'Open folder' })).toBeEnabled()
    expect(within(card).getByRole('button', { name: 'Copy path' })).toBeEnabled()
    await select('Model', /Turbo Q5/)
    await select('Device', /CPU only/)
    await user.click(screen.getByRole('button', { name: 'Save changes' }))
    expect(save).toHaveBeenCalledExactlyOnceWith({ model: turbo.tier, device_mode: 'cpu' }, { recover: true })
  })

  it('honors an existing custom registration even when its folder is absent from the model list', async () => {
    const { user, save, select } = renderPages(null, turbo.tier, [{ name: turbo.tier, source: 'custom-folder' }])
    await screen.findByText('Turbo Q5 (unavailable)')
    expect(screen.queryByText(/Restore the Turbo Q5 add-on/)).not.toBeInTheDocument()
    await select('Device', /CPU only/)
    await user.click(screen.getByRole('button', { name: 'Save changes' }))
    expect(save).toHaveBeenCalledExactlyOnceWith({ device_mode: 'cpu' }, { recover: true })
  })

  it.each([false, true])('guides replacement of a missing add-on (listed=%s)', async (listed) => {
    const { user, save, select } = renderPages(listed ? { ...turbo, available: false } : null, turbo.tier)
    expect(await screen.findByText('Turbo Q5 (unavailable)')).toBeInTheDocument()
    expect(screen.getByText(/Restore the Turbo Q5 add-on or choose another installed model/)).toBeInTheDocument()
    await select('Model', /Balanced/)
    expect(screen.queryByText(/Turbo Q5/)).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Save changes' }))
    expect(save).toHaveBeenCalledExactlyOnceWith({ model: 'Balanced' }, { recover: true })
  })
})
