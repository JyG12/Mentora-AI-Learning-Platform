// The calendar events the app owns, stored by the backend.
//
// CalendarView asks for one visible range at a time and draws what comes back,
// so the whole calendar is never held in memory. The list arrives merged: the
// backend folds the student's Google Calendar into it and labels every row
// with a `source`, so there is nothing to reconcile here. apiCall attaches the
// Bearer token, refreshes it once on a 401 and waits out a Render cold start.
//
// The backend speaks UTC instants (starts_at / ends_at); the app speaks a local
// midnight plus an "HH:MM" label. Everything crossing that line goes through
// toCalEvent and instant below, so the conversion lives in one place.
//
// A repeating event is one stored row that the list returns once per
// occurrence in the range, each with its `occurrence_start`. Writes name the
// occurrence they were made on: the backend moves the whole series by as much
// as that one moved, and a delete that names one skips only that day.
import type { CalEvent, ColorId, EventSource, EventType, Recurrence, RepeatFreq } from '../types'
import { apiCall, type ApiResult } from './auth'
import { isColorId } from './eventColors'
import { tzOffset } from './format'
import type { GoogleState } from './googleCalendar'

export type ApiEvent = {
  event_id: string
  workspace_id: string | null
  module_id: string | null
  title: string
  description: string | null
  location: string | null
  starts_at: string
  ends_at: string
  all_day: boolean
  type: EventType
  /** "1" to "24" (see eventColors.ts), or null for the calendar's default.
   *  Absent on a backend from before event colours. */
  color_id?: string | null
  /** "google" means it was imported: the backend refuses writes to it. */
  source: EventSource
  google_event_id: string | null
  /** Set when the event is an assessment in Course outline; the two move together.
   *  Absent on a backend from before the link. */
  assessment_id?: string | null
  /** How it repeats, or null. Absent on a backend from before repeats. */
  recurrence?: Recurrence | null
  /** Which occurrence of a repeating event this row is; null for a one-off. */
  occurrence_start?: string | null
  /** "timetable" for a class from Import timetable. */
  origin?: string | null
  created_at: string
  updated_at: string
}

/** A key that is unique per occurrence, for React lists of ApiEvents. */
export const eventKey = (row: Pick<ApiEvent, 'event_id' | 'occurrence_start'>): string =>
  row.occurrence_start ? `${row.event_id}@${row.occurrence_start}` : row.event_id

export type EventsPage = { events: ApiEvent[]; truncated: boolean; google: GoogleState }

/** What a write answers with. A false `google.synced` only means the copy in
 *  Google is behind; the event itself was saved either way. `reason` says why,
 *  and is absent on backends older than the one that introduced it. */
export type GooglePush = { synced?: boolean; reason?: string }

export type EventWritten = { event: ApiEvent; google?: GooglePush }

/** Everything the dialog can set on an event, going out. */
export type NewEvent = {
  name: string
  date: number
  time: string
  /** Midnight of the day it ends on: an event may run past midnight. */
  endDate: number
  endTime: string
  allDay: boolean
  type: EventType
  color: ColorId | null
  location: string
  notes: string
  /** The module it belongs to, or null for none. */
  moduleId?: string | null
  /** How it repeats; null for a one-off. Left out, the stored rule is kept. */
  repeat?: RepeatDraft | null
}

/** What the dialog sets of a repeat. The skipped days and the zone are the
 *  backend's to keep: it carries the stored ones over. */
export type RepeatDraft = { freq: RepeatFreq; interval: number; until: string | null }

const TYPES: EventType[] = ['Lecture', 'Tutorial', 'Lab', 'Quiz', 'Exam', 'Deadline', 'Revision']

/** The browser's zone, which a new repeat is counted in. */
const browserZone = (): string => {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || 'Asia/Singapore'
  } catch {
    return 'Asia/Singapore'
  }
}

const pad = (n: number) => String(n).padStart(2, '0')

/** Guarded rather than trusted: an older deploy, or a label added to the
 *  backend's enum before this file knows about it, still has to draw. "Tutor"
 *  is what a backend from before the rename still calls a Tutorial. */
function eventType(t: string): EventType {
  if (t === 'Tutor') return 'Tutorial'
  return TYPES.includes(t as EventType) ? (t as EventType) : 'Lecture'
}

/** A stored row, as the grid draws it. */
export function toCalEvent(row: ApiEvent): CalEvent {
  const start = new Date(row.starts_at)
  const midnight = new Date(start)
  midnight.setHours(0, 0, 0, 0)
  return {
    id: eventKey(row),
    eventId: row.event_id,
    occurrence: row.occurrence_start ?? null,
    recurrence: row.recurrence ?? null,
    origin: row.origin ?? null,
    name: row.title,
    date: +midnight,
    time: `${pad(start.getHours())}:${pad(start.getMinutes())}`,
    ends: +new Date(row.ends_at),
    type: eventType(row.type),
    color: isColorId(row.color_id) ? row.color_id : null,
    source: row.source === 'google' ? 'google' : 'app',
    location: row.location ?? undefined,
    notes: row.description ?? undefined,
    allDay: row.all_day,
    moduleId: row.module_id,
    assessmentId: row.assessment_id ?? null,
  }
}

/** The next local midnight. Built by day rather than by adding 24 hours, so a
 *  clock change does not land it an hour either side. */
function dayAfter(at: Date): Date {
  const next = new Date(at)
  next.setDate(next.getDate() + 1)
  return next
}

/** The app's local midnight + "HH:MM", as the instant the backend stores. */
function startOf(date: number, time: string): Date {
  const [h, m] = time.split(':').map(Number)
  const at = new Date(date)
  at.setHours(h || 0, m || 0, 0, 0)
  return at
}

export async function listEvents(start: number, end: number): Promise<ApiResult<EventsPage>> {
  const range = new URLSearchParams({
    start: new Date(start).toISOString(),
    end: new Date(end).toISOString(),
  })
  const result = await apiCall<EventsPage>(`/api/calendar/events?${range}`)
  // Never trust the shape of a response: a proxy error page would otherwise
  // crash the grid the moment the list is mapped.
  if (result.ok && !Array.isArray(result.data.events)) {
    return { ...result, ok: false, error: 'Unexpected response from the server.' }
  }
  return result
}

/** The row a create or an edit writes. Both ends are always explicit now that
 *  the dialog asks for them, so neither the backend's default duration nor any
 *  guess about what the student meant comes into it. */
function body(draft: NewEvent) {
  // An all-day event is still a real interval to the backend: midnight to the
  // midnight after the last day it covers, so a one-day event is 24 hours and
  // the end stays exclusive.
  const starts = draft.allDay ? startOf(draft.date, '00:00') : startOf(draft.date, draft.time)
  const ends = draft.allDay
    ? dayAfter(startOf(draft.endDate, '00:00'))
    : startOf(draft.endDate, draft.endTime)

  return {
    title: draft.name,
    type: draft.type,
    color_id: draft.color,
    all_day: draft.allDay,
    starts_at: starts.toISOString(),
    ends_at: ends.toISOString(),
    // Null rather than "": clearing a field should empty the column.
    location: draft.location.trim() || null,
    description: draft.notes.trim() || null,
    module_id: draft.moduleId ?? null,
    ...(draft.repeat !== undefined && {
      recurrence: draft.repeat && { ...draft.repeat, tz: browserZone() },
    }),
  }
}

/* Writes carry the browser's offset: an exam on a module is an assessment too,
   and its due date is the day the student sees, not the UTC one. */
const writeUrl = (ev?: Pick<CalEvent, 'id' | 'eventId' | 'occurrence'>) => {
  const params = new URLSearchParams({ tz_offset_minutes: String(tzOffset()) })
  if (ev?.occurrence) params.set('occurrence', ev.occurrence)
  const id = ev ? `/${encodeURIComponent(ev.eventId ?? ev.id)}` : ''
  return `/api/calendar/events${id}?${params}`
}

/** Move or stretch an event: only its times change. Used by drag on the grid.
 *  On an occurrence of a repeat, every occurrence moves with it. */
export async function rescheduleEvent(
  ev: CalEvent,
  starts: number,
  ends: number
): Promise<ApiResult<EventWritten>> {
  return apiCall<EventWritten>(writeUrl(ev), {
    method: 'PATCH',
    body: JSON.stringify({
      starts_at: new Date(starts).toISOString(),
      ends_at: new Date(ends).toISOString(),
    }),
  })
}

export async function createEvent(draft: NewEvent): Promise<ApiResult<EventWritten>> {
  return apiCall<EventWritten>(writeUrl(), {
    method: 'POST',
    body: JSON.stringify(body(draft)),
  })
}

export async function updateEvent(ev: CalEvent, draft: NewEvent): Promise<ApiResult<EventWritten>> {
  return apiCall<EventWritten>(writeUrl(ev), {
    method: 'PATCH',
    body: JSON.stringify(body(draft)),
  })
}

/** `withAssessment`: the event is an assessment, and the student has agreed
 *  to remove it from Course outline too. The backend refuses it otherwise.
 *  `onlyThis`: of a repeating event, delete just this occurrence. */
export async function deleteEvent(ev: CalEvent, withAssessment = false, onlyThis = false): Promise<ApiResult> {
  const params = new URLSearchParams()
  if (withAssessment) params.set('assessment', 'delete')
  if (onlyThis && ev.occurrence) params.set('occurrence', ev.occurrence)
  const query = params.toString() ? `?${params}` : ''
  return apiCall(`/api/calendar/events/${encodeURIComponent(ev.eventId ?? ev.id)}${query}`, {
    method: 'DELETE',
  })
}
