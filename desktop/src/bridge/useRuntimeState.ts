import { useContext, useEffect, useState } from 'react'

import { BackendStatusContext } from '@/bridge/BackendStatusContext'
import { useBridge } from '@/bridge/bridgeContext'
import type { AppState } from '@/bridge/types'

export function useRuntimeState() {
  const bridge = useBridge()
  const backend = useContext(BackendStatusContext)
  const backendReady = !backend || backend.backendStatus?.status === 'ready'
  const [state, setState] = useState<AppState | null>(null)

  useEffect(() => {
    if (!backendReady) return
    return bridge.onState(setState)
  }, [backendReady, bridge])

  const visibleState = backendReady || !state ? state : {
    ...state,
    connected: false,
    connection_error: backend?.backendStatus?.status === 'starting' ? 'Preparing dictation…' : 'Dictation is unavailable. Open Recording to try again.',
  }
  return { state: visibleState, backendReady, startBackend: backend?.startBackend, backendStatus: backend?.backendStatus ?? null }
}
