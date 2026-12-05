import { useEffect, useState } from 'react'
import Modal from '../components/Modal'
import { EXTRA_COLORS, GOOGLE_COLORS, TYPE_COLOR } from '../lib/eventColors'
import { midnightOf, toInputDate } from '../lib/format'
import { useApp } from '../state/appContext'
import type { CalEvent, ColorId, EventType, RepeatFreq } from '../types'

export type EventDraft = {
  name: string
  date: string
  time: string
  endDate: string
  endTime: string
  allDay: boolean
  type: EventType
  color: ColorId | null
  location: string
  notes: string
  moduleId: string | null
  repeat: RepeatFreq | 'none'
  /** Every n days / weeks / months / years. */
  interval: number
  /** Last day it repeats on, YYYY-MM-DD; '' for no end. */
  until: string
}

const REPEATS: { value: RepeatFreq | 'none'; label: string; unit: string }[] = [
  { value: 'none', label: 'Does not repeat', unit: '' },
  { value: 'daily', label: 'Daily', unit: 'day' },
  { value: 'weekly', label: 'Weekly', unit: 'week' },
  { value: 'monthly', label: 'Monthly', unit: 'month' },
  { value: 'yearly', label: 'Yearly', unit: 'year' },
]

const TYPES: EventType[] = ['Lecture', 'Tutorial', 'Lab', 'Quiz', 'Exam', 'Deadline', 'Revision']

/** What a new event lasts before the student says otherwise. */
const DEFAULT_MINUTES = 60
const MINUTE = 60_000

const minutesOf = (time: string): number => {
  const [h, m] = time.split(':').map(Number)
  return (h || 0) * 60 + (m || 0)
}

/** Minutes past midnight back into "HH:MM", stopping at the end of the day. */
const timeOf = (minutes: number): string => {
  const capped = Math.max(0, Math.min(23 * 60 + 59, minutes))
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${pad(Math.floor(capped / 60))}:${pad(capped % 60)}`
}

/** A date box's value plus a time box's, as one moment. */
const momentOf = (date: string, time: string): number =>
  midnightOf(date) + minutesOf(time) * MINUTE

/** When an event ends, split back into what the two boxes hold. An event with
 *  nothing stored ends the default length after it starts. */
function endOf(event: CalEvent): { date: string; time: string } {
  const fallback = event.date + (minutesOf(event.time) + DEFAULT_MINUTES) * MINUTE
  const ends = new Date(event.ends ?? fallback)
  return { date: toInputDate(+ends), time: timeOf(ends.getHours() * 60 + ends.getMinutes()) }
}

/**
 * Add an event, or edit one that already exists: `event` decides which. Saving
 * is a round trip to the backend, so the dialog stays open and locked until it
 * lands -- a failed save keeps what the student typed instead of dropping it.
 */
export default function EventModal({
  open,
  event = null,
  prefill,
  busy = false,
  onClose,
  onSave,
}: {
  open: boolean
  event?: CalEvent | null
  prefill: { date: number; time: string }
  busy?: boolean
  onClose: () => void
  onSave: (draft: EventDraft) => void
}) {
  const [name, setName] = useState('')
  const [date, setDate] = useState('')
  const [time, setTime] = useState('12:00')
  const [endDate, setEndDate] = useState('')
  const [endTime, setEndTime] = useState('13:00')
  const [allDay, setAllDay] = useState(false)
  const [type, setType] = useState<EventType>('Lecture')
  const [color, setColor] = useState<ColorId | null>(null)

  const swatch = (c: { id: ColorId | null; name: string; hex: string }, label = c.name) => (
    <label
      key={c.id ?? 'type'}
      className={`swatch${c.id === null ? ' by-type' : ''}`}
      title={label}
      style={{ background: c.hex }}
    >
      <input
        type="radio"
        name="event-color"
        checked={color === c.id}
        onChange={() => setColor(c.id)}
        disabled={busy}
        aria-label={label}
      />
    </label>
  )
  const [location, setLocation] = useState('')
  const [notes, setNotes] = useState('')
  const [moduleId, setModuleId] = useState<string | null>(null)
  const [repeat, setRepeat] = useState<RepeatFreq | 'none'>('none')
  const [every, setEvery] = useState(1)
  const [until, setUntil] = useState('')
  const { classrooms } = useApp()
  // An assessment has one date in Course outline, so it cannot repeat.
  const isAssessment = !!event?.assessmentId || (!!moduleId && (type === 'Quiz' || type === 'Exam' || type === 'Deadline'))
  const unit = REPEATS.find((r) => r.value === repeat)?.unit ?? ''

  // Re-prime the form each time the dialog opens, from the event being edited
  // or from the slot that was tapped.
  useEffect(() => {
    if (!open) return
    const ends = event
      ? endOf(event)
      : {
          date: toInputDate(prefill.date),
          time: timeOf(minutesOf(prefill.time) + DEFAULT_MINUTES),
        }
    setName(event ? event.name : '')
    setDate(toInputDate(event ? event.date : prefill.date))
    setTime(event ? event.time : prefill.time)
    setEndDate(ends.date)
    setEndTime(ends.time)
    setAllDay(event?.allDay ?? false)
    setType(event ? event.type : 'Lecture')
    setColor(event?.color ?? null)
    setLocation(event?.location ?? '')
    setNotes(event?.notes ?? '')
    setModuleId(event?.moduleId ?? null)
    setRepeat(event?.recurrence?.freq ?? 'none')
    setEvery(event?.recurrence?.interval ?? 1)
    setUntil(event?.recurrence?.until ?? '')
  }, [open, event, prefill.date, prefill.time])

  /* Moving the start carries the end with it, across days as well as hours:
     changing when a lecture begins should not quietly change how long it runs.
     The end is still editable on its own afterwards. */
  const moveStart = (nextDate: string, nextTime: string) => {
    const span = momentOf(endDate, endTime) - momentOf(date, time)
    const keep = span > 0 ? span : DEFAULT_MINUTES * MINUTE
    const ends = new Date(momentOf(nextDate, nextTime) + keep)
    setDate(nextDate)
    setTime(nextTime)
    setEndDate(toInputDate(+ends))
    setEndTime(timeOf(ends.getHours() * 60 + ends.getMinutes()))
  }

  return (
    <Modal open={open} onClose={onClose} dismissable={!busy}>
      <h3>{event ? 'Edit event' : 'Add calendar event'}</h3>
      <p>
        {event
          ? 'Changes are saved to your calendar.'
          : 'Tip: tap an empty slot in Week or Day view to start from that time.'}
      </p>

      <label className="lbl flush">Event name</label>
      <input
        className="field"
        placeholder="e.g. IE 101 Lecture"
        value={name}
        onChange={(e) => setName(e.target.value)}
        disabled={busy}
      />

      <label className="check-row">
        <input
          type="checkbox"
          checked={allDay}
          onChange={(e) => setAllDay(e.target.checked)}
          disabled={busy}
        />
        All day
      </label>

      <label className="lbl">{allDay ? 'First day' : 'Starts'}</label>
      <div className="btn-row event-when">
        <input
          className="field"
          type="date"
          value={date}
          onChange={(e) => moveStart(e.target.value, time)}
          disabled={busy}
        />
        {!allDay && (
          <input
            className="field time"
            type="time"
            value={time}
            onChange={(e) => moveStart(date, e.target.value)}
            disabled={busy}
          />
        )}
      </div>

      <label className="lbl">{allDay ? 'Last day' : 'Ends'}</label>
      <div className="btn-row event-when">
        <input
          className="field"
          type="date"
          value={endDate}
          onChange={(e) => setEndDate(e.target.value)}
          disabled={busy}
        />
        {!allDay && (
          <input
            className="field time"
            type="time"
            value={endTime}
            onChange={(e) => setEndTime(e.target.value)}
            disabled={busy}
          />
        )}
      </div>

      {!isAssessment && (
        <>
          <label className="lbl">Repeat</label>
          <div className="btn-row event-when">
            <select
              className="field"
              value={repeat}
              onChange={(e) => setRepeat(e.target.value as RepeatFreq | 'none')}
              disabled={busy}
            >
              {REPEATS.map((r) => (
                <option key={r.value} value={r.value}>
                  {r.label}
                </option>
              ))}
            </select>
            {repeat !== 'none' && (
              <label className="repeat-every">
                every
                <input
                  className="field time"
                  type="number"
                  min={1}
                  max={99}
                  value={every}
                  onChange={(e) => setEvery(Math.max(1, Math.min(99, Number(e.target.value) || 1)))}
                  disabled={busy}
                  aria-label={`Every how many ${unit}s`}
                />
                {every === 1 ? unit : `${unit}s`}
              </label>
            )}
          </div>
          {repeat !== 'none' && (
            <>
              <label className="lbl">Repeat until (optional)</label>
              <input
                className="field"
                type="date"
                value={until}
                min={date}
                onChange={(e) => setUntil(e.target.value)}
                disabled={busy}
              />
              {event?.occurrence && (
                <p className="mut tiny">Changes apply to every time this event repeats.</p>
              )}
            </>
          )}
        </>
      )}

      <label className="lbl">Type</label>
      <select
        className="field"
        value={type}
        onChange={(e) => setType(e.target.value as EventType)}
        disabled={busy}
      >
        {TYPES.map((t) => (
          <option key={t}>{t}</option>
        ))}
      </select>

      {/* The type's own colour for an event left uncoloured, then Google's 11,
          then our 13, which Google can only show as one of its own. Radios
          underneath, so the keyboard and screen readers get a proper single
          choice across both rows. */}
      <label className="lbl">Colour</label>
      <div className="color-pick" role="radiogroup" aria-label="Colour">
        <div className="color-row">
          {swatch({ id: null, name: `${type} colour`, hex: TYPE_COLOR[type] })}
          {GOOGLE_COLORS.map((c) => swatch(c))}
        </div>
        <div className="color-row">
          {EXTRA_COLORS.map((c) => swatch(c, `${c.name}, nearest colour in Google Calendar`))}
        </div>
        <div className="color-note">
          The second row shows as the nearest colour in Google Calendar.
        </div>
      </div>

      <label className="lbl">Module (optional)</label>
      <select
        className="field"
        value={moduleId ?? ''}
        onChange={(e) => setModuleId(e.target.value || null)}
        disabled={busy}
      >
        <option value="">No module</option>
        {classrooms
          .filter((c) => c.moduleId)
          .map((c) => (
            <option key={c.moduleId} value={c.moduleId}>
              {c.code} · {c.name}
            </option>
          ))}
      </select>
      {moduleId && (type === 'Quiz' || type === 'Exam' || type === 'Deadline') && (
        <p className="mut tiny">Also kept on this module's Course outline tab, so the date lives in one place.</p>
      )}

      <label className="lbl">Location (optional)</label>
      <input
        className="field"
        placeholder="e.g. LT7, or a Zoom link"
        value={location}
        onChange={(e) => setLocation(e.target.value)}
        disabled={busy}
      />

      <label className="lbl">Notes (optional)</label>
      <textarea
        className="field notes"
        placeholder="What to bring, what to revise, anything worth remembering"
        value={notes}
        onChange={(e) => setNotes(e.target.value)}
        disabled={busy}
      />

      <div className="btnrow">
        <button className="pill white" type="button" onClick={onClose} disabled={busy}>
          Cancel
        </button>
        <button
          className="pill black"
          type="button"
          onClick={() =>
            onSave({
              name,
              date,
              time,
              endDate,
              endTime,
              allDay,
              type,
              color,
              location,
              notes,
              moduleId,
              repeat: isAssessment ? 'none' : repeat,
              interval: every,
              until,
            })
          }
          disabled={busy}
        >
          {busy ? 'Saving…' : event ? 'Save changes' : 'Save event'}
        </button>
      </div>
    </Modal>
  )
}
