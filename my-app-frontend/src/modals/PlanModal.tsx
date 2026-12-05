import { useState } from 'react'
import Modal from '../components/Modal'
import type { ScheduleOptions } from '../lib/schedule'

/** How far ahead the planner may go from Home; the backend allows more. */
const MAX_DAYS = 14
const DAY_CHOICES = [3, 7, 14]
/** Block lengths on offer. Null leaves it to the backend, which uses the
 *  student's daily focus goal from registration. */
const BLOCKS: Array<{ minutes: number | null; label: string }> = [
  { minutes: null, label: 'My daily goal' },
  { minutes: 30, label: '30 min' },
  { minutes: 45, label: '45 min' },
  { minutes: 60, label: '1 hour' },
  { minutes: 90, label: '1½ hours' },
  { minutes: 120, label: '2 hours' },
]

type Choices = { days: number; start: number; end: number; block: number | null }

const DEFAULTS: Choices = { days: 14, start: 9, end: 21, block: null }
const STORE_KEY = 'ntu.planChoices'

/** The last run's choices, so the dialog opens as the student left it. */
function loadChoices(): Choices {
  try {
    const saved = JSON.parse(localStorage.getItem(STORE_KEY) || 'null') as Partial<Choices> | null
    if (!saved) return DEFAULTS
    const merged = { ...DEFAULTS, ...saved }
    const valid =
      merged.days >= 1 && merged.days <= MAX_DAYS && merged.start >= 0 && merged.end <= 24 && merged.end > merged.start
    return valid ? merged : DEFAULTS
  } catch {
    return DEFAULTS
  }
}

function saveChoices(c: Choices) {
  try {
    localStorage.setItem(STORE_KEY, JSON.stringify(c))
  } catch {
    /* private mode */
  }
}

/** 9 -> "9:00 am", 24 -> "midnight". */
const hourLabel = (h: number) =>
  h === 0 || h === 24 ? 'midnight' : h === 12 ? '12:00 pm' : h < 12 ? `${h}:00 am` : `${h - 12}:00 pm`

const HOURS = Array.from({ length: 25 }, (_, h) => h)

/**
 * The choices the Smart Planner works around, asked before it runs. Like
 * the event dialog it stays open and locked while the plan is written, so a
 * failed run keeps what the student picked.
 */
export default function PlanModal({
  open,
  busy = false,
  onClose,
  onPlan,
}: {
  open: boolean
  busy?: boolean
  onClose: () => void
  onPlan: (options: ScheduleOptions) => void
}) {
  const [choices, setChoices] = useState<Choices>(loadChoices)
  const { days, start, end, block } = choices
  const set = (patch: Partial<Choices>) => setChoices((c) => ({ ...c, ...patch }))

  const windowMinutes = (end - start) * 60
  const badWindow = end <= start
  const tight = !badWindow && block !== null && block > windowMinutes

  const submit = () => {
    if (badWindow) return
    saveChoices(choices)
    onPlan({ days, dayStartHour: start, dayEndHour: end, blockMinutes: block ?? undefined })
  }

  return (
    <Modal open={open} onClose={onClose} dismissable={!busy}>
      <h3>Smart Planner</h3>
      <p>
        Mentora puts one revision block a day into the first free slot in the hours you allow, on the topic that
        needs it most. Running it again replaces its earlier blocks and leaves your own events alone.
      </p>

      <label className="lbl flush">How far ahead</label>
      <div className="plan-days">
        <div className="seg" role="radiogroup" aria-label="How far ahead">
          {DAY_CHOICES.map((d) => (
            <button
              key={d}
              type="button"
              role="radio"
              aria-checked={days === d}
              className={days === d ? 'on' : ''}
              onClick={() => set({ days: d })}
              disabled={busy}
            >
              {d === 7 ? '1 week' : d === 14 ? '2 weeks' : `${d} days`}
            </button>
          ))}
        </div>
        <input
          className="field plan-num"
          type="number"
          min={1}
          max={MAX_DAYS}
          value={days}
          onChange={(e) => set({ days: Math.max(1, Math.min(MAX_DAYS, Number(e.target.value) || 1)) })}
          disabled={busy}
          aria-label="Days ahead"
        />
        <span className="mut t12">day{days === 1 ? '' : 's'}</span>
      </div>

      <div className="btn-row plan-hours">
        <div>
          <label className="lbl">Earliest start</label>
          <select className="field" value={start} onChange={(e) => set({ start: Number(e.target.value) })} disabled={busy}>
            {HOURS.slice(0, 24).map((h) => (
              <option key={h} value={h}>
                {hourLabel(h)}
              </option>
            ))}
          </select>
        </div>
        <div>
          <label className="lbl">Latest finish</label>
          <select className="field" value={end} onChange={(e) => set({ end: Number(e.target.value) })} disabled={busy}>
            {HOURS.slice(1).map((h) => (
              <option key={h} value={h}>
                {hourLabel(h)}
              </option>
            ))}
          </select>
        </div>
      </div>

      <label className="lbl">Block length</label>
      <select
        className="field"
        value={block ?? ''}
        onChange={(e) => set({ block: e.target.value ? Number(e.target.value) : null })}
        disabled={busy}
      >
        {BLOCKS.map((b) => (
          <option key={b.label} value={b.minutes ?? ''}>
            {b.label}
          </option>
        ))}
      </select>

      {badWindow && <p className="plan-warn">The latest finish has to be after the earliest start.</p>}
      {tight && (
        <p className="plan-warn">
          That window is shorter than the block, so each block is cut to {windowMinutes} minutes.
        </p>
      )}

      <div className="btnrow">
        <button className="pill white" type="button" onClick={onClose} disabled={busy}>
          Cancel
        </button>
        <button className="pill black" type="button" onClick={submit} disabled={busy || badWindow}>
          {busy ? 'Planning…' : 'Plan it'}
        </button>
      </div>
    </Modal>
  )
}
