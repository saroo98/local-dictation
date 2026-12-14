import { useRuntimeState } from '@/bridge/useRuntimeState'
import type { AppState, BackendStatusKind } from '@/bridge/types'
import { Badge } from '@/components/ui/badge'
import { cn } from '@/lib/cn'

const labels: Record<AppState['status'], string> = {
  idle: 'Idle',
  recording: 'Recording',
  transcribing: 'Transcribing',
  'paste-ready': 'Paste ready',
  error: 'Error',
}

const statusClasses: Record<AppState['status'], string> = {
  idle: 'border-border bg-secondary text-secondary-foreground',
  recording: 'bg-destructive text-destructive-foreground',
  transcribing: 'border-primary/30 bg-primary/10 text-foreground',
  'paste-ready': 'bg-primary text-primary-foreground',
  error: 'bg-destructive text-destructive-foreground',
}

const backendLabels: Partial<Record<BackendStatusKind, string>> = {
  not_running: 'Paused',
  starting: 'Starting',
  unhealthy: 'Unavailable',
  stopping: 'Stopping',
  error: 'Unavailable',
}

export function StatusPill() {
  const { state, backendStatus } = useRuntimeState()

  const pending = backendStatus && backendStatus.status !== 'ready'
  const disconnected = state?.connected === false
  const status = pending || disconnected || !state || state.loading ? 'idle' : state.status
  const label = pending
    ? backendLabels[backendStatus.status] ?? backendStatus.status
    : disconnected ? 'Reconnecting' : !state || state.loading ? 'Loading' : state.paused ? 'Paused' : status === 'idle' && (state.no_speech || state.speech_unrecognized) ? 'Ready' : labels[status]

  return (
    <Badge
      variant="secondary"
      role="status"
      aria-live="polite"
      className={cn('min-h-6 min-w-14 justify-center px-2', statusClasses[status])}
    >
      {label}
    </Badge>
  )
}
