import { useId, useLayoutEffect, useRef, type ReactNode } from 'react'

export function Modal({ title, description, children, onDismiss, alert = false }: {
  title: string
  description: string
  children: ReactNode
  onDismiss: () => void
  alert?: boolean
}) {
  const descriptionId = useId()
  const ref = useRef<HTMLDialogElement>(null)
  useLayoutEffect(() => {
    const dialog = ref.current!
    dialog.showModal()
    dialog.querySelector<HTMLElement>('[data-initial]')?.focus()
    return () => dialog.close()
  }, [])

  return (
    <dialog
      ref={ref}
      aria-label={title}
      aria-describedby={descriptionId}
      role={alert ? 'alertdialog' : 'dialog'}
      className="m-auto max-h-[calc(100dvh-2rem)] w-[min(26rem,calc(100%-2rem))] space-y-4 overflow-y-auto rounded-xl border bg-card p-5 [@media(max-height:30rem)]:space-y-2 [@media(max-height:30rem)]:p-3 text-card-foreground backdrop:bg-black/55"
      onCancel={(event) => { event.preventDefault(); onDismiss() }}
    >
      <div className="space-y-1.5">
        <h2 className="text-lg font-semibold tracking-tight">{title}</h2>
        <p id={descriptionId} className="text-sm leading-relaxed text-muted-foreground">{description}</p>
      </div>
      {children}
    </dialog>
  )
}
