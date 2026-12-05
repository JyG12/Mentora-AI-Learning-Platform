// Week progress: which of a module's thirteen teaching weeks have had their
// quiz done well, and which are overdue. The quiz only: teach-back is not
// tracked week by week, since there the AI student decides what to bring back. One answer from
// the backend (GET /api/classrooms/<id>/progress) that the Evaluation week
// picker and the module's tracker both draw, so a tick means the same thing
// in both.
import { apiCall, type ApiResult } from './auth'
import { tzOffset } from './format'

export type WeekProgress = {
  week: number
  /** The week's lecture topic from Course outline; empty when there is none. */
  title: string
  /** How many multiple-choice questions the week has to quiz on. */
  questions: number
  quiz: { attempted: number; score: number | null; passed: boolean }
  /** The highest grade of the quizzes taken on this week alone (0..1), and
   *  how many there were; null before the first. */
  best: { score: number; attempts: number } | null
  /** Its quiz should have been passed by now. */
  behind: boolean
}

export type ModuleProgress = {
  module_id: string
  workspace_id: string
  /** The Monday of teaching week 1; null until the student sets it. */
  semester_start: string | null
  /** Null in recess, outside term, or without a semester start. */
  current_week: number | null
  weeks: WeekProgress[]
  /** The weeks whose quiz is overdue. */
  behind: number[]
  thresholds: { quiz_pass: number; quiz_min: number }
}

export async function fetchProgress(moduleId: string): Promise<ApiResult<ModuleProgress>> {
  const result = await apiCall<ModuleProgress>(
    `/api/classrooms/${encodeURIComponent(moduleId)}/progress?tz_offset_minutes=${tzOffset()}`
  )
  if (result.ok && !Array.isArray(result.data.weeks)) {
    return { ...result, ok: false, error: 'Unexpected response from the server.' }
  }
  return result
}

/** Set the Monday of teaching week 1 for the workspace a module sits in. */
export function saveSemesterStart(
  workspaceId: string,
  startDate: string | null
): Promise<ApiResult<{ workspace: { start_date: string | null } }>> {
  return apiCall(`/api/workspaces/${encodeURIComponent(workspaceId)}?tz_offset_minutes=${tzOffset()}`, {
    method: 'PATCH',
    body: JSON.stringify({ start_date: startDate }),
  })
}
