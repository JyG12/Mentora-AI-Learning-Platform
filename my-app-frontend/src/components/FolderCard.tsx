import { textOn } from '../lib/eventColors'
import { darkenColor } from '../lib/format'
import type { Classroom, ModTab } from '../types'
import { ModuleIcon } from './moduleIcons'
import './FolderCard.css'

const PAPER_W = [92, 104, 116]
const PAPER_H = [80, 86, 92]

export default function FolderCard({
  classroom,
  onOpen,
}: {
  classroom: Classroom
  onOpen: (id: string, tab: ModTab) => void
}) {
  const back = darkenColor(classroom.color, 0.2)

  // One click anywhere on the card goes straight into the module.
  const enter = () => onOpen(classroom.id, 'materials')

  return (
    <div className="if-wrap">
      <div
        className="if-folder"
        role="button"
        tabIndex={0}
        aria-label={`Open ${classroom.name}`}
        onClick={enter}
        onKeyDown={(e) => {
          if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault()
            enter()
          }
        }}
      >
        <div className="if-tab" style={{ background: back }} />
        <div className="if-back" style={{ background: back }} />

        {[0, 1, 2].map((i) => (
          <div
            key={i}
            className="if-paper"
            style={{
              width: PAPER_W[i],
              height: PAPER_H[i],
              background: darkenColor('#ffffff', 0.1 - i * 0.05),
            }}
          >
            <div className="lines">
              <i style={{ width: '75%' }} />
              <i style={{ width: '50%' }} />
              <i style={{ width: '65%' }} />
            </div>
          </div>
        ))}

        <div className="if-flap left" style={{ background: classroom.color }} />
        <div className="if-flap right" style={{ background: classroom.color }} />
        {/* Over both flaps rather than inside one: each flap is clipped to its
            own half, which cut the front of the code off. */}
        <span className="if-label" style={{ color: textOn(classroom.color) }}>
          <ModuleIcon name={classroom.icon} className="if-icon" aria-hidden="true" />
          {classroom.code}
        </span>
      </div>

      <div className="if-meta">
        <div className="nm link" onClick={enter}>
          {classroom.name}
        </div>
      </div>
    </div>
  )
}
