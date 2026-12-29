import { getVersion } from '@tauri-apps/api/app'
import { invoke } from '@tauri-apps/api/core'
import { useCallback, useEffect, useRef, useState } from 'react'
import { toast } from 'sonner'

import { isTauriRuntime } from '@/bridge'
import { observeWindowVisibility } from '@/tauri/windowControls'

const endpoint = 'https://api.github.com/repos/saroo98/local-dictation/releases/latest'
const day = 86_400_000

function read(key: string) {
  try { return localStorage.getItem('updates.' + key) }
  catch { return null }
}

function save(key: string, value: string) {
  try { localStorage.setItem('updates.' + key, value) }
  catch { /* Checks still work when local storage is unavailable. */ }
}

function versionParts(tag: unknown) {
  if (typeof tag !== 'string' || !/^v?(0|[1-9]\d{0,8})\.(0|[1-9]\d{0,8})\.(0|[1-9]\d{0,8})$/.test(tag)) {
    throw new Error('Invalid stable version')
  }
  return tag.replace(/^v/, '').split('.').map(Number)
}

export function newerVersion(current: string, tag: unknown) {
  const installed = versionParts(current)
  const latest = versionParts(tag)
  const index = latest.findIndex((value, i) => value !== installed[i])
  return index !== -1 && latest[index] > installed[index] ? latest.join('.') : null
}

export async function openRelease(download = false) {
  try {
    if (download) await invoke('open_latest_release', { download: true })
    else await invoke('open_latest_release')
  }
  catch { toast.error('Open github.com/saroo98/local-dictation/releases/latest in your browser.') }
}

// Mounted once in the desktop window, independently of the speech backend.
export function useAppUpdates() {
  const native = isTauriRuntime()
  const [version, setVersion] = useState('')
  const [automatic, setAutomatic] = useState(() => native && read('automatic') !== 'off')
  const [latest, setLatest] = useState<string | null>(null)
  const [status, setStatus] = useState<'idle' | 'checking' | 'checked' | 'offline' | 'unavailable'>('idle')
  const request = useRef<AbortController | null>(null)
  const lastCheck = useRef(Number(read('checked')))

  useEffect(() => {
    if (!native) return
    let cancelled = false
    void getVersion().then((installed) => {
      if (cancelled) return
      versionParts(installed)
      setVersion(installed)
      const cached = read('latest')
      if (cached) {
        try { setLatest(newerVersion(installed, cached)) }
        catch { save('latest', '') }
      }
    }).catch(() => { if (!cancelled) setStatus('unavailable') })
    return () => { cancelled = true; request.current?.abort() }
  }, [native])

  const check = useCallback(async (manual = true) => {
    if (!native || !version || request.current) return
    const age = Date.now() - lastCheck.current
    if (!manual && age >= 0 && age < day) return
    const controller = new AbortController()
    request.current = controller
    const timeout = setTimeout(() => controller.abort(), 10_000)
    setStatus('checking')
    try {
      const response = await fetch(endpoint, {
        credentials: 'omit', referrerPolicy: 'no-referrer', redirect: 'error',
        cache: 'no-store', signal: controller.signal,
      })
      if (!response.ok) throw new Error('Release check failed')
      const release = await response.json()
      if (release.draft !== false || release.prerelease !== false) throw new Error('Not a stable release')
      const next = newerVersion(version, release.tag_name)
      setLatest(next)
      save('latest', next ?? '')
      lastCheck.current = Date.now()
      save('checked', String(lastCheck.current))
      setStatus('checked')
    } catch { setStatus('offline') }
    finally { clearTimeout(timeout); request.current = null }
  }, [native, version])

  useEffect(() => {
    if (!automatic || !version) return
    let timer: ReturnType<typeof setTimeout>
    function schedule(delay: number) {
      clearTimeout(timer)
      timer = setTimeout(() => { void check(false); schedule(3_600_000) }, delay)
    }
    const stop = observeWindowVisibility((visible) => {
      if (visible) schedule(12_000)
      else clearTimeout(timer)
    })
    return () => { stop(); clearTimeout(timer) }
  }, [automatic, version, check])

  useEffect(() => {
    if (!latest || !automatic || read('notified') === latest) return
    return observeWindowVisibility((visible) => {
      if (!visible || read('notified') === latest) return
      save('notified', latest)
      toast('Local Dictation ' + latest + ' is available', {
        duration: 12_000, action: { label: 'Download update', onClick: () => void openRelease(true) },
      })
    })
  }, [latest, automatic])

  return { version, status, latest, automatic, check, toggle(enabled: boolean) {
    save('automatic', enabled ? 'on' : 'off')
    setAutomatic(enabled)
  } }
}
