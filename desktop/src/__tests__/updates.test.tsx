import { act, renderHook } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { getVersion } from '@tauri-apps/api/app'
import { invoke } from '@tauri-apps/api/core'
import { toast } from 'sonner'

import { newerVersion, openRelease, useAppUpdates } from '@/app/useAppUpdates'
import { isTauriRuntime } from '@/bridge'

vi.mock('@/bridge', () => ({ isTauriRuntime: vi.fn(() => true) }))
vi.mock('@tauri-apps/api/app', () => ({ getVersion: vi.fn(async () => '0.4.1') }))
vi.mock('@tauri-apps/api/core', () => ({ invoke: vi.fn() }))
vi.mock('sonner', () => ({ toast: vi.fn() }))
vi.mock('@/tauri/windowControls', () => ({
  observeWindowVisibility: (listener: (visible: boolean) => void) => {
    listener(true)
    return () => {}
  },
}))

const release = (tag_name: string, extra = {}) => ({
  ok: true, json: async () => ({ tag_name, draft: false, prerelease: false, ...extra }),
})

describe('stable desktop releases', () => {
  beforeEach(() => {
    localStorage.clear()
    vi.useFakeTimers()
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(release('v0.10.0') as Response)
  })
  afterEach(() => {
    vi.useRealTimers()
    vi.clearAllMocks()
    vi.restoreAllMocks()
  })

  it('compares numeric versions, ignoring equal and older releases', () => {
    expect(newerVersion('0.9.99', 'v0.10.0')).toBe('0.10.0')
    expect(newerVersion('1.0.0', '1.0.1')).toBe('1.0.1')
    expect(newerVersion('1.0.0', 'v1.0.0')).toBeNull()
    expect(newerVersion('1.0.0', 'v0.99.99')).toBeNull()
    for (const invalid of ['v1.1.0-rc1', '1.00.2', 'https://example.org', null, 'v1.2']) {
      expect(() => newerVersion('1.0.0', invalid)).toThrow()
    }
  })

  it('delays checks, remembers one notice per version and picks up subsequent releases', async () => {
    const first = renderHook(useAppUpdates)
    await act(async () => {})
    expect(fetch).not.toHaveBeenCalled()
    await act(() => vi.advanceTimersByTimeAsync(12_000))
    expect(fetch).toHaveBeenCalledWith('https://api.github.com/repos/saroo98/local-dictation/releases/latest',
      expect.objectContaining({ credentials: 'omit', redirect: 'error', referrerPolicy: 'no-referrer' }))
    expect(first.result.current.latest).toBe('0.10.0')
    expect(toast).toHaveBeenCalledTimes(1)
    first.unmount()
    const second = renderHook(useAppUpdates)
    await act(async () => {})
    await act(() => vi.advanceTimersByTimeAsync(12_000))
    expect(second.result.current.latest).toBe('0.10.0')
    expect(fetch).toHaveBeenCalledTimes(1)
    expect(toast).toHaveBeenCalledTimes(1)
    vi.mocked(fetch).mockResolvedValueOnce(release('v1.0.0', { html_url: 'file:///untrusted' }) as Response)
    await act(() => vi.advanceTimersByTimeAsync(86_400_000))
    expect(second.result.current.latest).toBe('1.0.0')
    expect(toast).toHaveBeenCalledTimes(2)
    await openRelease()
    expect(invoke).toHaveBeenCalledWith('open_latest_release')
    await openRelease(true)
    expect(invoke).toHaveBeenCalledWith('open_latest_release', { download: true })
  })

  it('preserves opt-out, allows manual checks and keeps the last known update offline', async () => {
    const first = renderHook(useAppUpdates)
    await act(async () => { first.result.current.toggle(false) })
    first.unmount()
    const { result } = renderHook(useAppUpdates)
    await act(async () => {})
    await act(() => vi.advanceTimersByTimeAsync(86_400_000))
    expect(fetch).not.toHaveBeenCalled()
    await act(() => result.current.check())
    expect(result.current.latest).toBe('0.10.0')
    expect(toast).not.toHaveBeenCalled()
    vi.mocked(fetch).mockRejectedValueOnce(new Error('offline'))
    await act(() => result.current.check())
    expect(result.current.status).toBe('offline')
    expect(result.current.latest).toBe('0.10.0')
  })

  it('never recommends drafts, prereleases or invalid responses', async () => {
    const { result } = renderHook(useAppUpdates)
    await act(async () => {})
    for (const extra of [{ draft: true }, { prerelease: true }, { tag_name: 'bad' }]) {
      vi.mocked(fetch).mockResolvedValueOnce(release('v2.0.0', extra) as Response)
      await act(() => result.current.check())
      expect(result.current.latest).toBeNull()
      expect(result.current.status).toBe('offline')
    }
    vi.mocked(fetch).mockResolvedValueOnce(release('v0.4.1') as Response)
    await act(() => result.current.check())
    expect(result.current.status).toBe('checked')
    expect(result.current.latest).toBeNull()
  })

  it('leaves preview mode offline', async () => {
    vi.mocked(isTauriRuntime).mockReturnValueOnce(false)
    const { result } = renderHook(useAppUpdates)
    await act(() => result.current.check())
    expect(getVersion).not.toHaveBeenCalled()
    expect(fetch).not.toHaveBeenCalled()
  })
})
