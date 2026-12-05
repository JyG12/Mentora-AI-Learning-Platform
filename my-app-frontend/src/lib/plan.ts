// The course plan: what each teaching week covers and when the assessments
// fall, read off the course outline by the backend (routes/plan.py) and then
// corrected by the student.
//
// Nothing here is treated as fact until the student confirms it. Every row
// carries `confirmed`, false while it is still only AI's reading of the
// outline, and re-extracting after a better upload never overwrites a row
// they have already fixed.
import { apiCall, type ApiResult } from './auth'
import { tzOffset } from './format'

export type AssessmentKind =
  | 'quiz'
  | 'midterm'
  | 'final'
  | 'assignment'
  | 'project'
  | 'tutorial'
  | 'other'

export type PlanWeek = {
  teaching_week: number
  lecture_topic: string
  tutorial_topic: string
  /** The upload matched to this week, once there is one. */
  lecture_content_id: string | null
  tutorial_content_id: string | null
  confirmed: boolean
}

export type PlanAssessment = {
  assessment_id: string
  name: string
  kind: AssessmentKind
  teaching_week: number | null
  /** ISO date, or null until the outline states one or the student fills it in. */
  due_date: string | null
  weight_percent: number | null
  /** How it is run and graded, e.g. "MCQ, closed book, 1 hour". */
  format: string
  content_id: string | null
  confirmed: boolean
}

/** What a save did to the calendar: markers added for newly dated assessments, moved for changed dates. */
export type CalendarSync = { added: number; moved: number; removed: number }

export type CoursePlan = { weeks: PlanWeek[]; assessments: PlanAssessment[]; calendar?: CalendarSync }

export const ASSESSMENT_KINDS: AssessmentKind[] = [
  'quiz',
  'midterm',
  'final',
  'assignment',
  'project',
  'tutorial',
  'other',
]

/** One edit the student is sending back. `delete` removes an assessment. */
export type AssessmentEdit = Partial<Omit<PlanAssessment, 'confirmed' | 'content_id'>> & {
  delete?: boolean
}

const unexpected = <T>(r: ApiResult<T>): ApiResult<T> => ({
  ...r,
  ok: false,
  error: 'Unexpected response from the server.',
})

/** Whether any week has a topic: the first step of setting up a module. */
export function hasWeeklyTopics(weeks: PlanWeek[]): boolean {
  return weeks.some((w) => w.lecture_topic || w.tutorial_topic)
}

export async function fetchPlan(moduleId: string): Promise<ApiResult<CoursePlan>> {
  const result = await apiCall<CoursePlan>(`/api/classrooms/${encodeURIComponent(moduleId)}/plan`)
  if (result.ok && !Array.isArray(result.data.weeks)) return unexpected(result)
  return result
}

/**
 * Read the classroom's course outline into the plan. Slow: it is a full AI
 * pass over the syllabus, so the caller should show progress.
 */
export async function extractPlan(
  moduleId: string,
  contentId?: string
): Promise<ApiResult<CoursePlan & { outcomes_added: number; module_code: string }>> {
  const result = await apiCall<CoursePlan & { outcomes_added: number; module_code: string }>(
    `/api/classrooms/${encodeURIComponent(moduleId)}/plan/extract?tz_offset_minutes=${tzOffset()}`,
    { method: 'POST', body: JSON.stringify({ content_id: contentId }), timeoutMs: 180000 }
  )
  if (result.ok && !Array.isArray(result.data.weeks)) return unexpected(result)
  return result
}

/** Save the student's corrections. Anything sent here is stored confirmed. */
export async function savePlan(
  moduleId: string,
  changes: { weeks?: Array<Partial<PlanWeek>>; assessments?: AssessmentEdit[] }
): Promise<ApiResult<CoursePlan>> {
  const result = await apiCall<CoursePlan>(
    `/api/classrooms/${encodeURIComponent(moduleId)}/plan?tz_offset_minutes=${tzOffset()}`,
    { method: 'PUT', body: JSON.stringify(changes) }
  )
  if (result.ok && !Array.isArray(result.data.weeks)) return unexpected(result)
  return result
}

/** The next assessment ahead: dated ones by date, else by teaching week. */
export function nextAssessment(assessments: PlanAssessment[], today = new Date()): PlanAssessment | null {
  const iso = today.toISOString().slice(0, 10)
  const ahead = assessments.filter((a) => (a.due_date ? a.due_date >= iso : a.teaching_week !== null))
  ahead.sort((a, b) => (a.due_date ?? '9999').localeCompare(b.due_date ?? '9999') || (a.teaching_week ?? 99) - (b.teaching_week ?? 99))
  return ahead[0] ?? null
}
