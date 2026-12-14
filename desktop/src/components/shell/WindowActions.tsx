import { CircleDot, Move, PanelBottomClose, RotateCcw } from 'lucide-react'
import { useState, type KeyboardEvent } from 'react'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
import { Modal } from '@/components/ui/Modal'
import { hideAppToTray, placeBubbleWindow, restoreBubbleWindow } from '@/tauri/windowControls'

export function WindowActions() {
  const [open, setOpen] = useState(false)
  const [point, setPoint] = useState({ x: 90, y: 80 })
  const [busy, setBusy] = useState(false)

  async function run(action: () => Promise<void>) {
    if (busy) return
    setBusy(true)
    setOpen(false)
    try { await action() }
    catch { toast.error('Could not change the window. Try again.') }
    finally { setBusy(false) }
  }

  function adjust(event: KeyboardEvent) {
    const step = event.shiftKey ? 10 : 1
    const dx = event.key === 'ArrowLeft' ? -step : event.key === 'ArrowRight' ? step : 0
    const dy = event.key === 'ArrowUp' ? -step : event.key === 'ArrowDown' ? step : 0
    if (!dx && !dy) return
    event.preventDefault()
    setPoint(({ x, y }) => ({ x: Math.min(100, Math.max(0, x + dx)), y: Math.min(100, Math.max(0, y + dy)) }))
  }

  return (
    <>
      <Button variant="outline" size="sm" aria-haspopup="dialog" disabled={busy} onClick={() => setOpen(true)}>
        <CircleDot /> Window
      </Button>
      {open && (
        <Modal title="Bubble and tray" description="Right-click the bubble for recent transcripts." onDismiss={() => setOpen(false)}>
          <div className="flex flex-wrap gap-2">
            <Button data-initial variant="outline" onClick={() => void run(restoreBubbleWindow)}><CircleDot /> Show bubble</Button>
            <Button variant="outline" onClick={() => void run(hideAppToTray)}><PanelBottomClose /> Hide to tray</Button>
          </div>
          <div className="space-y-2">
            <h3 className="font-semibold">Move on this display</h3>
            <p id="placement-help" className="text-sm text-muted-foreground">Click to place, or use the arrow keys.</p>
            <button type="button" aria-label="Choose bubble position" aria-describedby="placement-help placement-output"
              className="relative block h-28 [@media(max-height:30rem)]:h-20 w-full cursor-crosshair rounded-lg border border-input bg-muted focus-visible:outline-2 focus-visible:outline-ring"
              onKeyDown={adjust}
              onClick={(event) => {
                if (event.detail === 0) return
                const rect = event.currentTarget.getBoundingClientRect()
                const percent = (value: number, size: number) => Math.max(0, Math.min(100, Math.round(100 * (value - 10) / (size - 20))))
                setPoint({ x: percent(event.clientX - rect.left, rect.width), y: percent(event.clientY - rect.top, rect.height) })
              }}>
              <span className="pointer-events-none absolute inset-2.5">
                <span className="absolute size-5 -translate-x-1/2 -translate-y-1/2 rounded-full bg-primary" style={{ left: point.x + '%', top: point.y + '%' }} />
              </span>
            </button>
            <output id="placement-output" className="block text-center text-[0.8125rem] text-muted-foreground tabular-nums">{point.x}% from left · {point.y}% from top</output>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Button variant="ghost" className="mr-auto" title="Move above the taskbar" onClick={() => void run(() => placeBubbleWindow())}><RotateCcw /> Reset</Button>
            <Button variant="outline" onClick={() => setOpen(false)}>Cancel</Button>
            <Button onClick={() => void run(() => placeBubbleWindow(point))}><Move /> Move bubble</Button>
          </div>
        </Modal>
      )}
    </>
  )
}
