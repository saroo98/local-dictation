import type { ModelInfo, ModelOrder } from '@/bridge/types'

// A single model scan returns both rankings.
export function orderedModels(models: ModelInfo[], order: ModelOrder) {
  const rank = order === 'Speed' ? 'speed_rank' : 'accuracy_rank'
  return [...models].sort((a, b) => a[rank] - b[rank])
}
