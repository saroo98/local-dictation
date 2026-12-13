import { invoke, isTauri } from '@tauri-apps/api/core'
import { toast } from 'sonner'

export async function copyText(text: string) {
  if (!isTauri()) return navigator.clipboard.writeText(text)

  // The non-activating quick history window cannot rely on web clipboard focus.
  try {
    await invoke<void>('copy_transcript', { text })
  } catch (error) {
    throw typeof error === 'string' ? new Error(error) : error
  }
}

export async function copyTranscript(text: string): Promise<void> {
  try {
    await copyText(text)
    toast.success('Copied transcript')
  } catch (error) {
    toast.error(error instanceof Error ? error.message : 'Could not copy transcript')
  }
}
