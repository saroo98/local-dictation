import { Mic, Square } from 'lucide-react'

import type { AppState } from '@/bridge/types'
import { Button } from '@/components/ui/button'

export function RecordButton({ state, onToggle, disabled = false }: { state: AppState | null; onToggle: () => void; disabled?: boolean }) {
  const recording = Boolean(state?.recording)

  return (
    <Button
      type="button"
      size="lg"
      className="size-[clamp(4.5rem,10vw,7rem)] shrink-0 flex-col gap-1 rounded-full p-0 text-sm lg:gap-2 lg:text-base"
      variant={recording ? 'destructive' : 'default'}
      onClick={onToggle}
      disabled={disabled || !state || state.connected === false || Boolean(state.loading || state.transcribing) || state.recording_ready === false}
      aria-label={recording ? 'Stop recording' : 'Start recording'}
    >
      {recording ? <Square className="size-6 fill-current lg:size-8" strokeWidth={1.8} /> : <Mic className="size-6 lg:size-8" strokeWidth={1.8} />}
      {recording ? 'Stop' : 'Start'}
    </Button>
  )
}
