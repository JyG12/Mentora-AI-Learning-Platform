// The mascot beside the greeting on Home, picked in Settings and stored on the
// profile as "<mascot>:<colour>" (auth.py MASCOTS / MASCOT_COLORS). Unset is
// the orb on lime, which is what Home always showed.
import type { ReactNode } from 'react'
import Blob from './Blob'
import { DogIcon } from './icons'
import type { Gear } from './MascotGear'
import Lion, { type LionMood } from './Lion'
import Orb from './Orb'
import './Mascot.css'

const INK = '#161616'

/** A face drawn like DogIcon: white fill, dark line, on a 24px grid. */
function face(parts: ReactNode) {
  return function Face({ size }: { size: number }) {
    return (
      <svg viewBox="0 0 24 24" width={size} height={size} aria-hidden="true">
        <g fill="#fff" stroke={INK} strokeWidth={1.5} strokeLinecap="round" strokeLinejoin="round">
          {parts}
        </g>
      </svg>
    )
  }
}

const eyes = (y: number, gap = 3) => (
  <>
    <circle cx={12 - gap} cy={y} r="1" fill={INK} stroke="none" />
    <circle cx={12 + gap} cy={y} r="1" fill={INK} stroke="none" />
  </>
)

const Cat = face(
  <>
    <path d="M5 10V3l4.5 3.5h5L19 3v7c0 5-3 9-7 9s-7-4-7-9z" />
    {eyes(11.5)}
    <path d="M11 14.5h2l-1 1.2zM12 15.7v1M9 16.5c1 .8 2 .6 3 0 1 .6 2 .8 3 0" fill="none" />
    <path d="M2.5 13 7 13.5M2.5 16 7 15M21.5 13 17 13.5M21.5 16 17 15" fill="none" />
  </>
)

const Owl = face(
  <>
    <path d="M5 6 7.5 3.5 10 6h4l2.5-2.5L19 6v8c0 4-3 7-7 7s-7-3-7-7z" />
    <circle cx="9" cy="10.5" r="2.6" />
    <circle cx="15" cy="10.5" r="2.6" />
    {eyes(10.5, 3)}
    <path d="m11 13 1 2 1-2z" fill="#f5d67b" />
    <path d="M9 18.5c1.8 1 4.2 1 6 0" fill="none" />
  </>
)

const Fox = face(
  <>
    <path d="M3 4l5 3h8l5-3-2 9c-1 4-4 7-7 7s-6-3-7-7z" fill="#f4a261" />
    <path d="M6.5 13c1.5 0 3.5 1 5.5 3.5 2-2.5 4-3.5 5.5-3.5-1 3.8-3.2 6-5.5 6s-4.5-2.2-5.5-6z" />
    {eyes(11)}
    <circle cx="12" cy="16" r="0.9" fill={INK} stroke="none" />
  </>
)

const Bear = face(
  <>
    <circle cx="6" cy="6" r="2.6" />
    <circle cx="18" cy="6" r="2.6" />
    <circle cx="12" cy="13" r="8" />
    {eyes(11.5)}
    <ellipse cx="12" cy="15.5" rx="3" ry="2.2" />
    <path d="M11 14.8h2l-1 1z" fill={INK} />
  </>
)

export const MASCOTS: Array<{ id: string; label: string }> = [
  { id: 'orb', label: 'Orb' },
  { id: 'lion', label: 'Lion' },
  { id: 'dog', label: 'Dog' },
  { id: 'cat', label: 'Cat' },
  { id: 'owl', label: 'Owl' },
  { id: 'fox', label: 'Fox' },
  { id: 'bear', label: 'Bear' },
  { id: 'blob', label: 'Blob' },
]

export const MASCOT_COLORS: Array<{ id: string; label: string; hex: string }> = [
  { id: 'lime', label: 'Lime', hex: '#ccf24f' },
  { id: 'teal', label: 'Teal', hex: '#aadde6' },
  { id: 'yellow', label: 'Yellow', hex: '#f5d67b' },
  { id: 'white', label: 'White', hex: '#ffffff' },
  { id: 'lilac', label: 'Lilac', hex: '#cdbdf5' },
]

/** "lion:teal" -> its parts, falling back to the orb on lime. */
export function parseMascot(value?: string | null): { name: string; color: string } {
  const [name, color] = (value || '').split(':')
  return {
    name: MASCOTS.some((m) => m.id === name) ? name : 'orb',
    color: MASCOT_COLORS.some((c) => c.id === color) ? color : 'lime',
  }
}

export const mascotHex = (color: string) => MASCOT_COLORS.find((c) => c.id === color)?.hex ?? '#ccf24f'

/** Just the figure, `size` px across; the coloured circle behind is the caller's. */
export default function Mascot({
  name,
  size,
  color = '#ccf24f',
  gear,
}: {
  name: string
  size: number
  /** The blob's body colour; the others take theirs from the circle. */
  color?: string
  /** What the blob is wearing (the others wear theirs around the circle). */
  gear?: Gear | null
}) {
  switch (name) {
    case 'blob':
      return <Blob size={size} color={color} gear={gear} />
    case 'lion':
      return <Lion size={size} still />
    case 'dog':
      return <DogIcon width={size} height={size} />
    case 'cat':
      return <Cat size={size} />
    case 'owl':
      return <Owl size={size} />
    case 'fox':
      return <Fox size={size} />
    case 'bear':
      return <Bear size={size} />
    default:
      return <Orb size={size} />
  }
}

/** The mascot on its coloured circle, `box` px across, as on Home. With a
 *  `mood` it acts it out (Mentora AI's chat): the lion has its own talking
 *  and thinking faces, the others bob while talking and tilt while thinking. */
export function MascotFace({
  value,
  box,
  mood,
  hex,
  gear,
}: {
  value?: string | null
  box: number
  mood?: LionMood
  /** A colour from the mascot shop, in place of the profile's. */
  hex?: string
  /** What the blob wears; ignored by the other mascots. */
  gear?: Gear | null
}) {
  const { name, color } = parseMascot(value)
  // The orb glows past its edge and the lion has a mane, so each takes its own share.
  const size = Math.round(box * (name === 'orb' ? 0.74 : name === 'lion' ? 0.86 : name === 'blob' ? 0.9 : 0.63))
  const fill = hex ?? mascotHex(color)
  return (
    <span
      className={`mascot-face m-${color}${name === 'blob' ? ' m-blob' : ''}${mood ? ` mood-${mood}` : ''}`}
      // The blob is its colour, so its circle is a pale wash of it.
      style={{ width: box, height: box, background: name === 'blob' ? `color-mix(in srgb, ${fill} 28%, #fffdf6)` : fill }}
    >
      {name === 'lion' && mood ? (
        <Lion mood={mood} size={size} />
      ) : (
        <span className="mascot-fig">
          <Mascot name={name} size={size} color={fill} gear={gear} />
        </span>
      )}
    </span>
  )
}

/* The sidebar follows the mascot's colour: a deep shade of it behind the
   icons, and the colour itself on the open page's button. Every mascot
   colour is a light one so the two always contrast. */
const RAIL_TONES: Record<string, { bg: string; active: string; activeInk: string }> = {
  lime: { bg: '#2b3a12', active: '#ccf24f', activeInk: '#161616' },
  teal: { bg: '#12393f', active: '#aadde6', activeInk: '#161616' },
  yellow: { bg: '#3d3210', active: '#f5d67b', activeInk: '#161616' },
  white: { bg: '#1f1f1f', active: '#ffffff', activeInk: '#161616' },
  lilac: { bg: '#2a1f4a', active: '#cdbdf5', activeInk: '#161616' },
}

/** CSS variables for the sidebar (components/Rail.css) from the chosen mascot. */
export function railTone(value?: string | null): Record<string, string> {
  const tone = RAIL_TONES[parseMascot(value).color]
  return { '--rail-bg': tone.bg, '--rail-active': tone.active, '--rail-active-ink': tone.activeInk }
}
