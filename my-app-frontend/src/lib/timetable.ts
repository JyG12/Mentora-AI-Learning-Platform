// Import timetable: a student's NTU STARS classes onto the calendar.
//
// STARS has no API we can call, so the student uploads what STARS shows them
// (a screenshot or PDF of the timetable, or its text pasted in). The backend
// reads the classes off it with Gemini and saves each as one weekly repeating
// event that skips recess and the weeks it does not run (routes/timetable.py).
// There is no review step: a class read wrong is fixed like any other event.
import { apiCall, type ApiResult } from './auth'

export type TimetableImported = {
  created: number
  /** Classes from an earlier import, replaced by these. */
  removed: number
  /** Rows the AI read that were not a usable class, e.g. no time. */
  skipped: string[]
  modules_added: string[]
  google: { synced: number; failed: number }
}

/** Reading a screenshot takes the model a while, and Render may be waking. */
const TIMEOUT_MS = 3 * 60 * 1000

function browserZone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || 'Asia/Singapore'
  } catch {
    return 'Asia/Singapore'
  }
}

/** Replaces whatever an earlier import added; nothing else is touched. */
export async function importTimetable(
  source: File | string,
  addModules: boolean
): Promise<ApiResult<TimetableImported>> {
  if (typeof source === 'string') {
    return apiCall<TimetableImported>('/api/calendar/timetable', {
      method: 'POST',
      body: JSON.stringify({ text: source, tz: browserZone(), add_modules: addModules }),
      timeoutMs: TIMEOUT_MS,
    })
  }
  const body = new FormData()
  body.append('file', source)
  body.append('tz', browserZone())
  body.append('add_modules', String(addModules))
  return apiCall<TimetableImported>('/api/calendar/timetable', { method: 'POST', body, timeoutMs: TIMEOUT_MS })
}
