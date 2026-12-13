import { useEffect, useState, type ReactNode } from 'react'
import { Check, Copy, Download, History, Settings, X } from 'lucide-react'
import { toast } from 'sonner'
import { listen } from '@tauri-apps/api/event'

import { useBridge } from '@/bridge/bridgeContext'
import { useHistory } from '@/bridge/useHistory'
import { useRuntimeState } from '@/bridge/useRuntimeState'
import type { HistoryEntry } from '@/bridge/types'
import { Button } from '@/components/ui/button'
import { copyText } from '@/lib/clipboard'
import { cn } from '@/lib/cn'
import { truncateText } from '@/lib/format'
import { formatTime } from '@/lib/time'
import { hideAppToTray, hideQuickPopoverWindow, showMainWindow } from '@/tauri/windowControls'

interface PopoverPlacementEvent {
  tail_x: number
  tail_on_top: boolean
}

export function QuickHistoryPopoverSurface() {
  const bridge = useBridge()
  const { state } = useRuntimeState()
  const [{ tail_x: tailX, tail_on_top: tailOnTop }, setPlacement] = useState({ tail_x: 340, tail_on_top: false })
  const canRead = state !== null && state.connected !== false
  const { entries, loaded, error, refresh } = useHistory(bridge, canRead, state?.history_revision)
  const [copied, setCopied] = useState<{ entry: HistoryEntry; index: number } | null>(null)
  const [copying, setCopying] = useState(false)
  const message = error || state?.connection_error || state?.history_error

  useEffect(() => {
    if (!copied) return
    const timer = window.setTimeout(() => setCopied(null), 1500)
    return () => window.clearTimeout(timer)
  }, [copied])

  useEffect(() => {
    let unlisten: (() => void) | undefined
    let cancelled = false

    void listen<PopoverPlacementEvent>('local-dictation:popover-placement', ({ payload }) => {
      if (cancelled) return
      setPlacement((current) => current.tail_x === payload.tail_x && current.tail_on_top === payload.tail_on_top ? current : payload)
    }).then((nextUnlisten) => {
      if (cancelled) {
        nextUnlisten()
      } else {
        unlisten = nextUnlisten
      }
    }).catch(() => {
      // Browser/mock mode has no Tauri event bus.
    })

    return () => {
      cancelled = true
      unlisten?.()
    }
  }, [])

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

  async function openRoute(route: string) {
    try { await showMainWindow(route); await hideQuickPopoverWindow() }
    catch (cause) { toast.error(cause instanceof Error ? cause.message : 'Could not open the app') }
  }

  async function hideToTray() {
    try { await hideAppToTray() }
    catch (cause) { toast.error(cause instanceof Error ? cause.message : 'Could not hide to the tray') }
  }

  async function closePopover() {
    try { await hideQuickPopoverWindow() }
    catch (cause) { toast.error(cause instanceof Error ? cause.message : 'Could not close the popover') }
  }

  return (
    <main className="relative h-screen w-screen overflow-hidden bg-transparent">
      <section className={cn('absolute inset-x-0 flex flex-col rounded-2xl border border-border/80 bg-popover px-4 py-3 text-popover-foreground shadow-[0_18px_44px_-28px_rgba(15,23,42,0.55)]', tailOnTop ? 'top-3 bottom-0' : 'top-0 bottom-3')}>
        <div className="flex min-h-0 flex-1 flex-col gap-1.5 overflow-y-auto">
          {entries.slice(0, 3).map((entry, index) => (
            <div key={`${entry.created_at}-${index}`} className="grid shrink-0 grid-cols-[minmax(0,1fr)_34px] gap-3 border-b border-border/70 pb-1.5 last:border-0">
              <div className="min-w-0">
                <p className="text-xs text-muted-foreground">{formatTime(entry.created_at)}</p>
                <p dir="auto" className="mt-0.5 line-clamp-2 text-[13px] leading-5 wrap-anywhere">{truncateText(entry.text, 110)}</p>
              </div>
              <Button
                type="button"
                aria-label="Copy transcript"
                size="icon"
                variant="outline"
                className="size-8 self-center border-border/70 bg-background/60 text-muted-foreground shadow-none hover:bg-accent hover:text-accent-foreground"
                disabled={copying}
                onClick={() => void copy(entry, index)}
              >
                {copied?.index === index && copied.entry === entry
                  ? <Check className="h-3.5 w-3.5" />
                  : <Copy className="h-3.5 w-3.5" />}
              </Button>
            </div>
          ))}
          {message ? (
            <div role="alert" className="flex items-center gap-2 text-xs">
              <p className="wrap-anywhere text-destructive">{message}</p>
              {canRead && error ? <Button size="sm" variant="outline" onClick={refresh}>Retry</Button> : null}
            </div>
          ) : null}
          {entries.length === 0 && !message ? (
            <div className="grid min-h-28 place-items-center rounded-xl border border-dashed border-border/70 text-sm text-muted-foreground">
              {loaded ? 'No recent transcripts yet' : 'Loading history...'}
            </div>
          ) : null}
        </div>
        {copied && entries[copied.index] === copied.entry ? <span className="sr-only" role="status">Copied transcript</span> : null}
        <div className="mt-2 grid shrink-0 grid-cols-[1fr_1fr_0.85fr_0.85fr] divide-x divide-border/70 border-t border-border/70 pt-2 text-xs">
          <FooterItem icon={<Settings />} label="Settings" onClick={() => void openRoute('settings')} />
          <FooterItem icon={<History />} label="History" onClick={() => void openRoute('history')} />
          <FooterItem icon={<Download />} label="Tray" onClick={() => void hideToTray()} />
          <FooterItem icon={<X />} label="Close" onClick={() => void closePopover()} />
        </div>
        <div
          className={cn('absolute size-5 rotate-45 rounded-[4px] border-border/80 bg-popover', tailOnTop ? '-top-[9px] border-t border-l' : '-bottom-[9px] border-b border-r')}
          style={{ left: `${tailX - 10}px` }}
        />
        <div
          className={cn('absolute size-4 rotate-45 bg-popover', tailOnTop ? '-top-[5px]' : '-bottom-[5px]')}
          style={{ left: `${tailX - 8}px` }}
        />
      </section>
    </main>
  )
}

function FooterItem({ icon, label, onClick }: { icon: ReactNode; label: string; onClick: () => void }) {
  return (
    <button
      type="button"
      aria-label={label}
      onClick={onClick}
      className="flex min-w-0 items-center justify-center gap-1.5 px-1.5 py-1.5 text-muted-foreground transition hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
    >
      <span className="[&_svg]:size-3.5">{icon}</span>
      <span className="truncate">{label}</span>
    </button>
  )
}
