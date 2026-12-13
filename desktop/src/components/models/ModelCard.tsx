import { Copy, Download, FolderOpen } from 'lucide-react'

import type { ModelInfo } from '@/bridge/types'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { localModelTier } from '@/lib/models'

interface ModelCardProps {
  model: ModelInfo
  onDownload: (tier: string) => void
  onCopyPath: (tier: string) => void
  onOpenFolder: (tier: string) => void
  disabled?: boolean
}

export function ModelCard({ model, onDownload, onCopyPath, onOpenFolder, disabled = false }: ModelCardProps) {
  const local = model.source_type === 'local'
  const localTier = localModelTier(model)
  const downloading = model.download_status === 'downloading'
  const downloadFailed = model.download_status === 'error'
  const downloadLabel = model.available ? 'Installed' : downloading ? 'Downloading...' : 'Download'
  const statusLabel = model.available ? 'Installed' : local ? 'Folder unavailable' : downloading ? 'Downloading' : downloadFailed ? 'Error' : 'Not installed'
  const statusClass = model.available
    ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 shadow-none'
    : downloadFailed
      ? 'border-destructive/30 bg-destructive/10 text-destructive dark:text-red-300 shadow-none'
      : 'border-border bg-secondary text-secondary-foreground shadow-none'

  return (
    <Card data-testid="model-card" className="flex flex-col">
      <CardHeader>
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0 wrap-anywhere">
            <CardTitle>{model.tier} ({model.size_text})</CardTitle>
            {!local && <CardDescription>{model.model_name}</CardDescription>}
          </div>
          <Badge variant="outline" className={statusClass}>
            {statusLabel}
          </Badge>
        </div>
      </CardHeader>
      <CardContent className="flex flex-1 flex-col gap-4">
        <p className="text-sm leading-6 text-muted-foreground">
          {local && !model.available ? 'Reconnect the drive or restore the missing model files, then check folders again.' : model.description}
        </p>
        {downloadFailed ? <p className="text-sm text-destructive">{model.download_error || 'Download failed.'}</p> : null}
        {localTier ? (
          <p className="mt-auto text-sm">
            {localTier === 'Turbo Q5'
              ? 'Auto always uses the NVIDIA GPU. CPU fallback is unavailable.'
              : 'In Settings, choose Starter English, set Input Language to English (US) and set Device to Auto or CPU.'}
          </p>
        ) : <div className="wrap-anywhere rounded-xl bg-secondary/60 p-3 text-xs text-muted-foreground">
          {model.repo_id && <p className="mb-1 font-medium text-foreground">{model.repo_id}</p>}
          <p>{model.cache_dir}</p>
        </div>}
        {!localTier && <div className="mt-auto flex flex-wrap gap-2">
          {!local && (
            <Button type="button" variant="outline" size="sm" disabled={disabled || model.available || downloading} onClick={() => onDownload(model.tier)}>
              <Download className="h-3.5 w-3.5" /> {downloadLabel}
            </Button>
          )}
          <Button type="button" variant="secondary" size="sm" disabled={disabled} onClick={() => onOpenFolder(model.tier)}>
            <FolderOpen className="h-3.5 w-3.5" /> Open folder
          </Button>
          <Button
            type="button"
            variant="ghost"
            size="sm"
            disabled={disabled}
            onClick={() => {
              onCopyPath(model.tier)
            }}
          >
            <Copy className="h-3.5 w-3.5" /> Copy path
          </Button>
        </div>}
      </CardContent>
    </Card>
  )
}
