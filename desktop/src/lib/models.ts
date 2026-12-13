import type { ModelInfo, ModelOrder } from '@/bridge/types'

// An existing custom registration can have the same display name.
export function isBundledStarter(model: ModelInfo) {
  return model.tier === 'Starter English' && model.source_type === 'local' && !model.custom
}

// A single model scan returns both rankings.
export function orderedModels(models: ModelInfo[], order: ModelOrder) {
  const rank = order === 'Speed' ? 'speed_rank' : 'accuracy_rank'
  return [...models].sort((a, b) => a[rank] - b[rank])
}
