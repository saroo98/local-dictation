let timeFormatter: Intl.DateTimeFormat | undefined

export function formatTime(value: string | null) {
  if (!value) return 'Earlier'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return 'Earlier'

  timeFormatter ??= new Intl.DateTimeFormat(undefined, {
    hour: 'numeric',
    minute: '2-digit',
  })
  const time = timeFormatter.format(date)
  const today = new Date()
  if (date.toDateString() === today.toDateString()) return time
  const day = date.toLocaleDateString(undefined, {
    month: 'short', day: 'numeric', year: date.getFullYear() === today.getFullYear() ? undefined : 'numeric',
  })
  return `${day} · ${time}`
}
