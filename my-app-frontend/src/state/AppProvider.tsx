import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { normaliseDeck } from '../lib/ai'
import { outcomesFrom, saveDeck, saveOutcomes, touchClassroom } from '../lib/classrooms'
import { fetchMastery, masteryFrom, recordAttempt, type WeakQuestion } from '../lib/evaluation'
import { uid } from '../lib/format'
import { useTasks } from './useTasks'
import { fetchWeekTodos, type WeekTodo } from '../lib/home'
import { fetchProgress, type ModuleProgress } from '../lib/progress'
import { fetchPlan, hasWeeklyTopics, type PlanWeek } from '../lib/plan'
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
import { useToast } from './toastContext'
import { useFocusTimer } from './useFocusTimer'
import {
  AppContext,
  type AppContextValue,
  type AppModal,
  type EvalStart,
} from './appContext'

export default function AppProvider({
  accountId,
  initialUser,
  children,
}: {
  /** The Auth0 user id: keys per-account browser storage. */
  accountId: string
  initialUser: User
  children: ReactNode
}) {
  const toast = useToast()

  const [user, setUser] = useState<User>(initialUser)
  const [homeReady, setHomeReady] = useState(false)
  // Filled from /api/classrooms by useDashboardSync. A new account has none.
  const [classrooms, setClassrooms] = useState<Classroom[]>([])
  const [curClassroomId, setCurClassroomId] = useState<string>('')
  const [materials, setMaterials] = useState<Material[]>([])
  // Personal to-dos, kept on the backend (routes/tasks.py) per account.
  const taskState = useTasks(accountId)
  const [deadlines, setDeadlines] = useState<Deadline[]>([])
  // Calendar events come from the backend, per visible range; CalendarView
  // fills this on mount. No demo rows: they have no id the server would know.
  const [events, setEvents] = useState<CalEvent[]>([])
  const [wrong, setWrong] = useState<WrongItem[]>([])
  const [notifs, setNotifs] = useState<Notif[]>([])
  const [mastery, setMastery] = useState<Mastery[]>([])
  const [weak, setWeak] = useState<WeakQuestion[]>([])
  const [weekTodos, setWeekTodos] = useState<WeekTodo[] | null>(null)
  const [progress, setProgress] = useState<Record<string, ModuleProgress>>({})
  const [topics, setTopics] = useState<Record<string, boolean>>({})

  const [view, setView] = useState<View>('home')
  const [modTab, setModTab] = useState<ModTab>('materials')
  const [railExpanded, setRailExpanded] = useState(true)
  const [calMode, setCalMode] = useState<CalMode>('month')
  const [modal, setModal] = useState<AppModal>(null)
  const [evalStart, setEvalStart] = useState<EvalStart>(null)
  const [evalWeeks, setEvalWeeks] = useState<number[] | null>(null)

  // The focus timer and the mascot's growth, kept by the backend.
  const focusTimer = useFocusTimer(accountId, toast)

  const classroom = useMemo(
    () => classrooms.find((c) => c.id === curClassroomId) ?? classrooms[0] ?? null,
    [classrooms, curClassroomId]
  )

  const updateClassroom = useCallback<AppContextValue['updateClassroom']>((id, patch) => {
    setClassrooms((list) =>
      list.map((c) => (c.id === id ? { ...c, ...(typeof patch === 'function' ? patch(c) : patch) } : c))
    )
  }, [])

  // Outcome saves are queued per classroom so quick successive edits (a tick,
  // then a delete) reach the backend in order, and only the newest list is
  // sent when several pile up.
  const pendingOutcomes = useRef(new Map<string, Outcome[]>())
  const outcomeQueue = useRef(new Map<string, Promise<void>>())

  const persistOutcomes = useCallback<AppContextValue['persistOutcomes']>(
    (room, outcomes) => {
      updateClassroom(room.id, { outcomes })
      const moduleId = room.moduleId
      if (!moduleId) return
      pendingOutcomes.current.set(room.id, outcomes)
      const run = async () => {
        const latest = pendingOutcomes.current.get(room.id)
        if (!latest) return
        pendingOutcomes.current.delete(room.id)
        const result = await saveOutcomes(moduleId, latest)
        if (!result.ok) {
          toast('Could not save your outcomes: ' + result.error)
          return
        }
        // The stored rows carry ids; skip when a newer list is already waiting,
        // its own save will bring them.
        if (!pendingOutcomes.current.has(room.id)) {
          updateClassroom(room.id, { outcomes: outcomesFrom(result.data.outcomes) })
        }
      }
      const previous = outcomeQueue.current.get(room.id) ?? Promise.resolve()
      outcomeQueue.current.set(room.id, previous.then(run, run))
    },
    [toast, updateClassroom]
  )

  const persistDeck = useCallback<AppContextValue['persistDeck']>(
    (room, deck: Deck, contentId) => {
      updateClassroom(room.id, { deck, topic: deck.topics[0] || room.topic })
      const moduleId = room.moduleId
      if (!moduleId) return Promise.resolve()
      return saveDeck(moduleId, deck, contentId).then((result) => {
        if (!result.ok) {
          toast('Could not save the deck: ' + result.error)
          return
        }
        const stored = normaliseDeck(result.data.deck)
        if (stored) updateClassroom(room.id, { deck: stored })
      })
    },
    [toast, updateClassroom]
  )

  /**
   * Send one answer to the backend and take the refreshed mastery from the
   * reply. Questions with no stored id came from the offline fallback deck and
   * cannot be recorded, so they are skipped silently rather than erroring.
   */
  const recordAnswer = useCallback<AppContextValue['recordAnswer']>(
    (input) => {
      if (!input.questionId) return
      void recordAttempt(input).then((result) => {
        if (result.ok) {
          setMastery(masteryFrom(result.data.mastery))
          if (Array.isArray(result.data.weak)) setWeak(result.data.weak)
        }
        // A failed save must not interrupt the quiz; the next answer retries.
        else if (result.status !== 401) console.warn('Could not record answer:', result.error)
      })
    },
    []
  )

  /** Re-read mastery after something other than an answer changed it. */
  const refreshMastery = useCallback(() => {
    void fetchMastery().then((result) => {
      if (!result.ok) return
      setMastery(masteryFrom(result.data.mastery))
      setWeak(result.data.weak ?? [])
    })
  }, [])

  /* This week's to-dos drive Notifications and its badge. Re-read every 15
     minutes, so a deadline whose day has passed drops off on its own. */
  const refreshWeekTodos = useCallback(() => {
    void fetchWeekTodos().then((result) => {
      if (result.ok) setWeekTodos(result.data.items)
    })
  }, [])
  useEffect(() => {
    refreshWeekTodos()
    const h = window.setInterval(refreshWeekTodos, 15 * 60 * 1000)
    return () => window.clearInterval(h)
  }, [refreshWeekTodos])

  const refreshProgress = useCallback((moduleId: string) => {
    void fetchProgress(moduleId).then((result) => {
      if (result.ok) setProgress((all) => ({ ...all, [moduleId]: result.data }))
    })
  }, [])

  const markTopics = useCallback((moduleId: string, weeks: PlanWeek[]) => {
    setTopics((all) => ({ ...all, [moduleId]: hasWeeklyTopics(weeks) }))
  }, [])

  const refreshTopics = useCallback((moduleId: string) => {
    void fetchPlan(moduleId).then((result) => {
      // A failed lookup locks nothing; the backend checks again on upload.
      setTopics((all) => ({ ...all, [moduleId]: !result.ok || hasWeeklyTopics(result.data.weeks) }))
    })
  }, [])

  /* A new list with the same events: anything keyed on `events` (the top
     bar's next event, the calendar's own range) reads the backend again. */
  const touchEvents = useCallback(() => setEvents((list) => [...list]), [])

  const pushNotif = useCallback((n: Omit<Notif, 'id'>) => {
    setNotifs((list) => [{ ...n, id: uid() }, ...list])
  }, [])

  const navigate = useCallback((v: View) => {
    setView(v)
    window.scrollTo(0, 0)
  }, [])

  // The current list, for callbacks that must not re-create on every change.
  const classroomsRef = useRef(classrooms)
  useEffect(() => {
    classroomsRef.current = classrooms
  }, [classrooms])

  const openClassroom = useCallback(
    (id: string, tab: ModTab = 'materials') => {
      setCurClassroomId(id)
      setModTab(tab)
      navigate('module')
      // Remember the visit so the classrooms page can order by last accessed.
      const room = classroomsRef.current.find((c) => c.id === id)
      if (room?.moduleId) {
        updateClassroom(id, { last: 'just now' })
        void touchClassroom(room.moduleId)
      }
    },
    [navigate, updateClassroom]
  )

  const toggleRail = useCallback(() => setRailExpanded((v) => !v), [])

  const logWrong = useCallback(
    (q: string, mode: string) => {
      if (!classroom) return
      let alreadyLogged = false
      setWrong((list) => {
        if (list.some((w) => w.q === q)) {
          alreadyLogged = true
          return list
        }
        return [
          { q, mode, topic: classroom.name, cid: classroom.id, when: 'just now' },
          ...list,
        ]
      })
      if (alreadyLogged) return
      pushNotif({
        t: 'Needs improvement: ' + q,
        s: 'just now · auto-logged by Mentora · ' + classroom.code,
        unread: true,
        ic: 'pin',
        bg: '#fdecec',
        wrong: true,
        cid: classroom.id,
        q,
      })
      toast('Logged to Notifications 📌 Mentora will remind you')
    },
    [classroom, pushNotif, toast]
  )


  const unread = weekTodos?.length ?? 0

  const value: AppContextValue = {
    homeReady,
    setHomeReady,
    user,
    setUser,
    classrooms,
    setClassrooms,
    classroom,
    curClassroomId,
    setCurClassroomId,
    updateClassroom,
    persistOutcomes,
    persistDeck,
    materials,
    setMaterials,
    ...taskState,
    deadlines,
    setDeadlines,
    events,
    setEvents,
    wrong,
    setWrong,
    notifs,
    setNotifs,
    mastery,
    setMastery,
    weak,
    setWeak,
    recordAnswer,
    refreshMastery,
    weekTodos,
    refreshWeekTodos,
    progress,
    refreshProgress,
    topics,
    refreshTopics,
    markTopics,
    touchEvents,
    unread,
    pushNotif,
    logWrong,
    view,
    navigate,
    modTab,
    setModTab,
    openClassroom,
    evalStart,
    setEvalStart,
    evalWeeks,
    setEvalWeeks,
    railExpanded,
    toggleRail,
    calMode,
    setCalMode,
    modal,
    setModal,
    ...focusTimer,
  }

  return <AppContext.Provider value={value}>{children}</AppContext.Provider>
}
