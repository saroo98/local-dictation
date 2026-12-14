import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import App from '@/App'
import { BridgeContext } from '@/bridge/bridgeContext'
import { createMockBridge } from '@/bridge/mockBridge'
import { SettingsPage } from '@/pages/SettingsPage'
import { ThemeProvider } from '@/theme/theme-provider'

describe('settings page', () => {
  beforeEach(() => { localStorage.clear() })
  it('keeps microphone changes pending until Save and clears the reminder on revert', async () => {
    const user = userEvent.setup()
    const bridge = createMockBridge()
    bridge.listMicrophones = async () => [{ id: 'desk', name: 'Desk microphone' }]
    const save = vi.spyOn(bridge, 'saveSettings')
    render(<BridgeContext.Provider value={bridge}><ThemeProvider><SettingsPage /></ThemeProvider></BridgeContext.Provider>)
    await screen.findByLabelText('Microphone')
    const button = screen.getByRole('button', { name: 'Save changes' })
    expect(button.parentElement).toHaveClass('sticky', 'bottom-0')
    await chooseLatestSelectOption(user, 'Microphone', 'Desk microphone')
    expect(screen.getByText('Unsaved changes')).toBeInTheDocument()
    await chooseLatestSelectOption(user, 'Microphone', 'System default')
    expect(screen.queryByText('Unsaved changes')).not.toBeInTheDocument()
    await chooseLatestSelectOption(user, 'Microphone', 'Desk microphone')
    expect(save).not.toHaveBeenCalled()
    await user.click(button)
    expect(save).toHaveBeenCalledExactlyOnceWith({ microphone: 'desk' }, { recover: true })
    expect(await screen.findByText('Settings saved')).toBeInTheDocument()
  })

  it('saves settings and updates theme controls live', async () => {
    const user = userEvent.setup()
    render(<App />)
    const nav = within(await screen.findByRole('navigation', { name: 'Main navigation' }))

    await user.click(nav.getByRole('button', { name: 'Settings' }))
    await chooseLatestSelectOption(user, 'Appearance', 'Dark')
    await chooseLatestSelectOption(user, 'Theme Preset', 'Blue')
    expect(screen.getByRole('button', { name: /save changes/i })).toBeDisabled()
    await user.type(screen.getByLabelText('Save Location'), 'output')
    await user.click(screen.getByRole('button', { name: /save changes/i }))

    expect(document.documentElement.classList.contains('dark')).toBe(true)
    expect(document.documentElement.classList.contains('theme-blue')).toBe(true)
    expect((await screen.findAllByText(/settings saved/i)).length).toBeGreaterThan(0)
  })

  it('protects a draft when navigating away and focuses the model from Models', async () => {
    const user = userEvent.setup()
    render(<App />)
    const nav = within(await screen.findByRole('navigation'))
    await user.click(nav.getByText('Models'))
    await user.click(screen.getByRole('button', { name: 'Choose model' }))
    expect(await screen.findByLabelText('Model')).toHaveFocus()
    await user.clear(screen.getByLabelText('Save Location'))
    await user.type(screen.getByLabelText('Save Location'), 'draft')
    await user.click(nav.getByText('History'))
    await user.click(screen.getByText('Stay'))
    expect(screen.getByLabelText('Save Location')).toHaveValue('draft')
    await user.click(nav.getByText('History'))
    await user.click(screen.getByText('Discard changes'))
    expect(await screen.findByLabelText('Search transcripts')).toBeVisible()
  })

  it('retries unavailable model choices and reuses them after changing order', async () => {
    const user = userEvent.setup()
    const bridge = createMockBridge()
    const getModels = vi.spyOn(bridge, 'getModels').mockRejectedValueOnce(new Error('Model list unavailable'))
    render(<BridgeContext.Provider value={bridge}><ThemeProvider><SettingsPage /></ThemeProvider></BridgeContext.Provider>)
    await user.type(await screen.findByLabelText('Save Location'), 'exports')
    await user.click(await screen.findByRole('button', { name: 'Retry models' }))
    expect(screen.getByLabelText('Save Location')).toHaveValue('exports')
    await chooseLatestSelectOption(user, 'Model Order', 'Accuracy')
    await user.click(screen.getByLabelText('Model'))
    expect((await screen.findAllByRole('option'))[0]).toHaveTextContent('High Accuracy')
    expect(getModels).toHaveBeenCalledTimes(2)
  })

  it('explains how to load the installed model when it is already selected', async () => {
    const bridge = createMockBridge()
    const initial = { ...await bridge.getState(), recording_ready: false }
    vi.spyOn(bridge, 'onState').mockImplementation((listener) => {
      listener(initial)
      return () => {}
    })
    render(<BridgeContext.Provider value={bridge}><ThemeProvider><SettingsPage /></ThemeProvider></BridgeContext.Provider>)
    expect(await screen.findByText(/Retry resources on Models/)).toBeInTheDocument()
    const user = userEvent.setup()
    await user.click(screen.getByLabelText('Model'))
    await user.click(await screen.findByText('Fast'))
    expect(screen.queryByText(/Retry resources on Models/)).not.toBeInTheDocument()
  })
})

async function chooseLatestSelectOption(
  user: ReturnType<typeof userEvent.setup>,
  label: string,
  option: string,
) {
  const triggers = screen.getAllByLabelText(label)
  const trigger = triggers.at(-1)
  expect(trigger).toBeDefined()
  await user.click(trigger!)
  await user.click(await screen.findByRole('option', { name: option }))
}
