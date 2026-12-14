import { RefreshCw } from 'lucide-react'
import { useEffect, useState } from 'react'
import { useBridge } from '@/bridge/bridgeContext'
import { useRuntimeState } from '@/bridge/useRuntimeState'
import type { Microphone } from '@/bridge/types'
import { Button } from '@/components/ui/button'
import { SimpleSelect } from '@/components/ui/simple-select'

interface Props {
  value?: string
  onChange?: (id: string) => void
  disabled?: boolean
}

export function MicrophoneSelect({ value, onChange, disabled }: Props) {
  const bridge = useBridge()
  const { backendReady, state } = useRuntimeState()
  const [inputs, setInputs] = useState<Microphone[]>([])
  const [current, setCurrent] = useState<string>()
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const immediate = !onChange
  const available = backendReady && state?.connected !== false
  const selected = immediate ? current : value

  useEffect(() => {
    if (!bridge.listMicrophones || !available) return
    let cancelled = false
    void Promise.all([bridge.listMicrophones(), immediate ? bridge.getSettings() : undefined])
      .then(([devices, settings]) => {
        if (cancelled) return
        setInputs(devices)
        setCurrent(settings?.microphone ?? '')
        setError('')
      }).catch(() => {
        if (!cancelled) setError('Couldn’t list microphones. Refresh to try again.')
      })
    return () => { cancelled = true }
  }, [bridge, immediate, available])

  async function refresh() {
    if (!bridge.listMicrophones) return
    setSaving(true)
    try {
      setInputs(await bridge.listMicrophones(true))
      setCurrent(immediate ? (await bridge.getSettings()).microphone ?? '' : '')
      setError('')
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Couldn’t refresh microphones.')
    } finally { setSaving(false) }
  }

  async function change(id: string) {
    if (onChange) return onChange(id)
    setSaving(true)
    try {
      const saved = await bridge.saveSettings({ microphone: id })
      setCurrent(saved.microphone ?? '')
      setError('')
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Couldn’t switch microphones.')
    } finally { setSaving(false) }
  }

  if (!bridge.listMicrophones) return null
  const options = inputs.map((input) => ({ label: input.name, value: input.id, disabled: false }))
  const missing = selected && current !== undefined && !inputs.some((input) => input.id === selected)
  if (missing) options.push({ value: selected, label: 'Microphone unavailable', disabled: true })
  const busy = disabled || saving || !available || state?.loading || state?.recording || state?.transcribing
  return (
    <div className="min-w-0 space-y-1">
      <div className="flex min-w-0 flex-wrap items-center gap-2">
        {immediate && <label className="text-sm font-medium" htmlFor="microphone">Microphone</label>}
        <SimpleSelect
          id="microphone" ariaLabel="Microphone" className="min-w-32 flex-1"
          value={selected || 'default'} disabled={busy || current === undefined}
          onValueChange={(id) => void change(id === 'default' ? '' : id)}
          options={[{ value: 'default', label: 'System default' }, ...options]}
        />
        <Button type="button" variant="ghost" size="icon" aria-label="Refresh microphones"
          title="Refresh microphones" disabled={busy} onClick={() => void refresh()}><RefreshCw /></Button>
      </div>
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      {missing && <p className="text-sm text-muted-foreground">Reconnect this input or choose another microphone.</p>}
    </div>
  )
}
