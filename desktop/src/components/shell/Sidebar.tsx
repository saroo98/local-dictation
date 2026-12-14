import type { useAppNavigation } from '@/app/useAppNavigation'
import { isTauriRuntime } from '@/bridge'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/cn'

interface SidebarProps {
  navigation: ReturnType<typeof useAppNavigation>
}

export function Sidebar({ navigation }: SidebarProps) {
  return (
    <aside className="flex w-20 flex-col overflow-y-auto bg-card px-1 py-3 expanded:w-[clamp(12.5rem,19vw,14.5rem)] expanded:px-3 expanded:py-4">
      <div className="mb-4 flex items-center justify-center gap-2.5 expanded:mb-6 expanded:justify-start expanded:px-1.5">
        <div className="grid size-8 shrink-0 place-items-center rounded-[0.625rem] bg-[#6250C8] expanded:size-9">
          <img src="/branding/icon-white.svg" alt="" className="size-4/5" draggable={false} />
        </div>
        <div className="sr-only expanded:not-sr-only">
          <h1 className="text-sm font-semibold leading-none">Local Dictation</h1>
          <p className="mt-1 text-xs text-muted-foreground">Offline voice typing</p>
        </div>
      </div>

      <nav className="space-y-1" aria-label="Main navigation">
        {navigation.routes.map((route) => {
          const Icon = route.icon
          const active = route.id === navigation.activeRouteId
          return (
            <Button
              key={route.id}
              type="button"
              variant="ghost"
              className={cn(
                'h-12 w-full flex-col gap-1 rounded-lg px-0 text-xs hover:bg-secondary hover:text-foreground expanded:h-10 expanded:flex-row expanded:justify-start expanded:gap-3 expanded:px-3 expanded:text-sm',
                active && 'bg-primary/10 font-semibold text-primary hover:bg-primary/10 hover:text-primary',
              )}
              onClick={() => navigation.setActiveRouteId(route.id)}
              aria-current={active ? 'page' : undefined}
            >
              <Icon className="size-4.5" strokeWidth={active ? 2.25 : 1.8} />
              {route.label}
            </Button>
          )
        })}
      </nav>

      <p className="mx-2 mt-auto hidden pt-6 text-xs leading-5 text-muted-foreground expanded:block [@media(max-height:34rem)]:hidden">
        {isTauriRuntime()
          ? 'Right-click the bubble for recent transcripts. Use the tray menu to quit.'
          : 'Offline speech recognition. Browser preview uses simulated data.'}
      </p>
    </aside>
  )
}
