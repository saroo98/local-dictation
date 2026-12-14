import { invoke, isTauri } from '@tauri-apps/api/core'
import { emit, listen } from '@tauri-apps/api/event'
import { getCurrentWindow } from '@tauri-apps/api/window'
import { observeWindowVisibility } from '@/tauri/windowControls'

import type {
  AppState,
  BackendHealth,
  BackendStartResult,
  BackendStatus,
  BackendStopResult,
  Bridge,
  HistoryEntry,
  ModelInfo,
  Microphone,
  ModelOrder,
  Settings,
} from '@/bridge/types'

interface BridgeResponse<T> {
  ok: boolean
  data?: T
  error?: string
}

const localBridgeUnavailableMessage = 'Dictation is unavailable. Open Recording to try again.'
const stateChanged = 'local-dictation:state-changed'
const incompatibleLocalBridgeMessage =
  'Another version of Local Dictation is open. Close it and try again.'

function errorMessage(error: unknown): string {
  if (error instanceof Error) return error.message
  return String(error)
}

function normalizeInvokeError(error: unknown): Error {
  const message = errorMessage(error)
  const lower = message.toLowerCase()
  if (
    lower.includes('connection refused') ||
    lower.includes('actively refused') ||
    lower.includes('failed to connect') ||
    lower.includes('timed out') ||
    lower.includes('os error 10061')
  ) {
    return new Error(localBridgeUnavailableMessage)
  }
  return new Error(message)
}

async function callPython<T>(cmd: string, args: Record<string, unknown> = {}): Promise<T> {
  let responseText: string
  try {
    responseText = await invoke<string>('bridge_call', {
      request: JSON.stringify({ cmd, args }),
    })
  } catch (error) {
    throw normalizeInvokeError(error)
  }

  let response: BridgeResponse<T>
  try {
    response = JSON.parse(responseText) as BridgeResponse<T>
  } catch {
    const trimmed = responseText.trim().toLowerCase()
    if (trimmed === 'ok' || trimmed === 'error') {
      throw new Error(incompatibleLocalBridgeMessage)
    }
    throw new Error('Local bridge returned invalid JSON.')
  }

  if (!response.ok) {
    throw new Error(response.error || 'Local bridge request failed.')
  }

  return response.data as T
}

async function callTauri<T>(command: string): Promise<T> {
  try {
    return await invoke<T>(command)
  } catch (error) {
    throw normalizeInvokeError(error)
  }
}

export function createPythonBridge(): Bridge {
  const label = isTauri() ? getCurrentWindow().label : undefined
  const stateArgs = label === 'bubble' || label === 'quick-popover' ? { include_transcript: false } : {}
  const listeners = new Set<(state: AppState) => void>()
  let lastState: AppState | undefined
  let inFlight: { version: number; promise: Promise<AppState> } | undefined
  let timer: number | undefined
  let polling: 'snapshot' | 'waiting' | undefined
  let recordingRequest: { cmd: string; promise: Promise<void> } | undefined
  let stateVersion = 0
  let visible = false
  let stopPolling: (() => void) | undefined

  function publish(state: AppState) {
    const previous = lastState
    const keys = Object.keys(state) as (keyof AppState)[]
    if (previous && Object.keys(previous).length === keys.length && keys.every((key) => previous[key] === state[key])) return
    lastState = state
    listeners.forEach((listener) => listener(state))
  }

  function currentRevision() {
    const revision = lastState?.state_revision
    return lastState?.connected && revision !== undefined && Number.isSafeInteger(revision) && revision >= 0 ? revision : undefined
  }

  function readState(afterRevision?: number) {
    if (inFlight) return inFlight
    // A manual read or re-show invalidates the outstanding wait without blocking on its timeout.
    if (afterRevision === undefined && polling === 'waiting') stateVersion += 1
    const version = stateVersion
    const args = afterRevision === undefined ? stateArgs : { ...stateArgs, after_revision: afterRevision }
    const promise = callPython<AppState>('get-state', args).then((next) => {
      const state = { ...next, connected: true, connection_error: undefined }
      if (version === stateVersion) publish(state)
      return state
    }).catch((error: unknown) => {
      if (version === stateVersion) {
        publish({
          recording: false, transcribing: false, waiting_for_target_click: false,
          status: 'idle', latestTranscript: '', activeModel: '', activeLanguage: '',
          ...lastState, connected: false, connection_error: 'Reconnecting to dictation…',
        })
      }
      throw error
    }).finally(() => { if (afterRevision === undefined) inFlight = undefined })
    const request = { version, promise }
    if (afterRevision === undefined) inFlight = request
    return request
  }

  async function poll(waitForChange = false) {
    if (polling || !visible) return
    const previous = currentRevision()
    const revision = waitForChange && !inFlight ? previous : undefined
    polling = revision === undefined ? 'snapshot' : 'waiting'
    const { promise, version } = readState(revision)
    try { await promise } catch { /* Connection failure is published separately. */ }
    finally { polling = undefined }
    if (visible) {
      const next = currentRevision()
      if (version !== stateVersion && revision === undefined) void poll()
      // Listen immediately for rapid transitions, but back off if the backend repeats a revision.
      else if (previous !== undefined && next !== undefined && next > previous) void poll(true)
      else timer = window.setTimeout(() => { timer = undefined; void poll(true) }, next === undefined ? 750 : 25)
    }
  }

  function refreshVisibleState() {
    if (timer !== undefined) window.clearTimeout(timer)
    timer = undefined
    if (visible && polling === 'waiting') void readState().promise.catch(() => undefined)
    else void poll()
  }

  function startPolling() {
    let cancelled = false
    let unlisten: (() => void) | undefined
    const off = observeWindowVisibility((next) => {
      visible = next
      if (!next) stateVersion += 1
      refreshVisibleState()
    })
    if (label) {
      void listen<string>(stateChanged, ({ payload }) => {
        if (cancelled || !visible || payload === label || polling === 'waiting') return
        stateVersion += 1
        refreshVisibleState()
      }).then((stop) => {
        if (cancelled) stop()
        else unlisten = stop
      }).catch(() => undefined)
    }
    return () => {
      cancelled = true
      visible = false
      stateVersion += 1
      if (timer !== undefined) window.clearTimeout(timer)
      timer = undefined
      off()
      unlisten?.()
    }
  }

  async function action<T>(cmd: string, args: Record<string, unknown> = {}, snapshot?: (response: T) => AppState | undefined): Promise<T> {
    const version = ++stateVersion
    const initialState = lastState
    let state: AppState | undefined
    try {
      const response = await callPython<T>(cmd, args)
      // A confirmed clear must survive a failed refresh or a hidden window.
      if (cmd === 'clear-history' && lastState) {
        const historyError = lastState.history_error && lastState.error === lastState.history_error
        publish({
          ...lastState, latestTranscript: '', latestTranscriptAt: null, waiting_for_target_click: false, history_error: '',
          no_speech: false, speech_unrecognized: false,
          error: historyError ? '' : lastState.error,
          status: lastState.status === 'paste-ready' || (lastState.status === 'error' && historyError) ? 'idle' : lastState.status,
        })
      }
      if (version === stateVersion) state = snapshot?.(response)
      if (label) void emit(stateChanged, label).catch(() => undefined)
      return response
    } finally {
      stateVersion += 1
      // A poll can report a later shortcut while the recording acknowledgement is in flight.
      const revision = currentRevision()
      const fresh = revision !== undefined && state?.state_revision !== undefined
        ? state.state_revision > revision
        : lastState === initialState
      if (fresh && state && typeof state.recording === 'boolean' && state.recording !== lastState?.recording) {
        publish({ ...state, connected: true, connection_error: undefined })
        // If the old wait finished before this acknowledgement, skip its remaining retry delay.
        if (timer !== undefined && currentRevision() !== undefined) {
          window.clearTimeout(timer)
          timer = undefined
          void poll(true)
        }
      } else refreshVisibleState()
    }
  }

  function recordingAction(cmd: string) {
    if (recordingRequest?.cmd === cmd) return recordingRequest.promise
    const promise = action<{ state?: AppState }>(cmd, {}, (response) => response?.state)
      .then(() => undefined)
      .finally(() => { if (recordingRequest?.promise === promise) recordingRequest = undefined })
    recordingRequest = { cmd, promise }
    return promise
  }

  return {
    getSettings() {
      return callPython<Settings>('get-settings')
    },
    saveSettings(settings, options) {
      if (!options?.recover && settings.bubble_position && Object.keys(settings).length === 1) {
        return callPython<Settings>('set-settings', { settings })
      }
      return action<Settings>('set-settings', { settings, ...(options?.recover ? { recover: true } : {}) })
    },
    pickExportFolder() {
      return callTauri<string | null>('pick_export_folder')
    },
    getHistory() {
      return callPython<HistoryEntry[]>('get-history')
    },
    clearHistory(expectedRevision) {
      return action<HistoryEntry[]>('clear-history', expectedRevision === undefined ? {} : { expected_revision: expectedRevision }).then(() => undefined)
    },
    exportHistory(format) {
      return callPython<string>('export-history', { format })
    },
    getModels(order: ModelOrder) {
      return callPython<ModelInfo[]>('list-models', { order })
    },
    listMicrophones(refresh = false) {
      return callPython<Microphone[]>('list-microphones', { refresh })
    },
    getMicrophoneLevels(all) {
      return invoke<Record<string, number | null>>('microphone_levels', { all })
    },
    deleteModel(choice) {
      return invoke<void>('delete_model', { choice })
    },
    downloadModel(choice, amd = false) {
      return callPython<{ choice: string; status: string }>('download-model', amd ? { choice, amd } : { choice }).then(() => undefined)
    },
    openModelFolder(choice) {
      return callPython<string>('open-model-folder', { choice }).then(() => undefined)
    },
    copyModelPath(choice) {
      return callPython<string>('copy-model-path', { choice }).then(() => undefined)
    },
    addCustomModel(name, source) {
      return action<Settings>('add-custom-model', { name, source }).then(() => undefined)
    },
    async getState() {
      for (;;) {
        const { version, promise } = readState()
        try {
          const next = await promise
          if (version === stateVersion) return next
        } catch (error) {
          if (version === stateVersion) throw error
        }
      }
    },
    onState(callback) {
      listeners.add(callback)
      if (lastState) callback(lastState)
      if (listeners.size === 1) stopPolling = startPolling()
      return () => {
        listeners.delete(callback)
        if (listeners.size === 0) {
          stopPolling?.()
          stopPolling = undefined
        }
      }
    },
    startRecording() {
      return recordingAction('start-recording')
    },
    stopRecording() {
      return recordingAction('stop-recording')
    },
    toggleRecording() {
      return recordingAction('toggle-recording')
    },
    setPaused(paused) {
      return action(paused ? 'pause-dictation' : 'resume-dictation').then(() => undefined)
    },
    retryResources() {
      return action<{ accepted: boolean }>('retry-resources').then(() => undefined)
    },
    getBackendStatus() {
      return callTauri<BackendStatus>('backend_status')
    },
    startBackend() {
      return callTauri<BackendStartResult>('backend_start')
    },
    stopBackend() {
      return callTauri<BackendStopResult>('backend_stop')
    },
    restartBackend() {
      return callTauri<BackendStartResult>('backend_restart')
    },
    getBackendHealth() {
      return callTauri<BackendHealth>('backend_health')
    },
  }
}
