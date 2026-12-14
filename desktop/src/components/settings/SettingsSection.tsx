import type { ReactNode } from 'react'

export function SettingsSection({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="@container/section min-w-0 rounded-xl border bg-card p-3 text-card-foreground sm:p-4">
      <h3 className="mb-3 text-base font-semibold tracking-tight">{title}</h3>
      <div className="grid min-w-0 grid-cols-1 gap-2.5 sm:gap-3">{children}</div>
    </section>
  )
}
