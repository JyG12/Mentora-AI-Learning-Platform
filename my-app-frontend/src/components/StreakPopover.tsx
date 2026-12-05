// The top bar's study streak: a lightning bolt and the number of days in a
// row with a quiz answer or a finished teach-back. Clicking it shows the streak, every study
// day so far and the last seven days. Hidden until the first read answers, and
// re-read each time it opens so a quiz just taken counts straight away.
import { useEffect, useRef, useState } from 'react'
import { fetchStreak, type Streak } from '../lib/streak'
import { useApp } from '../state/appContext'
import { BoltIcon } from './icons'
import './StreakPopover.css'

function dayLetter(iso: string): string {
  return new Date(iso + 'T00:00:00').toLocaleDateString(undefined, { weekday: 'narrow' })
}

export default function StreakPopover() {
  const { homeReady } = useApp()
  const [streak, setStreak] = useState<Streak | null>(null)
  const [open, setOpen] = useState(false)
  const wrapRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    let cancelled = false
    void fetchStreak().then((result) => {
      // A failure keeps what was there: the streak is a hint, not worth a toast.
      if (!cancelled && result.ok) setStreak(result.data)
    })
    return () => {
      cancelled = true
    }
  }, [open, homeReady])

  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && setOpen(false)
    const onDown = (e: MouseEvent) => {
      if (!wrapRef.current?.contains(e.target as Node)) setOpen(false)
    }
    document.addEventListener('keydown', onKey)
    document.addEventListener('mousedown', onDown)
    return () => {
      document.removeEventListener('keydown', onKey)
      document.removeEventListener('mousedown', onDown)
    }
  }, [open])

  if (!streak) return null
  const n = streak.streak_days

  return (
    <div className="streak-wrap" ref={wrapRef}>
      <button
        className={`pill white streak-pill${n ? '' : ' cold'}`}
        type="button"
        title={`${n}-day study streak`}
        aria-haspopup="dialog"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
      >
        <BoltIcon className="bolt" aria-hidden />
        <span>{n}</span>
      </button>
      {open && (
        <div className="top-pop streak-pop" role="dialog" aria-label="Study streak">
          <div className="streak-big">
            <BoltIcon className="bolt" aria-hidden /> {n}-day streak
          </div>
          <p className="streak-hint">
            {streak.studied_today
              ? 'Studied today ✓'
              : n
                ? 'Answer a question today to keep it going.'
                : 'Answer a question or teach a topic back to start one.'}
          </p>
          <div className="streak-week" aria-label="The last 7 days">
            {streak.last7.map((d) => (
              <div className="streak-day" key={d.date} title={`${d.date}: ${d.count} done`}>
                <span className={`streak-dot${d.count ? ' on' : ''}`}>{d.count > 0 && <BoltIcon aria-hidden />}</span>
                <span className="streak-letter">{dayLetter(d.date)}</span>
              </div>
            ))}
          </div>
          <div className="streak-total">
            {streak.study_days_total} study day{streak.study_days_total === 1 ? '' : 's'} in total
          </div>
        </div>
      )}
    </div>
  )
}
