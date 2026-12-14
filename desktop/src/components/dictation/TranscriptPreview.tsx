import { Copy, History } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { formatTime } from '@/lib/time'
import { copyTranscript } from '@/lib/clipboard'

export function TranscriptPreview({ text, previous, timestamp, onOpenHistory }: { text: string; previous?: boolean; timestamp?: string | null; onOpenHistory: () => void }) {
  async function copyLatest() {
    await copyTranscript(text)
  }

  return (
    <Card>
      <CardHeader className="flex-row flex-wrap items-center gap-x-5 gap-y-2 pb-2 sm:pb-3">
        <div>
          <CardTitle className="text-base font-semibold">{previous ? 'Previous transcript' : 'Latest transcript'}</CardTitle>
          {text && timestamp && <time className="text-[0.8125rem] text-muted-foreground tabular-nums" dateTime={timestamp}>{formatTime(timestamp)}</time>}
        </div>
        <div className="flex flex-wrap gap-2 max-sm:ml-auto">
          <Button type="button" variant="outline" className="max-sm:px-2" onClick={copyLatest} disabled={!text}>
            <Copy className="hidden size-4 sm:block" /> {previous ? 'Copy previous' : 'Copy last'}
          </Button>
          <Button type="button" variant="secondary" className="max-sm:hidden" onClick={onOpenHistory}>
            <History className="hidden size-4 sm:block" /> Open History
          </Button>
        </div>
      </CardHeader>
      <CardContent>
        <p dir="auto" className="max-w-[70ch] whitespace-pre-wrap wrap-anywhere text-base leading-6 lg:text-lg lg:leading-7 text-foreground">
          {text || 'Start and stop recording to create a transcript.'}
        </p>
      </CardContent>
    </Card>
  )
}
