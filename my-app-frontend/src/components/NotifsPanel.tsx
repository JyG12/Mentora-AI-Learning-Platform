// Notifications: only what is left to do this week (GET /api/notifications/week),
// grouped by day. Deadlines due, revision blocks the planner booked, this
// teaching week's quiz until it is passed, earlier weeks' quizzes to catch up
// on, and questions answered wrong this week. An item drops
// off once it is done or its day has passed, so the badge counts real to-dos
// rather than piling up for ever.
//
// It slides in from the right when the top bar's bell is pressed, over
// whatever page is open, and closes on Escape, a click outside or any action.
import { useEffect, useState } from 'react'
import { NOTIF_ICONS } from './icons'
import type { WeekTodo } from '../lib/home'
import { useApp } from '../state/appContext'
import type { ModTab } from '../types'
import './NotifsPanel.css'

const EXIT_MS = 220

const KIND = {
  deadline: { Icon: NOTIF_ICONS.clock, bg: '#fdecec', cta: 'Course outline' },
  revision: { Icon: NOTIF_ICONS.list, bg: '#aadde6', cta: 'Calendar' },
  quiz: { Icon: NOTIF_ICONS.edit, bg: '#ccf24f', cta: 'Take quiz' },
  catchup: { Icon: NOTIF_ICONS.clock, bg: '#f6d67b', cta: 'Catch up' },
  revisit: { Icon: NOTIF_ICONS.pin, bg: '#f6d67b', cta: 'Practise' },
} as const

/** Which module tab finishes an item. */
const tabFor = (item: WeekTodo): ModTab => (item.kind === 'deadline' ? 'plan' : 'eval')

function dayLabel(iso: string): string {
  const day = new Date(iso + 'T00:00:00')
  const today = new Date()
  today.setHours(0, 0, 0, 0)
  const diff = Math.round((+day - +today) / 86400000)
  if (diff === 0) return 'Today'
  if (diff === 1) return 'Tomorrow'
  return day.toLocaleDateString(undefined, { weekday: 'long', day: 'numeric', month: 'short' })
}

function timeLabel(item: WeekTodo): string {
  if (!item.starts_at || item.all_day) return ''
  return new Date(item.starts_at).toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' }) + ' · '
}

export default function NotifsPanel({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { weekTodos, refreshWeekTodos, classrooms, openClassroom, navigate } = useApp()
  // Kept on the page a moment after closing, so it can slide back out.
  const [mounted, setMounted] = useState(open)
  const [show, setShow] = useState(false)

  useEffect(() => {
    if (open) {
      setMounted(true)
      const frame = requestAnimationFrame(() => setShow(true))
      return () => cancelAnimationFrame(frame)
    }
    setShow(false)
    const t = window.setTimeout(() => setMounted(false), EXIT_MS)
    return () => window.clearTimeout(t)
  }, [open])

  // Opening the panel re-reads the list, so anything just finished is gone.
  useEffect(() => {
    if (open) refreshWeekTodos()
  }, [open, refreshWeekTodos])

  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [open, onClose])

  if (!mounted) return null

  const roomOf = (moduleId: string | null) => classrooms.find((c) => c.moduleId === moduleId)

  const act = (item: WeekTodo) => {
    onClose()
    const room = roomOf(item.module_id)
    if (item.kind === 'revision' || !room) return navigate('calendar')
    openClassroom(room.id, tabFor(item))
  }

  // Grouped by day, in the order the backend sent them (soonest first).
  const days: Array<{ date: string; items: WeekTodo[] }> = []
  for (const item of weekTodos ?? []) {
    const last = days[days.length - 1]
    if (last && last.date === item.date) last.items.push(item)
    else days.push({ date: item.date, items: [item] })
  }

  return (
    <div
      className={`notif-bg${show ? ' show' : ''}`}
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose()
      }}
    >
      <aside className="notif-panel" role="dialog" aria-modal="true" aria-label="Notifications">
        <div className="notif-head">
          <div>
            <h2>This week</h2>
            <p className="mut t12">What is left between now and Sunday. Each item disappears once it is done.</p>
          </div>
          {weekTodos && <span className="chip">{weekTodos.length} to do</span>}
          <button className="icon-btn close" type="button" aria-label="Close notifications" onClick={onClose}>
            ×
          </button>
        </div>

        <div className="notif-scroll">
          {weekTodos === null && <div className="card empty">Loading your week…</div>}
          {weekTodos?.length === 0 && <div className="card empty">Nothing left to do this week 🎉</div>}

          {days.map(({ date, items }) => (
            <div key={date} className="notif-day">
              <h3 className="mut t12">{dayLabel(date)}</h3>
              <div className="tasks-col">
                {items.map((item) => {
                  // A kind this build has not heard of still has to draw.
                  const { Icon, bg, cta } = KIND[item.kind] ?? KIND.quiz
                  const room = roomOf(item.module_id)
                  return (
                    <div key={item.id} className="notif">
                      <span className="ic" style={{ background: room?.color ?? bg }}>
                        <Icon />
                      </span>
                      <div className="body">
                        <div className="t">{item.title}</div>
                        <div className="s">
                          {timeLabel(item)}
                          {item.detail}
                        </div>
                      </div>
                      <div className="ops">
                        <button className="pill black sm" type="button" onClick={() => act(item)}>
                          {cta}
                        </button>
                      </div>
                    </div>
                  )
                })}
              </div>
            </div>
          ))}
        </div>
      </aside>
    </div>
  )
}
