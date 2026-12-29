import { Copy, Download, FolderOpen, Trash2 } from 'lucide-react'
import { useState } from 'react'

import type { ModelInfo } from '@/bridge/types'
import { DeleteModelDialog } from '@/components/models/DeleteModelDialog'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { localModelTier } from '@/lib/models'

interface ModelCardProps {
  model: ModelInfo
  onDownload: (tier: string, amd?: boolean) => void
  onDelete?: (tier: string) => Promise<void>
  selected?: boolean
  removalBlocked?: boolean
  onCopyPath: (tier: string) => void
  onOpenFolder: (tier: string) => void
  disabled?: boolean
}

export function ModelCard({
  model, onDownload, onDelete, onCopyPath, onOpenFolder,
  selected = false, removalBlocked = false, disabled = false,
}: ModelCardProps) {
  const [confirming, setConfirming] = useState(false)
  const local = model.source_type === 'local'
  const localTier = localModelTier(model)
  const standardDownload = !local || (localTier === 'Starter English' && !model.available)
  const separateAmd = !model.custom && localTier !== 'Starter English' && model.amd_available !== undefined
  const unregisterOnly = Boolean(model.unregister_only || (local && model.custom))
  const downloading = model.download_status === 'downloading'
  const downloadFailed = model.download_status === 'error'
  const deletionDisabled = disabled || removalBlocked || downloading
  const downloadLabel = downloading && !separateAmd ? 'Downloading...' : 'Download'
  const missingFolder = local && !localTier && !model.available
  const installed = model.available || (separateAmd && model.amd_available)
  let statusLabel = 'Not installed'
  if (downloading) statusLabel = 'Downloading'
  else if (selected && installed) statusLabel = 'In use'
  else if (model.available) statusLabel = 'Installed'
  else if (installed) statusLabel = 'AMD only'
  else if (missingFolder) statusLabel = 'Folder unavailable'
  else if (downloadFailed) statusLabel = 'Error'
  const statusClass = installed && !downloading
    ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 shadow-none'
    : downloadFailed
      ? 'border-destructive/30 bg-destructive/10 text-destructive dark:text-red-300 shadow-none'
      : 'border-border bg-secondary text-secondary-foreground shadow-none'

  return (
    <Card data-testid="model-card" className="flex flex-col">
      <CardHeader className="pb-2">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div className="min-w-0 wrap-anywhere">
            <CardTitle>{model.tier}{(!local || model.available) && ` (${model.size_text})`}</CardTitle>
          </div>
          <Badge variant="outline" className={statusClass}>
            {statusLabel}
          </Badge>
        </div>
      </CardHeader>
      <CardContent className="flex flex-1 flex-col gap-2 text-sm wrap-anywhere">
        <p className="text-muted-foreground">
          {missingFolder ? 'Reconnect the drive or restore the missing model files, then check folders again.' : model.description}
        </p>
        {downloadFailed ? <p role="alert" className="text-destructive">{model.download_error || 'Download failed.'}</p> : null}
        <details className="text-[0.8125rem] text-muted-foreground">
          <summary className="min-h-7 cursor-pointer font-medium">{localTier ? 'Setup' : 'Model details'}</summary>
          {!local && <CardDescription>{model.model_name}</CardDescription>}
          {localTier === 'Starter English' && <p>Choose English (US) in Settings. Use Auto or CPU, or choose AMD on compatible hardware.</p>}
          {localTier === 'Turbo Q5' && (
            <p>{model.auto_amd ? 'Auto can use the AMD version. CPU fallback is unavailable.' : model.available ? 'Auto uses the NVIDIA GPU. CPU fallback is unavailable.' : 'Reinstall the Turbo Q5 add-on to use NVIDIA.'}</p>
          )}
          {model.tiny_languages && <p>Choose Auto or CPU only in Settings. TinyASR by dkaraush · GPL-3.0-or-later.</p>}
          {!localTier && (
            <div className="text-xs text-muted-foreground">
              {model.repo_id && <p className="mb-1 font-medium text-foreground">{model.repo_id}</p>}
              <p>{model.cache_dir}</p>
            </div>
          )}
          {model.removable && selected && <p>Choose another model in Settings before removing this one.</p>}
        </details>
        <div className="mt-auto flex flex-col gap-2 has-[>div:only-child:empty]:hidden">
          {separateAmd && (
            <div className="flex flex-wrap items-center justify-between gap-2 border-t pt-2">
              <p className="text-xs font-medium">
                {model.amd_available ? 'AMD installed' : 'AMD'}{model.amd_size_text && ` · ${model.amd_size_text}`}
              </p>
              {!model.amd_available && (
                <Button type="button" variant="outline" size="sm" disabled={disabled || downloading} onClick={() => onDownload(model.tier, true)}>
                  <Download className="size-3.5" /> Download for AMD
                </Button>
              )}
            </div>
          )}
          <div className="flex flex-wrap items-center gap-2">
            {standardDownload && !model.available && (
              <Button type="button" variant="outline" size="sm" disabled={disabled || downloading} onClick={() => onDownload(model.tier)}>
                <Download className="size-3.5" /> {downloadLabel}
              </Button>
            )}
            {!localTier && (
              <>
                <Button type="button" variant="secondary" size="sm" disabled={disabled} onClick={() => onOpenFolder(model.tier)}>
                  <FolderOpen className="size-3.5" /> Open folder
                </Button>
                <Button type="button" variant="ghost" size="sm" disabled={disabled} onClick={() => onCopyPath(model.tier)}>
                  <Copy className="size-3.5" /> Copy path
                </Button>
              </>
            )}
            {model.removable && !selected && onDelete && (
              <>
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  className="ml-auto text-destructive hover:bg-destructive/10 hover:text-destructive"
                  aria-label={unregisterOnly ? `Remove ${model.tier} from list` : `Delete ${model.tier}`}
                  aria-haspopup="dialog"
                  disabled={deletionDisabled}
                  onClick={() => setConfirming(true)}
                >
                  <Trash2 className="size-3.5" /> {unregisterOnly ? 'Remove from list' : 'Delete'}
                </Button>
                {confirming && (
                  <DeleteModelDialog
                    model={model}
                    unregisterOnly={unregisterOnly}
                    disabled={deletionDisabled}
                    onDelete={onDelete}
                    onDismiss={() => setConfirming(false)}
                  />
                )}
              </>
            )}
          </div>
        </div>
      </CardContent>
    </Card>
  )
}
