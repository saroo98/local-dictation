import type { ModelInfo, ModelOrder, Settings } from '@/bridge/types'

// A saved tier can outlive its files. Custom registrations keep their own device choices.
export function localModelTier(model: ModelInfo | undefined, settings?: Settings) {
  const tier = model?.tier ?? settings?.model
  if (tier !== 'Starter English' && tier !== 'Turbo Q5') return
  if (model && (model.source_type !== 'local' || model.custom)) return
  if (settings?.custom_models.some((item) => item.name === tier)) return
  return tier
}

// A single model scan returns both rankings.
export function orderedModels(models: ModelInfo[], order: ModelOrder) {
  const rank = order === 'Speed' ? 'speed_rank' : 'accuracy_rank'
  return models.filter((model) => model.available || model.amd_available !== undefined || localModelTier(model) !== 'Turbo Q5')
    .sort((a, b) => a[rank] - b[rank])
}
