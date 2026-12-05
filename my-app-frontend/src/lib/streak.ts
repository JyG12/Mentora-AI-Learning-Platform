// The study streak for the top bar's 🔥 (GET /api/streak in routes/home.py).
// A day counts once a quiz question is answered or a teach-back finished; the
// browser's UTC offset goes along so "today" is the student's day.
import { apiCall, type ApiResult } from './auth'

export type Streak = {
  streak_days: number
  study_days_total: number
  studied_today: boolean
  /** The last 7 days, oldest first. */
  last7: Array<{ date: string; count: number }>
}

export function fetchStreak(): Promise<ApiResult<Streak>> {
  const tz = -new Date().getTimezoneOffset()
  return apiCall<Streak>(`/api/streak?tz_offset_minutes=${tz}`, { timeoutMs: 120000 })
}
