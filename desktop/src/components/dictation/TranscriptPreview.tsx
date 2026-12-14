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
      <CardHeader className="flex-row flex-wrap items-center justify-between gap-2 pb-2 sm:pb-3">
        <CardTitle className="text-sm sm:text-base">Latest transcript</CardTitle>
        <div className="flex flex-wrap gap-2">
          <Button type="button" variant="outline" className="max-sm:px-2" onClick={copyLatest} disabled={!text}>
            <Copy className="hidden size-4 sm:block" /> Copy last
          </Button>
          <Button type="button" variant="secondary" className="max-sm:px-2" onClick={onOpenHistory}>
            <History className="hidden size-4 sm:block" /> Open History
          </Button>
        </div>
      </CardHeader>
      <CardContent>
        <p dir="auto" className="min-h-[clamp(3rem,12vh,7rem)] whitespace-pre-wrap wrap-anywhere text-sm leading-6 text-foreground">
          {text || 'Start and stop recording to create a transcript.'}
        </p>
      </CardContent>
    </Card>
  )
}
