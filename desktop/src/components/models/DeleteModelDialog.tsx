import { TriangleAlert } from 'lucide-react'
import { useLayoutEffect, useRef, useState } from 'react'

import type { ModelInfo } from '@/bridge/types'
import { Button } from '@/components/ui/button'
import { localModelTier } from '@/lib/models'

function consequences(model: ModelInfo, unregisterOnly: boolean) {
  if (unregisterOnly) return 'Only the saved registration will be removed. All original files will stay in place.'
  if (model.tiny_languages) return 'This removes the downloaded TinyASR pack from this PC. You can download it again from Models.'
  const tier = localModelTier(model)
  if (tier === 'Starter English') return 'This deletes the included English model from this PC. You can download it again from Models.'
  if (tier === 'Turbo Q5') return 'This deletes the local add-on and any AMD model files. To use Turbo Q5 on NVIDIA again, reinstall the add-on.'
  return [
    `This deletes all downloaded revisions of ${model.repo_id || model.model_name} from the shared Hugging Face cache. Other apps may need to download them again.`,
    !model.custom && 'Any AMD files for this model will also be deleted.',
    model.custom && 'The custom model registration will also be removed.',
  ].filter(Boolean).join(' ')
}

interface DeleteModelDialogProps {
  model: ModelInfo
  unregisterOnly: boolean
  disabled: boolean
  onDelete: (tier: string) => Promise<void>
  onDismiss: () => void
}

export function DeleteModelDialog({ model, unregisterOnly, disabled, onDelete, onDismiss }: DeleteModelDialogProps) {
  const dialog = useRef<HTMLDialogElement>(null)
  const cancel = useRef<HTMLButtonElement>(null)
  const submitting = useRef(false)
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')

  useLayoutEffect(() => {
    const element = dialog.current!
    element.showModal()
    cancel.current?.focus()
    return () => element.close()
  }, [])

  async function confirm() {
    if (disabled || submitting.current) return
    submitting.current = true
    setPending(true)
    setError('')
    try {
      await onDelete(model.tier)
      onDismiss()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : typeof cause === 'string' ? cause : 'Could not remove this model.')
      submitting.current = false
      setPending(false)
    }
  }

  return (
    <dialog
      ref={dialog}
      role="alertdialog"
      aria-modal="true"
      aria-busy={pending}
      aria-labelledby="delete-model-title"
      aria-describedby="delete-model-details"
      className="m-auto max-h-[calc(100dvh-2rem)] w-[min(27rem,calc(100%-2rem))] overflow-y-auto rounded-xl border-2 border-destructive bg-card p-0 text-card-foreground backdrop:bg-black/55"
      onCancel={(event) => {
        event.preventDefault()
        if (!submitting.current) onDismiss()
      }}
    >
      <h2 id="delete-model-title" className="flex items-start gap-2 bg-destructive/10 px-4 py-3 font-semibold wrap-anywhere text-destructive">
        <TriangleAlert aria-hidden="true" className="mt-0.5 size-5 shrink-0" />
        {unregisterOnly ? `Remove ${model.tier} from the list?` : `Delete ${model.tier}?`}
      </h2>
      <p id="delete-model-details" className="p-4 text-sm leading-relaxed wrap-anywhere">{consequences(model, unregisterOnly)}</p>
      {error && <p role="alert" className="px-4 pb-4 text-sm wrap-anywhere text-destructive">{error}</p>}
      <div className="flex flex-wrap justify-end gap-2 px-4 pb-4">
        <Button ref={cancel} type="button" variant="outline" disabled={pending} onClick={onDismiss}>Cancel</Button>
        <Button type="button" variant="destructive" disabled={disabled || pending} onClick={() => void confirm()}>
          {pending ? 'Removing…' : unregisterOnly ? 'Remove from list' : 'Delete model'}
        </Button>
      </div>
    </dialog>
  )
}
