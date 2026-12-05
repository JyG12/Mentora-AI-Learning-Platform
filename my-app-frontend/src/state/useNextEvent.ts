import { useEffect, useState } from 'react'
import { listEvents, type ApiEvent } from '../lib/calendarEvents'
import { DAY } from '../lib/format'
import { useApp } from './appContext'

/** How far ahead the topbar looks for the next event. */
const LOOKAHEAD = 30 * DAY
/** How often "now" moves on, so a started event gives way to the one after. */
const TICK = 60_000
/** How often the window is refetched, so Google changes turn up unprompted. */
const REFRESH = 15 * 60_000

export type NextEvent = { event: ApiEvent; start: number; end: number; now: boolean }

export type TopbarEvents = {
  /** Events on today's date, all-day ones and those already over included. */
  todayCount: number
  /** The event happening now or starting soonest, or null if none is ahead. */
  next: NextEvent | null
}

function midnight(at: number): number {
  const d = new Date(at)
  d.setHours(0, 0, 0, 0)
  return +d
}

/* Today's event count and the next event, for the topbar.

   The `events` in app state are only whatever range CalendarView is showing,
   so this fetches its own window from the start of today onwards. It refetches whenever that
   state changes, which is how an add, edit or delete on the calendar reaches
   it, and every REFRESH besides.

   `undefined` until the first window lands, so the topbar can tell "nothing
   coming up" from "not known yet". */
export function useNextEvent(): TopbarEvents | undefined {
  const { events } = useApp()
  const [rows, setRows] = useState<ApiEvent[] | null>(null)
  const [now, setNow] = useState(() => Date.now())
  const [refresh, setRefresh] = useState(0)

  useEffect(() => {
    const tick = window.setInterval(() => setNow(Date.now()), TICK)
    const again = window.setInterval(() => setRefresh((n) => n + 1), REFRESH)
    return () => {
      window.clearInterval(tick)
      window.clearInterval(again)
    }
  }, [])

  useEffect(() => {
    let cancelled = false
    const from = midnight(Date.now())
    void listEvents(from, from + LOOKAHEAD).then((result) => {
      // A failure keeps what was there: the topbar is a hint, not worth a toast.
      if (cancelled || !result.ok) return
      setRows(result.data.events)
    })
    return () => {
      cancelled = true
    }
  }, [events, refresh])

  if (!rows) return undefined
  const dayStart = midnight(now)
  const dayEnd = dayStart + DAY
  let todayCount = 0
  let next: NextEvent | null = null
  for (const event of rows) {
    const start = +new Date(event.starts_at)
    const end = +new Date(event.ends_at)
    if (start < dayEnd && end > dayStart) todayCount++
    if (end <= now) continue
    // An all-day event that has begun would sit in the topbar all day,
    // hiding the timed events the student is actually heading to.
    if (event.all_day && start <= now) continue
    if (!next || start < next.start) next = { event, start, end, now: start <= now }
  }
  return { todayCount, next }
}
