import { Copy } from 'lucide-react'

import type { HistoryEntry } from '@/bridge/types'
import { Button } from '@/components/ui/button'
import { copyTranscript } from '@/lib/clipboard'
import { formatTime } from '@/lib/time'

export function HistoryRow({ entry }: { entry: HistoryEntry }) {
  return (
    <div className="grid grid-cols-[minmax(0,1fr)_auto] items-start gap-x-3 gap-y-1 rounded-xl border bg-card p-3 sm:grid-cols-[5.5rem_minmax(0,1fr)_auto] sm:gap-4 sm:p-4">
      <p className="text-xs tabular-nums text-muted-foreground sm:text-sm">{formatTime(entry.created_at)}</p>
      <p dir="auto" className="whitespace-pre-wrap wrap-anywhere text-sm leading-6">{entry.text}</p>
      <Button
        type="button"
        aria-label="Copy transcript"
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
