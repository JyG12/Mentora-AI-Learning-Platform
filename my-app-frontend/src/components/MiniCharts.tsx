// Tiny inline charts for the stat tiles: hand-drawn SVG, no library, so they
// cost nothing to load and match the tiles' colours. Each is sized by its
// container and scales with the viewBox.

/** A ring showing a 0-100 value, the way a progress donut does. */
export function Ring({ value, color = '#ccf24f', size = 44 }: { value: number; color?: string; size?: number }) {
  const r = 17
  const c = 2 * Math.PI * r
  const pct = Math.max(0, Math.min(100, value))
  return (
    <svg className="mini-chart ring" viewBox="0 0 44 44" width={size} height={size} aria-hidden="true">
      <circle cx="22" cy="22" r={r} fill="none" stroke="#efede3" strokeWidth="6" />
      <circle
        cx="22"
        cy="22"
        r={r}
        fill="none"
        stroke={color}
        strokeWidth="6"
        strokeLinecap="round"
        strokeDasharray={`${(pct / 100) * c} ${c}`}
        transform="rotate(-90 22 22)"
      />
      <text x="22" y="26" textAnchor="middle" fontSize="11" fontWeight="700" fill="#181818">
        {Math.round(pct)}
      </text>
    </svg>
  )
}

/** One bar a day, scaled to the busiest day; today is the last bar. */
export function Bars({ values: given, color = '#aadde6', height = 36 }: { values: number[]; color?: string; height?: number }) {
  // Before the data lands there is nothing to draw; a flat row keeps the tile's shape.
  const values = given.length ? given : Array<number>(7).fill(0)
  const max = Math.max(1, ...values)
  const w = 6
  const gap = 3
  const width = values.length * (w + gap) - gap
  return (
    <svg className="mini-chart bars" viewBox={`0 0 ${width} ${height}`} width={width} height={height} aria-hidden="true">
      {values.map((v, i) => {
        const h = v ? Math.max(3, (v / max) * height) : 2
        return (
          <rect
            key={i}
            x={i * (w + gap)}
            y={height - h}
            width={w}
            height={h}
            rx="2"
            fill={i === values.length - 1 ? '#181818' : v ? color : '#e6e4d9'}
          />
        )
      })}
    </svg>
  )
}

/** A line through the values, filled underneath. */
export function Sparkline({ values: given, color = '#1f9d57', height = 36 }: { values: number[]; color?: string; height?: number }) {
  const values = given.length > 1 ? given : [0, 0]
  const width = 120
  const max = Math.max(1, ...values)
  const step = values.length > 1 ? width / (values.length - 1) : width
  const points = values.map((v, i) => [i * step, height - 2 - (v / max) * (height - 6)] as const)
  const path = points.map(([x, y], i) => `${i ? 'L' : 'M'}${x.toFixed(1)},${y.toFixed(1)}`).join(' ')
  const area = `${path} L${width},${height} L0,${height} Z`
  return (
    <svg className="mini-chart spark" viewBox={`0 0 ${width} ${height}`} width={width} height={height} aria-hidden="true">
      <path d={area} fill={color} opacity="0.18" />
      <path d={path} fill="none" stroke={color} strokeWidth="2" strokeLinejoin="round" strokeLinecap="round" />
      {points.length > 0 && (
        <circle cx={points[points.length - 1][0]} cy={points[points.length - 1][1]} r="2.6" fill="#181818" />
      )}
    </svg>
  )
}
