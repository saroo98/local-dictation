import { Copy } from 'lucide-react'

import type { HistoryEntry } from '@/bridge/types'
import { Button } from '@/components/ui/button'
import { copyTranscript } from '@/lib/clipboard'
import { formatTime } from '@/lib/time'

export function HistoryRow({ entry, position = 1 }: { entry: HistoryEntry; position?: number }) {
  return (
    <div className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-3 gap-y-0.5 py-2.5 sm:grid-cols-[7rem_minmax(0,1fr)_auto] sm:gap-4 sm:py-3">
      <p className="text-[0.8125rem] tabular-nums text-muted-foreground sm:text-sm">{formatTime(entry.created_at)}</p>
      <p dir="auto" className="whitespace-pre-wrap max-w-[70ch] wrap-anywhere text-base leading-6">{entry.text}</p>
      <Button
        type="button"
        aria-label={`Copy transcript ${position}, ${formatTime(entry.created_at)}`} title="Copy transcript"
        variant="outline"
        size="icon"
        className="max-sm:col-start-2 max-sm:row-span-2 max-sm:row-start-1"
        onClick={() => {
          void copyTranscript(entry.text)
        }}
      >
        <Copy className="h-4 w-4" />
      </Button>
    </div>
  )
}
