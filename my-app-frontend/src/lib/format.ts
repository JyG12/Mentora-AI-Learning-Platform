// Small date / id / colour helpers shared across the app.

export const DAY = 86400000

/** Midnight today, as a timestamp. Every date in the app is stored at midnight. */
export const today = (() => {
  const d = new Date()
  d.setHours(0, 0, 0, 0)
  return +d
})()

export const uid = () => Math.random().toString(36).slice(2, 9)

export function fmtD(t: number): string {
  return new Date(t).toLocaleDateString(undefined, { day: 'numeric', month: 'short' })
}

/** Whole days between today and the given timestamp (negative = overdue). */
export function daysTo(t: number): number {
  return Math.round((t - today) / DAY)
}

export function midnightOf(isoDate: string): number {
  return +new Date(isoDate + 'T00:00:00')
}

export function toInputDate(t: number): string {
  const d = new Date(t)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
}

/** Darken a hex colour by a 0-1 proportion; used for the folder backs. */
export function darkenColor(hex: string, p: number): string {
  let c = hex.replace('#', '')
  if (c.length === 3) c = c.split('').map((x) => x + x).join('')
  const n = parseInt(c, 16)
  const clamp = (v: number) => Math.max(0, Math.min(255, Math.floor(v * (1 - p))))
  const r = clamp((n >> 16) & 255)
  const g = clamp((n >> 8) & 255)
  const b = clamp(n & 255)
  return '#' + ((1 << 24) + (r << 16) + (g << 8) + b).toString(16).slice(1)
}

/** "just now", "15m ago", "2d ago"... for an ISO timestamp; empty when unknown. */
export function timeAgo(iso: string | null | undefined): string {
  if (!iso) return ''
  const ms = Date.now() - +new Date(iso)
  if (!(ms >= 0)) return ''
  const m = Math.floor(ms / 60000)
  if (m < 1) return 'just now'
  if (m < 60) return `${m}m ago`
  const h = Math.floor(m / 60)
  if (h < 24) return `${h}h ago`
  return `${Math.floor(h / 24)}d ago`
}

/** The browser's offset from UTC, in minutes to add to UTC to get local time:
 *  what the backend's tz_offset_minutes expects. */
export const tzOffset = (): number => -new Date().getTimezoneOffset()

/** [2, 4, 5, 6] -> "Weeks 2, 4–6"; one week reads "Week 3". */
export function formatWeeks(weeks: number[]): string {
  const sorted = [...new Set(weeks)].sort((a, b) => a - b)
  if (!sorted.length) return 'No weeks'
  const runs: string[] = []
  for (let i = 0; i < sorted.length; i++) {
    let j = i
    while (sorted[j + 1] === sorted[j] + 1) j++
    runs.push(j > i ? `${sorted[i]}–${sorted[j]}` : String(sorted[i]))
    i = j
  }
  return (sorted.length === 1 ? 'Week ' : 'Weeks ') + runs.join(', ')
}
