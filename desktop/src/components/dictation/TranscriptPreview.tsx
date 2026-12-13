import { Copy, History } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { copyTranscript } from '@/lib/clipboard'

export function TranscriptPreview({ text, onOpenHistory }: { text: string; onOpenHistory: () => void }) {
  async function copyLatest() {
    await copyTranscript(text)
  }

  return (
    <Card>
      <CardHeader className="flex-row flex-wrap items-center justify-between gap-3 space-y-0 pb-3">
        <CardTitle>Latest transcript</CardTitle>
        <div className="flex flex-wrap gap-2">
          <Button type="button" variant="outline" onClick={copyLatest} disabled={!text}>
            <Copy className="h-4 w-4" /> Copy last
          </Button>
          <Button type="button" variant="secondary" onClick={onOpenHistory}>
            <History className="h-4 w-4" /> Open History
          </Button>
        </div>
      </CardHeader>
      <CardContent>
        <p dir="auto" className="min-h-28 whitespace-pre-wrap wrap-anywhere rounded-xl border border-border/70 bg-background p-4 text-sm leading-6 text-foreground">
          {text || 'Start and stop recording to create a transcript.'}
        </p>
      </CardContent>
    </Card>
  )
}
