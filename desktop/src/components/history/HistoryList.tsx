import type { HistoryEntry } from '@/bridge/types'
import { HistoryRow } from '@/components/history/HistoryRow'

export function HistoryList({ entries }: { entries: HistoryEntry[] }) {
  return (
    <div className="divide-y border-y">
      {entries.map((entry, index) => (
        <HistoryRow key={`${entry.created_at}-${index}`} entry={entry} position={index + 1} />
      ))}
    </div>
  )
}
