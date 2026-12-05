import './Lion.css'

export type LionMood = 'idle' | 'talking' | 'thinking'

/**
 * The Protege classmate: a lion cub in NTU blue and red who asks the
 * questions. Drawn here rather than taken from the university's crest, so it
 * can blink and talk. `talking` moves its mouth while a question types in,
 * `thinking` looks up while an answer is being marked. Motion stops for
 * anyone who has asked their system for less of it.
 */
export default function Lion({ mood = 'idle', size = 160, still = false }: { mood?: LionMood; size?: number; still?: boolean }) {
  return (
    <svg
      className={`lion ${mood}${still ? ' still' : ''}`}
      width={size}
      height={size}
      viewBox="0 0 200 200"
      role="img"
      aria-label={mood === 'talking' ? 'The lion is asking you a question' : mood === 'thinking' ? 'The lion is thinking' : 'The lion'}
    >
      <g className="lion-body">
        {/* Mane: a ring of tufts, darker behind lighter. */}
        <g className="lion-mane">
          {Array.from({ length: 14 }, (_, i) => (
            <ellipse key={`d${i}`} cx="100" cy="38" rx="20" ry="30" fill="#c9771f" transform={`rotate(${i * (360 / 14)} 100 96)`} />
          ))}
          {Array.from({ length: 14 }, (_, i) => (
            <ellipse
              key={`l${i}`}
              cx="100"
              cy="46"
              rx="16"
              ry="24"
              fill="#e9a23b"
              transform={`rotate(${i * (360 / 14) + 360 / 28} 100 96)`}
            />
          ))}
        </g>
        {/* Ears */}
        <circle cx="62" cy="58" r="15" fill="#f2c56d" />
        <circle cx="62" cy="58" r="8" fill="#e19a52" />
        <circle cx="138" cy="58" r="15" fill="#f2c56d" />
        <circle cx="138" cy="58" r="8" fill="#e19a52" />
        {/* Face */}
        <ellipse cx="100" cy="100" rx="46" ry="44" fill="#f6d17f" />
        {/* Brows: lift while thinking */}
        <g className="lion-brows" stroke="#7a4a1c" strokeWidth="4" strokeLinecap="round" fill="none">
          <path d="M72 78 Q80 72 88 77" />
          <path d="M112 77 Q120 72 128 78" />
        </g>
        {/* Eyes */}
        <g className="lion-eyes" fill="#1b1b1b">
          <ellipse cx="81" cy="92" rx="6" ry="7.5" />
          <ellipse cx="119" cy="92" rx="6" ry="7.5" />
          <circle cx="83" cy="89" r="2" fill="#fff" />
          <circle cx="121" cy="89" r="2" fill="#fff" />
        </g>
        {/* Muzzle */}
        <ellipse cx="88" cy="116" rx="15" ry="12" fill="#fde9c2" />
        <ellipse cx="112" cy="116" rx="15" ry="12" fill="#fde9c2" />
        <path d="M92 104 L108 104 Q100 115 92 104 Z" fill="#5b3620" strokeLinejoin="round" />
        {/* Mouth: a smile at rest, opening and closing while it talks. */}
        <path className="lion-smile" d="M88 126 Q100 135 112 126" stroke="#5b3620" strokeWidth="3.5" fill="none" strokeLinecap="round" />
        <ellipse className="lion-mouth" cx="100" cy="129" rx="9" ry="8" fill="#7d2331" />
        {/* Collar in NTU blue, with a red tag */}
        <path d="M60 140 Q100 162 140 140 L136 152 Q100 172 64 152 Z" fill="#0b2478" />
        <circle cx="100" cy="160" r="7" fill="#e0212e" />
      </g>
      {/* Thinking dots */}
      <g className="lion-dots" fill="#0b2478">
        <circle cx="150" cy="40" r="5" />
        <circle cx="166" cy="28" r="6" />
        <circle cx="184" cy="14" r="7" />
      </g>
    </svg>
  )
}
