import { Modal } from '@/components/ui/Modal'
import { Button } from '@/components/ui/button'
import { AppShell } from '@/components/shell/AppShell'
import { useAppNavigation } from '@/app/useAppNavigation'
import { useAppUpdates } from '@/app/useAppUpdates'

export default function DesktopApp() {
  const navigation = useAppNavigation()
  const updates = useAppUpdates()
  const Page = navigation.activeRoute.component

  return (
    <AppShell navigation={navigation}>
      <Page onNavigate={navigation.setActiveRouteId} updates={updates} onDraftChange={navigation.setDraft} focusModel={navigation.focusModel} />
      {navigation.destination && (
        <Modal title={navigation.draft ? 'Leave Settings?' : 'Settings saved'}
          description={navigation.draft === 'saving' ? 'Wait for your changes to finish saving.' : navigation.draft
            ? 'Your unsaved changes will be lost. Changes that apply immediately will stay in effect.'
            : 'Your changes were saved. You can leave Settings now.'}
          onDismiss={() => navigation.leaveSettings(false)}>
          <div className="flex flex-wrap justify-end gap-2">
            <Button data-initial variant="outline" onClick={() => navigation.leaveSettings(false)}>Stay</Button>
            <Button variant={navigation.draft ? 'destructive' : 'default'} disabled={navigation.draft === 'saving'}
              onClick={() => navigation.leaveSettings(true)}>{navigation.draft ? 'Discard changes' : 'Continue'}</Button>
          </div>
        </Modal>
      )}
    </AppShell>
  )
}
