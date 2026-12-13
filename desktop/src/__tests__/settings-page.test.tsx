import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import App from '@/App'
import { BridgeContext } from '@/bridge/bridgeContext'
import { createMockBridge } from '@/bridge/mockBridge'
import { SettingsPage } from '@/pages/SettingsPage'
import { ThemeProvider } from '@/theme/theme-provider'

describe('settings page', () => {
  it('saves settings and updates theme controls live', async () => {
    const user = userEvent.setup()
    render(<App />)
    const nav = within(await screen.findByRole('navigation', { name: 'Main navigation' }))

    await user.click(nav.getByRole('button', { name: 'Settings' }))
    await chooseLatestSelectOption(user, 'Appearance', 'Dark')
    await chooseLatestSelectOption(user, 'Theme Preset', 'Blue')
    await user.click(screen.getByRole('button', { name: /save changes/i }))

    expect(document.documentElement.classList.contains('dark')).toBe(true)
    expect(document.documentElement.classList.contains('theme-blue')).toBe(true)
    expect((await screen.findAllByText(/settings saved/i)).length).toBeGreaterThan(0)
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
