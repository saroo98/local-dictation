import type { HistoryEntry } from '@/bridge/types'
import { QuickHistoryPopoverPreview } from '@/components/dictation/QuickHistoryPopoverPreview'

export function BubblePreview({ entries }: { entries: HistoryEntry[] }) {
  return (
    <div className="flex w-full max-w-[328px] flex-col items-end gap-2">
      <QuickHistoryPopoverPreview entries={entries} />
      <div className="mr-3 grid size-11 place-items-center rounded-full border border-white/30 bg-[#6250C8] text-white">
        <img src="/branding/icon-white.svg" alt="" className="h-7 w-7" draggable={false} />
      </div>
    </div>
  )
}
