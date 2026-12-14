import { useMemo, useRef, useState } from 'react'
import { toast } from 'sonner'

import { useBridge } from '@/bridge/bridgeContext'
import { useHistory } from '@/bridge/useHistory'
import { useRuntimeState } from '@/bridge/useRuntimeState'
import { Modal } from '@/components/ui/Modal'
import { HistoryList } from '@/components/history/HistoryList'
import { HistorySearch } from '@/components/history/HistorySearch'
import { PageHeader } from '@/components/shell/PageHeader'
import { Button } from '@/components/ui/button'

export function HistoryPage() {
  const bridge = useBridge()
  const { state, backendReady } = useRuntimeState()
  const [query, setQuery] = useState('')
  const [confirmation, setConfirmation] = useState<{ count: number; revision?: number; corrupt: boolean } | null>(null)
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
    if (!confirmation || !canRead || actionPending.current) return
    actionPending.current = true
    setPending(true)
    setConfirmation(null)
    try {
      await bridge.clearHistory(confirmation.revision)
      setQuery('')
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
    <div className="max-w-[52rem] min-w-0 wrap-anywhere">
      <PageHeader description="Exports include all saved transcripts." />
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
        <Button type="button" variant="ghost" className="ml-auto px-2 text-destructive hover:bg-destructive/10 hover:text-destructive"
          disabled={!canRead || pending || (entries.length === 0 && !state?.history_error)}
          aria-haspopup="dialog" onClick={() => setConfirmation({ count: entries.length, revision: state?.history_revision, corrupt: Boolean(state?.history_error) })}>
          Clear all history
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
      ) : filtered.length ? <HistoryList entries={filtered} /> : entries.length ? (
        <div className="space-y-3 py-6 text-center text-sm">
          <p>No transcripts match your search.</p>
          <Button variant="outline" onClick={() => setQuery('')}>Reset search</Button>
        </div>
      ) : <p className="py-8 text-center text-muted-foreground">No transcripts yet. Your next dictation will appear here.</p>}
      {confirmation && (
        <Modal alert title="Clear all history?" onDismiss={() => setConfirmation(null)}
          description={confirmation.corrupt
            ? 'Back up the unreadable history file and replace it with an empty history? This also cancels any pending paste.'
            : `This permanently deletes ${confirmation.count === 1 ? 'the saved transcript' : `all ${confirmation.count} saved transcripts`}, including any hidden by search. Any pending paste will be cancelled.`}>
          {confirmation.revision !== state?.history_revision && <p role="alert" className="text-sm text-destructive">History changed. Cancel and review the latest transcripts.</p>}
          <div className="flex flex-wrap justify-end gap-2">
            <Button data-initial variant="outline" onClick={() => setConfirmation(null)}>Cancel</Button>
            <Button variant="destructive" disabled={!canRead || pending || confirmation.revision !== state?.history_revision} onClick={() => void clearHistory()}>Confirm clear</Button>
          </div>
        </Modal>
      )}
    </div>
  )
}
