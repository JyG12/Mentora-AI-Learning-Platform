// Protege Mode: the student teaches, the AI learns.
//
// One ongoing chat per module. The app picks what the AI student asks about
// (this week's topic first, then the weeks the student's quizzes say they are
// weak on) and the AI student opens each topic with a question. The student
// answers by explaining it; the backend (routes/protege.py) marks each answer
// against the module's materials and, once a topic has been taught well,
// closes it and opens the next in the same reply.
//
// Each topic is one "segment" (a protege_sessions row). A completed one counts
// towards that week's mastery like a quiz; a skipped one scores nothing.
// Segments are grouped into chats, listed like any AI chat app. Which topic is
// asked next is shared by every chat: they are rooms of one history.
import { apiCall, type ApiResult } from './auth'

export type ProtegeTurnMessage = {
  role: 'user' | 'assistant'
  content: string
  /** On the AI student's question that opens a topic: why the app chose it. */
  opening?: { why: string | null; chat_id?: string }
  /** On a question from an older session that brought an earlier topic back. */
  resurface?: { topic: string; teaching_week: number | null }
  /** Which classmate said it (a1-a4); missing on older messages, which are a1. */
  agent?: string
  /** The classmate's name when they said it; missing means their current name. */
  name?: string
  /** A classmate joining (their introduction) or leaving (their goodbye). */
  event?: 'join' | 'leave'
}

/** One topic of the chat. */
export type ProtegeSession = {
  session_id: string
  module_id: string
  topic: string
  teaching_week: number | null
  transcript: ProtegeTurnMessage[]
  understanding: number | null
  gaps: string[]
  inaccuracies: string[]
  feedback: string | null
  /** active: being asked now. complete: taught and scored. abandoned: skipped. */
  status: 'active' | 'complete' | 'abandoned'
  /** "This week's topic", "Your Week 3 quiz: 45%"; null on sessions from before the chat. */
  why?: string | null
  /** The chat this topic belongs to. */
  chat_id: string
  created_at?: string
}

/** One chat in the list. */
export type ChatSummary = {
  chat_id: string
  /** "Week 8 · CVD and 2 more" */
  title: string
  topics: number
  started_at: string | null
  updated_at: string | null
  /** A question is waiting in it. */
  active: boolean
}

/** The classmates' recap when a chat ends: the key learning points of each topic. */
export type ChatRecap = {
  intro: string
  topics: Array<{
    topic: string
    teaching_week: number | null
    /** The topic's score, 0..1; null when it was never answered. */
    understanding: number | null
    status: 'active' | 'complete' | 'abandoned'
    points: string[]
  }>
  /** What to go over again, each naming its week. */
  revisit: string[]
}

/** The invigilator's read on the explanation so far. */
export type Assessment = {
  understanding: number
  accurate: boolean
  inaccuracies: string[]
  gaps: string[]
  complete: boolean
  feedback: string | null
}

/** The student's chats, newest first. */
export async function fetchChats(moduleId: string): Promise<ApiResult<{ chats: ChatSummary[] }>> {
  const result = await apiCall<{ chats: ChatSummary[] }>(`/api/protege/chats?module_id=${encodeURIComponent(moduleId)}`)
  if (result.ok && !Array.isArray(result.data.chats)) {
    return { ...result, ok: false, error: 'Unexpected response from the server.' }
  }
  return result
}

export type OpenChat = {
  chat_id: string | null
  segments: ProtegeSession[]
  /** The recap, once the chat has ended (made the first time it is opened). */
  summary: ChatRecap | null
  /** No question is waiting in it: it is read-only. */
  ended: boolean
  /** The classmates taking part now (backends with chat settings only). */
  agents?: Array<{ id: string; name: string; personality: string }>
}

/** One chat's topics, oldest first. Without a chat id: the chat with a
 *  question waiting, else the latest. */
export async function fetchChat(
  moduleId: string,
  chatId?: string
): Promise<ApiResult<OpenChat>> {
  const query = `module_id=${encodeURIComponent(moduleId)}` + (chatId ? `&chat_id=${encodeURIComponent(chatId)}` : '')
  const result = await apiCall<OpenChat>(`/api/protege/chat?${query}`, { timeoutMs: 60000 })
  if (result.ok && !Array.isArray(result.data.segments)) {
    return { ...result, ok: false, error: 'Unexpected response from the server.' }
  }
  return result
}

/** Close the topic being taught and have the AI student open the next one,
 *  in the live chat, or in a new one (`newChat`, and always when nothing is
 *  waiting). `skip` ("ask me something else") closes it without a score. */
export function nextTopic(
  moduleId: string,
  options: { skip?: boolean; newChat?: boolean } = {}
): Promise<ApiResult<{ session: ProtegeSession }>> {
  return apiCall<{ session: ProtegeSession }>('/api/protege/chat/next', {
    method: 'POST',
    body: JSON.stringify({ module_id: moduleId, skip: !!options.skip, new: !!options.newChat }),
    timeoutMs: 90000,
  })
}

/** End the live chat: the classmates recap its key learning points. */
export function endChat(moduleId: string): Promise<ApiResult<{ chat_id: string; summary: ChatRecap }>> {
  return apiCall<{ chat_id: string; summary: ChatRecap }>('/api/protege/chat/end', {
    method: 'POST',
    body: JSON.stringify({ module_id: moduleId }),
    timeoutMs: 90000,
  })
}

/** Take a chat out of the list and wipe its text. Its scores still count. */
export function deleteChat(moduleId: string, chatId: string): Promise<ApiResult<{ deleted: number }>> {
  return apiCall<{ deleted: number }>(
    `/api/protege/chats/${encodeURIComponent(chatId)}?module_id=${encodeURIComponent(moduleId)}`,
    { method: 'DELETE' }
  )
}

export type TurnResult = {
  /** The lead classmate's follow-up; null when this answer finished the topic. */
  reply: string | null
  /** Every classmate's reply, lead first (backends with chat settings only).
   *  They are also in session.transcript, one entry each. */
  replies?: Array<{ agent: string; name: string; content: string }>
  assessment: Assessment
  session: ProtegeSession
  /** The topic is done (taught well, or talked about long enough). */
  finished?: boolean
  /** The topic opened after a finished one, with its first question. */
  next?: ProtegeSession | null
  next_error?: string
}

/**
 * One answer. Two or three Gemini calls happen server-side (marking, then the
 * follow-up or the next topic's question), so the UI shows the AI student
 * thinking meanwhile.
 */
export function takeTurn(sessionId: string, explanation: string): Promise<ApiResult<TurnResult>> {
  return apiCall<TurnResult>('/api/protege/turn', {
    method: 'POST',
    body: JSON.stringify({ session_id: sessionId, explanation }),
    timeoutMs: 120000,
  })
}
