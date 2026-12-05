// Home: a single student's dashboard, filled by /api/home plus this week's
// calendar events.
//
// Top to bottom: who and when; the student's to-dos (with today's planned
// blocks), what is coming up this week (the planner's blocks, then everything
// else) and the topics Mentora wants revisited; the mastery board per module
// and week. The study streak lives in the top bar. A block starts the quiz, a weak topic opens teach-back and a
// module on the mastery board opens that module.
import { useCallback, useEffect, useState } from 'react'
import GoogleSyncButton from '../components/GoogleSyncButton'
import GrowingMascot from '../components/GrowingMascot'
import { ChevronDownIcon, EditIcon } from '../components/icons'
import { eventKey, listEvents, type ApiEvent } from '../lib/calendarEvents'
import { deadlinesFrom, fetchDeadlines } from '../lib/deadlines'
import { masteryFrom } from '../lib/evaluation'
import { fetchGoogleStatus, type GoogleState } from '../lib/googleCalendar'
import { fetchHome, type HomeData } from '../lib/home'
import { describeSchedule, generateSchedule, type ScheduleOptions } from '../lib/schedule'
import PlanModal from '../modals/PlanModal'
import { useApp } from '../state/appContext'
import { useToast } from '../state/toastContext'
import type { ModTab } from '../types'
import './HomeView.css'

const DONE_KEY = 'homeDoneBlocks'
/** Rows per Coming up list before "See more" hands over to the Calendar. */
const SHOWN = 5

/** Local midnight today, and the midnight after this Sunday: the NTU week
 *  runs Monday to Sunday, as the Calendar's Week view does. */
function weekWindow(): { start: number; tomorrow: number; end: number } {
  const d = new Date()
  d.setHours(0, 0, 0, 0)
  const start = +d
  const tomorrow = new Date(d)
  tomorrow.setDate(d.getDate() + 1)
  const end = new Date(d)
  end.setDate(d.getDate() + (7 - ((d.getDay() + 6) % 7)))
  return { start, tomorrow: +tomorrow, end: +end }
}

/** "Today", "Tomorrow", or "Thu 23 Oct" for a moment this week. */
function dayLabel(at: number): string {
  const { start, tomorrow } = weekWindow()
  if (at < tomorrow && at >= start) return 'Today'
  if (at >= tomorrow && at < tomorrow + 86_400_000) return 'Tomorrow'
  return new Date(at).toLocaleDateString(undefined, { weekday: 'short', day: 'numeric', month: 'short' })
}

function greeting(): string {
  const h = new Date().getHours()
  return h < 12 ? 'Good morning' : h < 18 ? 'Good afternoon' : 'Good evening'
}

function clock(now: Date): string {
  return now.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' })
}

function timeOf(iso: string): string {
  return new Date(iso).toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' })
}

/** Which planned blocks the student ticked off, kept in this browser. */
function loadDone(): Set<string> {
  try {
    return new Set(JSON.parse(localStorage.getItem(DONE_KEY) || '[]') as string[])
  } catch {
    return new Set()
  }
}

export default function HomeView() {
  const {
    setHomeReady,
    user,
    classrooms,
    classroom,
    mastery,
    setMastery,
    navigate,
    openClassroom,
    setModal,
    deadlines,
    setDeadlines,
    setCalMode,
    focusStats,
  } = useApp()
  const toast = useToast()
  const { tasks, tasksBusy, tasksError, reloadTasks, addTask, setTaskCompleted, removeTask, importBrowserTasks, browserTaskCount } = useApp()
  const [newTask, setNewTask] = useState('')

  const [home, setHome] = useState<HomeData | null>(null)
  const [failed, setFailed] = useState('')
  // Seconds the dashboard has been waiting, so a cold server reads as "waking
  // up" rather than a page that does nothing.
  const [waited, setWaited] = useState(0)
  const [now, setNow] = useState(() => new Date())
  const [planning, setPlanning] = useState(false)
  const [planOpen, setPlanOpen] = useState(false)
  const [done, setDone] = useState<Set<string>>(loadDone)
  // Null until the backend says how the Google connection stands. A failed
  // check leaves it null: Home offers the sync only when it is known to be off.
  const [google, setGoogle] = useState<GoogleState | null>(null)

  const load = useCallback(async () => {
    const result = await fetchHome()
    if (!result.ok) {
      setFailed(result.error)
      return
    }
    setFailed('')
    setHome(result.data)
    setMastery(masteryFrom(result.data.mastery))
  }, [setMastery])

  useEffect(() => {
    void load()
  }, [load])

  // The rest of this week's calendar, for Coming up; /api/home only carries today.
  const [week, setWeek] = useState<ApiEvent[] | null>(null)
  const [weekFailed, setWeekFailed] = useState(false)
  const loadWeek = useCallback(async () => {
    const { start, end } = weekWindow()
    const result = await listEvents(start, end)
    setWeekFailed(!result.ok)
    if (result.ok) setWeek(result.data.events)
  }, [])

  useEffect(() => {
    void loadWeek()
  }, [loadWeek])

  // The boot loader stays up until the stats and this week's events are in.
  const settled = Boolean(home || failed) && (week !== null || weekFailed)
  useEffect(() => {
    if (settled) setHomeReady(true)
  }, [settled, setHomeReady])

  useEffect(() => {
    let cancelled = false
    void fetchGoogleStatus().then((result) => {
      if (!cancelled && result.ok) setGoogle(result.data)
    })
    return () => {
      cancelled = true
    }
  }, [])

  useEffect(() => {
    if (home || failed) return
    const h = window.setInterval(() => setWaited((s) => s + 1), 1000)
    return () => window.clearInterval(h)
  }, [home, failed])

  useEffect(() => {
    const h = window.setInterval(() => setNow(new Date()), 30_000)
    return () => window.clearInterval(h)
  }, [])

  const toggleDone = (id: string) => {
    setDone((set) => {
      const next = new Set(set)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      try {
        localStorage.setItem(DONE_KEY, JSON.stringify([...next]))
      } catch {
        /* private mode */
      }
      return next
    })
  }

  // With no module yet there is nothing to open, so send them to add one.
  const openCurrent = (tab: ModTab) => (classroom ? openClassroom(classroom.id, tab) : setModal('addModule'))
  const openModule = (moduleId: string | null | undefined, tab: ModTab) => {
    const room = classrooms.find((c) => c.moduleId === moduleId)
    if (room) openClassroom(room.id, tab)
    else openCurrent(tab)
  }

  const planRevision = async (options: ScheduleOptions) => {
    if (planning) return
    setPlanning(true)
    const result = await generateSchedule(options)
    setPlanning(false)
    if (!result.ok) return toast(result.error)
    setPlanOpen(false)
    toast(describeSchedule(result.data))
    void load()
    void loadWeek()
    void fetchDeadlines().then((r) => r.ok && setDeadlines(deadlinesFrom(r.data.deadlines)))
  }

  const codeOf = (moduleId: string | null | undefined) =>
    classrooms.find((c) => c.moduleId === moduleId)?.code ?? home?.modules.find((m) => m.module_id === moduleId)?.module_code ?? ''
  const colorOf = (moduleId: string | null | undefined) =>
    classrooms.find((c) => c.moduleId === moduleId)?.color ?? '#aadde6'

  const byModule = new Map<string, typeof mastery>()
  for (const m of mastery) {
    const key = m.moduleId ?? ''
    byModule.set(key, [...(byModule.get(key) ?? []), m])
  }

  // Today's planner blocks are things to do, so they sit in To-do with a tick
  // box; the rest of today is in Coming up.
  const isPlanned = (e: ApiEvent) => (e.description ?? '').includes('[protege-plan]')
  const todayBlocks = home?.today.filter(isPlanned) ?? []

  // Coming up this week, in two lists like the Calendar's day panel. The
  // planner's blocks from tomorrow on (today's are in To-do), then everything
  // else from today: calendar events, and dated assessments from a module's
  // plan that have no calendar event of their own. Each earliest first.
  const { start: weekStart, tomorrow, end: weekEnd } = weekWindow()
  const weekBlocks = (week ?? [])
    .filter((e) => isPlanned(e) && +new Date(e.starts_at) >= tomorrow)
    .sort((a, b) => +new Date(a.starts_at) - +new Date(b.starts_at))
  const weekItems = [
    ...(week ?? []).filter((e) => !isPlanned(e)).map((e) => ({ kind: 'event' as const, at: +new Date(e.starts_at), e })),
    ...deadlines
      .filter((d) => d.source === 'plan' && d.date >= weekStart && d.date < weekEnd)
      .map((d) => ({ kind: 'due' as const, at: d.date, d })),
  ].sort((a, b) => a.at - b.at)

  const openWeek = () => {
    setCalMode('week')
    navigate('calendar')
  }
  const seeMore = (total: number) =>
    total > SHOWN && (
      <button type="button" className="see-more" onClick={openWeek}>
        See {total - SHOWN} more in Week view →
      </button>
    )

  const blockLabel = (e: ApiEvent) => {
    const start = timeOf(e.starts_at)
    const mins = Math.round((+new Date(e.ends_at) - +new Date(e.starts_at)) / 60000)
    return e.all_day ? 'All day' : `${start} · ${mins}m`
  }

  return (
    <section>
      <div className="greet">
        <button
          type="button"
          className="face"
          title="Change your mascot"
          aria-label="Change your mascot"
          onClick={() => setModal('mascot')}
        >
          <GrowingMascot value={user.mascot} box={86} growth={focusStats?.mascot ?? null} />
          <span className="face-edit" aria-hidden>
            <EditIcon width={13} height={13} />
          </span>
        </button>
        <div className="greet-text">
          <h1>
            {greeting()}, {user.name}
          </h1>
          <p>
            {now.toLocaleDateString(undefined, { weekday: 'long', day: 'numeric', month: 'long' })} · {clock(now)}
            {user.course && ` · ${user.course}`}
          </p>
        </div>
      </div>

      {failed && (
        <div className="card empty">
          {failed}{' '}
          <button className="pill white sm" type="button" onClick={() => { setFailed(''); setWaited(0); void load() }}>
            Retry
          </button>
        </div>
      )}
      {!home && !failed && waited >= 4 && (
        <div className="card empty waking">
          {waited < 20
            ? 'Loading your dashboard…'
            : `Waking the server up — it sleeps when idle and takes up to a minute. ${waited}s so far…`}
        </div>
      )}

      {home && home.undated.length > 0 && (
        <div className="card alert-card home-alert">
          <div>
            <strong>📅 {home.undated.length} assessment{home.undated.length === 1 ? ' needs a date' : 's need dates'}</strong>
            <p className="mut t12">
              {home.undated.map((u) => `${u.module_code} ${u.name}${u.teaching_week ? ` (week ${u.teaching_week})` : ''}`).join(' · ')}.
              Add the dates on that module's Course outline tab and they go on your calendar.
            </p>
          </div>
          <button className="pill black" type="button" onClick={() => openModule(home.undated[0].module_id, 'plan')}>
            Add dates
          </button>
        </div>
      )}

      {/* ---- to-dos, what's coming, what to revisit ---- */}
      <div className="home-split">
        <div className="card home-todos">
          <div className="block-head flush">
            <h2>To-do</h2>
            {tasksError && (
              <button className="pill white sm" type="button" onClick={() => void reloadTasks()}>
                Retry
              </button>
            )}
          </div>
          <form
            onSubmit={(e) => {
              e.preventDefault()
              const v = newTask.trim()
              if (!v || tasksBusy) return
              void addTask(v).then((ok) => ok && setNewTask(''))
            }}
          >
            <input
              className="field"
              placeholder="Add a to-do and press Enter"
              aria-label="Add a to-do"
              value={newTask}
              onChange={(e) => setNewTask(e.target.value)}
              disabled={tasksBusy}
            />
          </form>
          {tasksError && <p className="mut t12">{tasksError}</p>}
          <ul className="todo-list">
            {todayBlocks.map((e) => {
              const ticked = done.has(e.event_id)
              return (
                <li className={`todo-block${ticked ? ' is-done' : ''}`} key={eventKey(e)}>
                  <label>
                    <input type="checkbox" checked={ticked} onChange={() => toggleDone(e.event_id)} />
                    <span className="todo-text">
                      <span>{e.title}</span>
                      <small>
                        Today · {blockLabel(e)} · Smart Planner
                        {e.module_id && ` · ${codeOf(e.module_id)}`}
                      </small>
                    </span>
                  </label>
                  {e.module_id && (
                    <button className="pill black sm" type="button" onClick={() => openModule(e.module_id, 'eval')}>
                      Start
                    </button>
                  )}
                </li>
              )
            })}
            {tasks.map((t) => (
              <li className={t.done ? 'is-done' : ''} key={t.id}>
                <label>
                  <input type="checkbox" checked={t.done} disabled={tasksBusy} onChange={(e) => void setTaskCompleted(t.id, e.target.checked)} />
                  <span>{t.t}</span>
                </label>
                <button type="button" title="Remove" aria-label={`Remove ${t.t}`} disabled={tasksBusy} onClick={() => void removeTask(t.id)}>
                  ×
                </button>
              </li>
            ))}
          </ul>
          {browserTaskCount > 0 && (
            <button className="pill white sm" type="button" disabled={tasksBusy} onClick={() => void importBrowserTasks()}>
              Bring over {browserTaskCount} saved task{browserTaskCount === 1 ? '' : 's'}
            </button>
          )}
        </div>

        <div className="card">
          <div className="block-head flush">
            <h2>Coming up this week</h2>
            <span className="link" onClick={() => navigate('calendar')}>
              Calendar →
            </span>
          </div>
          {/* Planning writes to Google Calendar, so it is offered only once
              Google is connected; until then the sync button stands in. */}
          {google && (
            <div className="btn-row plan-row">
              {google.connected ? (
                <button className="pill yellow" type="button" disabled={planning} onClick={() => setPlanOpen(true)}>
                  {planning ? 'Planning…' : '✨ Smart Planner'}
                </button>
              ) : (
                <GoogleSyncButton reauthorize={google.reauthorize} />
              )}
            </div>
          )}
          {weekFailed && !week && <p className="mut t12">Could not load this week’s calendar.</p>}
          {week && (
            <>
              <div className="coming-sec">
                <div className="side-sec-h">
                  <span className="title">
                    ✨ Smart Planner <span className="chip">{weekBlocks.length}</span>
                  </span>
                </div>
                <div className="tasks-col">
                  {weekBlocks.length === 0 && (
                    <div className="card dashed">
                      {google?.connected
                        ? 'No revision planned for the rest of the week. Press Smart Planner to fill it.'
                        : 'Connect Google Calendar and Mentora can plan your revision around your timetable.'}
                    </div>
                  )}
                  {weekBlocks.slice(0, SHOWN).map((e) => (
                    <div className="task clickable" key={eventKey(e)} onClick={() => openModule(e.module_id, 'eval')}>
                      <span className="ev-dot" style={{ background: colorOf(e.module_id) }} />
                      <div className="info">
                        <div className="t">{e.title}</div>
                        <div className="s">
                          {dayLabel(+new Date(e.starts_at))} · {blockLabel(e)}
                          {e.module_id && ` · ${codeOf(e.module_id)}`}
                        </div>
                      </div>
                    </div>
                  ))}
                </div>
                {seeMore(weekBlocks.length)}
              </div>

              <div className="coming-sec">
                <div className="side-sec-h">
                  <span className="title">
                    My Events <span className="chip">{weekItems.length}</span>
                  </span>
                </div>
                <div className="tasks-col">
                  {weekItems.length === 0 && <div className="card dashed">Nothing else on for the rest of the week.</div>}
                  {weekItems.slice(0, SHOWN).map((item) =>
                    item.kind === 'event' ? (
                      <div className="task" key={eventKey(item.e)}>
                        <span className="ev-dot" style={{ background: colorOf(item.e.module_id) }} />
                        <div className="info">
                          <div className="t">{item.e.title}</div>
                          <div className="s">
                            {dayLabel(item.at)} · {blockLabel(item.e)} · {item.e.type}
                            {item.e.module_id && ` · ${codeOf(item.e.module_id)}`}
                          </div>
                        </div>
                      </div>
                    ) : (
                      <div className="task" key={'plan:' + item.d.id}>
                        <span className="ev-dot" style={{ background: '#e5484d' }} />
                        <div className="info">
                          <div className="t">
                            {item.d.moduleCode && !item.d.name.startsWith(item.d.moduleCode)
                              ? `${item.d.moduleCode} ${item.d.name}`
                              : item.d.name}
                          </div>
                          <div className="s">
                            {dayLabel(item.at)} · {item.d.type}
                            {item.d.weightPercent != null && ` · ${item.d.weightPercent}%`}
                          </div>
                        </div>
                      </div>
                    ),
                  )}
                </div>
                {seeMore(weekItems.length)}
              </div>
            </>
          )}
        </div>

        <div className="card">
          <div className="block-head flush">
            <h2>Mentora wants to revisit</h2>
            <span className="chip">spaced repetition</span>
          </div>
          <div className="tasks-col">
            {home && home.resurface.length === 0 && (
              <div className="card dashed">
                Nothing slipping yet. Take a quiz and anything you miss shows up here for teach-back.
              </div>
            )}
            {home?.resurface.map((r) => (
              <div className="task clickable" key={`${r.module_id}-${r.teaching_week ?? 'x'}`} onClick={() => openModule(r.module_id, 'protege')}>
                <span className="ev-dot" style={{ background: colorOf(r.module_id) }} />
                <div className="info">
                  <div className="t">
                    {r.module_code}
                    {r.teaching_week ? ` · Week ${r.teaching_week}` : ''}
                    <span className="chip" style={{ background: r.state === 'Learning' ? '#f6d67b' : '#efede3' }}>
                      {r.percent}%
                    </span>
                  </div>
                  <div className="s">{r.missed ? `Missed: ${r.missed.length > 110 ? r.missed.slice(0, 110) + '…' : r.missed}` : r.module_name}</div>
                </div>
                <button className="pill white sm" type="button">
                  Teach it
                </button>
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* ---- mastery board ---- */}
      <div className="block-head">
        <h2>Mastery by module</h2>
        <span className="chip live">● live</span>
      </div>
      {mastery.length === 0 ? (
        <div className="card empty">
          No progress yet. Upload a material, take its quiz or teach the topic back; both count.
        </div>
      ) : (
        <div className="card mast-list">
          {[...byModule.entries()].map(([moduleId, rows]) => {
            const avg = Math.round(rows.reduce((sum, m) => sum + m.pct, 0) / rows.length)
            const done = rows.filter((m) => m.st === 'Mastered').length
            return (
              <details className="mast-mod" key={moduleId || 'none'}>
                <summary>
                  <span className="ev-dot" style={{ background: colorOf(moduleId) }} />
                  <span className="mast-code">{codeOf(moduleId) || rows[0]?.t}</span>
                  <span className="mast-sum mut">
                    {done}/{rows.length} mastered
                  </span>
                  <span className="bar mast-avg" aria-hidden>
                    <i style={{ width: avg + '%' }} />
                  </span>
                  <span className="mast-pct">{avg}%</span>
                  <ChevronDownIcon className="mast-chev" width={16} height={16} aria-hidden />
                </summary>
                <div className="mast-weeks">
                  {rows.map((m) => (
                    <div className="mast-week" key={m.t}>
                      <span className="mast-wk">{m.teachingWeek ? `Week ${m.teachingWeek}` : 'Whole module'}</span>
                      <span className="bar" aria-hidden>
                        <i style={{ width: m.pct + '%' }} />
                      </span>
                      <span className="mast-pct">{m.pct}%</span>
                      <span className="chip" style={{ background: m.st === 'Mastered' ? '#ccf24f' : m.st === 'Learning' ? '#f6d67b' : '#efede3' }}>
                        {m.st}
                      </span>
                      <span className="mast-how mut">
                        {[m.sources?.includes('evaluation') && 'quizzed', m.sources?.includes('protege') && 'taught'].filter(Boolean).join(' · ')}
                      </span>
                    </div>
                  ))}
                  <button className="pill white sm mast-open" type="button" onClick={() => openModule(moduleId, 'eval')}>
                    Open {codeOf(moduleId) || 'module'} →
                  </button>
                </div>
              </details>
            )
          })}
        </div>
      )}

      <PlanModal
        open={planOpen}
        busy={planning}
        onClose={() => setPlanOpen(false)}
        onPlan={(options) => void planRevision(options)}
      />
    </section>
  )
}
