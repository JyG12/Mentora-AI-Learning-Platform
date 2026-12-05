// The focus timer's length: 20 min to 2 h in 5-minute steps, kept per
// account in this browser.
export const FOCUS_MIN = 20
export const FOCUS_MAX = 120
export const FOCUS_STEP = 5
const FOCUS_DEFAULT = 25

export const focusKey = (accountId: string) => `study:focus:v1:${accountId}`

export function clampFocus(minutes: number): number {
  const stepped = Math.round(minutes / FOCUS_STEP) * FOCUS_STEP
  return Math.min(FOCUS_MAX, Math.max(FOCUS_MIN, stepped))
}

export function loadFocus(accountId: string): number {
  try {
    const n = Number(localStorage.getItem(focusKey(accountId)))
    if (Number.isFinite(n) && n > 0) return clampFocus(n)
  } catch {
    // Storage unavailable: use the default.
  }
  return FOCUS_DEFAULT
}

/** "25m", "1h", "1h 30m". */
export function minutesLabel(minutes: number): string {
  const h = Math.floor(minutes / 60)
  const m = minutes % 60
  if (!h) return `${m}m`
  return m ? `${h}h ${m}m` : `${h}h`
}

/** "24:59", or "1:04:59" from an hour up. */
export function clockLabel(seconds: number): string {
  const h = Math.floor(seconds / 3600)
  const m = Math.floor((seconds % 3600) / 60)
  const sec = String(seconds % 60).padStart(2, '0')
  return h ? `${h}:${String(m).padStart(2, '0')}:${sec}` : `${m}:${sec}`
}
