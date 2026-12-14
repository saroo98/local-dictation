import { useEffect, useId, useState, type ReactNode } from 'react'
import { Check, Copy, History, Minimize2, Pause, Play, Settings, X } from 'lucide-react'
import { toast } from 'sonner'

import type { HistoryEntry } from '@/bridge/types'
import { Button } from '@/components/ui/button'
import { copyText } from '@/lib/clipboard'
import { cn } from '@/lib/cn'
import { truncateText } from '@/lib/format'
import { formatTime } from '@/lib/time'

export interface PopoverPlacement {
  tail_x: number
  tail_on_top: boolean
  hide_tail?: boolean
}

const footer = [
  ['Settings', Settings],
  ['History', History],
  ['Tray', Minimize2],
  ['Pause', Pause],
  ['Close', X],
] as const

interface QuickHistoryPanelProps {
  entries: HistoryEntry[]
  placement?: PopoverPlacement
  paused?: boolean
  pauseDisabled?: boolean
  actions?: Record<typeof footer[number][0], () => void>
  children?: ReactNode
}

export function QuickHistoryPanel({ entries, placement, actions, paused, pauseDisabled, children }: QuickHistoryPanelProps) {
  const rowId = useId()
  const [copied, setCopied] = useState<{ entry: HistoryEntry; index: number } | null>(null)
  const [copying, setCopying] = useState(false)
  const tailOnTop = placement?.tail_on_top

  useEffect(() => {
    if (!copied) return
    const timer = window.setTimeout(() => setCopied(null), 1500)
    return () => window.clearTimeout(timer)
  }, [copied])

  async function copy(entry: HistoryEntry, index: number) {
    setCopying(true)
    setCopied(null)
    try {
      await copyText(entry.text)
      setCopied({ entry, index })
    } catch (cause) {
      toast.error(cause instanceof Error ? cause.message : 'Could not copy transcript')
    } finally { setCopying(false) }
  }

  return (
    <section
      aria-label="Quick History"
      className={cn(
        'absolute inset-x-0 flex flex-col rounded-xl border border-border bg-popover px-3 py-1.5 text-popover-foreground',
        placement?.hide_tail ? 'inset-0' : tailOnTop ? 'top-2.5 bottom-0' : 'top-0 bottom-2.5',
      )}
    >
      <div className="flex min-h-0 flex-1 flex-col overflow-y-auto">
        {entries.slice(0, 3).map((entry, index) => (
          <div key={`${entry.created_at}-${index}`} className="grid max-h-[60px] flex-auto shrink-0 grid-cols-[minmax(0,1fr)_auto] items-center gap-2 border-b border-border/70 py-1 last:border-0">
            <div id={`${rowId}-${index}`}>
              <p className="text-[11px] leading-[14px] text-muted-foreground tabular-nums">{formatTime(entry.created_at)}</p>
              <p dir="auto" className="mt-0.5 line-clamp-2 text-xs leading-4 wrap-anywhere">{truncateText(entry.text, 110)}</p>
            </div>
            <Button
              type="button"
              aria-label="Copy transcript"
              aria-describedby={`${rowId}-${index}`}
              size="icon"
              variant="ghost"
              className="size-7 text-muted-foreground hover:bg-muted hover:text-foreground focus-visible:ring-inset focus-visible:ring-offset-0"
              disabled={copying}
              onClick={() => void copy(entry, index)}
            >
              {copied?.index === index && copied.entry === entry ? <Check className="size-3.5 text-primary" /> : <Copy className="size-3.5" />}
            </Button>
          </div>
        ))}
        {children ?? (entries.length === 0 && <p className="m-auto text-xs text-muted-foreground">No recent transcripts yet</p>)}
      </div>
      {copied && entries[copied.index] === copied.entry ? <span className="sr-only" role="status">Copied transcript</span> : null}
      <div className="@container grid shrink-0 grid-flow-col auto-cols-auto border-t border-border pt-1.5 text-[11px] leading-4 font-medium text-muted-foreground">
        {footer.map(([label, DefaultIcon]) => {
          const resume = label === 'Pause' && paused
          const Icon = resume ? Play : DefaultIcon
          const content = <><Icon aria-hidden="true" className="size-3 shrink-0 @max-[285px]:hidden" />{resume ? 'Resume' : label}</>
          const item = 'flex h-7 items-center justify-center gap-0.5'
          return actions ? (
            <button key={label} type="button" onClick={actions[label]} disabled={label === 'Pause' && pauseDisabled}
              className={cn(item, 'rounded-md transition-colors hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none disabled:opacity-50', resume && 'text-primary')}>
              {content}
            </button>
          ) : <span key={label} className={item}>{content}</span>
        })}
      </div>
      {!placement?.hide_tail && (
        <svg
          aria-hidden="true"
          viewBox="0 0 20 10"
          className={cn('absolute h-2.5 w-5 -translate-x-1/2 fill-popover stroke-border', tailOnTop ? '-top-2.5 rotate-180' : '-bottom-2.5')}
          style={{ left: placement ? placement.tail_x - 1 : 'calc(100% - 33px)' }}
        >
          <path d="M0 0L8 8Q10 10 12 8L20 0" />
        </svg>
      )}
    </section>
  )
}
