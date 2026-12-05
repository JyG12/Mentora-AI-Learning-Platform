// The blob: the one mascot that can be dressed. Drawn in layers on a 100x100
// grid -- body, outfit, cheeks, eyes, mouth, glasses -- with the shop's hats,
// neck items and held items (MascotGear.tsx) placed on it where they fit
// this body, rather than around a circle as for the other mascots.
//
// Only the body sits inside the grid; hats rise above it, so the svg lets
// its content overflow and the circle behind it (Mascot.css .m-blob) does
// not clip.
import { useId, type ReactNode } from 'react'
import { HATS, HELD, NECK, type Art, type Gear } from './MascotGear'

const INK = '#161616'
const PINK = '#ff9db5'

const BODY = 'M50 26C73 26 86 45 86 64C86 82 71 92 50 92C29 92 14 82 14 64C14 45 27 26 50 26Z'
const EYE_Y = 55
const EYE_X = [39, 61]
const MOUTH_Y = 65

/** The parts every blob has when nothing is chosen. */
export const BLOB_DEFAULTS: Gear = { eyes: 'dots', mouth: 'smile' }

const eyePair = (draw: (x: number) => ReactNode) => EYE_X.map((x) => <g key={x}>{draw(x)}</g>)

const shine = (x: number, y: number, r = 1.1) => <circle cx={x} cy={y} r={r} fill="#fff" />

const EYES: Record<string, ReactNode> = {
  dots: eyePair((x) => (
    <>
      <circle cx={x} cy={EYE_Y} r="3.4" fill={INK} />
      {shine(x + 1.1, EYE_Y - 1.2)}
    </>
  )),
  happy: eyePair((x) => <path d={`M${x - 4.5} ${EYE_Y + 1}q4.5-6 9 0`} stroke={INK} strokeWidth="2.6" fill="none" strokeLinecap="round" />),
  round: eyePair((x) => (
    <>
      <circle cx={x} cy={EYE_Y} r="6" fill="#fff" stroke={INK} strokeWidth="1.8" />
      <circle cx={x + 0.8} cy={EYE_Y + 0.6} r="3.3" fill={INK} />
      {shine(x + 2, EYE_Y - 0.8)}
    </>
  )),
  wink: (
    <>
      <circle cx={EYE_X[0]} cy={EYE_Y} r="3.4" fill={INK} />
      {shine(EYE_X[0] + 1.1, EYE_Y - 1.2)}
      <path d={`M${EYE_X[1] - 4.5} ${EYE_Y}h9`} stroke={INK} strokeWidth="2.6" strokeLinecap="round" />
    </>
  ),
  sparkle: eyePair((x) => (
    <>
      <circle cx={x} cy={EYE_Y} r="4.8" fill={INK} />
      {shine(x + 1.6, EYE_Y - 1.8, 1.6)}
      {shine(x - 1.6, EYE_Y + 1.8, 0.8)}
    </>
  )),
  stars: eyePair((x) => (
    <path
      d={`M${x} ${EYE_Y - 5.5}l1.7 3.6 3.9.5-2.9 2.7.8 3.9-3.5-1.9-3.5 1.9.8-3.9-2.9-2.7 3.9-.5z`}
      fill="#f5c518"
      stroke={INK}
      strokeWidth="1.2"
      strokeLinejoin="round"
    />
  )),
}

const MOUTHS: Record<string, ReactNode> = {
  smile: <path d={`M45 ${MOUTH_Y}q5 5 10 0`} stroke={INK} strokeWidth="2.4" fill="none" strokeLinecap="round" />,
  grin: (
    <>
      <path d={`M43.5 ${MOUTH_Y - 1}h13q0 8-6.5 8t-6.5-8z`} fill={INK} />
      <path d={`M47 ${MOUTH_Y + 5}q3-2.6 6 0q-3 2-6 0z`} fill={PINK} />
    </>
  ),
  ooh: <ellipse cx="50" cy={MOUTH_Y + 1} rx="2.8" ry="3.4" fill={INK} />,
  cat: <path d={`M44 ${MOUTH_Y}q3 3.4 6 0q3 3.4 6 0`} stroke={INK} strokeWidth="2.2" fill="none" strokeLinecap="round" />,
  tongue: (
    <>
      <path d={`M51 ${MOUTH_Y + 1}q2.5 6 5 0z`} fill={PINK} stroke={INK} strokeWidth="1.2" />
      <path d={`M44 ${MOUTH_Y}q6 5 12 0`} stroke={INK} strokeWidth="2.4" fill="none" strokeLinecap="round" />
    </>
  ),
}

/** Glasses sit on the eyes, which only the blob has in a known place. */
const FACES: Record<string, ReactNode> = {
  roundglasses: (
    <g fill="#ffffff40" stroke={INK} strokeWidth="2">
      <circle cx={EYE_X[0]} cy={EYE_Y} r="8" />
      <circle cx={EYE_X[1]} cy={EYE_Y} r="8" />
      <path d={`M47 ${EYE_Y}q3-2 6 0`} fill="none" />
    </g>
  ),
  shades: (
    <g stroke={INK} strokeWidth="1.8" strokeLinejoin="round">
      <path d={`M29 ${EYE_Y - 6}h18l-1 7q-1 5-8 5t-8-5z`} fill="#22243a" />
      <path d={`M53 ${EYE_Y - 6}h18l-1 7q-1 5-8 5t-8-5z`} fill="#22243a" />
      <path d={`M47 ${EYE_Y - 4}h6`} fill="none" />
      <path d={`M33 ${EYE_Y - 3.5}l4 0`} stroke="#ffffff99" strokeWidth="1.6" strokeLinecap="round" />
    </g>
  ),
  hearts: (
    <g fill="#ff5c8a" stroke={INK} strokeWidth="1.6" strokeLinejoin="round">
      {EYE_X.map((x) => (
        <path key={x} d={`M${x} ${EYE_Y + 7}l-7.5-7.5a4.4 4.4 0 0 1 7.5-5.2a4.4 4.4 0 0 1 7.5 5.2z`} />
      ))}
      <path d={`M47.5 ${EYE_Y - 2}h5`} fill="none" />
    </g>
  ),
}

type Outfit = { fill: string; sleeves?: string; detail?: ReactNode }

/** Clothes cover the body below this line, clipped to its shape. */
const WAIST = 72

const OUTFITS: Record<string, Outfit> = {
  tee: { fill: '#ffffff', detail: <path d={`M41 ${WAIST}q9 5 18 0`} stroke={INK} strokeWidth="1.4" fill="none" /> },
  stripes: {
    fill: '#f4efe3',
    sleeves: '#e5484d',
    detail: [76, 82, 88].map((y) => <rect key={y} x="0" y={y} width="100" height="3" fill="#e5484d" />),
  },
  hoodie: {
    fill: '#7c8cff',
    detail: (
      <>
        <path d={`M40 ${WAIST}q10 6 20 0`} stroke={INK} strokeWidth="1.4" fill="#6a7af0" />
        <path d="M45 75v7M55 75v7" stroke="#fff" strokeWidth="1.4" strokeLinecap="round" />
        <rect x="39" y="83" width="22" height="8" rx="3" fill="#6a7af0" stroke={INK} strokeWidth="1.2" />
      </>
    ),
  },
  overalls: {
    fill: '#ffffff',
    detail: (
      <>
        <path d="M30 79h40v20H30z" fill="#4a78c2" stroke={INK} strokeWidth="1.2" />
        <path d="M36 72v8M64 72v8" stroke="#4a78c2" strokeWidth="4" />
        <circle cx="36" cy="80" r="1.6" fill="#f5c518" />
        <circle cx="64" cy="80" r="1.6" fill="#f5c518" />
        <rect x="45" y="83" width="10" height="6" rx="1.5" fill="#3c64a8" />
      </>
    ),
  },
  ntu: {
    fill: '#1d2b64',
    detail: (
      <>
        <path d={`M0 ${WAIST}h100v2.6H0z`} fill="#e5484d" />
        <path d="M50 74v22" stroke="#c9cfe6" strokeWidth="1.4" />
        <text x="58" y="85" fontSize="7" fontWeight="700" fill="#fff" fontFamily="system-ui, sans-serif">
          NTU
        </text>
      </>
    ),
  },
  tux: {
    fill: '#1f1f24',
    detail: (
      <>
        <path d={`M41 ${WAIST}l9 18 9-18z`} fill="#fff" />
        <path d={`M45.5 ${WAIST + 2}l4.5 2.5 4.5-2.5v5l-4.5-2.5-4.5 2.5z`} fill="#e5484d" stroke={INK} strokeWidth="0.8" />
        <circle cx="50" cy="83" r="0.9" fill={INK} />
        <circle cx="50" cy="87" r="0.9" fill={INK} />
      </>
    ),
  },
}

/** Where each item goes on this body: x, y and width in the 100 grid. */
const PLACE: Record<string, [number, number, number]> = {
  cap: [27, 7, 46],
  beanie: [25, 4, 50],
  party: [41, -6, 26],
  wizard: [24, -16, 52],
  crown: [31, 9, 38],
  scarf: [22, 66, 56],
  bowtie: [41, 68, 18],
  medal: [42, 66, 16],
  pencil: [78, 66, 22],
  book: [76, 70, 26],
  coffee: [78, 66, 22],
}

function placed(id: string, art: Art | undefined) {
  if (!art) return null
  const [x, y, w] = PLACE[id] ?? [25, 0, 50]
  const [, , vw, vh] = art.vb.split(' ').map(Number)
  return (
    <svg x={x} y={y} width={w} height={(w * vh) / vw} viewBox={art.vb} overflow="visible">
      {art.body}
    </svg>
  )
}

export default function Blob({ size, color, gear }: { size: number; color: string; gear?: Gear | null }) {
  const worn = { ...BLOB_DEFAULTS, ...(gear ?? {}) }
  const outfit = worn.outfit ? OUTFITS[worn.outfit] : undefined
  const arm = outfit?.sleeves ?? outfit?.fill ?? color
  const clip = `blob-${useId().replace(/[^a-zA-Z0-9]/g, '')}`
  return (
    // Framed on the body (x 14-86, y 26-92), so it fills its circle; hats,
    // the held item and the shadow overflow the frame.
    <svg className="blob" viewBox="10 17 80 80" width={size} height={size} overflow="visible" aria-hidden="true">
      <ellipse cx="50" cy="96" rx="25" ry="3.5" fill="#00000014" />
      <ellipse cx="38" cy="92" rx="8" ry="4.2" fill={color} stroke={INK} strokeWidth="2" />
      <ellipse cx="62" cy="92" rx="8" ry="4.2" fill={color} stroke={INK} strokeWidth="2" />
      <ellipse cx="15" cy="72" rx="5" ry="7.5" fill={arm} stroke={INK} strokeWidth="2" transform="rotate(20 15 72)" />
      <ellipse cx="85" cy="72" rx="5" ry="7.5" fill={arm} stroke={INK} strokeWidth="2" transform="rotate(-20 85 72)" />
      <defs>
        <clipPath id={clip}>
          <path d={BODY} />
        </clipPath>
      </defs>
      <path d={BODY} fill={color} />
      {outfit && (
        <g clipPath={`url(#${clip})`}>
          <rect x="0" y={WAIST} width="100" height="40" fill={outfit.fill} />
          {outfit.detail}
          <path d={`M0 ${WAIST}h100`} stroke={INK} strokeWidth="1.6" />
        </g>
      )}
      <path d={BODY} fill="none" stroke={INK} strokeWidth="2.4" />
      <ellipse cx="30" cy={EYE_Y + 8} rx="4.5" ry="2.8" fill={PINK} opacity="0.55" />
      <ellipse cx="70" cy={EYE_Y + 8} rx="4.5" ry="2.8" fill={PINK} opacity="0.55" />
      {EYES[worn.eyes ?? 'dots'] ?? EYES.dots}
      {MOUTHS[worn.mouth ?? 'smile'] ?? MOUTHS.smile}
      {worn.face && FACES[worn.face]}
      {worn.neck && placed(worn.neck, NECK[worn.neck])}
      {worn.hat && placed(worn.hat, HATS[worn.hat])}
      {worn.held && placed(worn.held, HELD[worn.held])}
    </svg>
  )
}
