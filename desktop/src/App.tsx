import { lazy, Suspense, useLayoutEffect } from 'react'

import { AppProviders } from '@/app/AppProviders'
import { FloatingBubbleSurface } from '@/components/dictation/FloatingBubbleSurface'
import { QuickHistoryPopoverSurface } from '@/components/dictation/QuickHistoryPopoverSurface'
import { TauriBubbleController } from '@/components/dictation/TauriBubbleController'

type AppSurface = 'main' | 'bubble' | 'quick-popover'

// Keep the page components and settings controls out of both utility webviews.
const DesktopApp = lazy(() => import('@/app/DesktopApp'))

function currentSurface(): AppSurface {
  const surface = new URLSearchParams(window.location.search).get('surface')
  if (surface === 'bubble' || surface === 'quick-popover') return surface
  return 'main'
}

export default function App() {
  const surface = currentSurface()

  useLayoutEffect(() => {
    document.documentElement.dataset.surface = surface
    if (surface === 'main') return

    // WebView2 settings can take effect on the next navigation. Protect the
    // initial document too, including clicks outside the popover panel.
    const print = window.print
    function preventPrint(event: KeyboardEvent) {
      if ((event.ctrlKey || event.metaKey) && (event.code === 'KeyP' || event.key.toLowerCase() === 'p')) {
        event.preventDefault()
      }
    }
    function preventBrowserMenu(event: MouseEvent) {
      event.preventDefault() // Keep propagation to Quick History.
    }
    window.print = () => {}
    window.addEventListener('keydown', preventPrint, true)
    window.addEventListener('contextmenu', preventBrowserMenu, true)
    return () => {
      window.print = print
      window.removeEventListener('keydown', preventPrint, true)
      window.removeEventListener('contextmenu', preventBrowserMenu, true)
    }
  }, [surface])

  return (
    <AppProviders backendStatusEnabled={surface === 'main'}>
      {surface === 'bubble' ? <FloatingBubbleSurface /> : null}
      {surface === 'quick-popover' ? <QuickHistoryPopoverSurface /> : null}
      {surface === 'main' ? (
        <>
          <TauriBubbleController />
          <Suspense fallback={<p role="status" className="p-6">Loading Local Dictation…</p>}>
            <DesktopApp />
          </Suspense>
        </>
      ) : null}
    </AppProviders>
  )
}
