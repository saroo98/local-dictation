import { useEffect, useEffectEvent, useMemo, useState } from 'react'
import { listen } from '@tauri-apps/api/event'

import { routes, type RouteId } from '@/app/routes'

export function useAppNavigation() {
  const [activeRouteId, activate] = useState<RouteId>('recording')
  const activeRoute = useMemo(() => routes.find((route) => route.id === activeRouteId) ?? routes[0], [activeRouteId])

  const [draft, setDraft] = useState<'dirty' | 'saving' | null>(null)
  const [destination, setDestination] = useState<RouteId | null>(null)
  const [focusModel, setFocusModel] = useState(false)

  function setActiveRouteId(route: RouteId) {
    if (route === activeRouteId) return
    if (draft) {
      setDestination(route)
      return
    }
    setFocusModel(activeRouteId === 'models' && route === 'settings')
    activate(route)
  }

  function leaveSettings(discard: boolean) {
    if (discard && destination && draft !== 'saving') {
      setDraft(null)
      activate(destination)
    }
    setDestination(null)
  }

  const navigateFromTray = useEffectEvent(setActiveRouteId)
  useEffect(() => {
    let cancelled = false
    let unlisten: (() => void) | undefined
    void listen<string>('local-dictation:navigate', (event) => {
      if (!cancelled && routes.some((route) => route.id === event.payload)) {
        navigateFromTray(event.payload as RouteId)
      }
    }).then((off) => {
      if (cancelled) {
        off()
      } else {
        unlisten = off
      }
    }).catch(() => undefined)
    return () => {
      cancelled = true
      unlisten?.()
    }
  }, [])

  return { activeRoute, activeRouteId, setActiveRouteId, routes, setDraft, draft, destination, leaveSettings, focusModel }
}
