import { toast } from 'sonner'
import { expect, it, vi } from 'vitest'

import { copyTranscript } from '@/lib/clipboard'

const invoke = vi.hoisted(() => vi.fn())
vi.mock('@tauri-apps/api/core', () => ({ isTauri: () => true, invoke }))

it('copies native transcripts without webview focus and reports native rejection', async () => {
  const text = 'Line 1\nمرحبا 🌎'
  const browserWrite = vi.spyOn(navigator.clipboard, 'writeText')
  const success = vi.spyOn(toast, 'success')
  const error = vi.spyOn(toast, 'error')
  invoke.mockResolvedValueOnce(undefined).mockRejectedValueOnce('Clipboard is busy')
  await copyTranscript(text)
  expect(invoke).toHaveBeenCalledExactlyOnceWith('copy_transcript', { text })
  expect(success).toHaveBeenCalledOnce()
  await copyTranscript(text)
  expect(error).toHaveBeenCalledWith('Clipboard is busy')
  expect(success).toHaveBeenCalledOnce()
  expect(browserWrite).not.toHaveBeenCalled()
})
