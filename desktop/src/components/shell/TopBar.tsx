import { getBridgeRuntimeLabel } from '@/bridge'
import { StatusPill } from '@/components/shell/StatusPill'
import { WindowActions } from '@/components/shell/WindowActions'

export function TopBar({ title }: { title: string }) {
  const native = getBridgeRuntimeLabel() === 'Local bridge'
  return (
    <header className="shrink-0 border-b border-border">
      <div className="flex flex-wrap items-center justify-between gap-2 px-(--page-gutter) py-2 sm:py-3">
        <div className="min-w-0">
          <h2 className="text-lg font-semibold tracking-tight sm:text-[1.375rem]">{title}</h2>
          {!native && <p className="text-[0.8125rem] text-muted-foreground">Browser preview with simulated data</p>}
        </div>
        <div className="flex min-w-0 flex-wrap items-center gap-2 sm:gap-3">
          <StatusPill />
          {native && <WindowActions />}
        </div>
      </div>
    </header>
  )
}
