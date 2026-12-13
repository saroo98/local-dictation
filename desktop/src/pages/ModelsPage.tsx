import { useEffect, useEffectEvent, useReducer, useRef, useState } from 'react'
import { toast } from 'sonner'

import { useBridge } from '@/bridge/bridgeContext'
import { useRuntimeState } from '@/bridge/useRuntimeState'
import type { ModelInfo, ModelOrder } from '@/bridge/types'
import { AddCustomModelDialog } from '@/components/models/AddCustomModelDialog'
import { ModelCard } from '@/components/models/ModelCard'
import { ModelOrderToggle } from '@/components/models/ModelOrderToggle'
import { PageHeader } from '@/components/shell/PageHeader'
import { Button } from '@/components/ui/button'
import { orderedModels } from '@/lib/models'
import { observeWindowVisibility } from '@/tauri/windowControls'

export function ModelsPage() {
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
  const selectedInstalled = models.some((model) => model.tier === state?.activeModel && model.available)
  const disconnectedFolder = models.some((model) => model.source_type === 'local' && !model.available)

  const downloading = useEffectEvent((list = models) => list.some((model) => model.download_status === 'downloading'))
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

  async function download(tier: string) {
    if (pendingDownloads.current.has(tier) || !canRead) return
    pendingDownloads.current.add(tier)
    setModels((current) => current.map((model) => model.tier === tier ? { ...model, download_status: 'downloading', download_error: '' } : model))
    try {
      await bridge.downloadModel(tier)
      toast.success(`Download started: ${tier}`)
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
    <div>
      <PageHeader title="Models" description="Choose an installed model in Settings, download another or add your own." />
      <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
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
        <div role="alert" className="mb-4 flex items-center gap-3 text-sm">
          <p className="text-destructive">{error ?? state?.connection_error ?? 'Waiting for the backend...'}</p>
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
      <div className="grid gap-4 lg:grid-cols-2">
        {orderedModels(models, order).map((model) => (
          <ModelCard
            key={model.tier}
            model={model}
            disabled={!canRead || Boolean(state?.loading)}
            onDownload={(tier) => { void download(tier) }}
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
