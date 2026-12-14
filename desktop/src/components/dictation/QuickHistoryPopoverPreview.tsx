import type { HistoryEntry } from '@/bridge/types'
import { QuickHistoryPanel } from '@/components/dictation/QuickHistoryPanel'

export function QuickHistoryPopoverPreview({ entries }: { entries: HistoryEntry[] }) {
  return (
    <div className="relative h-[240px] w-full max-w-[328px]">
      <QuickHistoryPanel entries={entries} />
    </div>
  )
}
