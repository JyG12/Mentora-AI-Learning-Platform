import { useEffect, useState } from 'react'
import Modal from '../components/Modal'
import type { CalEvent, Recurrence } from '../types'

const dayOf = (t: number): string =>
  new Date(t).toLocaleDateString(undefined, { weekday: 'long', day: 'numeric', month: 'long' })

/** "Monday 23 September · 09:00 – 11:00", naming the second day when an event
 *  runs past midnight, and just the start when nothing stored an end. */
function when(event: CalEvent): string {
  if (event.allDay) {
    // The stored end is the midnight *after* the last day it covers, so the
    // day the student would name is one step back from it.
    if (!event.ends) return `${dayOf(event.date)} · All day`
    const last = new Date(event.ends)
    last.setDate(last.getDate() - 1)
    const lastDay = last.setHours(0, 0, 0, 0)
    return lastDay === event.date
      ? `${dayOf(event.date)} · All day`
      : `${dayOf(event.date)} – ${dayOf(lastDay)} · All day`
  }

  const starts = `${dayOf(event.date)} · ${event.time}`
  if (!event.ends) return starts

  const ends = new Date(event.ends)
  const pad = (n: number) => String(n).padStart(2, '0')
  const clock = `${pad(ends.getHours())}:${pad(ends.getMinutes())}`
  const endsMidnight = new Date(ends).setHours(0, 0, 0, 0)

  return endsMidnight === event.date
    ? `${starts} – ${clock}`
    : `${starts} – ${dayOf(endsMidnight)} · ${clock}`
}

const UNITS = { daily: 'day', weekly: 'week', monthly: 'month', yearly: 'year' } as const

/** "Repeats every week until 9 Nov", "Repeats every 2 months". */
function repeats(rule: Recurrence): string {
  const unit = UNITS[rule.freq]
  const every = rule.interval === 1 ? `every ${unit}` : `every ${rule.interval} ${unit}s`
  const until = rule.until
    ? ` until ${new Date(`${rule.until}T00:00:00`).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' })}`
    : ''
  return `Repeats ${every}${until}`
}

/**
 * One event, with the things you can do to it. Deleting asks first: the button
 * arms itself rather than opening a second dialog on top of this one, and the
 * armed state is dropped whenever a different event is opened.
 *
 * An event imported from Google is read-only -- the backend refuses writes to
 * it, so the buttons that would fail are not offered in the first place.
 */
export default function EventDetailModal({
  event,
  busy = false,
  readOnly = false,
  onClose,
  onEdit,
  onDelete,
}: {
  event: CalEvent | null
  busy?: boolean
  readOnly?: boolean
  onClose: () => void
  onEdit: () => void
  /** `onlyThis`: of a repeating event, just the occurrence that was opened. */
  onDelete: (onlyThis: boolean) => void
}) {
  const repeating = !!event?.recurrence && !!event.occurrence
  const [armed, setArmed] = useState(false)

  useEffect(() => setArmed(false), [event?.id])

  return (
    <Modal open={!!event} onClose={onClose} dismissable={!busy}>
      <h3>{event?.name}</h3>
      {armed ? (
        <p>
          {event?.assessmentId
            ? 'This is an assessment. Deleting it also removes it from the Course outline tab.'
            : repeating
              ? 'This event repeats. Delete just this one, or every one?'
              : 'Delete this event? This cannot be undone.'}
        </p>
      ) : (
        event && (
          <>
            <p>
              {when(event)}
              {event.recurrence && (
                <>
                  <br />
                  {repeats(event.recurrence)}
                </>
              )}
              {readOnly && (
                <>
                  <br />
                  From your Google Calendar — edit it there and it updates here.
                </>
              )}
            </p>
            <div className="explain event-extra">
              {event.location && (
                <div>
                  <strong>Where:</strong> {event.location}
                </div>
              )}
              {event.notes && (
                <div className="event-notes">
                  <strong>Notes:</strong> {event.notes}
                </div>
              )}
              <div>
                <strong>Type:</strong> {event.type}
              </div>
            </div>
          </>
        )
      )}
      <div className="btnrow detail-row">
        {armed ? (
          <>
            {repeating ? (
              <>
                <button className="pill danger-solid" type="button" onClick={() => onDelete(true)} disabled={busy}>
                  {busy ? 'Deleting…' : 'Only this one'}
                </button>
                <button className="pill danger" type="button" onClick={() => onDelete(false)} disabled={busy}>
                  Every one
                </button>
              </>
            ) : (
              <button className="pill danger-solid" type="button" onClick={() => onDelete(false)} disabled={busy}>
                {busy ? 'Deleting…' : 'Yes, delete it'}
              </button>
            )}
            <button
              className="pill white"
              type="button"
              onClick={() => setArmed(false)}
              disabled={busy}
            >
              Keep it
            </button>
          </>
        ) : (
          <>
            {!readOnly && (
              <>
                <button className="pill white" type="button" onClick={onEdit}>
                  Edit
                </button>
                <button className="pill white danger" type="button" onClick={() => setArmed(true)}>
                  Delete event
                </button>
              </>
            )}
            <button className="pill white" type="button" onClick={onClose}>
              Close
            </button>
          </>
        )}
      </div>
    </Modal>
  )
}
