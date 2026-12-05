// The mascot as focus blocks shape it: wearing what was bought in the shop
// (components/MascotGear.tsx, shop.py), and dimmed and dozing while sleepy --
// a block was given up since the last one finished -- until the next block
// is finished.
//
// The gear is drawn around the coloured circle rather than on the face, so it
// fits every mascot the student can pick. A background is drawn only where
// the caller has room for one (`scene`).
import type { CSSProperties } from 'react'
import type { MascotGrowth } from '../lib/focus'
import { BACKGROUNDS, GEAR_COLORS, Hat, HeldItem, NeckItem, type Gear } from './MascotGear'
import { MascotFace, parseMascot } from './Mascot'
import './GrowingMascot.css'

export default function GrowingMascot({
  value,
  box,
  growth,
  gear,
  scene = false,
  showLevel = false,
}: {
  /** The profile's "<mascot>:<colour>". */
  value?: string | null
  box: number
  /** Null until the focus stats have loaded: the plain mascot. */
  growth: Pick<MascotGrowth, 'level' | 'sleepy'> | null
  /** What it is wearing; the student's own comes with `growth`. */
  gear?: Gear | null
  /** Draw the background scene, if one is worn. */
  scene?: boolean
  showLevel?: boolean
}) {
  const worn = gear ?? (growth as MascotGrowth | null)?.gear ?? {}
  const background = scene && worn.background ? BACKGROUNDS[worn.background] : null
  const blob = parseMascot(value).name === 'blob'

  return (
    <span
      className={`growing-mascot${growth?.sleepy ? ' sleepy' : ''}${background ? ' has-scene' : ''}`}
      style={{ width: box, height: box, '--gm-box': `${box}px` } as CSSProperties}
    >
      {background && <span className="gm-scene">{background}</span>}
      <MascotFace value={value} box={box} hex={worn.color ? GEAR_COLORS[worn.color] : undefined} gear={worn} />
      {/* The blob wears its own (Blob.tsx); the rest wear theirs around the circle. */}
      {!blob && worn.neck && <NeckItem id={worn.neck} />}
      {!blob && worn.hat && <Hat id={worn.hat} />}
      {!blob && worn.held && <HeldItem id={worn.held} />}
      {growth?.sleepy && (
        <span className="gm-zz" aria-label="Sleepy">
          z<small>z</small>
        </span>
      )}
      {showLevel && growth && <span className="gm-level">Lv {growth.level}</span>}
    </span>
  )
}
