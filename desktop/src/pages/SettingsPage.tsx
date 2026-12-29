import { invoke, isTauri } from '@tauri-apps/api/core'
import { Save } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import { toast } from 'sonner'

import type { RoutePageProps } from '@/app/routes'
import { useBridge } from '@/bridge/bridgeContext'
import { useRuntimeState } from '@/bridge/useRuntimeState'
import type { DeviceMode, ModelInfo, Settings, ThemeMode, ThemePreset } from '@/bridge/types'
import { MicrophoneSelect } from '@/components/MicrophoneSelect'
import { HotkeyInput } from '@/components/settings/HotkeyInput'
import { SettingsField } from '@/components/settings/SettingsField'
import { SettingsSection } from '@/components/settings/SettingsSection'
import { PageHeader } from '@/components/shell/PageHeader'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { SimpleSelect } from '@/components/ui/simple-select'
import { deviceModeChoices, languageChoices, textFormatChoices } from '@/fixtures/settings'
import { themeModes, themePresets } from '@/theme/theme-presets'
import { useTheme } from '@/theme/use-theme'
import { validHotkey } from '@/lib/hotkey'
import { localModelTier, orderedModels } from '@/lib/models'
import { bubbleAlwaysOnTop, setBubbleAlwaysOnTop } from '@/tauri/windowControls'

const starterDeviceChoices = deviceModeChoices.map((choice) =>
  choice.value === 'auto' ? { ...choice, label: 'Auto (CPU)' } : choice,
)
const turboDeviceChoices = deviceModeChoices.map((choice) => {
  if (choice.value === 'auto') return { ...choice, label: 'Auto (CUDA only)' }
  if (choice.value === 'cpu') return { ...choice, disabled: true }
  return choice
})
const customDeviceChoices = deviceModeChoices.map((choice) =>
  choice.value === 'amd' ? { ...choice, disabled: true } : choice,
)

function WindowsStartup() {
  const [enabled, setEnabled] = useState<boolean>()
  const [pending, setPending] = useState(false)
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    void invoke<boolean>('windows_startup').then(setEnabled).catch(() => setFailed(true))
  }, [])

  async function change(next: boolean) {
    setPending(true)
    try { setEnabled(await invoke<boolean>('windows_startup', { enabled: next })) }
    catch { toast.error('Could not change Windows startup. Check your startup apps in Windows Settings.') }
    finally { setPending(false) }
  }

  return (
    <SettingsField id="windows-startup" label="Startup" help={failed ? 'Check Startup apps in Windows Settings.' : 'Open the bubble and tray at sign-in.'}>
      <label className="flex min-h-9 cursor-pointer items-center gap-2 text-sm">
        <input id="windows-startup" type="checkbox" className="size-4 accent-primary"
          checked={enabled ?? false} disabled={pending || enabled === undefined}
          onChange={(event) => void change(event.target.checked)} />
        Start with Windows
      </label>
    </SettingsField>
  )
}

export function SettingsPage({ onDraftChange, focusModel }: RoutePageProps = {}) {
  const bridge = useBridge()
  const theme = useTheme()
  const { state, backendReady } = useRuntimeState()
  const [loaded, setLoaded] = useState<Settings | null>(null)
  const [patch, setPatch] = useState<Partial<Settings>>({})
  const settings = loaded && { ...loaded, ...patch }
  const [models, setModels] = useState<ModelInfo[]>([])
  const [saved, setSaved] = useState(false)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [saveError, setSaveError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const [browsing, setBrowsing] = useState(false)
  const [onTop, setOnTop] = useState(bubbleAlwaysOnTop)
  const [changingOnTop, setChangingOnTop] = useState(false)
  const [modelsError, setModelsError] = useState<string | null>(null)
  const [modelsRetry, setModelsRetry] = useState(0)
  const savePending = useRef(false)
  const readId = useRef(0)
  const savedTimer = useRef<number | undefined>(undefined)
  const canRead = backendReady && state !== null && state.connected !== false
  const formDisabled = saving || !canRead || Boolean(state?.loading)

  const loadSettings = useCallback(() => {
    if (savePending.current) return
    const id = ++readId.current
    return bridge.getSettings().then((next) => {
      if (id === readId.current) {
        setLoaded(next)
        setLoadError(null)
      }
    }).catch((error: unknown) => {
      if (id === readId.current) setLoadError(error instanceof Error ? error.message : 'Could not load settings')
    })
  }, [bridge])

  useEffect(() => {
    if (canRead) void loadSettings()
    return () => { readId.current += 1 }
  }, [canRead, loadSettings])

  useEffect(() => () => { if (savedTimer.current !== undefined) window.clearTimeout(savedTimer.current) }, [])

  const dirty = Object.keys(patch).length > 0
  useEffect(() => {
    onDraftChange?.(saving || browsing ? 'saving' : dirty ? 'dirty' : null)
  }, [onDraftChange, dirty, saving, browsing])

  const settingsReady = !!settings
  useEffect(() => {
    if (focusModel && settingsReady) document.getElementById('model')?.focus()
  }, [focusModel, settingsReady])

  const canReadModels = canRead && settings !== null
  useEffect(() => {
    if (!canReadModels) return

    let cancelled = false
    void bridge
      .getModels('Speed')
      .then((nextModels) => {
        if (!cancelled) { setModels(nextModels); setModelsError(null) }
      })
      .catch((error: unknown) => {
        if (!cancelled) setModelsError(error instanceof Error ? error.message : 'Could not load models')
      })

    return () => {
      cancelled = true
    }
  }, [bridge, canReadModels, modelsRetry])

  function edit<K extends keyof Settings>(key: K, value: Settings[K]) {
    if (savePending.current) return
    setPatch((current) => {
      const next = { ...current, [key]: value }
      if (value === loaded?.[key] || (key === 'microphone' && !value && !loaded?.microphone)) delete next[key]
      return next
    })
    setSaved(false)
    setSaveError(null)
  }

  async function changeOnTop(enabled: boolean) {
    setChangingOnTop(true)
    try {
      await setBubbleAlwaysOnTop(enabled)
      setOnTop(enabled)
    } catch {
      toast.error('Could not change Always on top. Try again.')
    } finally { setChangingOnTop(false) }
  }

  async function browse() {
    if (browsing || savePending.current) return
    setBrowsing(true)
    try {
      const folder = await bridge.pickExportFolder()
      if (folder !== null) edit('save_location', folder)
    } catch (error) { toast.error(error instanceof Error ? error.message : 'Could not choose a folder') }
    finally { setBrowsing(false) }
  }

  if (!settings) return (
    <div>
      <PageHeader description={loadError ?? state?.connection_error ?? (canRead ? 'Loading settings...' : 'Waiting for dictation…')} />
      {loadError ? <Button variant="outline" onClick={() => void loadSettings()} disabled={!canRead}>Retry settings</Button> : null}
    </div>
  )

  const selectedModel = models.find((model) => model.tier === settings.model)
  const localTier = localModelTier(selectedModel, settings)
  const custom = selectedModel?.custom || settings.custom_models.some((item) => item.name === settings.model)
  const starter = localTier === 'Starter English'
  const turbo = localTier === 'Turbo Q5'
  const tiny = selectedModel?.tiny_languages
  const autoAmd = settings.device_mode === 'auto' && selectedModel?.auto_amd
  const amd = settings.device_mode === 'amd'
  const ultra = selectedModel?.tier === 'Ultra Fast English' && selectedModel.source_type === 'builtin' && !selectedModel.custom
  const languages = [...new Set([...languageChoices, ...(tiny ?? []), settings.language])]
  const dialectMismatch = !tiny && settings.language.startsWith('Kurdish (')
  const incompatible = tiny ? settings.language !== 'Auto Detect' && !tiny.includes(settings.language) : dialectMismatch || settings.language !== 'English (US)' && (starter || (ultra && settings.language !== 'Auto Detect'))
  const unchangedUltra = ultra && settings.model === state?.activeModel && settings.language === state.activeLanguage
  const incompatibleDevice = (tiny && (amd || settings.device_mode === 'cuda')) || (starter && settings.device_mode === 'cuda') || (turbo && settings.device_mode === 'cpu') || (custom && amd)
  const missingAmd = amd && !custom && selectedModel?.amd_available === false
  const amdOnly = !autoAmd && !amd && !custom && selectedModel?.amd_available && !selectedModel.available
  const unavailable = missingAmd || amdOnly || (tiny && !selectedModel?.available)
  const saveDisabled = (!dirty && !state?.settings_error) || formDisabled || browsing || incompatibleDevice || unavailable || (incompatible && !unchangedUltra)
  let modelHelp
  if (tiny && !selectedModel?.available) {
    modelHelp = 'Download this TinyASR pack on Models before using it.'
  } else if (missingAmd) {
    modelHelp = 'Choose Download for AMD on Models before using this model with an AMD GPU.'
  } else if (amdOnly) {
    modelHelp = `Choose AMD GPU to use the installed version of ${settings.model}.`
  } else if (turbo && !amd && !autoAmd && !selectedModel?.available && models.length) {
    modelHelp = selectedModel?.amd_available === false
      ? 'Download the AMD version on Models or restore the NVIDIA add-on.'
      : 'Restore the Turbo Q5 add-on or choose another installed model.'
  } else if (starter && !selectedModel && models.length) {
    modelHelp = 'Repair the installation to restore Starter English or select another installed model.'
  } else if (selectedModel && !selectedModel.available && !amd && !autoAmd) {
    modelHelp = selectedModel.source_type === 'local'
      ? 'Restore the model folder, then choose Check folders again on Models.'
      : `Download ${selectedModel.tier} on Models before using it.`
  } else if (!incompatible && !incompatibleDevice && state?.recording_ready === false && !state.loading && settings.model === state.activeModel && (amd || autoAmd ? selectedModel?.amd_available : selectedModel?.available)) {
    modelHelp = 'This model is already selected. Choose Retry resources on Models to load it and check your microphone.'
  }

  async function saveChanges() {
    if (!settings || savePending.current || saveDisabled) return
    if (!validHotkey(settings.hotkey)) {
      setSaveError('Invalid shortcut. Try a combination such as Ctrl + Space.')
      return
    }
    savePending.current = true
    readId.current += 1
    setSaving(true)
    setSaveError(null)
    try {
      const savedSettings = await bridge.saveSettings(patch, { recover: true })
      setPatch({})
      setLoaded(savedSettings)
      setSaved(true)
      if (savedTimer.current !== undefined) window.clearTimeout(savedTimer.current)
      savedTimer.current = window.setTimeout(() => setSaved(false), 1800)
    } catch (error) {
      const message = error instanceof Error ? error.message : 'Could not save settings'
      setSaveError(message)
    } finally { savePending.current = false; setSaving(false) }
  }

  return (
    <div className="@container/settings min-w-0 wrap-anywhere">
      <PageHeader description="Choose how you record, transcribe and save text." />
      {state?.settings_error ? <p role="alert" className="mb-4 text-sm text-destructive">
        {state.settings_error} Save changes to recover these settings. The unreadable file will be backed up first.
      </p> : null}
      {loadError || !canRead ? (
        <div role="alert" className="mb-4 flex flex-wrap items-center gap-3 text-sm text-destructive">
          <p>{loadError ?? state?.connection_error ?? 'Waiting for dictation…'}</p>
          <Button variant="outline" onClick={() => void loadSettings()} disabled={!canRead || saving}>Retry settings</Button>
        </div>
      ) : null}
      <fieldset disabled={formDisabled || browsing} className="grid min-w-0 grid-cols-1 items-start gap-3 @min-[52rem]/settings:grid-cols-2">
        <div className="grid min-w-0 grid-cols-1 gap-3">
          <SettingsSection title="Transcription">
            {bridge.listMicrophones && (
              <SettingsField id="microphone" label="Microphone">
                <MicrophoneSelect value={settings.microphone ?? ''} activeValue={loaded?.microphone ?? ''} onChange={(id) => edit('microphone', id)} disabled={formDisabled} />
              </SettingsField>
            )}
            <SettingsField
              id="language"
              label="Input Language"
              help={tiny?.includes('Kurdish (Sorani)') ? 'Choose Sorani for Kurdish script or Kurmanji for Latin script. Kurdish lets the model choose.' : !tiny && !incompatible && settings.language === 'Kurdish' ? 'Whisper uses automatic detection for Kurdish. It may return another language. Review the text before pasting.' : undefined}
            >
              <SimpleSelect
                id="language"
                value={settings.language}
                onValueChange={(language) => edit('language', language)}
                options={languages.map((choice) => ({ label: choice, value: choice }))}
              />
            </SettingsField>
            <SettingsField
              id="model"
              label="Model"
              help={unavailable ? undefined : modelHelp}
            >
              <SimpleSelect
                id="model"
                value={settings.model}
                onValueChange={(model) => edit('model', model)}
                options={modelOptions(orderedModels(models, settings.model_order), settings.model, amd)}
              />
            </SettingsField>
            {unavailable && <p role="alert" className="text-sm text-destructive">{modelHelp}</p>}
            {incompatible && (
              <p role="alert" className="text-sm text-destructive">
                {tiny ? `Choose ${tiny.join(', ')} or Auto Detect for this pack.` : dialectMismatch ? 'Choose Kurdish or another input language for this model.' : `${settings.model} only supports English. Select English (US) or choose a multilingual model.`}
              </p>
            )}
            <SettingsField id="model-order" label="Model Order">
              <SimpleSelect
                id="model-order"
                value={settings.model_order}
                onValueChange={(modelOrder) => edit('model_order', modelOrder as Settings['model_order'])}
                options={['Speed', 'Accuracy'].map((choice) => ({ label: choice, value: choice }))}
              />
            </SettingsField>
            <SettingsField
              id="device-mode"
              label="Device"
              help={tiny || starter || turbo || (custom && amd) ? undefined : custom
                ? 'Custom models support Auto, NVIDIA CUDA and CPU only.'
                : 'Auto uses compatible installed GPU models or falls back to CPU. Choose Download for AMD on Models to add AMD weights.'}
            >
              <SimpleSelect
                id="device-mode"
                ariaLabel="Device"
                value={settings.device_mode}
                onValueChange={(deviceMode) => edit('device_mode', deviceMode as DeviceMode)}
                options={tiny ? starterDeviceChoices.map((item) => ({ ...item, disabled: ['cuda', 'amd'].includes(item.value) }))
                  : selectedModel?.auto_amd && (starter || turbo) ? deviceModeChoices.map((item) => ({ ...item, disabled: turbo && item.value === 'cpu' }))
                  : starter ? starterDeviceChoices : turbo ? turboDeviceChoices : custom ? customDeviceChoices : deviceModeChoices}
              />
            </SettingsField>
            {tiny && <p role={incompatibleDevice ? 'alert' : undefined} className={incompatibleDevice ? 'text-sm text-destructive' : 'text-sm text-muted-foreground'}>
              TinyASR runs on CPU. Choose Auto or CPU only.
            </p>}
            {(starter || turbo) && (
              <p role={incompatibleDevice ? 'alert' : undefined} className={incompatibleDevice ? 'text-sm text-destructive' : 'text-sm text-muted-foreground'}>
                {selectedModel?.auto_amd ? (starter ? 'Auto tries AMD DirectML first and falls back to CPU.' : 'Auto can use the AMD version. Turbo Q5 requires a GPU.') : turbo
                  ? 'Turbo Q5 uses an NVIDIA GPU in Auto or CUDA mode. Choose AMD GPU for the AMD version. There is no CPU fallback.'
                  : 'Starter English runs on CPU in Auto mode. You can also choose CPU only or AMD GPU.'}
              </p>
            )}
            {custom && amd && (
              <p role="alert" className="text-sm text-destructive">Custom models require Auto, CUDA or CPU only. Choose a built-in model to use AMD GPU.</p>
            )}
          </SettingsSection>

          <SettingsSection title="Commands & Hotkeys">
            <SettingsField
              id="hotkey"
              label="Start/Stop Key"
              help="Press a key combination here to set your shortcut. Delete or Backspace clears it."
            >
              <HotkeyInput value={settings.hotkey} onChange={(hotkey) => edit('hotkey', hotkey)} disabled={formDisabled} />
            </SettingsField>
          </SettingsSection>
        </div>

        <div className="grid min-w-0 grid-cols-1 gap-3">
          <SettingsSection title="Interface">
            <p className="-mt-2 text-[0.8125rem] text-muted-foreground">Applies immediately</p>
            <SettingsField id="appearance" label="Appearance">
              <SimpleSelect
                id="appearance"
                ariaLabel="Appearance"
                value={theme.mode}
                onValueChange={(mode) => theme.setMode(mode as ThemeMode)}
                options={themeModes}
              />
            </SettingsField>
            <SettingsField id="theme-preset" label="Theme Preset">
              <SimpleSelect
                id="theme-preset"
                ariaLabel="Theme Preset"
                value={theme.preset}
                onValueChange={(preset) => theme.setPreset(preset as ThemePreset)}
                options={themePresets}
              />
            </SettingsField>
            {isTauri() && <WindowsStartup />}
            <SettingsField id="bubble-on-top" label="Floating bubble">
              <label className="flex min-h-9 cursor-pointer items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  id="bubble-on-top"
                  checked={onTop}
                  disabled={changingOnTop}
                  onChange={(event) => void changeOnTop(event.target.checked)}
                  className="size-4 accent-primary focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
                />
                Always on top
              </label>
            </SettingsField>
          </SettingsSection>

          <SettingsSection title="Output">
            <SettingsField id="text-format" label="Text Format">
              <SimpleSelect
                id="text-format"
                value={settings.text_format}
                onValueChange={(textFormat) => edit('text_format', textFormat)}
                options={textFormatChoices.map((choice) => ({ label: choice, value: choice }))}
              />
            </SettingsField>
            <SettingsField id="save-location" label="Save Location" help={settings.save_location ? 'Clear this field to use Documents.' : undefined}>
              <div className="flex min-w-0 gap-2 max-[22rem]:flex-col">
                <Input
                  id="save-location"
                  placeholder="Documents (default)"
                  className="min-w-0"
                  value={settings.save_location}
                  onChange={(event) => edit('save_location', event.target.value)}
                />
                <Button type="button" variant="outline" onClick={() => void browse()} disabled={browsing}>
                  {browsing ? 'Choosing...' : 'Browse'}
                </Button>
              </div>
            </SettingsField>
          </SettingsSection>
        </div>
      </fieldset>
      {modelsError ? (
        <div role="alert" className="mt-3 flex flex-wrap items-center gap-3 text-sm">
          <p className="text-destructive">{modelsError}</p>
          <Button variant="outline" disabled={!canRead} onClick={() => setModelsRetry((n) => n + 1)}>Retry models</Button>
        </div>
      ) : null}
      <div className="sticky bottom-0 z-10 mt-3 flex min-w-0 flex-wrap items-center justify-between gap-2 border-t bg-background py-2">
        {saveError ? <p role="alert" className="max-h-16 min-w-0 overflow-y-auto text-sm text-destructive">{saveError}</p> : (
          <p role="status" className="min-w-0 flex-1 text-sm text-muted-foreground">
            {saved ? 'Settings saved' : dirty && !saving ? 'Unsaved changes' : ''}
          </p>
        )}
        <Button type="button" className="shrink-0" disabled={saveDisabled} onClick={() => void saveChanges()}>
          <Save className="h-4 w-4" /> {saving ? 'Saving...' : 'Save changes'}
        </Button>
      </div>
    </div>
  )
}

function modelOptions(models: ModelInfo[], currentModel: string, amd: boolean) {
  const options = models.map((model) => {
    let size = model.size_text
    if (amd && !model.custom && model.amd_available !== undefined) {
      size = model.amd_size_text || (model.amd_available ? model.size_text : 'Download')
    } else if (!model.available && model.amd_available) size = 'AMD only'
    const label = `${model.tier} (${size})`
    return {
      label,
      value: model.tier,
      content: <ModelSelectLabel name={model.tier} size={size} />,
      selectedContent: <ModelSelectLabel name={model.tier} size={size} />,
    }
  })
  if (models.some((model) => model.tier === currentModel)) return options
  const label = models.length ? `${currentModel} (unavailable)` : currentModel
  return [{ label, value: currentModel, disabled: true }, ...options]
}

function ModelSelectLabel({ name, size }: { name: string; size: string }) {
  return (
    <span className="flex! min-w-0 flex-1 items-center justify-between gap-2 pr-2 text-left">
      <span className="truncate" title={name}>{name}</span>
      <span className="shrink-0 text-right text-xs tabular-nums text-muted-foreground">({size})</span>
    </span>
  )
}
