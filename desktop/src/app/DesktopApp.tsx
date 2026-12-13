import { AppShell } from '@/components/shell/AppShell'
import { useAppNavigation } from '@/app/useAppNavigation'
import { useAppUpdates } from '@/app/useAppUpdates'

export default function DesktopApp() {
  const navigation = useAppNavigation()
  const updates = useAppUpdates()
  const Page = navigation.activeRoute.component

  return (
    <AppShell navigation={navigation}>
      <Page onNavigate={navigation.setActiveRouteId} updates={updates} />
    </AppShell>
  )
}
