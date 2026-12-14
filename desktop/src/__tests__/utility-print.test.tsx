import { fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import App from '@/App'
import { getBridge } from '@/bridge'
import { toggleQuickPopoverWindow } from '@/tauri/windowControls'

vi.mock('@/tauri/windowControls', async (importOriginal) => ({
  ...await importOriginal<typeof import('@/tauri/windowControls')>(),
  toggleQuickPopoverWindow: vi.fn(async () => {}),
}))

afterEach(() => {
  window.history.replaceState(null, '', '/')
  vi.unstubAllGlobals()
})

it.each(['bubble', 'quick-popover'])('keeps browser print UI out of the paused %s', async (surface) => {
  window.history.replaceState(null, '', '/?surface=' + surface)
  const print = vi.fn()
  vi.stubGlobal('print', print)
  await getBridge().setPaused(true)
  const view = render(<App />)
  try {
    const control = await screen.findByRole('button', { name: surface === 'bubble' ? /Dictation paused/ : 'Resume' })
    expect(fireEvent.keyDown(control, { ctrlKey: true, key: 'p' })).toBe(false)
    expect(fireEvent.keyDown(document, { ctrlKey: true, shiftKey: true, code: 'KeyP' })).toBe(false)
    expect(fireEvent.keyDown(control, { ctrlKey: true, key: 'c' })).toBe(true)
    expect(fireEvent.keyDown(control, { key: 'p' })).toBe(true)
    window.print()
    expect(print).not.toHaveBeenCalled()
    expect(fireEvent.contextMenu(document.body)).toBe(false)
    expect(fireEvent.contextMenu(control)).toBe(false)
    if (surface === 'bubble') {
      expect(toggleQuickPopoverWindow).toHaveBeenCalledOnce()
      fireEvent.click(control)
      expect(toggleQuickPopoverWindow).toHaveBeenCalledTimes(2)
    }
  } finally {
    view.unmount()
    await getBridge().setPaused(false)
  }
  expect(window.print).toBe(print)
  expect(fireEvent.keyDown(document, { ctrlKey: true, key: 'p' })).toBe(true)
  expect(fireEvent.contextMenu(document.body)).toBe(true)
})
