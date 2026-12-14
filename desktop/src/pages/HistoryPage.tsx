import { useMemo, useRef, useState } from 'react'
import { toast } from 'sonner'

import { useBridge } from '@/bridge/bridgeContext'
import { useHistory } from '@/bridge/useHistory'
import { useRuntimeState } from '@/bridge/useRuntimeState'
import { EmptyHistory } from '@/components/history/EmptyHistory'
import { HistoryList } from '@/components/history/HistoryList'
import { HistorySearch } from '@/components/history/HistorySearch'
import { PageHeader } from '@/components/shell/PageHeader'
import { Button } from '@/components/ui/button'

export function HistoryPage() {
  const bridge = useBridge()
  const { state, backendReady } = useRuntimeState()
  const [query, setQuery] = useState('')
  const [pending, setPending] = useState(false)
  const actionPending = useRef(false)
  const canRead = backendReady && state !== null && state.connected !== false
  const { entries, loaded, error, refresh, forgetEntries } = useHistory(bridge, canRead, state?.history_revision)
  const canExport = !pending && entries.length > 0

  const filtered = useMemo(() => {
    const normalized = query.trim().toLowerCase()
    if (!normalized) return entries
    return entries.filter((entry) => entry.text.toLowerCase().includes(normalized))
  }, [entries, query])

  async function clearHistory() {
    if (actionPending.current) return
    actionPending.current = true
    setPending(true)
    try {
      await bridge.clearHistory()
      forgetEntries()
      toast.success('History cleared')
    } catch (error) {
      toast.error(error instanceof Error ? error.message : 'Could not clear history')
    } finally { actionPending.current = false; setPending(false) }
  }

  async function exportHistory(format: 'txt' | 'md') {
    if (actionPending.current) return
    actionPending.current = true
    setPending(true)
    try {
      const path = await bridge.exportHistory(format)
      toast.success(`Exported to ${path}`)
    } catch (error) {
      toast.error(error instanceof Error ? error.message : `Could not export ${format.toUpperCase()}`)
    } finally { actionPending.current = false; setPending(false) }
  }

  return (
    <div className="min-w-0 wrap-anywhere">
      <PageHeader description="Search the last five transcripts. Export and Clear apply to the entire history." />
      <div className="mb-3 flex flex-wrap items-center gap-2 sm:mb-4">
        <div className="min-w-0 basis-full sm:flex-[1_1_12rem]">
          <HistorySearch value={query} onChange={setQuery} />
        </div>
        <Button type="button" variant="outline" disabled={!canExport} onClick={() => void exportHistory('txt')}>
          Export TXT
        </Button>
        <Button type="button" variant="outline" disabled={!canExport} onClick={() => void exportHistory('md')}>
          Export MD
        </Button>
        <Button type="button" variant="ghost" disabled={!canRead || pending || (entries.length === 0 && !state?.history_error)} onClick={() => void clearHistory()}>
          Clear
        </Button>
      </div>
      {canRead && state.history_error ? <p role="alert" className="mb-4 text-sm text-destructive">
        {state.history_error} Clear to recover an empty history. The unreadable file will be backed up first.
      </p> : error || !canRead ? (
        <div role="alert" className="mb-4 flex flex-wrap items-center gap-3 text-sm">
          <p className="text-destructive">{error ?? state?.connection_error ?? 'Waiting for dictation…'}</p>
          <Button variant="outline" disabled={!canRead} onClick={refresh}>Retry history</Button>
        </div>
      ) : !loaded ? (
        <p className="text-sm text-muted-foreground">Loading history...</p>
      ) : filtered.length ? <HistoryList entries={filtered} /> : <EmptyHistory />}
    </div>
  )
}
