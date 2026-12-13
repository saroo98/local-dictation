import { useEffect, useReducer, useState } from 'react'

import type { Bridge, HistoryEntry } from '@/bridge/types'
import { observeWindowVisibility } from '@/tauri/windowControls'

type HistorySnapshot = { revision: number; entries: HistoryEntry[]; error?: string }

export function useHistory(bridge: Bridge, canRead: boolean, revision = 0) {
  const [snapshot, setSnapshot] = useState<HistorySnapshot | null>(null)
  const [attempt, refresh] = useReducer((value: number) => value + 1, 0)

  useEffect(() => {
    if (!canRead) return
    let generation = 0
    const stop = observeWindowVisibility((visible) => {
      const id = ++generation
      if (!visible) { setSnapshot(null); return }
      void bridge.getHistory().then((entries) => {
        if (generation === id) setSnapshot({ revision, entries })
      }).catch((cause: unknown) => {
        if (generation !== id) return
        const error = cause instanceof Error ? cause.message : 'Could not load history'
        setSnapshot({ revision, entries: [], error })
      })
    })
    return () => { generation += 1; stop() }
  }, [bridge, canRead, revision, attempt])

  // A newer revision may be a clear. Never offer copies from an older snapshot.
  const current = canRead && snapshot?.revision === revision ? snapshot : null
  function forgetEntries() {
    setSnapshot((previous) => previous?.revision === revision ? { revision, entries: [] } : previous)
  }
  return { entries: current?.entries ?? [], loaded: !!current, error: current?.error, refresh, forgetEntries }
}
