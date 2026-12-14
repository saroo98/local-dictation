import type { ReactNode } from 'react'

import type { useAppNavigation } from '@/app/useAppNavigation'
import { Sidebar } from '@/components/shell/Sidebar'
import { TopBar } from '@/components/shell/TopBar'

interface AppShellProps {
  children: ReactNode
  navigation: ReturnType<typeof useAppNavigation>
}

export function AppShell({ children, navigation }: AppShellProps) {
  return (
    <div className="ld-shell-grid mx-auto grid h-full max-w-[86.5rem] grid-rows-[minmax(0,1fr)]">
      <Sidebar navigation={navigation} />
      <main className="flex min-w-0 flex-col border-l border-border">
        <TopBar title={navigation.activeRoute.title} />
        <div
          key={navigation.activeRouteId}
          className="min-h-0 flex-1 overflow-y-auto scroll-pb-16 wrap-anywhere"
        >
          <div className="min-w-0 px-(--page-gutter) py-3 sm:py-4 lg:py-5">{children}</div>
        </div>
      </main>
    </div>
  )
}
