// Geometry for the week and day grids: where an event sits, how overlapping
// events share a column, and which slot a pointer is over.
//
// Events are absolutely positioned by minute rather than dropped into hour
// cells, so a 09:30-10:45 block is drawn 09:30-10:45. Overlapping events are
// laid out side by side, the way a calendar does when two things clash:
// `layoutColumns` groups events that touch, assigns each a column within the
// group, and tells it how many columns the group has.
import type { CalEvent } from '../types'

export const MINUTE = 60_000

export type Geo = {
  /** Pixels per hour. */
  hourHeight: number
  /** Minutes a click or drag snaps to. */
  slotMinutes: number
}

export const GEO: Geo = { hourHeight: 56, slotMinutes: 30 }
export const DAY_HEIGHT = GEO.hourHeight * 24
/** Shortest an event is drawn, so a 10-minute one is still clickable. */
export const MIN_EVENT_PX = 18

export type Laid = { ev: CalEvent; col: number; cols: number; start: number; end: number }

/** Minutes past local midnight for an event's start on its own day. */
export function startMinutes(ev: CalEvent): number {
  const [h, m] = ev.time.split(':').map(Number)
  return (h || 0) * 60 + (m || 0)
}

/** Minutes past the event's day's midnight when it ends, capped at the day's end. */
export function endMinutes(ev: CalEvent): number {
  const start = startMinutes(ev)
  if (!ev.ends) return Math.min(24 * 60, start + 60)
  const minutes = Math.round((ev.ends - ev.date) / MINUTE)
  return Math.max(start + 15, Math.min(24 * 60, minutes))
}

export function layoutColumns(events: CalEvent[]): Laid[] {
  const items = events
    .map((ev) => ({ ev, start: startMinutes(ev), end: endMinutes(ev), col: 0, cols: 1 }))
    .sort((a, b) => a.start - b.start || b.end - a.end)
  let i = 0
  while (i < items.length) {
    // A cluster: every event that overlaps the running span of the group.
    let groupEnd = items[i].end
    let j = i + 1
    const group = [items[i]]
    while (j < items.length && items[j].start < groupEnd) {
      group.push(items[j])
      groupEnd = Math.max(groupEnd, items[j].end)
      j++
    }
    // First column whose last event has finished, else a new one.
    const colEnd: number[] = []
    for (const it of group) {
      let chosen = -1
      for (let k = 0; k < colEnd.length; k++) {
        if (it.start >= colEnd[k]) {
          chosen = k
          colEnd[k] = it.end
          break
        }
      }
      if (chosen === -1) {
        colEnd.push(it.end)
        chosen = colEnd.length - 1
      }
      it.col = chosen
    }
    for (const it of group) it.cols = colEnd.length
    i = j
  }
  return items
}

export const topFor = (minutes: number, geo: Geo = GEO): number => (minutes / 60) * geo.hourHeight

/** Pixels from the top of the grid -> minutes, snapped to the slot. */
export function minutesAt(px: number, geo: Geo = GEO): number {
  const raw = (px / geo.hourHeight) * 60
  const snapped = Math.round(raw / geo.slotMinutes) * geo.slotMinutes
  return Math.max(0, Math.min(24 * 60 - geo.slotMinutes, snapped))
}

export function timeLabel(minutes: number): string {
  const capped = Math.max(0, Math.min(24 * 60 - 1, minutes))
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${pad(Math.floor(capped / 60))}:${pad(capped % 60)}`
}
