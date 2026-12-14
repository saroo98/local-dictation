import { useRef, useState } from 'react'
import { toast } from 'sonner'

import { openRelease } from '@/app/useAppUpdates'
import { getBridgeRuntimeLabel } from '@/bridge'
import { useBridge } from '@/bridge/bridgeContext'
import { useRuntimeState } from '@/bridge/useRuntimeState'
import type { RouteId, RoutePageProps } from '@/app/routes'
import { MicrophoneSelect } from '@/components/MicrophoneSelect'
import { RecordButton } from '@/components/dictation/RecordButton'
import { RecordingStatusCard } from '@/components/dictation/RecordingStatusCard'
import { TranscriptPreview } from '@/components/dictation/TranscriptPreview'
import { PageHeader } from '@/components/shell/PageHeader'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Card, CardContent } from '@/components/ui/card'
import { Button } from '@/components/ui/button'
import { showMainWindow } from '@/tauri/windowControls'

export function RecordingPage({ onNavigate }: RoutePageProps = {}) {
  const bridge = useBridge()
  const runtimeLabel = getBridgeRuntimeLabel()
  const { state, backendReady, backendStatus, startBackend } = useRuntimeState()
  const [pending, setPending] = useState(false)
  const actionPending = useRef(false)
  const isBrowserMockBackend = backendStatus?.health?.backend_owner === 'browser-mock'
  const isLocalBridge = runtimeLabel === 'Local bridge' || (backendStatus !== null && !isBrowserMockBackend)
  const canReadRuntimeState = backendReady && state !== null && state.connected !== false
  const reconnecting = backendReady && state?.connected === false
  const preparing = !backendStatus || backendStatus.status === 'starting' || reconnecting
  const capturePaused = canReadRuntimeState && state?.paused
  const paused = backendStatus?.status === 'not_running' || capturePaused
  const stopping = backendStatus?.status === 'stopping'
  const showConnection = !backendReady || reconnecting || capturePaused
  const showRecordingAlert = !showConnection && state && (
    state.error || (state.recording_ready === false && !state.loading)
  )
  const recordingDisabled = pending || !canReadRuntimeState

  async function toggleRecording() {
    if (!state || actionPending.current || recordingDisabled || state.loading || state.transcribing || state.recording_ready === false) return
    actionPending.current = true
    setPending(true)
    try {
      // A global shortcut may already have changed the state since this button rendered.
      if (state.recording) await bridge.stopRecording()
      else await bridge.startRecording()
    } catch (error) {
      toast.error(error instanceof Error ? error.message : 'Could not change recording state')
    } finally { actionPending.current = false; setPending(false) }
  }

  function navigate(route: RouteId) {
    if (onNavigate) onNavigate(route)
    else void showMainWindow(route).catch((error: unknown) => toast.error(error instanceof Error ? error.message : 'Could not open the app'))
  }

  async function retryResources() {
    if (actionPending.current) return
    actionPending.current = true
    setPending(true)
    try { await bridge.retryResources(); await bridge.getState() }
    catch (error) { toast.error(error instanceof Error ? error.message : 'Could not retry recording resources') }
    finally { actionPending.current = false; setPending(false) }
  }

  async function reconnect() {
    if (actionPending.current) return
    actionPending.current = true
    setPending(true)
    try {
      if (capturePaused) await bridge.setPaused(false)
      else await startBackend?.()
    } catch {
      if (capturePaused) toast.error('Couldn’t resume. Check your microphone and try again.')
    }
    finally { actionPending.current = false; setPending(false) }
  }

  return (
    <div className="@container/recording min-w-0 space-y-3 lg:space-y-4">
      {runtimeLabel !== 'Local bridge' && (
        <PageHeader description="Browser preview uses simulated recordings. Open the desktop app to dictate." />
      )}
      <MicrophoneSelect />
      {showRecordingAlert ? (
        <Alert>
          <AlertTitle>Recording needs attention</AlertTitle>
          <AlertDescription>
            {state.error || 'Recording resources are unavailable. Check Models and your microphone settings.'}
            <div className="mt-3 flex flex-wrap gap-2">
              {state.recording_ready === false ? (
                <Button variant="outline" disabled={pending || state.loading || state.recording || state.transcribing || state.connected === false} onClick={() => void retryResources()}>
                  Retry resources
                </Button>
              ) : null}
              <Button variant="outline" onClick={() => navigate('models')}>Open Models</Button>
              <Button variant="outline" onClick={() => navigate('settings')}>Open Settings</Button>
            </div>
          </AlertDescription>
        </Alert>
      ) : null}
      <div className="grid grid-cols-[auto_minmax(0,1fr)] gap-3 @min-[36rem]/recording:grid-cols-2 lg:gap-4">
        <Card className="flex items-center justify-center border-0 bg-transparent @min-[36rem]/recording:border @min-[36rem]/recording:bg-card">
          <CardContent className="flex items-center gap-3 p-0 @min-[36rem]/recording:p-(--panel-padding) lg:gap-4">
            <RecordButton
              state={state}
              onToggle={() => void toggleRecording()}
              disabled={recordingDisabled}
            />
            <div className="hidden @min-[36rem]/recording:block">
              <p className="text-sm font-medium lg:text-base">Click once to record and again to stop.</p>
              <p className="mt-1 text-sm text-muted-foreground">
                {runtimeLabel === 'Local bridge'
                  ? 'To paste manually, copy the transcript below.'
                  : 'The mock flow transcribes after stop and keeps output clipboard-ready.'}
              </p>
            </div>
          </CardContent>
        </Card>
        {showConnection ? (
          <Card className="flex items-center">
            <CardContent className="space-y-3 pt-(--panel-padding)">
              {preparing || stopping ? (
                <p role="status" className="font-medium">
                  {stopping ? 'Pausing dictation…' : reconnecting || state ? 'Reconnecting to dictation…' : 'Preparing dictation…'}
                </p>
              ) : (
                <>
                  <p role="status" className="font-medium">{paused ? 'Dictation is paused' : 'Dictation couldn’t start'}</p>
                  {!paused && <p className="text-sm text-muted-foreground">
                    {backendStatus.status === 'unhealthy'
                      ? 'Close any other version of Local Dictation and try again.'
                      : 'Try again. If the problem continues, reinstall Local Dictation to restore missing files.'}
                  </p>}
                  <div className="flex flex-wrap gap-2">
                  <Button disabled={pending || !!capturePaused && !!state?.loading} onClick={() => void reconnect()}>{paused ? 'Resume dictation' : 'Try again'}</Button>
                    {backendStatus.status === 'error' &&
                      <Button variant="outline" onClick={() => void openRelease()}>Get installer</Button>}
                  </div>
                </>
              )}
            </CardContent>
          </Card>
        ) : <RecordingStatusCard state={state} mock={!isLocalBridge} />}
      </div>
      <TranscriptPreview text={state?.latestTranscript ?? ''} timestamp={state?.latestTranscriptAt}
        previous={Boolean(state?.latestTranscript && (state.recording || state.transcribing || state.no_speech || state.speech_unrecognized || state.status === 'error'))}
        onOpenHistory={() => navigate('history')} />
    </div>
  )
}
