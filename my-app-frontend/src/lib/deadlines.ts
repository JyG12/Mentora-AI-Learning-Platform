// Upcoming tests and deadlines, from the backend (routes/schedule.py).
//
// Each module's plan (routes/plan.py) holds its assessments; the backend
// turns the dated ones into one list across every module, adds calendar
// events saved as Quiz, Exam or Deadline (Google's included) and sorts by
// date. The Deadlines page and the Home "Upcoming" list draw this; nothing is
// kept locally.
import { apiCall, type ApiResult } from './auth'
import { midnightOf } from './format'
import type { Deadline, DeadlineEventType, DeadlineType } from '../types'

export type ApiDeadline = {
  id: string
  name: string
  type: DeadlineType
  /** The type as saved, where `type` folds Quiz into Exam and Deadline into
   *  Assignment. Optional, like the three below: a backend from before these
   *  fields existed leaves them out. */
  event_type?: DeadlineEventType
  /** ISO date, YYYY-MM-DD: the student's local day when tz_offset_minutes is sent. */
  date: string
  /** ISO timestamps; null on 'plan' rows. */
  starts_at?: string | null
  ends_at?: string | null
  all_day?: boolean
  module_id: string | null
  module_code: string | null
  weight_percent: number | null
  inferred: boolean
  confirmed: boolean
  source: 'plan' | 'app' | 'google'
}

export async function fetchDeadlines(): Promise<ApiResult<{ deadlines: ApiDeadline[] }>> {
  // Minutes to add to UTC for this browser's local time. Without it the backend
  // dates each row in UTC, and an all-day deadline lands a day early.
  const tz = -new Date().getTimezoneOffset()
  const result = await apiCall<{ deadlines: ApiDeadline[] }>(`/api/deadlines?tz_offset_minutes=${tz}`)
  if (result.ok && !Array.isArray(result.data.deadlines)) {
    return { ...result, ok: false, error: 'Unexpected response from the server.' }
  }
  return result
}

const instant = (iso: string | null | undefined): number | null => {
  const t = iso ? +new Date(iso) : NaN
  return Number.isNaN(t) ? null : t
}

export function deadlinesFrom(rows: ApiDeadline[]): Deadline[] {
  return rows.map((r) => ({
    id: r.id,
    name: r.name,
    type: r.type,
    eventType: r.event_type,
    date: midnightOf(r.date),
    startsAt: instant(r.starts_at),
    endsAt: instant(r.ends_at),
    // Only a row that says it is timed gets a time shown.
    allDay: r.all_day ?? true,
    moduleCode: r.module_code,
    weightPercent: r.weight_percent,
    inferred: r.inferred,
    source: r.source,
  }))
}
