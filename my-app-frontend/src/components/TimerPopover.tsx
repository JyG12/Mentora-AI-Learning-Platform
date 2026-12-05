// The top bar's focus timer: the yellow pill shows the length (or the time
// left) and opens a small panel to set the length, 20 min to 2 h in 5-minute
// steps, the module it is for, and to start, pause or reset the block. The
// length and module can only change while the timer is stopped at full
// length. Blocks are saved (state/useFocusTimer.ts) and grow the mascot.
import { useEffect, useRef, useState } from 'react'
import { FOCUS_MAX, FOCUS_MIN, FOCUS_STEP, minutesLabel } from '../lib/focusTimer'
import { useApp } from '../state/appContext'
import { TimerIcon } from './icons'
import './TimerPopover.css'

export default function TimerPopover() {
  const {
    timerOn,
    timerIdle,
    timerLabel,
    toggleTimer,
    resetTimer,
    focusMinutes,
    setFocusMinutes,
    focusModuleId,
    setFocusModuleId,
    focusStats,
    classrooms,
    classroom,
    view,
    navigate,
  } = useApp()
  const [open, setOpen] = useState(false)
  const wrapRef = useRef<HTMLDivElement>(null)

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

  const modules = classrooms.filter((c) => c.moduleId)
  // Opening the timer inside a classroom suggests that module.
  const openPop = () => {
    if (!open && timerIdle && !focusModuleId && view === 'module' && classroom?.moduleId) {
      setFocusModuleId(classroom.moduleId)
    }
    setOpen((v) => !v)
  }

  const start = () => {
    toggleTimer()
    if (!timerOn) setOpen(false)
  }

  return (
    <div className="timer-wrap" ref={wrapRef}>
      <button
        className="pill yellow"
        type="button"
        title="Focus timer"
        aria-haspopup="dialog"
        aria-expanded={open}
        onClick={openPop}
      >
        <TimerIcon />
        <span>{timerLabel}</span>
      </button>
      {open && (
        <div className="top-pop timer-pop" role="dialog" aria-label="Focus timer">
          <div className="timer-pop-label">Focus length</div>
          <div className="timer-step">
            <button
              type="button"
              aria-label={`${FOCUS_STEP} minutes shorter`}
              disabled={!timerIdle || focusMinutes <= FOCUS_MIN}
              onClick={() => setFocusMinutes(focusMinutes - FOCUS_STEP)}
            >
              −
            </button>
            <span className="timer-len">{minutesLabel(focusMinutes)}</span>
            <button
              type="button"
              aria-label={`${FOCUS_STEP} minutes longer`}
              disabled={!timerIdle || focusMinutes >= FOCUS_MAX}
              onClick={() => setFocusMinutes(focusMinutes + FOCUS_STEP)}
            >
              +
            </button>
          </div>
          {!timerIdle && <p className="timer-hint">Finish or give up this block to change the length.</p>}
          {modules.length > 0 && (
            <select
              className="field timer-module"
              value={focusModuleId ?? ''}
              onChange={(e) => setFocusModuleId(e.target.value || null)}
              disabled={!timerIdle}
              aria-label="Module this block is for"
            >
              <option value="">General study</option>
              {modules.map((c) => (
                <option key={c.moduleId} value={c.moduleId as string}>
                  {c.code}
                </option>
              ))}
            </select>
          )}
          <div className="timer-actions">
            <button className="pill black sm" type="button" onClick={start}>
              {timerOn ? 'Pause' : timerIdle ? 'Start' : 'Resume'}
            </button>
            <button
              className="pill white sm"
              type="button"
              disabled={timerIdle}
              onClick={resetTimer}
              title="Ends this block early; the minutes so far still count"
            >
              Give up
            </button>
          </div>
          <button
            className="timer-today"
            type="button"
            onClick={() => {
              setOpen(false)
              navigate('focus')
            }}
          >
            Today: {minutesLabel(focusStats?.today_minutes ?? 0)} · See your progress →
          </button>
        </div>
      )}
    </div>
  )
}
