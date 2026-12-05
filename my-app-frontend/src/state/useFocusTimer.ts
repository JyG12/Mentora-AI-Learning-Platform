// The focus timer, backed by the server (lib/focus.ts).
//
// The countdown is drawn here, once a second, from when the block ends; the
// server keeps the real time. Every start, pause, resume, finish and give-up
// goes to it, and each answer carries the student's stats, so the mascot on
// the Focus page and Home grows the moment a block finishes.
//
// A block is started straight away on screen and saved behind it. If saving
// fails (offline, say), the timer still runs -- it just does not count, and
// the student is told so once.
import { useCallback, useEffect, useRef, useState } from 'react'
import {
  coinsFor,
  fetchFocus,
  focusAction,
  GIVE_UP_XP,
  startFocus,
  type FocusAction,
  type FocusState,
  type FocusStats,
} from '../lib/focus'
import { clampFocus, clockLabel, focusKey, loadFocus, minutesLabel } from '../lib/focusTimer'

type Live = {
  /** The server's id; null while it is being saved, or if saving failed. */
  id: string | null
  planned: number
  status: 'running' | 'paused'
  /** When a running block ends (ms); null while paused. */
  endsAt: number | null
  /** Seconds left, as of the last tick or pause. */
  remaining: number
}

export function useFocusTimer(accountId: string, toast: (msg: string) => void) {
  const [focusMinutes, setFocusState] = useState(() => loadFocus(accountId))
  const [live, setLive] = useState<Live | null>(null)
  const [stats, setStats] = useState<FocusStats | null>(null)
  const [focusModuleId, setFocusModuleId] = useState<string | null>(null)
  // The clock the countdown is drawn from, moved on once a second while running.
  const [now, setNow] = useState(() => Date.now())
  const finishing = useRef(false)
  const levelRef = useRef<number | null>(null)

  /* An answer from the server: the block as it stands, and the stats. */
  const apply = useCallback(
    (state: FocusState) => {
      setStats(state.stats)
      const before = levelRef.current
      levelRef.current = state.stats.mascot.level
      if (before !== null && state.stats.mascot.level > before) {
        toast(`Your mascot reached level ${state.stats.mascot.level} 🎉`)
      }
      const s = state.session
      if (!s) return setLive(null)
      setLive({
        id: s.session_id,
        planned: s.planned_minutes,
        status: s.status === 'running' ? 'running' : 'paused',
        // From the seconds left rather than ends_at, so a clock that is a
        // minute out does not shorten the block.
        endsAt: s.status === 'running' ? Date.now() + s.remaining_seconds * 1000 : null,
        remaining: s.remaining_seconds,
      })
    },
    [toast]
  )

  const refreshFocus = useCallback(async () => {
    const result = await fetchFocus()
    if (result.ok) apply(result.data)
  }, [apply])

  // A block running in another tab, or before a reload, carries on here.
  useEffect(() => {
    void refreshFocus()
  }, [refreshFocus])

  const remaining = live
    ? live.status === 'running' && live.endsAt
      ? Math.max(0, Math.min(live.remaining, Math.round((live.endsAt - now) / 1000)))
      : live.remaining
    : focusMinutes * 60

  useEffect(() => {
    if (live?.status !== 'running') return
    const h = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(h)
  }, [live?.status])

  const liveId = live?.id ?? null
  const act = useCallback(
    async (action: FocusAction) => {
      if (!liveId) return null
      const result = await focusAction(liveId, action)
      if (result.ok) apply(result.data)
      return result
    },
    [liveId, apply]
  )

  /* The block ran out. */
  useEffect(() => {
    if (!live || live.status !== 'running' || remaining > 0 || finishing.current) return
    finishing.current = true
    const planned = live.planned
    if (!live.id) {
      setLive(null)
      finishing.current = false
      return toast('Focus block complete ☕')
    }
    void act('finish').then((result) => {
      finishing.current = false
      if (result && !result.ok) {
        setLive(null)
        return toast('Focus block complete ☕ (it could not be saved)')
      }
      toast(`Focus block complete ☕ +${planned} XP · +${coinsFor(planned)} coins`)
    })
  }, [live, remaining, act, toast])

  const toggleTimer = useCallback(() => {
    if (!live) {
      const planned = focusMinutes
      setLive({ id: null, planned, status: 'running', endsAt: Date.now() + planned * 60_000, remaining: planned * 60 })
      void startFocus(planned, focusModuleId).then((result) => {
        if (result.ok) apply(result.data)
        else if (result.status === 409 && result.data?.stats) apply(result.data)
        else toast("The timer is running, but this block couldn't be saved")
      })
      return
    }
    if (live.status === 'running') {
      setLive({ ...live, status: 'paused', endsAt: null, remaining })
      void act('pause')
    } else {
      setLive({ ...live, status: 'running', endsAt: Date.now() + live.remaining * 1000 })
      void act('resume')
    }
  }, [live, focusMinutes, focusModuleId, remaining, apply, act, toast])

  const resetTimer = useCallback(() => {
    if (!live) return
    const focused = live.planned * 60 - remaining
    setLive(null)
    if (!live.id) return
    void act('give-up').then(() => {
      if (focused >= 60) toast(`Block given up: −${GIVE_UP_XP} XP, and your mascot is a bit sleepy 💤`)
    })
  }, [live, remaining, act, toast])

  // Only while idle, so a running block is never cut short. The new length
  // is remembered for this account.
  const setFocusMinutes = useCallback(
    (minutes: number) => {
      const next = clampFocus(minutes)
      setFocusState(next)
      try {
        localStorage.setItem(focusKey(accountId), String(next))
      } catch {
        // Not saved; it still applies until the page is reloaded.
      }
    },
    [accountId]
  )

  const timerIdle = !live
  return {
    timerOn: live?.status === 'running',
    timerIdle,
    timerLabel: timerIdle ? minutesLabel(focusMinutes) : clockLabel(remaining),
    toggleTimer,
    resetTimer,
    focusMinutes,
    setFocusMinutes,
    focusModuleId,
    setFocusModuleId,
    focusStats: stats,
    refreshFocus,
  }
}
