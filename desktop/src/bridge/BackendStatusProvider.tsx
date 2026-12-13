import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { observeWindowVisibility } from '@/tauri/windowControls'

import { isTauriRuntime } from '@/bridge'
import { BackendStatusContext } from '@/bridge/BackendStatusContext'
import { useBridge } from '@/bridge/bridgeContext'
import type { BackendStatus } from '@/bridge/types'

const fallbackLogPath = 'C:\\local-dictation\\dictation_debug.log'

function errorStatus(error: unknown): BackendStatus {
  return {
    status: 'error',
    owned: false,
    message: error instanceof Error ? error.message : 'Backend status unavailable.',
    log_path: fallbackLogPath,
  }
}

function transitionalStatus(status: BackendStatus['status'], message: string, current: BackendStatus | null): BackendStatus {
  return {
    status,
    owned: current?.owned ?? false,
    message,
    log_path: current?.log_path ?? fallbackLogPath,
    health: current?.health,
    launch_kind: current?.launch_kind,
    starting_seconds: current?.starting_seconds,
    last_error: current?.last_error,
  }
}

export function BackendStatusProvider({ children }: { children: ReactNode }) {
  const bridge = useBridge()
  const [backendStatus, setBackendStatus] = useState<BackendStatus | null>(null)
  const [visible, setVisible] = useState(false)
  const statusVersion = useRef(0)
  const statusRead = useRef<Promise<BackendStatus> | null>(null)
  const operation = useRef<Promise<BackendStatus> | null>(null)
  const mounted = useRef(true)
  const transitioning = backendStatus?.status === 'starting' || backendStatus?.status === 'stopping'

  const refreshBackendStatus = useCallback(async () => {
    if (operation.current) return operation.current.catch(errorStatus)
    if (statusRead.current) return statusRead.current
    statusRead.current = (async () => {
      for (;;) {
        if (operation.current) return operation.current.catch(errorStatus)
        const version = statusVersion.current
        const next = await bridge.getBackendStatus().catch(errorStatus)
        if (!mounted.current) return next
        if (version !== statusVersion.current) continue
        setBackendStatus(next)
        return next
      }
    })().finally(() => { statusRead.current = null })
    return statusRead.current
  }, [bridge])

  const runOperation = useCallback((action: () => Promise<BackendStatus>, status: BackendStatus['status'], message: string) => {
    if (operation.current) return Promise.reject(new Error('A backend operation is already in progress.'))
    statusVersion.current += 1
    setBackendStatus((current) => transitionalStatus(status, message, current))
    operation.current = Promise.resolve().then(action).then((next) => {
      setBackendStatus(next)
      return next
    }).catch((error: unknown) => {
      setBackendStatus(errorStatus(error))
      throw error
    }).finally(() => { statusVersion.current += 1; operation.current = null })
    return operation.current
  }, [])

  const startBackend = useCallback(() => runOperation(() => bridge.startBackend(), 'starting', 'Backend starting.'), [bridge, runOperation])
  const stopBackend = useCallback(() => runOperation(() => bridge.stopBackend(), 'stopping', 'Backend stopping.'), [bridge, runOperation])
  const restartBackend = useCallback(() => runOperation(() => bridge.restartBackend(), 'starting', 'Backend restarting.'), [bridge, runOperation])

  useEffect(() => {
    mounted.current = true
    let initial = true
    const off = observeWindowVisibility((next) => {
      setVisible(next)
      // The native shell starts Python once. A stopped backend must stay stopped.
      if (initial || next) void refreshBackendStatus()
      initial = false
    })
    return () => {
      mounted.current = false
      statusVersion.current += 1
      off()
    }
  }, [refreshBackendStatus])

  useEffect(() => {
    // Finish startup even if main was hidden before the bubble could be restored.
    if (!isTauriRuntime() || (!visible && !transitioning)) return
    let cancelled = false
    const delay = transitioning ? 250 : 5000
    let timer = window.setTimeout(tick, delay)
    async function tick() {
      await refreshBackendStatus()
      if (!cancelled) timer = window.setTimeout(tick, delay)
    }
    return () => { cancelled = true; window.clearTimeout(timer) }
  }, [refreshBackendStatus, transitioning, visible])

  const value = useMemo(
    () => ({
      backendStatus,
      refreshBackendStatus,
      startBackend,
      stopBackend,
      restartBackend,
    }),
    [backendStatus, refreshBackendStatus, restartBackend, startBackend, stopBackend],
  )

  return <BackendStatusContext.Provider value={value}>{children}</BackendStatusContext.Provider>
}
