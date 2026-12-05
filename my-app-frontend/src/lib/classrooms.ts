// The classroom pages' data, read and written through the Flask backend's
// /api/classrooms routes (routes/classrooms.py), which back every classroom
// with the modules tables in Supabase: modules (the classroom), learning_outcomes
// (the Outcomes tab), module_contents + documents (the Materials tab) and
// questions (the deck).
//
// Same contract as /api/dashboard: the backend takes the user from the verified
// Bearer token, so nothing here sends a user id and no request can reach
// another user's rows. apiCall attaches the token and refreshes it once on 401.
import { normaliseDeck } from './ai'
import { apiCall, type ApiResult } from './auth'
import { timeAgo } from './format'
import { isMaterialType } from './materials'
import type { Classroom, Deck, Material, Outcome } from '../types'

export type ApiOutcome = {
  outcome_id: string
  text: string
  completed: boolean
  position: number | null
  /** 'pending' rows are AI suggestions from the course outline. */
  status: 'pending' | 'confirmed' | 'dismissed'
  source: 'ai' | 'user'
}

export type ApiMaterial = {
  content_id: string
  content_type: string
  title: string
  week_number: number | null
  /** First 6000 characters of the extracted text. */
  extract: string
  topics: string[]
  summary?: string
  question_types?: string[]
  question_trends?: string
  created_at: string
  document_id: string | null
  original_filename: string | null
  mime_type: string | null
  size_bytes: number | null
  page_count: number | null
}

export type ApiClassroom = {
  module_id: string
  workspace_id: string
  module_code: string
  name: string
  color: string | null
  icon?: string | null
  last_accessed_at: string | null
  created_at: string
  outcomes: ApiOutcome[]
  /** Newest first. */
  materials: ApiMaterial[]
  /** The newest upload's excerpt, for Protege chat and re-synthesis. */
  extract: string
  deck: Deck | null
}

const unexpected = <T>(result: ApiResult<T>): ApiResult<T> => ({
  ...result,
  ok: false,
  error: 'Unexpected response from the server.',
})

/** Every classroom of the signed-in user, most recently opened first. */
export async function fetchClassrooms(): Promise<ApiResult<{ classrooms: ApiClassroom[] }>> {
  const result = await apiCall<{ classrooms: ApiClassroom[] }>('/api/classrooms')
  if (result.ok && !Array.isArray(result.data.classrooms)) return unexpected(result)
  return result
}

export async function createClassroom(input: {
  name: string
  code: string
  color?: string
  icon?: string
}): Promise<ApiResult<{ classroom: ApiClassroom }>> {
  const result = await apiCall<{ classroom: ApiClassroom }>('/api/classrooms', {
    method: 'POST',
    body: JSON.stringify(input),
  })
  if (result.ok && !result.data.classroom?.module_id) return unexpected(result)
  return result
}

/** Change how a module looks: its colour and icon. */
export function updateClassroomLook(
  moduleId: string,
  look: { color?: string; icon?: string }
): Promise<ApiResult<{ classroom: ApiClassroom }>> {
  return apiCall<{ classroom: ApiClassroom }>(`/api/classrooms/${encodeURIComponent(moduleId)}`, {
    method: 'PATCH',
    body: JSON.stringify(look),
  })
}

/** Record that the student opened the classroom (orders the classrooms page). */
export function touchClassroom(moduleId: string): Promise<ApiResult<{ classroom: ApiClassroom }>> {
  return apiCall<{ classroom: ApiClassroom }>(`/api/classrooms/${encodeURIComponent(moduleId)}`, {
    method: 'PATCH',
    body: JSON.stringify({ touch: true }),
  })
}

/**
 * Replace the classroom's whole outcome checklist. Outcomes that already have
 * an id are updated in place; the response carries ids for the new ones.
 */
export async function saveOutcomes(
  moduleId: string,
  outcomes: Outcome[]
): Promise<ApiResult<{ outcomes: ApiOutcome[] }>> {
  const result = await apiCall<{ outcomes: ApiOutcome[] }>(
    `/api/classrooms/${encodeURIComponent(moduleId)}/outcomes`,
    {
      method: 'PUT',
      body: JSON.stringify({
        outcomes: outcomes.map((o) => ({
          outcome_id: o.id,
          text: o.t,
          completed: o.done,
          status: o.status,
        })),
      }),
    }
  )
  if (result.ok && !Array.isArray(result.data.outcomes)) return unexpected(result)
  return result
}

/**
 * Store a synthesised deck. Questions are kept per upload (contentId), and the
 * response is the whole classroom's deck across all of its uploads.
 */
export function saveDeck(
  moduleId: string,
  deck: Deck,
  contentId?: string
): Promise<ApiResult<{ deck: Deck | null }>> {
  return apiCall<{ deck: Deck | null }>(`/api/classrooms/${encodeURIComponent(moduleId)}/deck`, {
    method: 'PUT',
    body: JSON.stringify({ ...deck, content_id: contentId }),
  })
}

export function outcomesFrom(rows: ApiOutcome[]): Outcome[] {
  return rows.map((r) => ({
    id: r.outcome_id,
    t: r.text,
    done: !!r.completed,
    status: r.status ?? 'confirmed',
    source: r.source ?? 'user',
  }))
}

/** A classroom as the views use it. Its id is the Supabase module id. */
export function classroomFrom(api: ApiClassroom): Classroom {
  const outcomes = outcomesFrom(api.outcomes || [])
  const deck = normaliseDeck(api.deck)
  const done = outcomes.filter((o) => o.done).length
  return {
    id: api.module_id,
    moduleId: api.module_id,
    name: api.name || api.module_code,
    code: api.module_code,
    color: api.color || '#0b66c3',
    icon: api.icon || undefined,
    progress: outcomes.length ? Math.round((done / outcomes.length) * 100) : 0,
    last: timeAgo(api.last_accessed_at),
    topic: deck?.topics[0] || 'No topics yet',
    deck,
    extract: api.extract || '',
    outcomes,
  }
}

/** The classroom's stored uploads, as rows for the Materials tab. */
export function materialsFrom(api: ApiClassroom): Material[] {
  return (api.materials || []).map((m) => {
    const name = m.original_filename || m.title
    return {
      id: m.content_id,
      contentId: m.content_id,
      cid: api.module_id,
      name,
      short: name.replace(/\.\w+$/, '').slice(0, 24),
      type: isMaterialType(m.content_type) ? m.content_type : 'lecture_notes',
      status: 'ready',
      topics: (m.topics || []).length,
      extract: m.extract || '',
      pages: m.page_count ?? undefined,
      source: 'backend',
      summary: m.summary || undefined,
      questionTypes: m.question_types?.length ? m.question_types : undefined,
      questionTrends: m.question_trends || undefined,
      week: m.week_number,
    }
  })
}

/** How a module is examined, read off its tutorials and past papers at upload time. */
export type QuestionStyles = {
  question_types: string[]
  question_trends: string[]
  sources: number
  examples?: Array<{ title: string | null; week: number | null }>
}

export function fetchQuestionStyles(moduleId: string): Promise<ApiResult<QuestionStyles>> {
  return apiCall<QuestionStyles>(`/api/classrooms/${encodeURIComponent(moduleId)}/question-styles`)
}

/** Delete a module and everything filed under it. */
export function deleteClassroom(moduleId: string): Promise<ApiResult<{ deleted: string }>> {
  return apiCall<{ deleted: string }>(`/api/classrooms/${encodeURIComponent(moduleId)}`, { method: 'DELETE' })
}

/** Delete one upload and everything made from it: its file, its quiz questions,
 *  and the outcomes and assessments read from it. */
export function deleteContent(
  moduleId: string,
  contentId: string
): Promise<ApiResult<{ deleted: string }>> {
  return apiCall<{ deleted: string }>(
    `/api/classrooms/${encodeURIComponent(moduleId)}/contents/${encodeURIComponent(contentId)}`,
    { method: 'DELETE' }
  )
}
