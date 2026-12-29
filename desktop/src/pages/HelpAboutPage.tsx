import { ExternalLink, RefreshCw, ShieldCheck } from 'lucide-react'
import { useRef, useState } from 'react'
import { toast } from 'sonner'

import type { RoutePageProps } from '@/app/routes'
import { openRelease } from '@/app/useAppUpdates'
import { useBridge } from '@/bridge/bridgeContext'
import { isTauriRuntime } from '@/bridge'
import { useBackendStatus } from '@/bridge/useBackendStatus'
import { useRuntimeState } from '@/bridge/useRuntimeState'
import { useHistory } from '@/bridge/useHistory'
import { BubblePreview } from '@/components/dictation/BubblePreview'
import { PageHeader } from '@/components/shell/PageHeader'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'

export function HelpAboutPage({ updates }: RoutePageProps) {
  const bridge = useBridge()
  const { backendStatus, startBackend, stopBackend, restartBackend } = useBackendStatus()
  const { state, backendReady } = useRuntimeState()
  const [preview, setPreview] = useState(false)
  const { entries } = useHistory(bridge, preview && backendReady && !!state && state.connected !== false, state?.history_revision)
  const native = isTauriRuntime()
  const [pending, setPending] = useState(false)
  const actionPending = useRef(false)
  const isBrowserMock = backendStatus?.health?.backend_owner === 'browser-mock'
  const backendBusy = pending || backendStatus?.status === 'starting' || backendStatus?.status === 'stopping'
  const health = backendStatus?.health
  const model = state?.connected === false ? undefined : state?.activeModel ?? health?.model
  const device = model && health?.model === model ? health.device : undefined

  async function runBackendAction(action: 'start' | 'restart' | 'stop') {
    if (actionPending.current || backendBusy) return
    actionPending.current = true
    setPending(true)
    try {
      let next
      if (action === 'start') {
        next = await startBackend()
      } else if (action === 'restart') {
        next = await restartBackend()
      } else {
        next = await stopBackend()
      }
      if (next.status === 'error' || next.status === 'unhealthy') toast.error('Dictation is unavailable.')
    } catch {
      toast.error('Could not change dictation status.')
    } finally { actionPending.current = false; setPending(false) }
  }

  async function retryResources() {
    if (actionPending.current) return
    actionPending.current = true
    setPending(true)
    try { await bridge.retryResources(); await bridge.getState() }
    catch (error) { toast.error(error instanceof Error ? error.message : 'Could not retry recording resources') }
    finally { actionPending.current = false; setPending(false) }
  }

  return (
    <div className="@container/help min-w-0 wrap-anywhere">
      <PageHeader description="Local recording, recovery, and app information." />
      <details className="mb-4 text-sm" open={preview} onToggle={(event) => setPreview(event.currentTarget.open)}>
        <summary className="cursor-pointer font-medium">Floating bubble and transcript popover preview</summary>
        <p className="my-3 text-muted-foreground">Right-click the bubble for Quick History. Use Window to move it or hide to the tray. To quit, use the tray menu.</p>
        {preview && <BubblePreview entries={entries} />}
      </details>
      <div className="grid grid-cols-1 gap-3 @min-[42rem]/help:grid-cols-2 lg:gap-4">
        <Card className="col-span-full">
          <CardHeader>
            <CardTitle>Version and updates</CardTitle>
          </CardHeader>
          <CardContent className="space-y-3 text-sm">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="min-w-0">
                <img src="/branding/logo-horizontal-color.svg" alt="Local Dictation" className="h-auto w-48 dark:hidden" width={627} height={128} />
                <img src="/branding/logo-horizontal-white.svg" alt="Local Dictation" className="hidden h-auto w-48 dark:block" width={627} height={128} />
                <p className="mt-2 text-muted-foreground">
                  {!native ? 'Browser preview' : updates?.version ? 'Installed version ' + updates.version
                    : updates?.status === 'unavailable' ? 'App version unavailable' : 'Reading app version…'}
                </p>
              </div>
              {native && updates && <div className="flex flex-wrap gap-2">
                <Button type="button" variant="outline" disabled={!updates.version || updates.status === 'checking'} onClick={() => void updates.check()}>
                  <RefreshCw className={updates.status === 'checking' ? 'motion-safe:animate-spin' : ''} />
                  {updates.status === 'checking' ? 'Checking…' : 'Check for updates'}
                </Button>
                {updates.latest && <Button type="button" onClick={() => void openRelease(true)}>
                  <ExternalLink /> Download {updates.latest}
                </Button>}
                <Button type="button" variant="outline" onClick={() => void openRelease()}>
                  <ExternalLink /> View releases
                </Button>
              </div>}
            </div>
            {native && updates && <>
              <div role="status" className="empty:hidden">
                {updates.latest && <p className="font-medium">Local Dictation {updates.latest} is available. Download the matching edition, then run the installer when you’re ready.</p>}
                {updates.status === 'checked' && !updates.latest && <p>You’re up to date.</p>}
                {updates.status === 'offline' && <p>Couldn’t check GitHub. Try again later or view releases in your browser.</p>}
              </div>
              <label className="flex items-center gap-2">
                <input type="checkbox" className="size-4 shrink-0 accent-primary" checked={updates.automatic} onChange={(event) => updates.toggle(event.target.checked)} />
                Check GitHub automatically for updates
              </label>
              <p className="text-xs text-muted-foreground">Checks run about once a day while this window is open. You choose when to download and install.</p>
            </>}
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <ShieldCheck className="h-4 w-4 text-primary" /> Local-first by design
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-3 text-sm leading-6 text-muted-foreground">
            <p>Speech is transcribed on your device. Models and transcript history stay local. Explicit model downloads use the network.</p>
            <p>Update checks request public release information from GitHub. They send no recordings, transcripts or settings.</p>
            {!native && <p>The native app starts the packaged local backend. Real backend start/stop controls require the Tauri runtime.</p>}
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>Speech recognition</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4 text-sm">
            <p>{model ? `${model}${device ? ' · ' + device.toUpperCase() : ''}` : 'Local speech recognition'}</p>
            <details open={!native}>
              <summary className="cursor-pointer text-sm text-muted-foreground">Advanced diagnostics</summary>
              <div className="mt-3 space-y-3">
                <div className="rounded-lg border border-border bg-secondary/40 p-3">
                  <p role="status" aria-live="polite" className="font-medium">{backendStatus?.message ?? 'Checking backend status.'}</p>
                  <dl className="mt-3 grid grid-cols-2 gap-2 text-muted-foreground">
                    <div>
                      <dt className="text-xs uppercase tracking-wide">Status</dt>
                      <dd>{backendStatus?.status ?? 'checking'}</dd>
                    </div>
                    <div>
                      <dt className="text-xs uppercase tracking-wide">Owner</dt>
                      <dd>{backendStatus?.health?.backend_owner ?? 'unknown'}</dd>
                    </div>
                  </dl>
                  <p className="mt-3 wrap-anywhere text-xs text-muted-foreground">Log: {backendStatus?.log_path ?? 'C:\\local-dictation\\dictation_debug.log'}</p>
                </div>
                {state?.error || state?.connected === false ? <p role="alert" className="text-destructive">{state.connection_error || state.error}</p> : null}
                <div className="flex flex-wrap gap-2">
                  <Button type="button" disabled={isBrowserMock || backendBusy || backendStatus?.status === 'ready'} onClick={() => void runBackendAction('start')}>
                    Start backend
                  </Button>
                  <Button type="button" variant="outline" disabled={isBrowserMock || backendBusy || !backendStatus?.owned} onClick={() => void runBackendAction('restart')}>
                    Restart backend
                  </Button>
                  <Button type="button" variant="outline" disabled={isBrowserMock || backendBusy || !backendStatus?.owned} onClick={() => void runBackendAction('stop')}>
                    Stop backend
                  </Button>
                  {backendStatus?.status === 'ready' ? <Button type="button" variant="outline" disabled={pending || Boolean(state?.loading || state?.recording || state?.transcribing) || state?.connected === false} onClick={() => void retryResources()}>Retry resources</Button> : null}
                </div>
                {isBrowserMock ? <p className="text-xs text-muted-foreground">Backend process controls require the Tauri runtime.</p> : null}
              </div>
            </details>
          </CardContent>
        </Card>
      </div>
    </div>
  )
}
