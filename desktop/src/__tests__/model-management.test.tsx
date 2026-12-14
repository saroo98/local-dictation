import { act, fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterAll, beforeAll, describe, expect, it, vi } from 'vitest'

import { BridgeContext } from '@/bridge/bridgeContext'
import { createMockBridge } from '@/bridge/mockBridge'
import type { Bridge, ModelInfo } from '@/bridge/types'
import { modelFixtures } from '@/fixtures/models'
import { ModelsPage } from '@/pages/ModelsPage'

// jsdom has the native dialog element, but lacks its top-layer methods.
const dialog = HTMLDialogElement.prototype
const mockDialog = !dialog.showModal
beforeAll(() => {
  if (!mockDialog) return
  dialog.showModal = function () { this.open = true }
  dialog.close = function () { this.open = false }
})
afterAll(() => {
  if (!mockDialog) return
  Reflect.deleteProperty(dialog, 'showModal')
  Reflect.deleteProperty(dialog, 'close')
})

const fast: ModelInfo = { ...modelFixtures[1], removable: true, amd_available: true, amd_size_text: '190 MB' }
const starter: ModelInfo = { ...fast, tier: 'Starter English', source_type: 'local', repo_id: '', amd_size_text: undefined }
const turbo: ModelInfo = { ...starter, tier: 'Turbo Q5', amd_size_text: '550 MB' }

function renderModels(...models: ModelInfo[]) {
  const getModels = vi.fn<Bridge['getModels']>().mockResolvedValue(models)
  const remove = vi.fn<NonNullable<Bridge['deleteModel']>>().mockResolvedValue(undefined)
  const download = vi.fn<Bridge['downloadModel']>().mockResolvedValue(undefined)
  const bridge = { ...createMockBridge(), getModels, deleteModel: remove, downloadModel: download }
  render(<BridgeContext.Provider value={bridge}><ModelsPage /></BridgeContext.Provider>)
  return { user: userEvent.setup(), getModels, remove, download }
}

describe('model deletion', () => {
  it('names the shared cache, revisions and AMD files, defaults to Cancel, and accepts Escape', async () => {
    const { user, remove } = renderModels(fast)
    const trigger = await screen.findByRole('button', { name: 'Delete Fast' })
    await user.click(trigger)
    const confirmation = screen.getByRole('alertdialog', { name: 'Delete Fast?' })
    expect(confirmation).toHaveAccessibleDescription(/all.*revisions.*shared Hugging Face cache.*AMD/i)
    expect(confirmation).toHaveTextContent(fast.repo_id)
    expect(within(confirmation).getByRole('button', { name: 'Cancel' })).toHaveFocus()
    await user.keyboard('{Enter}')
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    await user.click(trigger)
    fireEvent(screen.getByRole('alertdialog'), new Event('cancel', { cancelable: true }))
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    expect(remove).not.toHaveBeenCalled()
  })

  it('sends just the model name once, prevents dismissal while busy and reloads after success', async () => {
    const { user, remove, getModels } = renderModels(fast)
    let finish!: () => void
    remove.mockImplementationOnce(() => new Promise<void>((resolve) => { finish = resolve }))
    await user.click(await screen.findByRole('button', { name: 'Delete Fast' }))
    const confirmation = screen.getByRole('alertdialog')
    const confirm = within(confirmation).getByRole('button', { name: 'Delete model' })
    await user.dblClick(confirm)
    expect(remove.mock.calls).toEqual([['Fast']])
    expect(confirmation).toHaveAttribute('aria-busy', 'true')
    expect(within(confirmation).getByRole('button', { name: 'Cancel' })).toBeDisabled()
    expect(fireEvent(confirmation, new Event('cancel', { cancelable: true }))).toBe(false)
    expect(confirmation).toBeInTheDocument()
    getModels.mockResolvedValue([{ ...fast, available: false, amd_available: false, removable: false }])
    await act(async () => finish())
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Delete Fast' })).not.toBeInTheDocument()
    expect(getModels).toHaveBeenCalledTimes(2)
    expect(screen.getByRole('button', { name: 'Download' })).toBeEnabled()
    expect(screen.getByRole('button', { name: 'Download for AMD' })).toBeEnabled()
  })

  it('keeps a native rejection visible and allows cancellation without losing the model', async () => {
    const { user, remove } = renderModels(fast)
    remove.mockRejectedValueOnce('Another model uses these files.')
    await user.click(await screen.findByRole('button', { name: 'Delete Fast' }))
    await user.click(screen.getByRole('button', { name: 'Delete model' }))
    expect(screen.getByRole('alert')).toHaveTextContent('Another model uses these files.')
    await user.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(screen.getByRole('button', { name: 'Delete Fast' })).toBeEnabled()
  })

  it('removes stale actions after a successful deletion even if the rescan fails', async () => {
    const { user, getModels } = renderModels(fast)
    await user.click(await screen.findByRole('button', { name: 'Delete Fast' }))
    getModels.mockRejectedValueOnce(new Error('Temporary service interruption.'))
    await user.click(screen.getByRole('button', { name: 'Delete model' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Temporary service interruption.')
    expect(screen.queryByRole('button', { name: 'Delete Fast' })).not.toBeInTheDocument()
    expect(screen.queryByText(/AMD installed/i)).not.toBeInTheDocument()
  })

  it('disables removal on other models while any download is active', async () => {
    renderModels(fast, { ...modelFixtures[0], download_status: 'downloading' })
    expect(await screen.findByRole('button', { name: 'Delete Fast' })).toBeDisabled()
  })

  it('protects the selected model and hides actions for unsupported models', async () => {
    renderModels({ ...modelFixtures[3], removable: true }, { ...fast, removable: false })
    expect(await screen.findByRole('button', { name: 'Delete Balanced' })).toBeDisabled()
    expect(screen.getByText(/another model in Settings/i)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Delete Fast' })).not.toBeInTheDocument()
  })

  it.each(['local', 'repo'] as const)('keeps existing files for a %s registration marked unregister-only', async (source_type) => {
    const { user, remove } = renderModels({ ...starter, source_type, custom: true, unregister_only: true })
    await user.click(await screen.findByRole('button', { name: /Remove .* from list/ }))
    const confirmation = screen.getByRole('alertdialog')
    expect(confirmation).toHaveAccessibleDescription(/files.*stay/i)
    expect(confirmation).not.toHaveTextContent(/delete|revisions|download/i)
    await user.click(within(confirmation).getByRole('button', { name: 'Remove from list' }))
    expect(remove.mock.calls).toEqual([['Starter English']])
  })

  it.each([
    [starter, /download.*again/i],
    [turbo, /reinstall.*add-on/i],
    [{ ...fast, source_type: 'repo' as const, custom: true }, /registration/i],
  ] as const)('explains model-specific consequences for $tier', async (model, guidance) => {
    const { user } = renderModels(model)
    await user.click(await screen.findByRole('button', { name: `Delete ${model.tier}` }))
    expect(screen.getByRole('alertdialog')).toHaveAccessibleDescription(guidance)
  })
})

describe('AMD and standard model downloads', () => {
  it('offers the AMD file separately, locks both actions during a shared download and reports installation', async () => {
    const { user, download, getModels } = renderModels({ ...fast, available: false, amd_available: false })
    let finish!: () => void
    download.mockImplementationOnce(() => new Promise<void>((resolve) => { finish = resolve }))
    const button = await screen.findByRole('button', { name: 'Download for AMD' })
    expect(screen.getByText(/190 MB/)).toBeInTheDocument()
    await user.dblClick(button)
    expect(download.mock.calls).toEqual([['Fast', true]])
    expect(button).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Download' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Delete Fast' })).toBeDisabled()
    getModels.mockResolvedValue([{ ...fast, available: false }])
    await act(async () => finish())
    expect(screen.getByText(/AMD installed/i)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Download for AMD' })).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Download' }))
    expect(download.mock.calls[1]).toEqual(['Fast'])
  })

  it('uses one download for missing Starter and offers only AMD for missing Turbo', async () => {
    const { user, download } = renderModels({ ...starter, available: false, amd_available: false }, { ...turbo, available: false, amd_available: false })
    await user.click(await screen.findByRole('button', { name: 'Download' }))
    await user.click(screen.getByRole('button', { name: 'Download for AMD' }))
    expect(download.mock.calls).toEqual([['Starter English'], ['Turbo Q5', true]])
    expect(screen.queryByText('Check folders again')).not.toBeInTheDocument()
    expect(screen.queryByText('Copy path')).not.toBeInTheDocument()
  })

  it('retains standard downloads for custom repositories without adding AMD actions', async () => {
    const { user, download } = renderModels({ ...fast, source_type: 'repo', custom: true, available: false, amd_available: false })
    await user.click(await screen.findByRole('button', { name: 'Download' }))
    expect(download.mock.calls).toEqual([['Fast']])
    expect(screen.queryByText(/AMD/)).not.toBeInTheDocument()
  })
})
