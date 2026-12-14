import { RefreshCw } from 'lucide-react'
import { useCallback, useEffect, useEffectEvent, useState } from 'react'
import { useBridge } from '@/bridge/bridgeContext'
import { useRuntimeState } from '@/bridge/useRuntimeState'
import type { Bridge, Microphone } from '@/bridge/types'
import { Button } from '@/components/ui/button'
import { SimpleSelect } from '@/components/ui/simple-select'
import { observeWindowVisibility } from '@/tauri/windowControls'

type Levels = Record<string, number | null>
const segments = [1, 2, 3, 4, 5, 6, 7, 8]

// Serialize meter reads and release requests across Recording/Settings navigation.
const meterJobs = new WeakMap<Bridge, Promise<void>>()
function enqueue(bridge: Bridge, job: () => Promise<void>) {
  const previous = meterJobs.get(bridge) ?? Promise.resolve()
  meterJobs.set(bridge, previous.then(job))
}

function useLevels(bridge: Bridge, enabled: boolean, all: boolean, active: string) {
  const [sample, setSample] = useState<{ active: string; levels: Levels }>()
  const mode = useEffectEvent(() => ({ all, active }))

  useEffect(() => {
    if (!bridge.getMicrophoneLevels || !enabled) return
    let timer: number | undefined
    let generation = 0
    let probing = false

    async function read(everyInput: boolean): Promise<Levels> {
      try { return await bridge.getMicrophoneLevels?.(everyInput) ?? {} }
      catch { return {} }
    }

    function stop() {
      generation++
      window.clearTimeout(timer)
      if (probing) {
        probing = false
        enqueue(bridge, async () => { await read(false) })
      }
    }

    function poll(id: number) {
      enqueue(bridge, async () => {
        if (id !== generation) return
        const next = mode()
        probing = next.all
        const raw = await read(next.all)
        if (id !== generation) return
        setSample((previous) => {
          const old = previous?.active === next.active ? previous.levels : {}
          const levels: Levels = {}
          for (const [key, value] of Object.entries(raw)) {
            // Rise immediately, then lose two segments per tick. Omitted devices clear at once.
            if (value === null || !Number.isFinite(value)) continue
            const count = Math.round(Math.max(0, Math.min(1, value)) * segments.length)
            levels[key] = Math.max(count, (old[key] ?? 0) - 2)
          }
          const keys = Object.keys(levels)
          if (keys.length === Object.keys(old).length && keys.every((key) => levels[key] === old[key])) return previous
          return { active: next.active, levels }
        })
        timer = window.setTimeout(() => poll(id), 100)
      })
    }

    const off = observeWindowVisibility((visible) => {
      if (visible) poll(generation)
      else { stop(); setSample(undefined) }
    })
    return () => { off(); stop() }
  }, [bridge, enabled])

  return enabled && sample?.active === active ? sample.levels : {}
}

function MicrophoneLabel({ label, level, staged, compact }: { label: string; compact?: boolean; level?: number | null; staged?: boolean }) {
  const percent = Math.round((level ?? 0) * 100 / segments.length)
  const status = staged ? 'Save changes to monitor this microphone' : level == null ? 'Level unavailable' : `${percent}%`
  return (
    <span className="flex min-w-0 items-center gap-2">
      <span role="meter" aria-label={`Input level for ${label}`} aria-valuemin={0} aria-valuemax={100}
        aria-valuenow={percent} aria-valuetext={status} aria-live="off" title={status} className="flex h-3.5 w-9 shrink-0 items-stretch gap-px rounded-[3px] bg-(--meter-track) p-0.5">
        {level == null ? <span aria-hidden="true" className="m-auto h-0.5 w-3 rounded-full bg-white" /> : null}
        {level != null && segments.map((n) => (
          <span key={n} className={`flex-1 rounded-[1px] motion-safe:transition-colors motion-safe:duration-75 ${
            n > (level ?? 0) ? 'bg-(--meter-empty)' : n === 8 ? 'bg-(--meter-peak)'
              : n >= 6 ? 'bg-(--meter-high)' : 'bg-(--meter-signal)'
          }`} />
        ))}
      </span>
      <span className={compact ? 'truncate' : 'wrap-anywhere whitespace-normal'} title={label}>{compact ? label.replace(/^Microphone \((.+)\)$/i, '$1') : label}</span>
    </span>
  )
}

interface Props {
  value?: string
  activeValue?: string
  onChange?: (id: string) => void
  disabled?: boolean
}

export function MicrophoneSelect({ value, activeValue, onChange, disabled }: Props) {
  const bridge = useBridge()
  const { backendReady, backendStatus, state } = useRuntimeState()
  const [inputs, setInputs] = useState<Microphone[]>([])
  const [current, setCurrent] = useState<string>()
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const [open, setOpen] = useState(false)
  const [inView, setInView] = useState(typeof IntersectionObserver === 'undefined')
  const observePicker = useCallback((node: HTMLDivElement | null) => {
    if (!node || typeof IntersectionObserver === 'undefined') return
    const observer = new IntersectionObserver(([entry]) => setInView(entry.isIntersecting))
    observer.observe(node)
    return () => observer.disconnect()
  }, [])
  const immediate = !onChange
  const available = backendReady && state?.connected !== false
  const selected = immediate ? current : value
  const active = (immediate ? current : activeValue ?? value) || 'default'
  const choice = selected || 'default'
  const staged = choice !== active
  const missing = Boolean(selected && current !== undefined && !inputs.some((input) => input.id === selected))
  const busy = disabled || saving || !available || state?.loading || state?.recording || state?.transcribing
  const all = open && !busy
  const managed = backendStatus?.owned !== false || backendStatus.health?.backend_owner === 'browser-mock'
  const monitor = managed && available && !!state && !state.paused && !state.loading && current !== undefined
    && (all || (inView && !missing && !staged))
  const levels = useLevels(bridge, monitor, all, active)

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
  const options = [{ id: 'default', name: 'System default' }, ...inputs]
  if (missing) options.push({ id: choice, name: 'Microphone unavailable' })
  return (
    <div className="min-w-0 space-y-1">
      <div ref={observePicker} className="flex min-w-0 flex-wrap items-center gap-2">
        {immediate && <label className="text-sm font-medium" htmlFor="microphone">Microphone</label>}
        <SimpleSelect
          id="microphone" ariaLabel="Microphone" className="min-w-[min(100%,8rem)] flex-1 disabled:bg-muted disabled:text-muted-foreground disabled:opacity-100"
          value={choice} disabled={busy || current === undefined}
          onOpenChange={setOpen}
          onValueChange={(id) => void change(id === 'default' ? '' : id)}
          options={options.map(({ id, name }) => ({
            value: id, label: name, disabled: missing && id === choice,
            content: open && bridge.getMicrophoneLevels ? <MicrophoneLabel label={name} level={levels[id]} /> : undefined,
            selectedContent: bridge.getMicrophoneLevels && id === choice ? (
              <MicrophoneLabel compact label={name} level={staged ? levels[id] : levels.selected} staged={staged && !all} />
            ) : undefined,
          }))}
        />
        <Button type="button" variant="ghost" size="icon" aria-label="Refresh microphones"
          title="Refresh microphones" disabled={busy} onClick={() => void refresh()}><RefreshCw /></Button>
      </div>
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      {missing && <p className="text-sm text-muted-foreground">Reconnect this input or choose another microphone.</p>}
    </div>
  )
}
