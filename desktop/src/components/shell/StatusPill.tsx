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
  idle: 'border border-border bg-secondary text-secondary-foreground shadow-sm',
  recording: 'border border-destructive/30 bg-destructive text-destructive-foreground shadow-sm',
  transcribing: 'border border-primary/30 bg-primary/10 text-foreground shadow-sm',
  'paste-ready': 'border border-primary/30 bg-primary text-primary-foreground shadow-sm',
  error: 'border border-destructive bg-destructive text-destructive-foreground shadow-sm',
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

  if (backendStatus && backendStatus.status !== 'ready') {
    return (
      <Badge
        variant="secondary"
        className="min-w-14 justify-center border border-border bg-secondary text-secondary-foreground"
      >
        {backendLabels[backendStatus.status] ?? backendStatus.status}
      </Badge>
    )
  }

  return (
    <Badge
      variant="secondary"
      role="status"
      aria-live="polite"
      className={cn(
        'min-w-14 justify-center',
        state ? statusClasses[state.connected === false ? 'idle' : state.status] : 'border border-border bg-secondary text-secondary-foreground',
      )}
    >
      {state?.connected === false ? 'Reconnecting' : state?.loading ? 'Loading' : state ? labels[state.status] : 'Loading'}
    </Badge>
  )
}
