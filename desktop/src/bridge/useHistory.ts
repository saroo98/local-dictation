import { useEffect, useReducer, useRef, useState } from 'react'

import type { Bridge, HistoryEntry } from '@/bridge/types'
import { observeWindowVisibility } from '@/tauri/windowControls'

type HistorySnapshot = { revision: number; entries: HistoryEntry[]; error?: string }

export function useHistory(bridge: Bridge, canRead: boolean, revision = 0) {
  const [snapshot, setSnapshot] = useState<HistorySnapshot | null>(null)
  const [attempt, refresh] = useReducer((value: number) => value + 1, 0)
  const activeRead = useRef<{ revision: number } | null>(null)

  // A restarted backend can reuse the previous history revision.
  if (!canRead && snapshot) setSnapshot(null)

  useEffect(() => {
    if (!canRead) return
    const stop = observeWindowVisibility((visible) => {
      if (!visible) { activeRead.current = null; setSnapshot(null); return }
      const request = { revision }
      activeRead.current = request
      void bridge.getHistory().then((entries) => {
        if (activeRead.current === request) setSnapshot({ revision, entries })
      }).catch((cause: unknown) => {
        if (activeRead.current !== request) return
        const error = cause instanceof Error ? cause.message : 'Could not load history'
        setSnapshot({ revision, entries: [], error })
      })
    })
    return () => { activeRead.current = null; stop() }
  }, [bridge, canRead, revision, attempt])

  // A newer revision may be a clear. Never offer copies from an older snapshot.
  const current = canRead && snapshot?.revision === revision ? snapshot : null
  function forgetEntries() {
    if (activeRead.current?.revision === revision) activeRead.current = null
    setSnapshot((previous) => !previous || previous.revision === revision ? { revision, entries: [] } : previous)
  }
  return { entries: current?.entries ?? [], loaded: !!current, error: current?.error, refresh, forgetEntries }
}
