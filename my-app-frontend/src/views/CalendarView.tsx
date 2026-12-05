import { Fragment, useEffect, useMemo, useRef, useState, type CSSProperties } from 'react'
import { useAcademicCalendar, weekTag, weekTitle, type AcademicWeek } from '../lib/academicCalendar'
import DeadlineRow from '../components/DeadlineRow'
import GoogleSyncButton from '../components/GoogleSyncButton'
import { GoogleIcon, RefreshIcon } from '../components/icons'
import { mascotHex, parseMascot } from '../components/Mascot'
import TimeGrid from '../components/TimeGrid'
import {
  createEvent,
  deleteEvent as deleteOnServer,
  listEvents,
  rescheduleEvent,
  toCalEvent,
  updateEvent,
  type GooglePush,
} from '../lib/calendarEvents'
import { classroomFrom, fetchClassrooms } from '../lib/classrooms'
import { eventColor } from '../lib/eventColors'
import { DAY, daysTo, fmtD, midnightOf, today } from '../lib/format'
import { disconnectGoogle, type GoogleState } from '../lib/googleCalendar'
import { describeSchedule, generateSchedule } from '../lib/schedule'
import EventDetailModal from '../modals/EventDetailModal'
import EventModal, { type EventDraft } from '../modals/EventModal'
import TimetableModal from '../modals/TimetableModal'
import type { TimetableImported } from '../lib/timetable'
import { useApp } from '../state/appContext'
import { useToast } from '../state/toastContext'
import type { CalEvent, CalMode } from '../types'
import './CalendarView.css'

/** Height of one hour row, kept in step with lib/calendarLayout GEO. */
const SLOT_HEIGHT = 56
/** How far the agenda looks ahead. */
const AGENDA_DAYS = 14
/** Where a full day opens: early enough for a 08:00 lab, not 00:00. */
const OPENS_AT = 8
const DOW = ['M', 'T', 'W', 'T', 'F', 'S', 'S']
const MODES: CalMode[] = ['month', 'week', 'day', 'agenda']
/** The agenda is where the planner's fortnight reads best, so it carries its name. */
const MODE_LABELS: Record<CalMode, string> = { month: 'Month', week: 'Week', day: 'Day', agenda: 'Smart Planner' }
/** On the month grid these are written out; every other event is a dot, a
 *  thing to do. A quiz or a final is a date to know, not a task. */
const WORDED: ReadonlySet<CalEvent['type']> = new Set(['Quiz', 'Exam', 'Deadline'])
/** Bars that fit in a month cell; the rest become "+N more". */
const CELL_WORDS = 3
/** The planner's tag and closing line in a revision block's notes (schedule.py). */
const PLAN_TAG = '[protege-plan]'

/** A revision block as the day panel lists it: the topic, and why it is due. */
function revisionItem(ev: CalEvent): { topic: string; why: string } {
  const topic = ev.name.replace(/^Revise\s+/i, '')
  const why = (ev.notes ?? '')
    .replace(PLAN_TAG, '')
    .replace(/\s*Take the quiz, then teach it back in Protege\.?\s*$/i, '')
    .trim()
  return { topic, why }
}




/** A midnight plus "HH:MM" as one moment, for comparing the two ends. */
function moment(date: number, time: string): number {
  const [h, m] = time.split(':').map(Number)
  return date + ((h || 0) * 60 + (m || 0)) * 60_000
}

/** The line to toast after a write. Google being behind is worth saying, but
 *  it is never a failed save: the event is stored either way.
 *
 *  A student with no Google connection just gets the ordinary confirmation --
 *  telling them Google will catch up would be nonsense. `reason` is missing on
 *  older backends, which fall through to the general line. */
function pushed(google: GooglePush | undefined, done: string): string {
  if (google?.synced !== false) return done
  switch (google.reason) {
    case 'not_connected':
      return done
    case 'unavailable':
      return 'Saved — Google was unreachable, it will sync later'
    case 'never_synced':
      return 'Saved — it will reach Google on the next sync'
    default:
      return 'Saved — Google will catch up later'
  }
}

/** Monday-first start of the week containing t. */
function weekStart(t: number): number {
  return t - ((new Date(t).getDay() + 6) % 7) * DAY
}

export default function CalendarView() {
  const {
    events,
    setEvents,
    deadlines,
    classrooms,
    setClassrooms,
    openClassroom,
    refreshWeekTodos,
    user,
    calMode: mode,
    setCalMode: setMode,
  } = useApp()
  // Which NTU week a day falls in: "Week 8 · AY26/27 S1". Null outside term,
  // and everywhere until an admin has entered the academic calendar.
  const { weekOn, holidayOn, holidaysBetween } = useAcademicCalendar()
  // A module's events share its folder colour unless they have one of their own.
  const moduleColors = useMemo(
    () => Object.fromEntries(classrooms.filter((c) => c.moduleId).map((c) => [c.moduleId as string, c.color])),
    [classrooms]
  )
  const chipStyle = (ev: CalEvent) => {
    const { bg, fg } = eventColor(ev, ev.moduleId ? moduleColors[ev.moduleId] : undefined)
    return { background: bg, color: fg }
  }

  const toast = useToast()

  const [monthOffset, setMonthOffset] = useState(0)
  const [selDay, setSelDay] = useState<number>(today)

  const [planning, setPlanning] = useState(false)
  const [loading, setLoading] = useState(false)
  // Whether the grid is behind the blur: for the first range of the session,
  // and again whenever the student asks for a reload or disconnects Google.
  // Paging to another week does not cover it -- that is a move, not a wait.
  // While covered, the toolbar's controls are disabled too, so nothing can
  // page, switch view or add an event underneath the wait.
  const [covered, setCovered] = useState(true)
  // How the Google connection is doing, as reported by the last range fetch.
  const [google, setGoogle] = useState<GoogleState | null>(null)
  const [armDisconnect, setArmDisconnect] = useState(false)
  const [disconnecting, setDisconnecting] = useState(false)
  // Bumped to re-run the range fetch after something outside it changes.
  const [reload, setReload] = useState(0)
  // The hours pane, scrolled to the morning when a day first opens.
  const hoursRef = useRef<HTMLDivElement | null>(null)

  const [draftSlot, setDraftSlot] = useState<{
    date: number
    time: string
  } | null>(null)
  const [editing, setEditing] = useState<CalEvent | null>(null)
  const [detailId, setDetailId] = useState<string | null>(null)
  // A write is in flight: the dialogs stay open and locked until it lands.
  const [saving, setSaving] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [importing, setImporting] = useState(false)

  const detailEvent = events.find((e) => e.id === detailId) ?? null

  // The first of the month, stepped by calendar month: stepping by 30 days
  // skipped February from the 31st of January.
  const monthBase = useMemo(() => {
    const now = new Date(today)
    return new Date(now.getFullYear(), now.getMonth() + monthOffset, 1)
  }, [monthOffset])

  const step = (dir: 1 | -1) => {
    if (mode === 'month') setMonthOffset((o) => o + dir)
    else setSelDay((d) => d + dir * (mode === 'week' ? 7 : 1) * DAY)
  }

  const goToday = () => {
    setMonthOffset(0)
    setSelDay(today)
  }

  // The NTU week for the view: the week shown, the day shown, or (month and
  // agenda) today's, as long as today is in the month on screen.
  const headWeek: AcademicWeek | null =
    mode === 'week'
      ? weekOn(weekStart(selDay)) ?? weekOn(weekStart(selDay) + 4 * DAY)
      : mode === 'day'
        ? weekOn(selDay)
        : mode === 'month'
          ? new Date(today).getMonth() === monthBase.getMonth() && new Date(today).getFullYear() === monthBase.getFullYear()
            ? weekOn(today)
            : null
          : weekOn(today)

  const title =
    mode === 'agenda'
      ? `Next ${AGENDA_DAYS} days`
      : mode === 'month'
      ? monthBase.toLocaleDateString(undefined, { month: 'long', year: 'numeric' })
      : mode === 'week'
        ? fmtD(weekStart(selDay)) +
          ' – ' +
          fmtD(weekStart(selDay) + 6 * DAY) +
          ' ' +
          new Date(weekStart(selDay)).getFullYear()
        : new Date(selDay).toLocaleDateString(undefined, {
            weekday: 'long',
            day: 'numeric',
            month: 'long',
            year: 'numeric',
          })

  /* Write the next fortnight's revision blocks, then refetch the range so
     they appear where the planner put them. */
  const planRevision = async () => {
    if (planning) return
    setPlanning(true)
    const result = await generateSchedule()
    setPlanning(false)
    if (!result.ok) return toast(result.error)
    toast(describeSchedule(result.data))
    setReload((n) => n + 1)
  }

  /* Give up the Google grant. The range is refetched afterwards so imported
     events leave the grid straight away instead of lingering until the next
     time the student pages. The grid stays covered from the click until that
     refetch lands, since the imported events on it are about to go. */
  const disconnect = async () => {
    setDisconnecting(true)
    setCovered(true)
    const result = await disconnectGoogle()
    setDisconnecting(false)
    setArmDisconnect(false)
    if (!result.ok) {
      setCovered(false)
      return toast(result.error)
    }
    setGoogle({ connected: false })
    setReload((n) => n + 1)
    toast('Google Calendar disconnected')
  }

  /* Save the dialog, whether it is adding an event or editing one. The dialog
     is only closed once the write lands, so a failure leaves the student's
     input on screen to retry rather than throwing it away.

     Every field the dialog collects is stored, so what comes back from the
     write is what the grid draws. */
  const saveEvent = async (d: EventDraft) => {
    if (!d.name.trim()) return toast('Give the event a name')
    if (!d.date) return toast('Pick a date')

    const draft = {
      name: d.name.trim(),
      date: midnightOf(d.date),
      time: d.time || '12:00',
      endDate: midnightOf(d.endDate || d.date),
      endTime: d.endTime,
      allDay: d.allDay,
      type: d.type,
      color: d.color,
      location: d.location,
      notes: d.notes,
      moduleId: d.moduleId,
      repeat: d.repeat === 'none' ? null : { freq: d.repeat, interval: d.interval, until: d.until || null },
    }
    // Compared as moments, not as clock faces: an event may run to 01:00 the
    // next morning, which is earlier on the clock and later in the day. An
    // all-day event has no clock to compare, only which day it stops on.
    if (draft.allDay) {
      if (draft.endDate < draft.date) return toast('The last day is before the first')
    } else if (moment(draft.endDate, draft.endTime) <= moment(draft.date, draft.time)) {
      return toast('The event has to end after it starts')
    }
    setSaving(true)

    if (editing) {
      // Untouched, a one-off stays one: an older event never sends a rule.
      if (!editing.recurrence && !draft.repeat) delete (draft as { repeat?: unknown }).repeat
      const result = await updateEvent(editing, draft)
      setSaving(false)
      if (!result.ok) return toast(result.error)
      // A repeat edited, or an event made to repeat, changes more of the
      // range than the one row that came back: fetch it again.
      if (editing.recurrence || result.data.event.recurrence) setReload((n) => n + 1)
      else {
        const saved = toCalEvent(result.data.event)
        setEvents((list) => list.map((e) => (e.id === saved.id ? saved : e)))
      }
      setEditing(null)
      if (result.data.event.assessment_id) refreshWeekTodos()
      return toast(pushed(result.data.google, 'Event updated ✏️'))
    }

    const result = await createEvent(draft)
    setSaving(false)
    if (!result.ok) return toast(result.error)
    if (result.data.event.recurrence) setReload((n) => n + 1)
    else setEvents((list) => [...list, toCalEvent(result.data.event)])
    if (result.data.event.assessment_id) refreshWeekTodos()
    setDraftSlot(null)
    toast(pushed(result.data.google, 'Event added 📅'))
  }

  const deleteEvent = async (onlyThis: boolean) => {
    const target = detailEvent
    if (!target) return
    setDeleting(true)
    // An assessment's event takes the assessment with it; the dialog said so.
    const assessment = !!target.assessmentId
    const result = await deleteOnServer(target, assessment, onlyThis)
    setDeleting(false)
    if (!result.ok) return toast(result.error)
    // One occurrence goes on its own; the whole series takes all of them.
    const series = target.eventId ?? target.id
    setEvents((list) =>
      list.filter((e) => (onlyThis ? e.id !== target.id : (e.eventId ?? e.id) !== series))
    )
    if (assessment) refreshWeekTodos()
    setDetailId(null)
    toast('Event deleted 🗑')
  }

  /* A drag on the grid: the event keeps everything but its times. */
  const reschedule = async (ev: CalEvent, starts: number, ends: number): Promise<boolean> => {
    const result = await rescheduleEvent(ev, starts, ends)
    if (!result.ok) {
      toast(result.error)
      return false
    }
    // Moving one occurrence moves them all, so the range is fetched again.
    if (ev.recurrence) setReload((n) => n + 1)
    else {
      const saved = toCalEvent(result.data.event)
      setEvents((list) => list.map((e) => (e.id === saved.id ? saved : e)))
    }
    toast(pushed(result.data.google, 'Moved ✅'))
    return true
  }

  /* Import timetable done: show the classes, and any classroom it made. */
  const timetableImported = async (saved: TimetableImported) => {
    setImporting(false)
    setReload((n) => n + 1)
    const google = saved.google.failed ? ' — some could not reach Google yet' : ''
    const skipped = saved.skipped.length ? ` (${saved.skipped.length} unreadable row${saved.skipped.length === 1 ? '' : 's'} left out)` : ''
    toast(`Added ${saved.created} ${saved.created === 1 ? 'class' : 'classes'} to your calendar 🎓${skipped}${google}`)
    if (saved.modules_added.length) {
      const rooms = await fetchClassrooms()
      if (rooms.ok) {
        const fresh = rooms.data.classrooms.map(classroomFrom)
        setClassrooms((list) => [...list, ...fresh.filter((c) => !list.some((x) => x.id === c.id))])
      }
    }
  }

  /* Straight from the detail dialog into the edit one. */
  const editEvent = () => {
    setEditing(detailEvent)
    setDetailId(null)
  }

  /* ---------- month grid ---------- */
  const monthCells = useMemo(() => {
    const y = monthBase.getFullYear()
    const m = monthBase.getMonth()
    const start = (new Date(y, m, 1).getDay() + 6) % 7
    const dim = new Date(y, m + 1, 0).getDate()
    const dimPrev = new Date(y, m, 0).getDate()

    return Array.from({ length: 42 }, (_, i) => {
      const dn = i - start + 1
      let dt: Date
      let other = false
      if (dn < 1) {
        dt = new Date(y, m - 1, dimPrev + dn)
        other = true
      } else if (dn > dim) {
        dt = new Date(y, m + 1, dn - dim)
        other = true
      } else {
        dt = new Date(y, m, dn)
      }
      const t = +dt
      const onDay = events.filter((ev) => ev.date === t)
      const colors = onDay.filter((ev) => !WORDED.has(ev.type)).map((ev) => eventColor(ev).bg)
      const worded = [
        ...onDay.filter((ev) => WORDED.has(ev.type)).map((ev) => ({ id: ev.id, name: ev.name, ...eventColor(ev) })),
        // Dated assessments from a module's plan that have no calendar event of
        // their own: on the Deadlines page, so on the grid too.
        ...deadlines
          .filter((d) => d.source === 'plan' && d.date === t)
          .map((d) => ({
            id: 'plan:' + d.id,
            name: d.moduleCode && !d.name.startsWith(d.moduleCode) ? `${d.moduleCode} ${d.name}` : d.name,
            ...eventColor({ type: d.eventType ?? (d.type === 'Exam' ? 'Exam' : 'Deadline'), color: null }),
          })),
      ]
      return { t, label: dt.getDate(), other, colors, worded, week: weekOn(t), holiday: holidayOn(t) }
    })
  }, [monthBase, events, deadlines, weekOn, holidayOn])

  /* A full day is 24 hours tall, so opening one at 00:00 would show nothing
     but empty night. Start at the morning instead, once per switch into the
     week or day grid; scrolling after that is the student's own. */
  useEffect(() => {
    if (mode === 'month' || mode === 'agenda') return
    if (hoursRef.current) hoursRef.current.scrollTop = OPENS_AT * SLOT_HEIGHT
  }, [mode])

  /* The window the current view draws, and the only thing fetched. The month
     grid always paints 42 cells, so its range runs from the first of them to
     the end of the last. */
  const [rangeStart, rangeEnd] = useMemo<[number, number]>(() => {
    if (mode === 'agenda') return [today, today + AGENDA_DAYS * DAY]
    if (mode === 'month') return [monthCells[0].t, monthCells[41].t + DAY]
    const start = mode === 'week' ? weekStart(selDay) : selDay
    return [start, start + (mode === 'week' ? 7 : 1) * DAY]
  }, [mode, monthCells, selDay])

  /* Reload whenever the visible range moves. The grid shows what the server
     returned for this window, so events outside it are dropped rather than
     piling up in memory. */
  useEffect(() => {
    let cancelled = false
    setLoading(true)
    void listEvents(rangeStart, rangeEnd).then((result) => {
      if (cancelled) return
      setLoading(false)
      // Whether it worked or not, the wait is over: the grid is uncovered
      // either way, so a failure can still be read and retried.
      setCovered(false)
      if (!result.ok) {
        // The range carries the Google status, so a failed range leaves us
        // knowing nothing about it -- and the two reasons a student would
        // care about, never connected and the call falling over, both want
        // the same button. Offer the sync rather than an empty toolbar.
        setGoogle({ connected: false })
        return toast(result.error)
      }
      setEvents(result.data.events.map(toCalEvent))
      setGoogle(result.data.google ?? { connected: false })
      if (result.data.truncated) toast('Too many events in view — try a shorter range')
    })
    return () => {
      // StrictMode mounts twice in dev; the flag stops a stale response from
      // landing after the range has already moved on.
      cancelled = true
    }
  }, [rangeStart, rangeEnd, reload, setEvents, toast])

  const dayEvents = events
    .filter((ev) => ev.date === selDay)
    .sort((a, b) => a.time.localeCompare(b.time))
  // The day panel splits what to revise (the month grid's dots) from the rest.
  const dayRevision = dayEvents.filter((ev) => ev.type === 'Revision')
  const dayOther = dayEvents.filter((ev) => ev.type !== 'Revision')
  const dayDeadlines = deadlines.filter((d) => daysTo(d.date) === daysTo(selDay))

  /* ---------- week / day grid ---------- */
  const days = mode === 'week' ? 7 : 1
  const gridStart = mode === 'week' ? weekStart(selDay) : selDay

  return (
    <>
      <div className="cal-headbar">
        <h3>
          {title}
          {headWeek && (
            <span className={`ntu-week ${headWeek.type}`} title={mode === 'week' || mode === 'day' ? undefined : 'This week'}>
              {weekTitle(headWeek)}
            </span>
          )}
        </h3>
        <div className="btn-row cal-tools">
          {/* Nothing until the first fetch says how the connection stands:
              an already-connected student should not see "Connect" flash by
              while the backend wakes up. */}
          {google &&
            (google.connected ? (
              armDisconnect ? (
                <>
                  <button
                    className="pill danger"
                    type="button"
                    onClick={disconnect}
                    disabled={disconnecting}
                  >
                    {disconnecting ? 'Disconnecting…' : 'Disconnect Google?'}
                  </button>
                  <button
                    className="pill white"
                    type="button"
                    onClick={() => setArmDisconnect(false)}
                    disabled={disconnecting}
                  >
                    Keep it
                  </button>
                </>
              ) : (
                <button
                  className="chip google-chip"
                  type="button"
                  title={
                    google.email
                      ? `Connected as ${google.email} — click to disconnect`
                      : 'Click to disconnect'
                  }
                  onClick={() => setArmDisconnect(true)}
                  disabled={covered}
                >
                  <GoogleIcon />
                  {google.stale ? 'Google unreachable' : 'Google connected'}
                </button>
              )
            ) : (
              <GoogleSyncButton reauthorize={google.reauthorize} disabled={covered} />
            ))}
          <button
            className="pill yellow"
            type="button"
            onClick={() => void planRevision()}
            disabled={covered || planning}
            title="One revision block a day for the next two weeks, on what needs it most"
          >
            {planning ? 'Planning…' : '✨ Plan revision'}
          </button>
          <button
            className="pill white"
            type="button"
            onClick={() => setImporting(true)}
            disabled={covered}
            title="Add your NTU STARS classes from a screenshot or PDF of your timetable"
          >
            Import timetable
          </button>
          <button
            className="pill black"
            type="button"
            onClick={() => setDraftSlot({ date: selDay, time: '12:00' })}
            disabled={covered}
          >
            + Add event
          </button>
        </div>
      </div>

      {/* The view switch has the left edge to itself, so changing views,
          loading or a longer title never moves it. */}
      <div className={`cal-subbar${mode === 'month' ? ' month' : ''}`}>
        <div className="cal-mode">
          {MODES.map((m) => (
            <button
              key={m}
              type="button"
              className={mode === m ? 'on' : ''}
              onClick={() => setMode(m)}
              disabled={covered}
            >
              {MODE_LABELS[m]}
            </button>
          ))}
        </div>
        <div className="cal-subright">
          {loading && <span className="cal-sync">Syncing…</span>}
          <div className="cal-nav">
            <button type="button" onClick={() => step(-1)} disabled={covered} aria-label="Previous">
              ‹
            </button>
            <button type="button" className="wide" onClick={goToday} disabled={covered}>
              Today
            </button>
            <button type="button" onClick={() => step(1)} disabled={covered} aria-label="Next">
              ›
            </button>
            <button
              type="button"
              onClick={() => {
                setCovered(true)
                setReload((n) => n + 1)
              }}
              disabled={loading || covered}
              title="Reload calendar"
              aria-label="Reload calendar"
            >
              <RefreshIcon />
            </button>
          </div>
        </div>
      </div>

      {/* inert as well as the CSS: pointer-events alone still lets the
          keyboard tab into a grid that is about to be replaced. */}
      <div
        className={`cal-body${covered ? ' waiting' : ''}`}
        aria-busy={covered}
        inert={covered}
        style={{ '--today-bg': mascotHex(parseMascot(user.mascot).color) } as CSSProperties}
      >
        {mode === 'month' ? (
          <div className="cal-wrap">
            <div className="card">
              <div className="cal-grid">
                {DOW.map((d, i) => (
                  <div key={i} className="cal-dow">
                    {d}
                  </div>
                ))}
                {monthCells.map((c, i) => (
                  <div
                    key={i}
                    className={[
                      'cal-day',
                      c.other ? 'other' : '',
                      c.t === today ? 'today' : '',
                      c.t === selDay ? 'sel' : '',
                      c.week && c.week.type !== 'teaching' ? `term-${c.week.type}` : '',
                      c.holiday ? 'holiday' : '',
                    ]
                      .filter(Boolean)
                      .join(' ')}
                    title={c.holiday?.name}
                    onClick={() => setSelDay(c.t)}
                    // A double click adds an event on that day, as an empty
                    // slot does in Week and Day view.
                    onDoubleClick={() => {
                      if (covered) return
                      setSelDay(c.t)
                      setDraftSlot({ date: c.t, time: '12:00' })
                    }}
                  >
                    {/* The week tag sits on Mondays, and on the first day of a
                        week that starts midweek. */}
                    {c.week && (i % 7 === 0 || c.t === c.week.start) && <span className="wk-tag">{weekTag(c.week)}</span>}
                    {c.label}
                    {(c.holiday || c.worded.length > 0) && (
                      // One item gets two lines so a name like "IE2106 Quiz 1 (CA 1)" reads in full.
                      <span className={`cell-words${(c.holiday ? 1 : 0) + c.worded.length === 1 ? ' single' : ''}`}>
                        {c.holiday && (
                          <span className="hol-name" title={c.holiday.name}>
                            {c.holiday.name}
                          </span>
                        )}
                        {c.worded.slice(0, CELL_WORDS - (c.holiday ? 1 : 0)).map((w) => (
                          <span key={w.id} className="ev-word" style={{ background: w.bg, color: w.fg }} title={w.name}>
                            {w.name}
                          </span>
                        ))}
                        {c.worded.length > CELL_WORDS - (c.holiday ? 1 : 0) && (
                          <span className="more-words">+{c.worded.length - (CELL_WORDS - (c.holiday ? 1 : 0))} more</span>
                        )}
                      </span>
                    )}
                    {c.colors.length > 0 && (
                      <span className="ev">
                        {c.colors.map((bg, k) => (
                          <i key={k} style={{ background: bg }} />
                        ))}
                      </span>
                    )}
                  </div>
                ))}
              </div>
            </div>

            <div>
              <div className="card">
                <h3 className="side-h">
                  {new Date(selDay).toLocaleDateString(undefined, {
                    weekday: 'long',
                    day: 'numeric',
                    month: 'long',
                  })}
                  {weekOn(selDay) && <span className="side-week">{weekOn(selDay)?.label}</span>}
                </h3>
                {holidayOn(selDay) && <div className="holiday-note">{holidayOn(selDay)?.name} · public holiday</div>}
                {/* The planner's revision blocks first, then the student's own
                    events and deadlines, each under its own heading. */}
                <div className="revise-today">
                  <div className="side-sec-h">
                    <span className="title">
                      ✨ Smart Planner <span className="chip">{dayRevision.length}</span>
                    </span>
                    <button type="button" className="link-btn" onClick={() => setMode('agenda')}>
                      Open Smart Planner →
                    </button>
                  </div>
                  {dayRevision.length === 0 && (
                    <div className="card dashed">No revision planned{selDay === today ? ' today' : ' this day'}.</div>
                  )}
                  {dayRevision.map((ev) => {
                    const { topic, why } = revisionItem(ev)
                    return (
                      <div key={ev.id} className="task clickable revise-row" onClick={() => setDetailId(ev.id)}>
                        <span className="ev-dot" style={{ background: chipStyle(ev).background }} />
                        <div className="info">
                          <div className="t">{topic}</div>
                          <div className="s">
                            {ev.allDay ? 'Any time' : ev.time}
                            {why ? ` · ${why}` : ''}
                          </div>
                        </div>
                        {ev.moduleId && (
                          <button
                            className="pill black sm"
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation()
                              openClassroom(ev.moduleId as string, 'eval')
                            }}
                          >
                            Start
                          </button>
                        )}
                      </div>
                    )
                  })}
                </div>
                <div className="tasks-col">
                  <div className="side-sec-h">
                    <span className="title">
                      My Events <span className="chip">{dayOther.length + dayDeadlines.length}</span>
                    </span>
                  </div>
                  {dayOther.map((ev) => (
                    <div key={ev.id} className="task clickable" onClick={() => setDetailId(ev.id)}>
                      <span className="ev-dot" style={{ background: eventColor(ev).bg }} />
                      <div className="info">
                        <div className="t">
                          {ev.allDay ? 'All day' : ev.time} · {ev.name}
                        </div>
                        <div className="s">{ev.type}</div>
                      </div>
                    </div>
                  ))}
                  {dayDeadlines.map((d) => (
                    <DeadlineRow key={d.id} deadline={d} />
                  ))}
                  {dayOther.length === 0 && dayDeadlines.length === 0 && (
                    <div className="card dashed">Nothing scheduled — tap "+ Add event".</div>
                  )}
                </div>
              </div>
            </div>
          </div>
        ) : mode === 'agenda' ? (
          <div className="card">
            {/* A week heading above the first day shown in each NTU week. */}
            {(() => {
              let lastWeek: AcademicWeek | null = null
              return Array.from({ length: AGENDA_DAYS }, (_, i) => today + i * DAY).map((t) => {
              const rows = events
                .filter((ev) => (ev.allDay ? ev.date <= t && (ev.ends ?? ev.date) > t : ev.date === t))
                .sort((a, b) => Number(!!b.allDay) - Number(!!a.allDay) || a.time.localeCompare(b.time))
              const due = deadlines.filter((d) => d.date === t)
              const holiday = holidayOn(t)
              if (!rows.length && !due.length && !holiday) return null
              const d = new Date(t)
              const week = weekOn(t)
              const newWeek = week !== null && week !== lastWeek
              lastWeek = week
              return (
                <Fragment key={t}>
                {newWeek && week && (
                  <div className="agenda-week">
                    {weekTitle(week)} <span>{fmtD(week.start)} – {fmtD(week.end)}</span>
                  </div>
                )}
                <div className={`agenda-day${t === today ? ' today' : ''}`}>
                  <div className="when">
                    {t === today ? 'Today' : t === today + DAY ? 'Tomorrow' : d.toLocaleDateString(undefined, { weekday: 'long' })}
                    <span>{d.toLocaleDateString(undefined, { day: 'numeric', month: 'short' })}</span>
                  </div>
                  <div>
                    {holiday && (
                      <div className="agenda-row holiday-row">
                        <span className="ev-dot" />
                        <span className="t">All day</span>
                        <div>
                          <div className="n">{holiday.name}</div>
                          <div className="s">Public holiday</div>
                        </div>
                      </div>
                    )}
                    {due.map((dl) => (
                      <DeadlineRow key={dl.id} deadline={dl} />
                    ))}
                    {rows.map((ev) => (
                      <div key={ev.id} className="agenda-row" onClick={() => setDetailId(ev.id)}>
                        <span className="ev-dot" style={{ background: chipStyle(ev).background }} />
                        <span className="t">{ev.allDay ? 'All day' : ev.time}</span>
                        <div>
                          <div className="n">{ev.name}</div>
                          <div className="s">
                            {ev.type}
                            {ev.moduleId && classrooms.find((c) => c.moduleId === ev.moduleId)
                              ? ` · ${classrooms.find((c) => c.moduleId === ev.moduleId)?.code}`
                              : ''}
                            {ev.type === 'Revision' && ev.moduleId && (
                              <button
                                type="button"
                                className="link-btn"
                                onClick={(e) => {
                                  e.stopPropagation()
                                  openClassroom(ev.moduleId as string, 'eval')
                                }}
                              >
                                start →
                              </button>
                            )}
                          </div>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
                </Fragment>
              )
              })
            })()}
            {!events.length && !deadlines.some((d) => d.date >= today && d.date < today + AGENDA_DAYS * DAY) && (
              <div className="card dashed">Nothing in the next two weeks — press ✨ Plan revision.</div>
            )}
          </div>
        ) : (
          <>
          {/* Public holidays in view, above the hours: a day off is not an hour-long event. */}
          {holidaysBetween(gridStart, gridStart + (days - 1) * DAY).length > 0 && (
            <div className="hol-strip">
              {holidaysBetween(gridStart, gridStart + (days - 1) * DAY).map((h) => (
                <span key={h.date} className="hol-chip">
                  {new Date(h.date).toLocaleDateString(undefined, { weekday: 'short', day: 'numeric', month: 'short' })} · {h.name}
                </span>
              ))}
            </div>
          )}
          <TimeGrid
            events={events}
            gridStart={gridStart}
            days={days}
            moduleColors={moduleColors}
            scrollRef={hoursRef}
            onSlot={(date, time) => setDraftSlot({ date, time })}
            onOpen={setDetailId}
            onReschedule={reschedule}
          />
          </>
        )}
      </div>

      <EventModal
        open={!!draftSlot || !!editing}
        event={editing}
        prefill={draftSlot ?? { date: selDay, time: '12:00' }}
        busy={saving}
        onClose={() => {
          setDraftSlot(null)
          setEditing(null)
        }}
        onSave={saveEvent}
      />
      <EventDetailModal
        event={detailEvent}
        busy={deleting}
        readOnly={detailEvent?.source === 'google'}
        onClose={() => setDetailId(null)}
        onEdit={editEvent}
        onDelete={deleteEvent}
      />

      <TimetableModal
        open={importing}
        googleConnected={!!google?.connected}
        onClose={() => setImporting(false)}
        onImported={(saved) => void timetableImported(saved)}
      />
    </>
  )
}
