// What colour a calendar event is drawn in.
//
// An event's colour is its own setting, separate from its type, stored as an
// id from "1" to "24".
//
// "1" to "11" are Google Calendar's colorIds: the only colours Google can show
// on an event, synced with Google both ways. The hexes are Google's, so such
// an event looks the same in both calendars.
//
// "12" to "24" are our own ids for the rest of Google's 24-colour palette.
// The backend keeps the exact id and sends Google the nearest of its eleven,
// so such an event is the picked colour here and the stand-in over there.
//
// An event with no colour (null) is drawn in its type's colour instead.
import type { CalEvent, ColorId, EventType, GoogleColorId } from '../types'

export type EventColor<Id extends ColorId = ColorId> = { id: Id; name: string; hex: string }

export const GOOGLE_COLORS: EventColor<GoogleColorId>[] = [
  { id: '1', name: 'Lavender', hex: '#7986cb' },
  { id: '2', name: 'Sage', hex: '#33b679' },
  { id: '3', name: 'Grape', hex: '#8e24aa' },
  { id: '4', name: 'Flamingo', hex: '#e67c73' },
  { id: '5', name: 'Banana', hex: '#f6bf26' },
  { id: '6', name: 'Tangerine', hex: '#f4511e' },
  { id: '7', name: 'Peacock', hex: '#039be5' },
  { id: '8', name: 'Graphite', hex: '#616161' },
  { id: '9', name: 'Blueberry', hex: '#3f51b5' },
  { id: '10', name: 'Basil', hex: '#0b8043' },
  { id: '11', name: 'Tomato', hex: '#d50000' },
]

/** The colours Google cannot show on an event. */
export const EXTRA_COLORS: EventColor<Exclude<ColorId, GoogleColorId>>[] = [
  { id: '12', name: 'Radicchio', hex: '#ad1457' },
  { id: '13', name: 'Cherry Blossom', hex: '#d81b60' },
  { id: '14', name: 'Pumpkin', hex: '#ef6c00' },
  { id: '15', name: 'Mango', hex: '#f09300' },
  { id: '16', name: 'Pistachio', hex: '#7cb342' },
  { id: '17', name: 'Avocado', hex: '#c0ca33' },
  { id: '18', name: 'Eucalyptus', hex: '#009688' },
  { id: '19', name: 'Cobalt', hex: '#4285f4' },
  { id: '20', name: 'Citron', hex: '#e4c441' },
  { id: '21', name: 'Wisteria', hex: '#b39ddb' },
  { id: '22', name: 'Amethyst', hex: '#9e69af' },
  { id: '23', name: 'Birch', hex: '#a79b8e' },
  { id: '24', name: 'Cocoa', hex: '#795548' },
]

const HEX_BY_ID = new Map<ColorId, string>(
  [...GOOGLE_COLORS, ...EXTRA_COLORS].map((c) => [c.id, c.hex]),
)

export const isColorId = (v: unknown): v is ColorId =>
  typeof v === 'string' && HEX_BY_ID.has(v as ColorId)

/** The colour an event with no colour of its own gets, per type. */
export const TYPE_COLOR: Record<EventType, string> = {
  Lecture: '#aadde6',
  Tutorial: '#eadff5',
  Lab: '#c9e7c4',
  Quiz: '#f9c89b',
  Exam: '#f5d67b',
  Deadline: '#f5b3b5',
  Revision: '#ccf24f',
}

const INK = '#181818'

/** Relative luminance of a #rrggbb colour, per WCAG. */
function luminance(hex: string): number {
  const n = parseInt(hex.slice(1), 16)
  const [r, g, b] = [(n >> 16) & 255, (n >> 8) & 255, n & 255].map((v) => {
    const c = v / 255
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4
  })
  return 0.2126 * r + 0.7152 * g + 0.0722 * b
}

/** Dark text or white, whichever reads better on the background. Several of
 *  Google's colours (Grape, Blueberry, Basil, Tomato...) are too dark for ink. */
export function textOn(hex: string): string {
  const l = luminance(hex)
  const onWhite = 1.05 / (l + 0.05)
  const onInk = (l + 0.05) / (luminance(INK) + 0.05)
  return onWhite > onInk ? '#fff' : INK
}

/** Background and text colour for an event's chip or dot. */
export function eventColor(
  ev: Pick<CalEvent, 'type' | 'color'>,
  moduleColor?: string
): { bg: string; fg: string } {
  // The event's own colour, else its module's folder colour, else its type's.
  const bg = (ev.color && HEX_BY_ID.get(ev.color)) || moduleColor || TYPE_COLOR[ev.type]
  return { bg, fg: textOn(bg) }
}
