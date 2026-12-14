import { Moon, Sun, Monitor, Palette } from 'lucide-react'

import { getBridgeRuntimeLabel } from '@/bridge'
import { StatusPill } from '@/components/shell/StatusPill'
import { SimpleSelect } from '@/components/ui/simple-select'
import { themeModes, themePresets } from '@/theme/theme-presets'
import { useTheme } from '@/theme/use-theme'

export function TopBar({ title }: { title: string }) {
  const { mode, preset, setMode, setPreset } = useTheme()
  const ModeIcon = mode === 'dark' ? Moon : mode === 'light' ? Sun : Monitor

  return (
    <header className="shrink-0 border-b border-border">
      <div className="mx-auto flex w-full max-w-6xl flex-wrap items-center justify-between gap-2 px-(--page-gutter) py-2 sm:py-3">
        <div className="min-w-0">
          <h2 className="text-base font-semibold tracking-tight sm:text-xl">{title}</h2>
          {getBridgeRuntimeLabel() !== 'Local bridge' && (
            <p className="text-xs text-muted-foreground">
              <span className="md:hidden">Browser preview</span>
              <span className="hidden md:inline">Browser preview with simulated data</span>
            </p>
          )}
        </div>
        <div className="flex shrink-0 items-center gap-1.5 sm:gap-3">
          <StatusPill />
          <label className="flex items-center gap-1.5 text-muted-foreground">
            <ModeIcon className="hidden size-4 sm:block" />
            <SimpleSelect
              ariaLabel="Appearance"
              value={mode}
              onValueChange={(value) => setMode(value as typeof mode)}
              options={themeModes}
              className="h-8 w-21 px-2 text-xs text-foreground sm:w-25"
            />
          </label>
          <label className="flex items-center gap-1.5 text-muted-foreground">
            <Palette className="hidden size-4 sm:block" />
            <SimpleSelect
              ariaLabel="Theme Preset"
              value={preset}
              onValueChange={(value) => setPreset(value as typeof preset)}
              options={themePresets}
              className="h-8 w-21 px-2 text-xs text-foreground sm:w-25"
            />
          </label>
        </div>
      </div>
    </header>
  )
}
