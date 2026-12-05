// Mentora's AI lives on the backend, which holds the server's Gemini key.
// The browser only ever sends text and receives results; no user API keys.
import { apiCall } from './auth'
import type { Deck, Difficulty, MCQ } from '../types'

export type ChatMessage = { role: 'user' | 'assistant'; content: string }

export const OFFLINE_CHAT_FALLBACK =
  "I couldn't reach my AI just now, so I can't answer from your materials. Please try again in a moment."

type LooseRecord = Record<string, unknown>
const arr = (v: unknown): unknown[] => (Array.isArray(v) ? v : [])
/** The stored question id, when this deck came back from the backend. */
const id = (o: LooseRecord): string | undefined =>
  typeof o.id === 'string' && o.id ? o.id : undefined
const week = (o: LooseRecord): number | null | undefined =>
  typeof o.week === 'number' ? o.week : o.week === null ? null : undefined

/** Normalise whatever came back into a deck we can safely render. */
export function normaliseDeck(obj: unknown): Deck | null {
  if (!obj || typeof obj !== 'object') return null
  const o = obj as LooseRecord
  const mcq: MCQ[] = []
  const fc: Deck['fc'] = []
  const sa: Deck['sa'] = []

  arr(o.mcq).forEach((raw) => {
    const q = raw as LooseRecord
    if (!q || !q.q) return
    const opts = (Array.isArray(q.o) ? q.o : Array.isArray(q.options) ? q.options : null) as
      | unknown[]
      | null
    if (!opts || opts.length < 2) return
    const options = opts.map(String)
    let a: number
    if (typeof q.a === 'string') {
      const idx = options.indexOf(q.a)
      a = idx >= 0 ? idx : 0
    } else {
      a = Number(q.a)
    }
    if (!(a >= 0 && a < options.length)) a = 0
    mcq.push({ id: id(q), week: week(q), q: String(q.q), o: options, a, ex: String(q.ex || q.explain || '') })
  })

  arr(o.fc).forEach((raw) => {
    const c = raw as LooseRecord
    if (c && c.q && c.a) fc.push({ id: id(c), week: week(c), q: String(c.q), a: String(c.a) })
  })

  arr(o.sa).forEach((raw) => {
    const s = raw as LooseRecord
    if (!s || !s.q) return
    const keys =
      Array.isArray(s.keys) && s.keys.length
        ? s.keys.map((k) => String(k).toLowerCase())
        : String(s.model || s.q)
            .toLowerCase()
            .split(/\s+/)
            .filter((w) => w.length > 5)
            .slice(0, 6)
    sa.push({ id: id(s), week: week(s), q: String(s.q), keys, model: String(s.model || '') })
  })

  const topics = arr(o.topics).map(String).slice(0, 8)
  const topic_weeks = arr(o.topic_weeks)
    .slice(0, topics.length)
    .map((w) => (typeof w === 'number' && w >= 1 && w <= 13 ? w : null))
  if (!mcq.length && !fc.length) return null
  const difficulty = isDifficulty(o.difficulty) ? o.difficulty : undefined
  return { mcq, fc, sa, topics, topic_weeks, difficulty }
}

export const DIFFICULTIES: Array<{ id: Difficulty; label: string; hint: string }> = [
  { id: 'easy', label: 'Easy', hint: 'Recall the definitions and main facts' },
  { id: 'medium', label: 'Medium', hint: 'Apply and compare the concepts' },
  { id: 'hard', label: 'Hard', hint: 'Exam-style: multi-step working and subtle distractors' },
]

export function isDifficulty(v: unknown): v is Difficulty {
  return v === 'easy' || v === 'medium' || v === 'hard'
}

export type SynthesisOptions = {
  difficulty?: Difficulty
  /** With a module, the questions follow the style of its tutorials and past papers. */
  moduleId?: string
  /** The upload's teaching week: that week's tutorial is used as the template first. */
  week?: number | null
  /** Last week covered, for an upload that spans several. */
  weekTo?: number | null
  /** A stored upload of the module: the deck is written from all of its text,
      not just what is passed here. */
  contentId?: string
}

/** Which uploads shaped the deck's question style, as the backend reports it. */
export type SynthesisStyle = {
  question_types: string[]
  question_trends: string[]
  sources: number
  /** The tutorials or papers whose questions were used as templates. */
  examples?: Array<{ title: string | null; week: number | null }>
}

/** Ask the backend to turn document text into a deck. Throws with a readable message on failure. */
export async function synthesiseDeck(
  text: string,
  options: SynthesisOptions = {}
): Promise<Deck & { style?: SynthesisStyle }> {
  // A long document is written in several sections; outlast the default 60s.
  const result = await apiCall<{ style?: SynthesisStyle }>('/api/synthesise', {
    method: 'POST',
    body: JSON.stringify({
      text,
      difficulty: options.difficulty ?? 'medium',
      module_id: options.moduleId,
      content_id: options.contentId,
      week: options.week ?? null,
      week_to: options.weekTo ?? null,
    }),
    timeoutMs: 300000,
  })
  if (!result.ok) throw new Error(result.error)
  const deck = normaliseDeck(result.data)
  if (!deck) throw new Error('the AI returned an unusable deck')
  return { ...deck, style: result.data.style }
}

/**
 * One turn of Protege chat, grounded in the classroom's materials. With a
 * module id the backend also searches that module's indexed uploads for the
 * passages closest to the question and answers from those.
 */
export async function askProtege(
  messages: ChatMessage[],
  context: string,
  moduleId?: string
): Promise<string> {
  const result = await apiCall<{ reply?: string }>('/api/chat', {
    method: 'POST',
    body: JSON.stringify({ messages, context, module_id: moduleId }),
  })
  if (!result.ok) throw new Error(result.error)
  const reply = (result.data.reply || '').trim()
  if (!reply) throw new Error('the AI returned an empty reply')
  return reply
}
