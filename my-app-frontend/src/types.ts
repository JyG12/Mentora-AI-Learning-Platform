// Shared domain types for the study platform. These mirror the shapes the
// original prototype kept in its single global DATA object.

// `id` is questions.question_id once the deck has been stored by the backend.
// Answers are recorded against it, so a deck built in the browser (the offline
// fallback) simply records nothing until it is saved.
// `week` is the teaching week of the upload the question came from, so the
// Practice tab can quiz one week at a time.
export type MCQ = { id?: string; week?: number | null; q: string; o: string[]; a: number; ex: string }
export type Flashcard = { id?: string; week?: number | null; q: string; a: string }
export type ShortAnswer = { id?: string; week?: number | null; q: string; keys: string[]; model: string }

/** Everything Mentora synthesises from one document. */
export type Difficulty = 'easy' | 'medium' | 'hard'

export type Deck = {
  mcq: MCQ[]
  fc: Flashcard[]
  sa: ShortAnswer[]
  topics: string[]
  /** One entry per topic: its teaching week as tagged against the plan, or null. */
  topic_weeks?: Array<number | null>
  /** How hard the student asked for the questions; absent on older stored decks. */
  difficulty?: Difficulty
}

export type OutcomeStatus = 'pending' | 'confirmed' | 'dismissed'

export type Outcome = {
  t: string
  done: boolean
  /** learning_outcomes.outcome_id once the backend has stored it. */
  id?: string
  /** 'pending' means AI suggested it from the course outline and the student has not ruled on it. */
  status?: OutcomeStatus
  source?: 'ai' | 'user'
}

export type Classroom = {
  id: string
  name: string
  code: string
  color: string
  /** A name from components/moduleIcons.tsx; unset is the default screen. */
  icon?: string
  progress: number
  last: string
  topic: string
  deck: Deck | null
  /** First few thousand characters of the uploaded document, for re-synthesis and chat grounding. */
  extract: string
  outcomes: Outcome[]
  /**
   * Supabase modules.module_id when the classroom is a real one from
   * /api/classrooms (then it equals id). Without it, edits are not saved.
   */
  moduleId?: string
}

/** Mirrors the backend's content_type enum (migrations/20260902000000_initial_schema.sql). */
export type MaterialType = 'course_outline' | 'lecture_notes' | 'tutorial' | 'quiz' | 'midterm' | 'final'
export type MaterialStatus = 'proc' | 'ready' | 'error'

export type Material = {
  id: string
  /** Classroom the file was uploaded into; materials are scoped per classroom. */
  cid: string
  name: string
  short: string
  type: MaterialType
  status: MaterialStatus
  topics: number
  extract: string
  /** module_contents.content_id once the backend has stored the upload. */
  contentId?: string
  /** Why the upload failed, in a few plain words, when status is 'error'. */
  error?: string
  /** Page count reported by the backend's extractor, when it did the reading. */
  pages?: number
  /** Where the text came from: the backend's docling service or pdf.js in the browser. */
  source?: 'backend' | 'browser'
  /** AI's 2-4 sentence summary of the upload, once the backend has read it. */
  summary?: string
  /** Tutorials and past papers only: the kinds of question they ask, e.g. "numerical calculation". */
  questionTypes?: string[]
  questionTrends?: string
  /** Teaching week the backend placed the upload in. */
  week?: number | null
}

export type Task = { id: string; t: string; meta: string; done: boolean }

export type DeadlineType = 'Exam' | 'Assignment' | 'Revision'
/** The calendar types that count as a test or a deadline. */
export type DeadlineEventType = 'Quiz' | 'Exam' | 'Deadline'
export type Deadline = {
  id: string
  name: string
  /** The coarse label; `eventType` is the one to show when it is there. */
  type: DeadlineType
  /** The type as saved. Absent on a deadline added locally. */
  eventType?: DeadlineEventType
  date: number
  /** When it starts and ends. Null on 'plan' rows, which only have a day. */
  startsAt?: number | null
  endsAt?: number | null
  allDay?: boolean
  moduleCode?: string | null
  weightPercent?: number | null
  /** The date was worked out from the teaching week, not stated by the outline. */
  inferred?: boolean
  /** 'plan' rows come from a module's assessment schedule; the rest are calendar events. */
  source?: 'plan' | 'app' | 'google'
}

export type EventType = 'Lecture' | 'Tutorial' | 'Lab' | 'Quiz' | 'Exam' | 'Deadline' | 'Revision'

export type RepeatFreq = 'daily' | 'weekly' | 'monthly' | 'yearly'
/** How an event repeats (the backend's recurrence.py). Its first occurrence is
 *  the stored start; `exceptions` are the local days it is skipped on. */
export type Recurrence = {
  freq: RepeatFreq
  interval: number
  /** Last day it may fall on, YYYY-MM-DD; null repeats for good. */
  until: string | null
  tz: string
  exceptions: string[]
}
/** Google Calendar's event colours, Lavender ("1") to Tomato ("11"). */
export type GoogleColorId = '1' | '2' | '3' | '4' | '5' | '6' | '7' | '8' | '9' | '10' | '11'
/** An event's colour: one of Google's, or one of our own, Radicchio ("12") to
 *  Cocoa ("24"), which Google shows as the nearest of its eleven. */
export type ColorId =
  | GoogleColorId
  | '12' | '13' | '14' | '15' | '16' | '17' | '18' | '19' | '20' | '21' | '22' | '23' | '24'
/** Who owns an event: the app, or the student's Google Calendar. */
export type EventSource = 'app' | 'google'

export type CalEvent = {
  /** Unique on screen: a repeating event's occurrences each get their own,
   *  "<eventId>@<occurrence>". Use `eventId` to talk to the backend. */
  id: string
  /** The stored event's id; the same for every occurrence of a repeat. */
  eventId?: string
  /** Which occurrence of a repeating event this is (its start, ISO), else null. */
  occurrence?: string | null
  recurrence?: Recurrence | null
  /** "timetable" for a class added by Import timetable. */
  origin?: string | null
  name: string
  date: number
  time: string
  type: EventType
  /** The event's own colour, separate from its type and synced with Google.
   *  Null or absent: drawn in its type's colour. */
  color?: ColorId | null
  /** When the event ends. Absent on events that have not been stored yet;
   *  editing one keeps its length rather than snapping it back to an hour. */
  ends?: number
  /** Where the event came from. Imported Google events cannot be changed here. */
  source?: EventSource
  location?: string
  notes?: string
  /** Runs the whole day: it has no clock time to draw, so the grid gives it
   *  its own row above the hours. */
  allDay?: boolean
  /** The module the event belongs to, when it has one; drawn in that module's colour. */
  moduleId?: string | null
  /** Set when the event is an assessment in Course outline. */
  assessmentId?: string | null
}

export type WrongItem = {
  q: string
  mode: string
  topic: string
  cid: string
  when: string
}

export type IconName = 'clock' | 'file' | 'list' | 'chart' | 'pin' | 'edit' | 'trash'

export type Notif = {
  id: string
  t: string
  s: string
  unread: boolean
  ic: IconName
  bg: string
  /** Set when the notification was auto-logged from a wrong answer. */
  wrong?: boolean
  cid?: string
  q?: string
}

export type MasteryState = 'Mastered' | 'Learning' | 'New'
export type Mastery = {
  t: string
  pct: number
  st: MasteryState
  /** Which modes produced this score: quizzes, teach-back, or both. */
  sources?: Array<'evaluation' | 'protege'>
  moduleId?: string
  teachingWeek?: number | null
}

export type User = {
  name: string
  email: string
  year: string
  course: string
  streak: number
  /** daily_goal_minutes from the profile; the planner's block length. */
  goalMinutes?: number
  /** The greeting's mascot as "<mascot>:<colour>" (components/Mascot.tsx). */
  mascot?: string
  /** Profile photo URL (avatar_url), shown in the top bar's avatar. */
  avatarUrl?: string
}

export type View =
  | 'home'
  | 'classrooms'
  | 'module'
  | 'calendar'
  | 'deadlines'
  | 'focus'
  | 'friends'
  | 'rooms'
  | 'shop'

export type ModTab = 'materials' | 'plan' | 'eval' | 'protege' | 'history'
export type CalMode = 'month' | 'week' | 'day' | 'agenda'
