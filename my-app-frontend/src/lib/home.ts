// The Home dashboard's data, in one request (routes/home.py).
//
// Everything the page draws arrives together: the stat tiles, a fortnight of
// activity for the sparkline, today's agenda, the next deadlines, the weakest
// topics Mentora wants to revisit, the mastery board and the recent uploads.
// The browser's UTC offset goes with the request so "today" and the streak are
// the student's days.
import { apiCall, type ApiResult } from './auth'
import type { ApiEvent } from './calendarEvents'
import type { ApiMastery } from './evaluation'

export type HomeStats = {
  modules: number
  materials: number
  outcomes_done: number
  outcomes_total: number
  decks: number
  topics_mastered: number
  topics_learning: number
  topics_new: number
  /** 0-100 across every module and week with a score. */
  average_mastery: number
  attempts_week: number
  sessions_week: number
  streak_days: number
  study_days_total: number
}

export type ActivityDay = { date: string; count: number }

export type Upcoming = {
  id: string
  name: string
  kind: string
  /** ISO date. */
  date: string
  days: number
  weight_percent: number | null
  module_id: string
}

export type Undated = {
  id: string
  module_id: string
  module_code: string
  name: string
  kind: string
  teaching_week: number | null
  weight_percent: number | null
  format: string
}

export type Resurface = {
  module_id: string
  module_code: string
  module_name: string
  teaching_week: number | null
  label: string
  percent: number
  state: 'Mastered' | 'Learning' | 'New'
  sources: Array<'evaluation' | 'protege'>
  /** The question most recently missed in this module, if any. */
  missed: string | null
}

export type RecentMaterial = {
  content_id: string
  module_id: string
  module_code: string | null
  content_type: string
  title: string
  week_number: number | null
  summary: string
  pages: number | null
  created_at: string
}

export type HomeData = {
  profile: {
    full_name: string | null
    email: string | null
    school: string | null
    year_of_study: number | null
    daily_goal_minutes: number | null
  }
  stats: HomeStats
  activity: ActivityDay[]
  today: ApiEvent[]
  next_block: ApiEvent | null
  upcoming: Upcoming[]
  /** Assessments the plan knows but cannot place: no date yet. */
  undated: Undated[]
  resurface: Resurface[]
  mastery: ApiMastery[]
  recent_materials: RecentMaterial[]
  modules: Array<{ module_id: string; module_code: string; name: string }>
}

export async function fetchHome(): Promise<ApiResult<HomeData>> {
  const tz = -new Date().getTimezoneOffset()
  // The backend sleeps on Render's free tier and can take most of a minute to
  // wake; the dashboard is the first thing asked of it, so give it longer.
  const result = await apiCall<HomeData>(`/api/home?tz_offset_minutes=${tz}`, { timeoutMs: 120000 })
  if (result.ok && !result.data.stats) {
    return { ...result, ok: false, error: 'Unexpected response from the server.' }
  }
  return result
}

/** One thing to do this week, from GET /api/notifications/week. */
export type WeekTodo = {
  id: string
  kind: 'deadline' | 'revision' | 'quiz' | 'catchup' | 'revisit'
  title: string
  detail: string
  module_id: string | null
  /** The day it falls on, YYYY-MM-DD; Sunday for "by the end of the week" items. */
  date: string
  starts_at?: string
  all_day?: boolean
  /** A deadline whose date was worked out from its teaching week, not stated. */
  inferred?: boolean
  teaching_week?: number
  /** On a catch-up item: the earlier weeks whose quiz is still to do. */
  weeks?: number[]
}

/** What is left to do between now and Sunday, soonest first. */
export function fetchWeekTodos(): Promise<
  ApiResult<{ week_start: string; week_end: string; items: WeekTodo[] }>
> {
  const tz = -new Date().getTimezoneOffset()
  return apiCall(`/api/notifications/week?tz_offset_minutes=${tz}`, { timeoutMs: 120000 })
}
