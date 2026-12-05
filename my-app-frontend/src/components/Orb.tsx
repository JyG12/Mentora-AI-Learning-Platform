import type { CSSProperties } from 'react'
import './Orb.css'

/** Protege's aurora orb. `size` drives the whole thing through a CSS var. */
export default function Orb({ size = 72, style }: { size?: number; style?: CSSProperties }) {
  return (
    <div className="orb" style={{ ['--s' as string]: size + 'px', ...style }}>
      <div className="orb-glow" />
      <svg className="orb-face" viewBox="0 0 100 100">
        <path d="M28 40 Q36 26 44 38" />
        <path d="M56 38 Q64 26 72 40" />
        <circle cx="37" cy="52" r="3.2" />
        <circle cx="63" cy="52" r="3.2" />
        <path d="M50 46 L50 62 L58 62" />
      </svg>
    </div>
  )
}
