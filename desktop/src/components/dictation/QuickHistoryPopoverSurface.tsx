import { useEffect, useState } from 'react'
import { toast } from 'sonner'
import { listen } from '@tauri-apps/api/event'

import { useBridge } from '@/bridge/bridgeContext'
import { useHistory } from '@/bridge/useHistory'
import { useRuntimeState } from '@/bridge/useRuntimeState'
import { QuickHistoryPanel, type PopoverPlacement } from '@/components/dictation/QuickHistoryPanel'
import { Button } from '@/components/ui/button'
import { hideAppToTray, hideQuickPopoverWindow, showMainWindow } from '@/tauri/windowControls'

export function QuickHistoryPopoverSurface() {
  const bridge = useBridge()
  const { state } = useRuntimeState()
  const [placement, setPlacement] = useState<PopoverPlacement>()
  const canRead = state !== null && state.connected !== false
  const { entries, loaded, error, refresh } = useHistory(bridge, canRead, state?.history_revision)
  const message = error || state?.connection_error || state?.history_error

  useEffect(() => {
    let unlisten: (() => void) | undefined
    let cancelled = false

    void listen<PopoverPlacement>('local-dictation:popover-placement', ({ payload }) => {
      if (cancelled) return
      setPlacement((current) =>
        current?.tail_x === payload.tail_x && current.tail_on_top === payload.tail_on_top && current.hide_tail === payload.hide_tail
          ? current
          : payload,
      )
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
    <main
      className="relative h-screen w-screen overflow-hidden bg-transparent"
      onPointerDown={(event) => {
        if (event.target === event.currentTarget) void closePopover()
      }}
    >
      <QuickHistoryPanel
        entries={entries}
        placement={placement}
        actions={{
          Settings: () => void openRoute('settings'),
          History: () => void openRoute('history'),
          Tray: hideToTray,
          Close: closePopover,
        }}
      >
        {message ? (
          <div role="alert" className="flex items-center gap-2 py-2 text-xs">
            <p className="wrap-anywhere text-destructive">{message}</p>
            {canRead && error ? <Button size="sm" variant="outline" onClick={refresh}>Retry</Button> : null}
          </div>
        ) : !loaded && !entries.length ? (
          <p className="m-auto text-xs text-muted-foreground">Loading history...</p>
        ) : null}
      </QuickHistoryPanel>
    </main>
  )
}
