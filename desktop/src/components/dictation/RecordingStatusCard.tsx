import { AudioLines, ClipboardCheck, Loader2, MousePointerClick } from 'lucide-react'

import type { AppState } from '@/bridge/types'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'

export function RecordingStatusCard({ state, mock = false }: { state: AppState | null; mock?: boolean }) {
  const status = state?.status ?? 'idle'
  const noSpeech = state?.no_speech && status === 'idle' && !state.loading && state.connected !== false
  const description = noSpeech
    ? 'Move closer to the microphone and try again. Nothing was copied.'
    : mock ? 'Browser preview uses simulated recording.' : 'Audio capture and transcription run locally.'
  const Icon =
    status === 'recording' ? AudioLines : status === 'transcribing' ? Loader2 : status === 'paste-ready' ? ClipboardCheck : MousePointerClick

  return (
    <Card className="wrap-anywhere">
      <CardHeader className="pb-2 sm:pb-3">
        <CardTitle role="status" aria-live="polite" className="flex items-center gap-2 text-sm sm:text-base">
          <Icon className="size-4 shrink-0 text-primary" strokeWidth={1.8} />
          {state?.connected === false ? 'Disconnected' : state?.loading ? 'Loading resources' : !state ? 'Checking recording state' : noSpeech ? 'No speech detected' : status === 'paste-ready' ? 'Ready to paste' : status.charAt(0).toUpperCase() + status.slice(1)}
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
      <p className="text-xs text-muted-foreground">{label}</p>
      <p className="mt-0.5 font-medium">{value}</p>
    </div>
  )
}
