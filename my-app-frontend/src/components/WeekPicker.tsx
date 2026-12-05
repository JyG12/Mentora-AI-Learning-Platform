import { Ring } from './MiniCharts'
import './WeekPicker.css'

/** One teaching week as the picker draws it. The caller decides what counts
 *  as done and what can be chosen, so the same picker serves any activity. */
export type WeekOption = {
  week: number
  /** The week's lecture topic, under the week number. */
  title?: string
  status: 'done' | 'part' | 'none'
  /** How the week's quiz stands: "Passed", "Overdue · 80% to pass"… */
  statusText?: string
  /** Its quiz should have been passed by now. */
  late?: boolean
  /** The week's highest quiz grade (0..1) and how many quizzes it took. */
  best?: { score: number; attempts: number } | null
  /** Why it cannot be chosen; a disabled tile shows this as its tooltip. */
  disabled?: string
  /** The teaching week the semester is in now. */
  current?: boolean
}

/** A shortcut that narrows the weeks down. Several can be on at once: the
 *  weeks picked are the ones that match every filter that is on. */
export type WeekFilter = { id: string; label: string; hint: string }

/**
 * Pick any set of teaching weeks. A tile per week toggles it and shows how
 * its quiz stands (best grade, passed or not), so choosing what to practise
 * and seeing what is left are the same glance. Above the tiles, filters
 * narrow the choice down and can be combined; picking a tile by hand turns
 * them off, since the choice is then the student's own.
 */
export default function WeekPicker({
  weeks,
  selected,
  onChange,
  filters = [],
  activeFilters = [],
  onToggleFilter,
  passMark = 80,
}: {
  weeks: WeekOption[]
  selected: number[]
  onChange: (weeks: number[]) => void
  filters?: WeekFilter[]
  activeFilters?: string[]
  onToggleFilter?: (id: string) => void
  passMark?: number
}) {
  const open = weeks.filter((w) => !w.disabled)
  const toggle = (week: number) =>
    onChange(selected.includes(week) ? selected.filter((w) => w !== week) : [...selected, week].sort((a, b) => a - b))

  return (
    <div className="week-picker">
      <div className="wp-filters">
        {filters.length > 0 && <span className="wp-label">Filter</span>}
        {filters.map((f) => {
          const on = activeFilters.includes(f.id)
          return (
            <button
              key={f.id}
              type="button"
              role="checkbox"
              aria-checked={on}
              className={`wp-filter${on ? ' on' : ''}`}
              title={f.hint}
              onClick={() => onToggleFilter?.(f.id)}
            >
              <span className="wp-filter-box" aria-hidden="true">
                {on ? '✓' : ''}
              </span>
              {f.label}
            </button>
          )
        })}
        <span className="wp-spacer" />
        <button
          className="wp-link"
          type="button"
          disabled={!open.length || selected.length === open.length}
          onClick={() => onChange(open.map((w) => w.week))}
        >
          Select all
        </button>
        <button className="wp-link" type="button" disabled={!selected.length} onClick={() => onChange([])}>
          Clear
        </button>
      </div>

      <div className="wp-grid" role="group" aria-label="Teaching weeks">
        {weeks.map((w) => {
          const on = selected.includes(w.week)
          const best = w.best ? Math.round(w.best.score * 100) : null
          return (
            <button
              key={w.week}
              type="button"
              role="checkbox"
              aria-checked={on}
              disabled={!!w.disabled}
              className={`wp-week ${w.status}${w.late ? ' late' : ''}${on ? ' on' : ''}${w.current ? ' current' : ''}`}
              title={w.disabled || [`Week ${w.week}`, w.title].filter(Boolean).join(' · ')}
              onClick={() => toggle(w.week)}
            >
              <span className="wp-top">
                <span className="wp-n">
                  Week {w.week}
                  {w.current && <span className="wp-now"> · now</span>}
                </span>
                <span className="wp-check" aria-hidden="true">
                  {on ? '✓' : ''}
                </span>
              </span>
              <span className="wp-t">{w.title || ' '}</span>
              {w.disabled ? (
                <span className="wp-s">No questions yet</span>
              ) : (
                <>
                  <span className={`best-grade${best === null ? ' empty' : best >= passMark ? ' pass' : ' below'}`}>
                    {best === null ? (
                      <span className="ring-empty" aria-hidden="true">
                        –
                      </span>
                    ) : (
                      <Ring value={best} size={34} color={best >= passMark ? '#9fd12a' : '#f5c84b'} />
                    )}
                    <span className="best-label">
                      {best === null ? (
                        'No quiz yet'
                      ) : (
                        <>
                          <strong>Best {best}%</strong>
                          <span>
                            of {w.best?.attempts} quiz{w.best?.attempts === 1 ? '' : 'zes'}
                          </span>
                        </>
                      )}
                    </span>
                  </span>
                  {w.statusText && <span className="wp-s week-status">{w.statusText}</span>}
                </>
              )}
            </button>
          )
        })}
      </div>
    </div>
  )
}
