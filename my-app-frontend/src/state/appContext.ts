import { createContext, useContext, type Dispatch, type SetStateAction } from 'react'
import type { FocusStats } from '../lib/focus'
import type { AttemptInput, WeakQuestion } from '../lib/evaluation'
import type { useTasks } from './useTasks'
import type { WeekTodo } from '../lib/home'
import type { ModuleProgress } from '../lib/progress'
import type { PlanWeek } from '../lib/plan'
import type {
  CalEvent,
  CalMode,
  Classroom,
  Deadline,
  Deck,
  Mastery,
  Material,
  ModTab,
  Notif,
  Outcome,
  User,
  View,
  WrongItem,
} from '../types'

export type AppModal = 'settings' | 'mascot' | 'addModule' | null
/** Set when another view wants Practice to open straight into one activity. */
export type EvalStart = 'mcq' | 'fc' | 'sa' | null

export type AppContextValue = ReturnType<typeof useTasks> & {
  /** Home has its first data (or an error to show); the boot loader waits for it. */
  homeReady: boolean
  setHomeReady: (ready: boolean) => void

  /* profile */
  user: User
  setUser: Dispatch<SetStateAction<User>>

  /* classrooms */
  classrooms: Classroom[]
  setClassrooms: Dispatch<SetStateAction<Classroom[]>>
  /** The open classroom, or null while the user has none. */
  classroom: Classroom | null
  curClassroomId: string
  setCurClassroomId: Dispatch<SetStateAction<string>>
  /** Merge a patch into one classroom without touching the others. */
  updateClassroom: (id: string, patch: Partial<Classroom> | ((c: Classroom) => Partial<Classroom>)) => void
  /**
   * Replace a classroom's outcome checklist in state and save it to the
   * backend (learning_outcomes).
   */
  persistOutcomes: (classroom: Classroom, outcomes: Outcome[]) => void
  /**
   * Set a classroom's deck in state and store it on the backend (questions),
   * filed under the upload it was built from. The stored deck covers all of
   * the classroom's uploads, and replaces the local one once saved.
   */
  /** Resolves once the backend has stored it (or failed to). */
  persistDeck: (classroom: Classroom, deck: Deck, contentId?: string) => Promise<void>

  /* content */
  materials: Material[]
  setMaterials: Dispatch<SetStateAction<Material[]>>
  deadlines: Deadline[]
  setDeadlines: Dispatch<SetStateAction<Deadline[]>>
  events: CalEvent[]
  setEvents: Dispatch<SetStateAction<CalEvent[]>>
  wrong: WrongItem[]
  setWrong: Dispatch<SetStateAction<WrongItem[]>>
  notifs: Notif[]
  setNotifs: Dispatch<SetStateAction<Notif[]>>
  mastery: Mastery[]
  setMastery: Dispatch<SetStateAction<Mastery[]>>
  /** Questions whose latest attempt scored below the weak line, newest first (backend). */
  weak: WeakQuestion[]
  setWeak: Dispatch<SetStateAction<WeakQuestion[]>>
  /**
   * Record one answer against its stored question and refresh mastery from the
   * reply. Fire and forget: a save failure never interrupts the activity.
   */
  recordAnswer: (input: AttemptInput) => void
  /** Re-read mastery from the backend, e.g. after a teach-back session. */
  refreshMastery: () => void
  /** What is left to do this week (null until loaded); the badge counts these. */
  weekTodos: WeekTodo[] | null
  /** Re-read this week's to-dos, e.g. after a quiz is finished. */
  refreshWeekTodos: () => void
  /** Week-by-week progress per module id, once that module's has been read. */
  progress: Record<string, ModuleProgress>
  /** Re-read one module's progress, e.g. after a quiz or a new semester start. */
  refreshProgress: (moduleId: string) => void
  /** Whether each module has its weekly topics, per module id, once read. */
  topics: Record<string, boolean>
  /** Re-read whether a module has its weekly topics, e.g. after an outline upload. */
  refreshTopics: (moduleId: string) => void
  /** Record a module's weeks just saved or read elsewhere, without a round trip. */
  markTopics: (moduleId: string, weeks: PlanWeek[]) => void
  /** Tell everything that shows calendar events they changed somewhere else. */
  touchEvents: () => void
  unread: number
  pushNotif: (n: Omit<Notif, 'id'>) => void
  /** Record a missed question and remind the student about it in Notifications. */
  logWrong: (q: string, mode: string) => void

  /* navigation */
  view: View
  navigate: (v: View) => void
  modTab: ModTab
  setModTab: Dispatch<SetStateAction<ModTab>>
  openClassroom: (id: string, tab?: ModTab) => void
  evalStart: EvalStart
  setEvalStart: Dispatch<SetStateAction<EvalStart>>
  /** Weeks the Practice tab should open with selected; it clears this once read. */
  evalWeeks: number[] | null
  setEvalWeeks: Dispatch<SetStateAction<number[] | null>>
  railExpanded: boolean
  toggleRail: () => void
  /** The Calendar's view, kept here so another page can open it in a given one. */
  calMode: CalMode
  setCalMode: Dispatch<SetStateAction<CalMode>>

  /* shared modals */
  modal: AppModal
  setModal: Dispatch<SetStateAction<AppModal>>

  /* focus timer */
  timerOn: boolean
  /** Stopped at the full length: not running and not part-way through. */
  timerIdle: boolean
  timerLabel: string
  toggleTimer: () => void
  resetTimer: () => void
  /** The block's length in minutes, 20 to 120 in steps of 5. */
  focusMinutes: number
  setFocusMinutes: (minutes: number) => void
  /** The module the next block is for; null for general study. */
  focusModuleId: string | null
  setFocusModuleId: (moduleId: string | null) => void
  /** Study time and the mascot's growth; null until the first answer. */
  focusStats: FocusStats | null
  refreshFocus: () => Promise<void>
}

export const AppContext = createContext<AppContextValue | null>(null)

export function useApp(): AppContextValue {
  const ctx = useContext(AppContext)
  if (!ctx) throw new Error('useApp must be used inside <AppProvider>')
  return ctx
}

/** The open classroom, for the module tabs, which ModuleView only renders when there is one. */
export function useClassroom(): Classroom {
  const { classroom } = useApp()
  if (!classroom) throw new Error('useClassroom needs an open classroom')
  return classroom
}
