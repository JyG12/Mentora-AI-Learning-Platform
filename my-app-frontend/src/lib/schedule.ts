// The revision planner (routes/schedule.py, schedule.py on the backend).
//
// One call writes the next fortnight's revision blocks into the calendar:
// one block a day, in the first free slot of the student's day, carrying the
// topic that most needs it. "Needs it" blends what is coming up (the plan's
// assessments, by closeness and weight) with what is weak (mastery from
// quizzes and teach-back), across every module, so the same call is the
// charter's cross-module scheduler and its spaced-repetition trigger.
//
// Running it again replaces the planner's own future blocks and leaves the
// student's events and Google's alone, so the schedule's shape stays steady
// while the topics underneath it move.
import { apiCall, type ApiResult } from './auth'
import type { ApiEvent } from './calendarEvents'

export type PlanQueueItem = {
  module_code: string
  module_name: string
  teaching_week: number | null
  topic: string
  mastery: number | null
  assessment: string | null
  score: number
}

export type GeneratedSchedule = {
  events: ApiEvent[]
  milestones: ApiEvent[]
  removed: number
  block_minutes: number
  queue: PlanQueueItem[]
}

export type ScheduleOptions = {
  days?: number
  blockMinutes?: number
  dayStartHour?: number
  dayEndHour?: number
}

export async function generateSchedule(options: ScheduleOptions = {}): Promise<ApiResult<GeneratedSchedule>> {
  const result = await apiCall<GeneratedSchedule>('/api/schedule/generate', {
    method: 'POST',
    body: JSON.stringify({
      days: options.days,
      block_minutes: options.blockMinutes,
      day_start_hour: options.dayStartHour,
      day_end_hour: options.dayEndHour,
      // Minutes to add to UTC for this browser's local time, so "9am to 9pm"
      // is the student's day wherever the server runs.
      tz_offset_minutes: -new Date().getTimezoneOffset(),
    }),
    // Google pushes happen per event; give a fortnight of them room.
    timeoutMs: 120000,
  })
  if (result.ok && !Array.isArray(result.data.events)) {
    return { ...result, ok: false, error: 'Unexpected response from the server.' }
  }
  return result
}

/** The line to toast after a run. */
export function describeSchedule(plan: GeneratedSchedule): string {
  if (!plan.events.length && !plan.milestones.length) {
    return 'Nothing to plan yet — take a quiz or add assessment dates on a module’s Course outline tab.'
  }
  const bits = [`${plan.events.length} revision block${plan.events.length === 1 ? '' : 's'} planned`]
  if (plan.milestones.length) bits.push(`${plan.milestones.length} assessment date${plan.milestones.length === 1 ? '' : 's'} added`)
  return bits.join(' · ') + ' 📅'
}
