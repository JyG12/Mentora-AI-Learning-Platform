// Drawings of everything the mascot shop sells (the backend's shop.py has the
// catalogue and prices; an item id there must have a drawing here). Each is
// drawn around the coloured circle rather than on the face, so it fits every
// mascot: hats on top, neck items over the bottom edge, a held item at the
// bottom right, and a scene behind.
import type { ReactNode } from 'react'

const INK = '#161616'

export type GearSlot = 'hat' | 'neck' | 'held' | 'background' | 'color' | 'eyes' | 'mouth' | 'outfit' | 'face'
export type Gear = Partial<Record<GearSlot, string>>

/** The shop's colours for the circle, in place of the profile's. */
export const GEAR_COLORS: Record<string, string> = {
  coral: '#ffb4a2',
  mint: '#bdf0d2',
  rose: '#f7c1d9',
  gold: '#f3cf5a',
}

export type Art = { vb: string; body: ReactNode }
const svg = (vb: string, body: ReactNode): Art => ({ vb, body })
const draw = (art: Art) => (
  <svg viewBox={art.vb} aria-hidden="true">
    {art.body}
  </svg>
)

export const HATS: Record<string, Art> = {
  cap: svg(
    '0 0 48 30',
    <>
      <path d="M24 2 46 11 24 20 2 11z" fill={INK} />
      <path d="M12 15v7c0 3 5.5 5 12 5s12-2 12-5v-7l-12 5z" fill={INK} />
      <path d="M44 12v9" stroke="#f5d67b" strokeWidth="2" strokeLinecap="round" />
      <circle cx="44" cy="22" r="2.2" fill="#f5d67b" />
    </>
  ),
  beanie: svg(
    '0 0 48 32',
    <>
      <circle cx="24" cy="5" r="4" fill="#fff" stroke={INK} strokeWidth="1.6" />
      <path d="M7 24C7 13 14.5 7 24 7s17 6 17 17z" fill="#e5484d" stroke={INK} strokeWidth="1.6" strokeLinejoin="round" />
      <rect x="5" y="22" width="38" height="8" rx="3" fill="#f6f1e7" stroke={INK} strokeWidth="1.6" />
      <path d="M12 22v8M18 22v8M24 22v8M30 22v8M36 22v8" stroke={INK} strokeWidth="1" opacity="0.35" />
    </>
  ),
  party: svg(
    '0 0 40 44',
    <>
      <path d="M20 4 33 40H7z" fill="#aadde6" stroke={INK} strokeWidth="1.6" strokeLinejoin="round" />
      <path d="M14.5 20 25.5 20M11.5 30h17" stroke="#e5484d" strokeWidth="3" strokeLinecap="round" />
      <circle cx="20" cy="4" r="3.5" fill="#f5c518" stroke={INK} strokeWidth="1.4" />
    </>
  ),
  wizard: svg(
    '0 0 48 46',
    <>
      <path d="M26 2c-7 8-11 22-12 36h22C34 26 31 14 26 2z" fill="#5b4bb7" stroke={INK} strokeWidth="1.6" strokeLinejoin="round" />
      <ellipse cx="24" cy="39" rx="22" ry="5" fill="#5b4bb7" stroke={INK} strokeWidth="1.6" />
      <path d="m22 18 1 2.4 2.5.3-1.9 1.6.6 2.5-2.2-1.4-2.2 1.4.6-2.5-1.9-1.6 2.5-.3zM28 28l.7 1.6 1.7.2-1.3 1.1.4 1.7-1.5-.9-1.5.9.4-1.7-1.3-1.1 1.7-.2z" fill="#f5c518" />
    </>
  ),
  crown: svg(
    '0 0 48 30',
    <>
      <path d="M5 26 3 7l11 9L24 3l10 13 11-9-2 19z" fill="#f5c518" stroke={INK} strokeWidth="1.6" strokeLinejoin="round" />
      <circle cx="24" cy="18" r="2.6" fill="#e5484d" stroke={INK} strokeWidth="1.2" />
      <circle cx="13" cy="20" r="1.8" fill="#aadde6" stroke={INK} strokeWidth="1" />
      <circle cx="35" cy="20" r="1.8" fill="#aadde6" stroke={INK} strokeWidth="1" />
    </>
  ),
}

export const NECK: Record<string, Art> = {
  scarf: svg(
    '0 0 60 30',
    <>
      <path d="M4 6c16 7 36 7 52 0v9C40 22 20 22 4 15z" fill="#e5484d" stroke={INK} strokeWidth="1.6" strokeLinejoin="round" />
      <path d="M38 15l2 13h8l-2-15" fill="#e5484d" stroke={INK} strokeWidth="1.6" strokeLinejoin="round" />
      <path d="M14 10.5v8M24 12v8.5M34 12v8.5M44 10.5v8M40.5 20h6.5" stroke="#fff" strokeWidth="2.4" />
    </>
  ),
  bowtie: svg(
    '0 0 40 22',
    <>
      <path d="M20 11 4 3v16zM20 11l16-8v16z" fill="#e5484d" stroke={INK} strokeWidth="1.6" strokeLinejoin="round" />
      <rect x="16" y="7" width="8" height="8" rx="2.5" fill="#c6303a" stroke={INK} strokeWidth="1.6" />
    </>
  ),
  medal: svg(
    '0 0 40 40',
    <>
      <path d="M8 2l10 20M32 2 22 22" stroke="#3b6fd8" strokeWidth="6" />
      <circle cx="20" cy="28" r="10" fill="#f5c518" stroke={INK} strokeWidth="1.6" />
      <path d="m20 22 1.8 3.7 4 .6-2.9 2.8.7 4-3.6-1.9-3.6 1.9.7-4-2.9-2.8 4-.6z" fill="#fff4c2" />
    </>
  ),
}

export const HELD: Record<string, Art> = {
  book: svg(
    '0 0 32 26',
    <>
      <path d="M3 4c5-2 9-1 13 2v18c-4-3-8-4-13-2z" fill="#fff" stroke={INK} strokeWidth="1.6" strokeLinejoin="round" />
      <path d="M29 4c-5-2-9-1-13 2v18c4-3 8-4 13-2z" fill="#aadde6" stroke={INK} strokeWidth="1.6" strokeLinejoin="round" />
      <path d="M6 9c2.5-.6 5-.3 7 .8M6 13c2.5-.6 5-.3 7 .8" stroke={INK} strokeWidth="1.1" strokeLinecap="round" fill="none" />
    </>
  ),
  coffee: svg(
    '0 0 32 32',
    <>
      <path d="M11 3c-2 2 2 3 0 5M17 3c-2 2 2 3 0 5" stroke={INK} strokeWidth="1.3" strokeLinecap="round" fill="none" opacity="0.6" />
      <path d="M5 11h20l-2 17H7z" fill="#fff" stroke={INK} strokeWidth="1.6" strokeLinejoin="round" />
      <path d="M25 14c4 0 4 7-1 7" stroke={INK} strokeWidth="1.6" fill="none" />
      <rect x="6" y="16" width="18" height="6" fill="#b5805a" />
    </>
  ),
  pencil: svg(
    '0 0 32 32',
    <>
      <path d="M6 26 22 4l5 4-16 22-6 2z" fill="#f5c518" stroke={INK} strokeWidth="1.6" strokeLinejoin="round" />
      <path d="M22 4l5 4 1.5-2c.8-1.1.5-2.6-.6-3.4l-.9-.7c-1.1-.8-2.6-.5-3.4.6z" fill="#f2a1b3" stroke={INK} strokeWidth="1.6" />
      <path d="M6 26l5 4-6 2z" fill={INK} />
    </>
  ),
}

/** A scene filling a square, drawn behind the circle. */
const SCENES: Record<string, Art> = {
  library: svg(
    '0 0 100 100',
    <>
      <rect width="100" height="100" fill="#efe2c8" />
      {[18, 50, 82].map((y) => (
        <rect key={y} x="0" y={y} width="100" height="4" fill="#9a6b43" />
      ))}
      {[
        [4, '#e5484d'], [12, '#3b6fd8'], [19, '#2fb36b'], [27, '#f5c518'], [66, '#5b4bb7'], [74, '#e5484d'], [82, '#3b6fd8'], [90, '#f5a35c'],
      ].map(([x, c]) => (
        <g key={x as number}>
          <rect x={x as number} y="4" width="7" height="14" fill={c as string} />
          <rect x={(x as number) + 2} y="68" width="7" height="14" fill={c as string} opacity="0.85" />
        </g>
      ))}
    </>
  ),
  night: svg(
    '0 0 100 100',
    <>
      <defs>
        <linearGradient id="gm-night" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#1d2350" />
          <stop offset="1" stopColor="#4a3f8f" />
        </linearGradient>
      </defs>
      <rect width="100" height="100" fill="url(#gm-night)" />
      <path d="M84 8a10 10 0 1 0 8 15 8 8 0 1 1-8-15z" fill="#fff4c2" />
      {[[10, 12], [28, 6], [46, 16], [14, 40], [90, 44], [8, 74], [92, 80], [70, 10]].map(([x, y]) => (
        <circle key={`${x}-${y}`} cx={x} cy={y} r="1.3" fill="#fff" />
      ))}
    </>
  ),
  beach: svg(
    '0 0 100 100',
    <>
      <rect width="100" height="100" fill="#bfe6f5" />
      <circle cx="82" cy="16" r="9" fill="#ffd166" />
      <rect y="62" width="100" height="18" fill="#4fb3d9" />
      <path d="M0 66c8-3 16 3 25 0s16 3 25 0 16 3 25 0 16 3 25 0" stroke="#fff" strokeWidth="2" fill="none" opacity="0.7" />
      <rect y="80" width="100" height="20" fill="#f3d9a4" />
    </>
  ),
  sakura: svg(
    '0 0 100 100',
    <>
      <rect width="100" height="100" fill="#fde7ef" />
      <path d="M0 14c20 4 34 2 50 10M20 17c4 6 4 12 2 18" stroke="#7a4b3a" strokeWidth="3" fill="none" strokeLinecap="round" />
      {[[10, 10], [24, 20], [38, 14], [52, 24], [22, 34], [80, 60], [12, 70], [88, 30], [64, 86]].map(([x, y]) => (
        <circle key={`${x}-${y}`} cx={x} cy={y} r="3.2" fill="#f49ac1" />
      ))}
    </>
  ),
}

export function Hat({ id }: { id: string }) {
  return HATS[id] ? <span className={`gm-hat gm-hat-${id}`}>{draw(HATS[id])}</span> : null
}

export function NeckItem({ id }: { id: string }) {
  return NECK[id] ? <span className={`gm-neck gm-neck-${id}`}>{draw(NECK[id])}</span> : null
}

export function HeldItem({ id }: { id: string }) {
  return HELD[id] ? <span className="gm-held">{draw(HELD[id])}</span> : null
}

/** A scene filling a square, drawn behind the mascot. */
export const BACKGROUNDS: Record<string, ReactNode> = Object.fromEntries(
  Object.entries(SCENES).map(([id, art]) => [id, draw(art)])
)
