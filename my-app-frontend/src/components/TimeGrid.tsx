// The week and day grids: a minute-accurate time grid in the manner of a
// desktop calendar.
//
//   - events are placed by their real start and end, overlapping ones side by
//     side (lib/calendarLayout);
//   - a line marks the current time and moves every minute;
//   - clicking an empty half-hour opens the add dialog at that time;
//   - dragging an event moves it (its length is kept), dragging its bottom
//     edge changes when it ends; both snap to the half hour and are saved on
//     release. Events imported from Google are drawn exactly like the
//     app's own and open the same detail dialog; they just do not drag,
//     because the backend refuses writes to them.
import { useEffect, useRef, useState, type PointerEvent as ReactPointerEvent } from 'react'
import { DAY, today } from '../lib/format'
import { eventColor } from '../lib/eventColors'
import {
  DAY_HEIGHT,
  GEO,
  MIN_EVENT_PX,
  MINUTE,
  endMinutes,
  layoutColumns,
  minutesAt,
  startMinutes,
  timeLabel,
  topFor,
} from '../lib/calendarLayout'
import type { CalEvent } from '../types'
import './TimeGrid.css'

const HOURS = Array.from({ length: 24 }, (_, h) => h)
/** A press that moves less than this is a click, not a drag. */
const DRAG_THRESHOLD = 4

type Drag = {
  kind: 'move' | 'resize'
  id: string
  startX: number
  startY: number
  originDay: number
  originStart: number
  originEnd: number
  /** Live preview, updated as the pointer moves. */
  day: number
  start: number
  end: number
  moved: boolean
}

export type TimeGridProps = {
  events: CalEvent[]
  /** Midnight of the first column. */
  gridStart: number
  days: number
  /** Folder colour per module, so a module's events share its colour. */
  moduleColors: Record<string, string>
  scrollRef: React.RefObject<HTMLDivElement | null>
  onSlot: (date: number, time: string) => void
  onOpen: (id: string) => void
  /** Save a moved or resized event. Resolves false when the save failed. */
  onReschedule: (ev: CalEvent, start: number, end: number) => Promise<boolean>
}

function NowLine() {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const h = window.setInterval(() => setNow(Date.now()), MINUTE)
    return () => window.clearInterval(h)
  }, [])
  const minutes = (now - today) / MINUTE
  return (
    <div className="tg-now" style={{ top: topFor(minutes) }}>
      <span className="tg-now-dot" />
    </div>
  )
}

export default function TimeGrid({
  events,
  gridStart,
  days,
  moduleColors,
  scrollRef,
  onSlot,
  onOpen,
  onReschedule,
}: TimeGridProps) {
  const [drag, setDrag] = useState<Drag | null>(null)
  const dragRef = useRef<Drag | null>(null)
  const colsRef = useRef<HTMLDivElement | null>(null)
  const [saving, setSaving] = useState<string | null>(null)

  const columns = Array.from({ length: days }, (_, i) => gridStart + i * DAY)
  const cols = `56px repeat(${days}, 1fr)`

  const colour = (ev: CalEvent) => eventColor(ev, ev.moduleId ? moduleColors[ev.moduleId] : undefined)

  /* All-day events run along a strip above the hours; an event covering
     several days appears on each. */
  const allDayRows = columns.map((t) => events.filter((ev) => ev.allDay && ev.date <= t && (ev.ends ?? ev.date) > t))

  const dayAt = (clientX: number): number => {
    const box = colsRef.current?.getBoundingClientRect()
    if (!box) return gridStart
    const inner = box.width - 56
    const x = Math.max(0, Math.min(inner - 1, clientX - box.left - 56))
    return gridStart + Math.floor((x / inner) * days) * DAY
  }

  const begin = (e: ReactPointerEvent<HTMLElement>, ev: CalEvent, kind: Drag['kind']) => {
    if (ev.source === 'google' || saving) return
    e.preventDefault()
    e.stopPropagation()
    const d: Drag = {
      kind,
      id: ev.id,
      startX: e.clientX,
      startY: e.clientY,
      originDay: ev.date,
      originStart: startMinutes(ev),
      originEnd: endMinutes(ev),
      day: ev.date,
      start: startMinutes(ev),
      end: endMinutes(ev),
      moved: false,
    }
    dragRef.current = d
    setDrag(d)
    e.currentTarget.setPointerCapture?.(e.pointerId)
  }

  const move = (e: ReactPointerEvent<HTMLElement>) => {
    const d = dragRef.current
    if (!d) return
    const dy = e.clientY - d.startY
    const dx = e.clientX - d.startX
    if (!d.moved && Math.abs(dy) < DRAG_THRESHOLD && Math.abs(dx) < DRAG_THRESHOLD) return
    d.moved = true
    const deltaMin = minutesAt(Math.abs(dy)) * Math.sign(dy)
    if (d.kind === 'resize') {
      d.end = Math.max(d.originStart + GEO.slotMinutes, Math.min(24 * 60, d.originEnd + deltaMin))
    } else {
      const length = d.originEnd - d.originStart
      const start = Math.max(0, Math.min(24 * 60 - length, d.originStart + deltaMin))
      d.start = start
      d.end = start + length
      d.day = days > 1 ? dayAt(e.clientX) : d.originDay
    }
    setDrag({ ...d })
  }

  const finish = async (e: ReactPointerEvent<HTMLElement>, ev: CalEvent) => {
    const d = dragRef.current
    dragRef.current = null
    setDrag(null)
    if (!d) return
    e.currentTarget.releasePointerCapture?.(e.pointerId)
    if (!d.moved) {
      onOpen(ev.id)
      return
    }
    const changed = d.day !== d.originDay || d.start !== d.originStart || d.end !== d.originEnd
    if (!changed) return
    setSaving(ev.id)
    await onReschedule(ev, d.day + d.start * MINUTE, d.day + d.end * MINUTE)
    setSaving(null)
  }

  return (
    <div className="wk tg">
      <div className="wk-head" style={{ gridTemplateColumns: cols }}>
        <div />
        {columns.map((t) => {
          const d = new Date(t)
          return (
            <div key={t} className={`wk-hd${t === today ? ' today' : ''}`}>
              {d.toLocaleDateString(undefined, { weekday: 'short' })}
              <span className="d">{d.getDate()}</span>
            </div>
          )
        })}
      </div>

      {allDayRows.some((day) => day.length > 0) && (
        <div className="wk-allday" style={{ gridTemplateColumns: cols }}>
          <div className="wk-allday-h">All day</div>
          {allDayRows.map((day, i) => (
            <div key={i} className="wk-allday-col">
              {day.map((ev) => {
                const { bg, fg } = colour(ev)
                return (
                  <div
                    key={ev.id}
                    className="ev-chip"
                    style={{ background: bg, color: fg }}
                    title={ev.name}
                    onClick={() => onOpen(ev.id)}
                  >
                    {ev.name}
                  </div>
                )
              })}
            </div>
          ))}
        </div>
      )}

      <div className="wk-scroll" ref={scrollRef}>
        <div className="tg-body" style={{ gridTemplateColumns: cols, height: DAY_HEIGHT }} ref={colsRef}>
          <div className="tg-times">
            {HOURS.map((h) => (
              <div key={h} className="tg-time" style={{ top: topFor(h * 60) }}>
                {h ? `${String(h).padStart(2, '0')}:00` : ''}
              </div>
            ))}
          </div>

          {columns.map((t) => {
            const dayEvents = events.filter((ev) => !ev.allDay && ev.date === t)
            const laid = layoutColumns(dayEvents)
            const isToday = t === today
            return (
              <div key={t} className={`tg-col${isToday ? ' today' : ''}`}>
                {HOURS.map((h) => (
                  <div key={h} className="tg-hour" style={{ top: topFor(h * 60) }}>
                    <button
                      type="button"
                      className="tg-slot"
                      aria-label={`Add event at ${timeLabel(h * 60)}`}
                      onClick={() => onSlot(t, timeLabel(h * 60))}
                    />
                    <button
                      type="button"
                      className="tg-slot half"
                      aria-label={`Add event at ${timeLabel(h * 60 + 30)}`}
                      onClick={() => onSlot(t, timeLabel(h * 60 + 30))}
                    />
                  </div>
                ))}

                {isToday && <NowLine />}

                {laid.map(({ ev, col, cols: n, start, end }) => {
                  const live = drag && drag.id === ev.id ? drag : null
                  // A moved event is drawn in its new column while dragging.
                  if (live && live.kind === 'move' && live.day !== t) return null
                  const s = live ? live.start : start
                  const en = live ? live.end : end
                  const top = topFor(s)
                  const height = Math.max(MIN_EVENT_PX, topFor(en) - top)
                  const { bg, fg } = colour(ev)
                  const readOnly = ev.source === 'google'
                  return (
                    <div
                      key={ev.id}
                      className={`tg-ev${live ? ' dragging' : ''}${readOnly ? ' ro' : ''}${saving === ev.id ? ' saving' : ''}`}
                      style={{
                        top,
                        height,
                        left: `calc(${(col * 100) / n}% + 2px)`,
                        width: `calc(${100 / n}% - 4px)`,
                        background: bg,
                        color: fg,
                      }}
                      title={`${ev.name} · ${timeLabel(s)}–${timeLabel(en)}`}
                      onPointerDown={(e) => (readOnly ? undefined : begin(e, ev, 'move'))}
                      onPointerMove={move}
                      onPointerUp={(e) => void finish(e, ev)}
                      onPointerCancel={() => {
                        dragRef.current = null
                        setDrag(null)
                      }}
                      onClick={(e) => {
                        if (readOnly) {
                          e.stopPropagation()
                          onOpen(ev.id)
                        }
                      }}
                    >
                      <div className="tg-ev-t">
                        {timeLabel(s)}
                        {height > 34 && ` – ${timeLabel(en)}`}
                      </div>
                      <div className="tg-ev-n">{ev.name}</div>
                      {!readOnly && (
                        <div
                          className="tg-grip"
                          onPointerDown={(e) => begin(e, ev, 'resize')}
                          onPointerMove={move}
                          onPointerUp={(e) => void finish(e, ev)}
                        />
                      )}
                    </div>
                  )
                })}

                {/* The ghost of an event dragged in from another column. */}
                {drag && drag.kind === 'move' && drag.day === t && drag.day !== drag.originDay && (() => {
                  const ev = events.find((x) => x.id === drag.id)
                  if (!ev) return null
                  const { bg, fg } = colour(ev)
                  return (
                    <div
                      className="tg-ev dragging ghost"
                      style={{
                        top: topFor(drag.start),
                        height: Math.max(MIN_EVENT_PX, topFor(drag.end) - topFor(drag.start)),
                        left: 2,
                        right: 2,
                        background: bg,
                        color: fg,
                      }}
                    >
                      <div className="tg-ev-t">
                        {timeLabel(drag.start)} – {timeLabel(drag.end)}
                      </div>
                      <div className="tg-ev-n">{ev.name}</div>
                    </div>
                  )
                })()}
              </div>
            )
          })}
        </div>
      </div>
    </div>
  )
}
