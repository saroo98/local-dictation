import { AudioLines, ClipboardCheck, MessageSquareWarning, Loader2, MousePointerClick } from 'lucide-react'

import type { AppState } from '@/bridge/types'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'

export function RecordingStatusCard({ state, mock = false }: { state: AppState | null; mock?: boolean }) {
  const status = state?.status ?? 'idle'
  let title = status === 'paste-ready' ? 'Ready to paste' : status.charAt(0).toUpperCase() + status.slice(1)
  let description = mock ? 'Browser preview uses simulated recording.' : 'Audio capture and transcription run locally.'
  if (!state) title = 'Checking recording state'
  else if (state.connected === false) title = 'Disconnected'
  else if (state.loading) title = 'Loading resources'
  else if (status === 'paste-ready') description = 'Click a text field to paste. In game chat, try Shift+click and release Shift.'
  else if (status === 'idle' && state.speech_unrecognized) {
    title = 'Speech detected, no transcript'
    description = 'Try another phrase or a different model. Nothing was copied.'
  } else if (status === 'idle' && state.no_speech) {
    title = 'No speech detected'
    description = 'Move closer to the microphone and try again. Nothing was copied.'
  }
  const Icon =
    status === 'idle' && (state?.no_speech || state?.speech_unrecognized) ? MessageSquareWarning :
    status === 'recording' ? AudioLines : status === 'transcribing' ? Loader2 : status === 'paste-ready' ? ClipboardCheck : MousePointerClick

  return (
    <Card className="wrap-anywhere">
      <CardHeader className="pb-2 sm:pb-3">
        <CardTitle role="status" aria-live="polite" className="flex items-center gap-2 text-base">
          <Icon className="size-4 shrink-0 text-primary" strokeWidth={1.8} />
          {title}
        </CardTitle>
        <CardDescription>
          {state?.connection_error || state?.error || description}
        </CardDescription>
      </CardHeader>
      <CardContent className="grid grid-cols-2 gap-2 text-sm">
        <Info label="Model" value={state?.activeModel || 'Unavailable'} />
        <Info label="Language" value={state?.activeLanguage || 'Unavailable'} />
      </CardContent>
    </Card>
  )
}

function Info({ label, value }: { label: string; value: string }) {
  return (
    <div className="min-w-0">
      <p className="text-[0.8125rem] text-muted-foreground">{label}</p>
      <p className="mt-0.5 font-medium">{value}</p>
    </div>
  )
}
