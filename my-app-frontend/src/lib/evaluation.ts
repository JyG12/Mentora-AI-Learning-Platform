// Evaluation results and mastery, through the Flask backend's
// /api/attempts and /api/mastery routes (routes/evaluation.py).
//
// Every answer the student gives becomes an `attempts` row, and mastery is read
// back from the `topic_mastery` view, which averages quiz attempts with
// completed Protege teach-back sessions. This is what makes the Home dashboard
// real and what the Protege Mode gate reads.
import { apiCall, type ApiResult } from './auth'
import type { Mastery, MasteryState } from '../types'

export type ApiMastery = {
  module_id: string
  module_code: string
  teaching_week: number | null
  /** "Quality & Statistics · Week 7" */
  label: string
  items: number
  sources: Array<'evaluation' | 'protege'>
  score: number
  percent: number
  state: MasteryState
}

export type WeakQuestion = {
  question_id: string
  module_id: string
  kind: 'mcq' | 'flashcard' | 'short_answer'
  prompt: string
  teaching_week: number | null
  score: number
  mode: string | null
  answered_at: string
}

/** How the student answered one question. `score` is 0..1 whatever the kind. */
export type AttemptInput = {
  questionId: string
  score: number
  answer?: string
  mode: 'quiz' | 'flashcards' | 'short_answer' | 'protege' | 'review'
}

export function masteryFrom(rows: ApiMastery[]): Mastery[] {
  return rows.map((r) => ({
    t: r.label,
    pct: r.percent,
    st: r.state,
    sources: r.sources,
    moduleId: r.module_id,
    teachingWeek: r.teaching_week,
  }))
}

/**
 * Record one answer. The response carries refreshed mastery, so the dashboard
 * updates without a second request. A question with no stored id (a deck built
 * in the browser) cannot be recorded, and the caller should skip it.
 */
export function recordAttempt(
  input: AttemptInput
): Promise<ApiResult<{ mastery: ApiMastery[]; weak: WeakQuestion[] }>> {
  return apiCall<{ mastery: ApiMastery[]; weak: WeakQuestion[] }>('/api/attempts', {
    method: 'POST',
    body: JSON.stringify({
      question_id: input.questionId,
      score: input.score,
      answer: input.answer,
      mode: input.mode,
    }),
  })
}

/** Mastery per module and week, weakest first, plus the recently missed questions. */
export async function fetchMastery(): Promise<
  ApiResult<{ mastery: ApiMastery[]; weak: WeakQuestion[] }>
> {
  const result = await apiCall<{ mastery: ApiMastery[]; weak: WeakQuestion[] }>('/api/mastery')
  if (result.ok && !Array.isArray(result.data.mastery)) {
    return { ...result, ok: false, error: 'Unexpected response from the server.' }
  }
  return result
}

/** What Gemini made of a short answer, marked against the stored model answer. */
export type AnswerMark = {
  score: number
  covered: string[]
  missing: string[]
  feedback: string
  mastery: ApiMastery[]
  weak: WeakQuestion[]
}

/**
 * Have the backend mark a short answer with AI and record it as an attempt.
 * The caller falls back to keyword marking when this fails, so the quiz never
 * waits on the AI.
 */
export function markAnswer(questionId: string, answer: string): Promise<ApiResult<AnswerMark>> {
  return apiCall<AnswerMark>('/api/mark', {
    method: 'POST',
    body: JSON.stringify({ question_id: questionId, answer }),
    timeoutMs: 90000,
  })
}

/** A finished quiz, as /api/quiz-sessions stores it. */
export type QuizSession = {
  session_id: string
  module_id: string
  mode: string
  week_from: number | null
  week_to: number | null
  /** What the Evaluation tab showed, e.g. "Weeks 3–5" or "Prep: Midterm". */
  label: string | null
  total: number
  correct: number
  started_at: string | null
  finished_at: string
}

export type QuizResult = {
  moduleId: string
  total: number
  correct: number
  weekFrom: number | null
  weekTo: number | null
  label: string
  startedAt: string
}

/** Save a quiz once it ends; an abandoned quiz is never sent. */
export function saveQuizSession(result: QuizResult): Promise<ApiResult<{ session: QuizSession }>> {
  return apiCall<{ session: QuizSession }>('/api/quiz-sessions', {
    method: 'POST',
    body: JSON.stringify({
      module_id: result.moduleId,
      total: result.total,
      correct: result.correct,
      week_from: result.weekFrom,
      week_to: result.weekTo,
      label: result.label,
      started_at: result.startedAt,
    }),
  })
}

/** The student's finished quizzes in a module, newest first. */
export function fetchQuizSessions(moduleId: string): Promise<ApiResult<{ sessions: QuizSession[] }>> {
  return apiCall<{ sessions: QuizSession[] }>(`/api/quiz-sessions?module_id=${encodeURIComponent(moduleId)}`)
}
