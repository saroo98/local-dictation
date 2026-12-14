import type { ReactNode } from 'react'

import { Label } from '@/components/ui/label'

export function SettingsField({
  id,
  label,
  help,
  children,
}: {
  id: string
  label: string
  help?: string
  children: ReactNode
}) {
  return (
    <div className="grid min-w-0 grid-cols-1 items-center gap-x-3 gap-y-1 @min-[20rem]/section:grid-cols-[clamp(7rem,28%,10rem)_minmax(0,1fr)]">
      <Label htmlFor={id} className="leading-5">{label}</Label>
      <div className="min-w-0">{children}</div>
      {help ? <p className="col-span-full wrap-anywhere text-[0.8125rem] leading-5 text-muted-foreground">{help}</p> : null}
    </div>
  )
}
