import { useEffect, useEffectEvent, useReducer, useRef, useState } from 'react'
import { toast } from 'sonner'

import { useBridge } from '@/bridge/bridgeContext'
import { useRuntimeState } from '@/bridge/useRuntimeState'
import type { ModelInfo, ModelOrder } from '@/bridge/types'
import { AddCustomModelDialog } from '@/components/models/AddCustomModelDialog'
import { ModelCard } from '@/components/models/ModelCard'
import { ModelOrderToggle } from '@/components/models/ModelOrderToggle'
import type { RoutePageProps } from '@/app/routes'
import { Button } from '@/components/ui/button'
import { orderedModels } from '@/lib/models'
import { observeWindowVisibility } from '@/tauri/windowControls'

export function ModelsPage({ onNavigate }: RoutePageProps = {}) {
  const bridge = useBridge()
  const { state, backendReady } = useRuntimeState()
  const [order, setOrder] = useState<ModelOrder>('Speed')
  const [models, setModels] = useState<ModelInfo[]>([])
  const [error, setError] = useState<string | null>(null)
  const [loaded, setLoaded] = useState(false)
  const [retry, setRetry] = useState<'idle' | 'pending' | 'requested'>('idle')
  const [revision, refresh] = useReducer((value: number) => value + 1, 0)
  const pendingDownloads = useRef(new Set<string>())
  const canRead = backendReady && state !== null && state.connected !== false
  const selectedInstalled = models.some((model) => model.tier === state?.activeModel && (model.available || model.amd_available))
  const disconnectedFolder = models.some((model) => model.custom && model.source_type === 'local' && !model.available)
  const downloadsActive = models.some((model) => model.download_status === 'downloading')
  const removalBlocked = state?.recording || state?.transcribing || downloadsActive

  const downloading = useEffectEvent((list?: ModelInfo[]) => list?.some((model) => model.download_status === 'downloading') ?? downloadsActive)
  useEffect(() => {
    if (!canRead) return
    let readId = 0
    let timer: number | undefined

    async function readModels() {
      const id = ++readId
      let next: ModelInfo[] | undefined
      try {
        next = await bridge.getModels('Speed')
        if (id !== readId) return
        setModels(next)
        setError(null)
        setLoaded(true)
      } catch (cause) {
        if (id !== readId) return
        setError(cause instanceof Error ? cause.message : 'Could not load models')
      }
      if (downloading(next)) timer = window.setTimeout(readModels, 1500)
    }

    function cancelRead() {
      readId += 1
      window.clearTimeout(timer)
    }
    const stop = observeWindowVisibility((visible) => {
      if (visible) void readModels()
      else cancelRead()
    })
    return () => { stop(); cancelRead() }
  }, [bridge, canRead, revision])

  const deleteModel = bridge.deleteModel
  const removeModel = deleteModel && (async (tier: string) => {
    await deleteModel(tier)
    // A failed rescan must not leave the old files or registration actionable.
    setModels((current) => current.filter((model) => model.tier !== tier))
    toast.success(`Removed ${tier}`)
    refresh()
  })

  async function download(tier: string, amd = false) {
    if (pendingDownloads.current.has(tier) || !canRead) return
    pendingDownloads.current.add(tier)
    setModels((current) => current.map((model) => model.tier === tier ? { ...model, download_status: 'downloading', download_error: '' } : model))
    try {
      if (amd) await bridge.downloadModel(tier, true)
      else await bridge.downloadModel(tier)
      toast.success(`Download started for ${tier}${amd ? ' on AMD' : ''}`)
      refresh()
    } catch (cause) {
      const message = cause instanceof Error ? cause.message : 'Could not start model download'
      setModels((current) => current.map((model) => model.tier === tier ? { ...model, download_status: 'error', download_error: message } : model))
      toast.error(message)
    } finally { pendingDownloads.current.delete(tier) }
  }

  async function retryResources() {
    if (retry === 'pending') return
    setRetry('pending')
    try {
      await bridge.retryResources()
      await bridge.getState()
      setRetry('requested')
    } catch (cause) {
      setRetry('idle')
      toast.error(cause instanceof Error ? cause.message : 'Could not retry recording resources')
    }
  }

  return (
    <div className="min-w-0 wrap-anywhere">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2 text-sm">
        <p className="text-muted-foreground">Sort models by speed or accuracy.</p>
        {onNavigate && <Button variant="link" size="sm" className="px-0 text-sm" onClick={() => onNavigate('settings')}>Choose model</Button>}
      </div>
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2 sm:mb-4">
        <ModelOrderToggle value={order} onChange={setOrder} />
        {disconnectedFolder && (
          <Button variant="outline" disabled={!canRead} onClick={refresh}>Check folders again</Button>
        )}
        <AddCustomModelDialog
          disabled={!canRead || Boolean(state?.loading)}
          onAdd={async (name, source) => {
            await bridge.addCustomModel(name, source)
            refresh()
          }}
        />
      </div>
      {error || !canRead ? (
        <div role="alert" className="mb-4 flex flex-wrap items-center gap-3 text-sm">
          <p className="text-destructive">{error ?? state?.connection_error ?? 'Waiting for dictation…'}</p>
          <Button variant="outline" onClick={refresh} disabled={!canRead}>Retry models</Button>
        </div>
      ) : null}
      {canRead && selectedInstalled && state.recording_ready === false && (
        <div className="mb-4 flex flex-wrap items-center gap-3 text-sm">
          <p role="status">{state.loading ? 'Loading recording resources…' : `${state.activeModel} is already selected. Retry to load it and check your microphone.`}</p>
          <Button disabled={retry === 'pending' || state.loading || state.recording || state.transcribing} onClick={() => void retryResources()}>
            Retry resources
          </Button>
          {retry === 'requested' && !state.loading && state.error && (
            <p role="alert" className="text-destructive">{state.error}</p>
          )}
        </div>
      )}
      {!loaded && !error && canRead ? <p className="mb-4 text-sm text-muted-foreground">Loading models...</p> : null}
      <div className="grid grid-cols-[repeat(auto-fill,minmax(min(100%,22rem),1fr))] gap-3 sm:gap-4">
        {orderedModels(models, order).map((model) => (
          <ModelCard
            key={model.tier}
            model={model}
            selected={model.tier === state?.activeModel}
            removalBlocked={removalBlocked}
            disabled={!canRead || Boolean(state?.loading)}
            onDownload={download}
            onDelete={removeModel}
            onCopyPath={(tier) => {
              void bridge
                .copyModelPath(tier)
                .then(() => toast.success('Model path copied'))
                .catch((error: unknown) => {
                  toast.error(error instanceof Error ? error.message : 'Could not copy model path')
                })
            }}
            onOpenFolder={(tier) => {
              void bridge.openModelFolder(tier).catch((error: unknown) => {
                toast.error(error instanceof Error ? error.message : 'Could not open model folder')
              })
            }}
          />
        ))}
      </div>
    </div>
  )
}
