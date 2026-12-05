// Sends a document to the backend and waits for it to be read.
//
// Reading a course document takes tens of seconds to minutes, which is longer
// than a request should be held open, so the backend does it as a background
// job (ingestion_jobs.py): POST /api/upload returns 202 with an ingestion id
// straight away, and GET /api/ingestions/<id> reports progress until the work
// finishes.
//
// uploadDocument hides that. It posts, polls, and resolves with the finished
// payload, so callers see one awaited call as before and get progress lines
// through `onProgress` for the upload dialog.
import { apiCall, getAccessToken, refreshTokens, type ApiResult } from './auth'
import type { CalendarSync } from './plan'
import type { MaterialType } from '../types'

export type UploadResponse = {
  filename: string
  content_type: MaterialType
  markdown: string
  pages: number
  partial: boolean
  extractor?: 'gemini' | 'docling' | 'office' | 'ai-service'
  formulas?: { found: number; filled: number; no_image: number; failed: number }
  /** Set once the backend has filed the document under a module and indexed it. */
  stored?: boolean
  storage_error?: string
  module_id: string | null
  module_code?: string
  content_id?: string
  document_id?: string
  chunks?: number
  chunking_error?: string
  /** Set on a course outline: the weekly plan and assessments read off it. */
  plan_built?: boolean
  /** How many rows the outline produced (course_plan.save_plan). */
  plan?: { weeks: number; assessments: number; outcomes_added: number; module_code: string }
  plan_error?: string
  /** What reading the outline changed on the student's calendar. Missing when
      the outline could not be read; all zeros when nothing changed. */
  calendar?: CalendarSync
  /** Set on every other kind: the summary and teaching week. */
  analysed?: boolean
  analysis?: { summary?: string; week_number?: number | null }
  analysis_error?: string
  week_number?: number | null
  /** Last week covered when the upload spans several, e.g. "Tutorials 1 - 7". */
  week_to?: number | null
}

export type IngestionStatus =
  | 'pending'
  | 'uploading'
  | 'extracting'
  | 'saving'
  | 'done'
  | 'failed'

export type Ingestion = {
  ingestion_id: string
  filename: string
  content_type: MaterialType | null
  module_id: string | null
  status: IngestionStatus
  /** Ready to show the student, e.g. "Reading your document…". */
  message: string
  done: boolean
  error: string | null
  result: UploadResponse | null
  created_at: string
  updated_at: string
}

/** Sending the file itself; the reading no longer happens inside this request. */
const POST_TIMEOUT_MS = 5 * 60 * 1000
/** How long to keep polling before giving up. Longer than the backend will
    spend on one file, including the time it waits when the AI is over quota. */
const POLL_LIMIT_MS = 20 * 60 * 1000
const POLL_EVERY_MS = 2000

export type UploadTarget = {
  /** Supabase module the classroom maps to, when it came from /api/dashboard. */
  moduleId?: string
  /** Otherwise the classroom's code; the backend creates the module on first upload. */
  moduleCode: string
}

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms))

async function rawUpload(
  file: File,
  type: MaterialType,
  target: UploadTarget
): Promise<ApiResult<Ingestion>> {
  const body = new FormData()
  body.append('file', file, file.name)
  body.append('content_type', type)
  if (target.moduleId) body.append('module_id', target.moduleId)
  else body.append('module_code', target.moduleCode)

  // No Content-Type header on purpose: the browser sets the multipart boundary.
  const headers: Record<string, string> = { Accept: 'application/json' }
  const token = getAccessToken()
  if (token) headers.Authorization = `Bearer ${token}`

  const controller = new AbortController()
  const timeoutId = setTimeout(() => controller.abort(), POST_TIMEOUT_MS)
  try {
    const response = await fetch('/api/upload', {
      method: 'POST',
      headers,
      body,
      signal: controller.signal,
    })
    clearTimeout(timeoutId)
    const data = (await response.json().catch(() => ({}))) as Ingestion & { error?: string }
    return {
      ok: response.ok,
      data,
      error: data.error ?? `Server returned status ${response.status}`,
      status: response.status,
    }
  } catch (err) {
    clearTimeout(timeoutId)
    const timedOut = err instanceof Error && err.name === 'AbortError'
    return {
      ok: false,
      data: {} as Ingestion,
      error: timedOut ? 'Sending the file took too long. Check your connection.' : 'Unable to reach the backend.',
      status: 0,
    }
  }
}

/** One poll. apiCall attaches the token and refreshes it once on a 401. */
function pollOnce(id: string): Promise<ApiResult<Ingestion>> {
  return apiCall<Ingestion>(`/api/ingestions/${encodeURIComponent(id)}`)
}

/**
 * Upload one file and wait for the backend to finish reading it.
 *
 * Resolves with the finished payload, the same shape the upload used to
 * return directly. `onProgress` is called once the file has been sent and then
 * whenever the backend has something new to say: a new stage, or how many
 * pages of a long PDF it has read so far.
 */
export async function uploadDocument(
  file: File,
  type: MaterialType,
  target: UploadTarget,
  onProgress?: (message: string, status: IngestionStatus) => void
): Promise<ApiResult<UploadResponse>> {
  let started = await rawUpload(file, type, target)
  if (started.status === 401 && (await refreshTokens())) started = await rawUpload(file, type, target)
  if (!started.ok) {
    return { ok: false, data: {} as UploadResponse, error: started.error, status: started.status }
  }

  const id = started.data.ingestion_id
  if (!id) {
    return {
      ok: false,
      data: {} as UploadResponse,
      error: 'The server did not start this upload. Please try again.',
      status: started.status,
    }
  }

  const deadline = Date.now() + POLL_LIMIT_MS
  let lastMessage = started.data.message || ''
  if (onProgress && lastMessage) onProgress(lastMessage, started.data.status)
  // A poll that fails transiently should not lose an upload that is still
  // running, so a few consecutive failures are tolerated before giving up.
  let consecutiveFailures = 0

  while (Date.now() < deadline) {
    await sleep(POLL_EVERY_MS)
    const poll = await pollOnce(id)

    if (!poll.ok) {
      // The job is gone or not ours: no amount of waiting fixes that.
      if (poll.status === 404 || poll.status === 401 || poll.status === 403) {
        return { ok: false, data: {} as UploadResponse, error: poll.error, status: poll.status }
      }
      if (++consecutiveFailures >= 5) {
        return { ok: false, data: {} as UploadResponse, error: poll.error, status: poll.status }
      }
      continue
    }
    consecutiveFailures = 0

    const job = poll.data
    if (job.message && job.message !== lastMessage && !job.done) {
      lastMessage = job.message
      if (onProgress) onProgress(job.message, job.status)
    }
    if (!job.done) continue

    if (job.status === 'failed' || !job.result) {
      // 422, not 502: the backend is up and has said why it could not read
      // this file, so the caller reports that rather than treating the
      // backend as unreachable (isServiceUnavailable).
      return {
        ok: false,
        data: {} as UploadResponse,
        error: job.error || 'This upload could not be read. Please try again.',
        status: 422,
      }
    }
    return { ok: true, data: job.result, error: '', status: 200 }
  }

  return {
    ok: false,
    data: {} as UploadResponse,
    error: 'This upload is taking longer than expected. Check your materials in a moment.',
    status: 0,
  }
}

/**
 * True when the failure is the backend being down or slow, rather than the
 * request being rejected, so reading the file in the browser is a sensible
 * fallback.
 */
export function isServiceUnavailable(result: ApiResult<unknown>): boolean {
  return result.status === 0 || result.status === 502 || result.status === 503 || result.status === 504
}

/**
 * Why an upload failed, in a few plain words for the file's row. The full
 * message (which may quote the AI service) still goes to the toast and log.
 */
export function plainReason(message: string): string {
  const m = message.toLowerCase()
  if (/weekly topics/.test(m)) return 'Add the weekly topics first (upload the course outline, or type them into the Course outline tab).'
  if (/larger than|too large|files over|too big/.test(m)) return 'The file is too big (50 MB at most).'
  if (/password/.test(m)) return 'The PDF is password protected.'
  if (/damaged|could not be opened/.test(m)) return 'The file is damaged and could not be opened.'
  if (/not supported|pre-2007|older format/.test(m)) return 'This type of file is not supported.'
  if (/empty|not enough extractable text|returned no text/.test(m)) return 'No readable text was found in the file.'
  if (/busy|too many|quota|exhausted/.test(m)) return 'The AI is busy. Try again in a minute.'
  if (/restarted/.test(m)) return 'The server restarted during the upload.'
  if (/took too long|longer than expected|timed out/.test(m)) return 'It took too long. Try again.'
  if (/connection|unreachable|network|failed to fetch|not be reached/.test(m)) {
    return 'The server could not be reached. Check your connection.'
  }
  if (/sign in|session|not allowed|forbidden/.test(m)) return 'You need to sign in again.'
  if (/\bai\b/.test(m)) return 'The AI could not read this file.'
  return 'Something went wrong reading this file.'
}
