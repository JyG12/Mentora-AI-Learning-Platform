// Study rooms: friends focusing together, each on their own timer. A
// student opens a room or joins one a friend opened, and sees everyone's
// timer count down live. The page polls /api/rooms (lib/rooms.ts) every 10s,
// which is also how the backend knows the student is still there; between
// polls the countdowns are drawn here, once a second. The student's own
// card uses the top bar's timer, so Start here is the same block.
import { useCallback, useEffect, useState, type FormEvent } from 'react'
import GrowingMascot from '../components/GrowingMascot'
import { MascotFace } from '../components/Mascot'
import type { ApiResult } from '../lib/auth'
import { nameTag } from '../lib/friends'
import { clockLabel, minutesLabel } from '../lib/focusTimer'
import { fetchRooms, joinRoom, leaveRoom, openRoom, type RoomMember, type RoomsPage } from '../lib/rooms'
import { useApp } from '../state/appContext'
import { useToast } from '../state/toastContext'
import './RoomsView.css'

const POLL_MS = 10_000

const growthAt = (level: number) => ({ level, sleepy: false })

export default function RoomsView() {
  const toast = useToast()
  const { timerOn, timerIdle, timerLabel, toggleTimer, navigate } = useApp()
  const [page, setPage] = useState<RoomsPage | null>(null)
  const [fetchedAt, setFetchedAt] = useState(() => Date.now())
  const [now, setNow] = useState(() => Date.now())
  const [loadError, setLoadError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [name, setName] = useState('')

  const show = useCallback((result: ApiResult<RoomsPage>) => {
    if (!result.ok) return result.error
    setPage(result.data)
    setFetchedAt(Date.now())
    setLoadError(null)
    return null
  }, [])

  const load = useCallback(async () => {
    const error = show(await fetchRooms())
    if (error) setLoadError(error)
  }, [show])

  useEffect(() => {
    void load()
    const poll = window.setInterval(() => {
      if (document.visibilityState === 'visible') void load()
    }, POLL_MS)
    const tick = window.setInterval(() => setNow(Date.now()), 1000)
    return () => {
      window.clearInterval(poll)
      window.clearInterval(tick)
    }
  }, [load])

  const act = async (call: Promise<ApiResult<RoomsPage>>, done?: string) => {
    setBusy(true)
    const error = show(await call)
    setBusy(false)
    if (error) toast(error)
    else if (done) toast(done)
  }

  const open = (e: FormEvent) => {
    e.preventDefault()
    void act(openRoom(name.trim()), 'Room opened. Friends can join it from their Study rooms page')
    setName('')
  }

  // The student's own timer changed: show it to the room straight away.
  const toggle = () => {
    toggleTimer()
    window.setTimeout(() => void load(), 1500)
  }

  const timerText = (m: RoomMember): { text: string; cls: string } => {
    if (m.is_me) {
      if (timerOn) return { text: timerLabel, cls: 'running' }
      return timerIdle ? { text: 'Not focusing', cls: 'idle' } : { text: `Paused · ${timerLabel}`, cls: 'paused' }
    }
    const t = m.timer
    if (t.status === 'idle' || t.remaining_seconds === null) return { text: 'Not focusing', cls: 'idle' }
    if (t.status === 'paused') return { text: `Paused · ${clockLabel(t.remaining_seconds)}`, cls: 'paused' }
    const left = Math.max(0, t.remaining_seconds - Math.floor((now - fetchedAt) / 1000))
    return left > 0 ? { text: clockLabel(left), cls: 'running' } : { text: 'Just finished ☕', cls: 'idle' }
  }

  if (!page) {
    return (
      <section className="rooms-page">
        <div className="card empty">
          {loadError ? (
            <>
              <p>{loadError}</p>
              <button className="pill white" type="button" onClick={() => void load()}>
                Try again
              </button>
            </>
          ) : (
            <p className="mut">Loading study rooms…</p>
          )}
        </div>
      </section>
    )
  }

  const { room, open: rooms } = page
  return (
    <section className="rooms-page">
      {room ? (
        <div className="card rm-room">
          <div className="rm-head">
            <div>
              <h2>{room.name}</h2>
              <p className="mut tiny">
                {room.is_owner ? 'Your room' : `${room.owner.name}'s room`} · {room.members.length}{' '}
                {room.members.length === 1 ? 'person' : 'people'} · you stay in while this page is open
              </p>
            </div>
            <div className="rm-head-actions">
              <button className="pill black" type="button" onClick={toggle}>
                {timerOn ? 'Pause my timer' : timerIdle ? 'Start my timer' : 'Resume my timer'}
              </button>
              <button className="pill white" type="button" disabled={busy} onClick={() => void act(leaveRoom(), 'You left the room')}>
                Leave
              </button>
            </div>
          </div>
          <div className="rm-members">
            {room.members.map((m) => {
              const t = timerText(m)
              return (
                <div key={`${m.handle}#${m.tag}`} className={`rm-member ${t.cls}${m.is_me ? ' me' : ''}`}>
                  <GrowingMascot value={m.mascot} box={72} growth={growthAt(m.level)} gear={m.gear} />
                  <div className="rm-name">{m.is_me ? 'You' : m.name}</div>
                  <div className="rm-timer">{t.text}</div>
                  <div className="mut tiny">
                    {minutesLabel(m.today_minutes)} today · Lv {m.level}
                  </div>
                </div>
              )
            })}
          </div>
          {room.members.length === 1 && (
            <p className="mut rm-alone">
              It's just you for now. Your friends will see this room on their Study rooms page and can join you.
            </p>
          )}
        </div>
      ) : (
        <form className="card rm-open" onSubmit={open}>
          <div>
            <h2>Study with friends</h2>
            <p className="mut">Open a room and your friends can join. Everyone runs their own timer, and you see each other's.</p>
          </div>
          <div className="rm-open-row">
            <input
              className="field"
              placeholder="Room name (optional)"
              value={name}
              maxLength={40}
              onChange={(e) => setName(e.target.value)}
              aria-label="Room name"
            />
            <button className="pill black" type="submit" disabled={busy}>
              Open a room
            </button>
          </div>
        </form>
      )}

      <div className="card">
        <h4>Friends' rooms</h4>
        {rooms.length === 0 ? (
          <p className="mut">
            None open right now.{' '}
            <button className="rm-link" type="button" onClick={() => navigate('friends')}>
              Add friends
            </button>{' '}
            to see their rooms here.
          </p>
        ) : (
          rooms.map((r) => (
            <div key={r.room_id} className="rm-row">
              <div className="rm-faces">
                {r.members.slice(0, 4).map((m, i) => (
                  <span key={i} className={`rm-face${m.focusing ? ' focusing' : ''}`} title={m.name}>
                    <MascotFace value={m.mascot} box={36} />
                  </span>
                ))}
              </div>
              <div className="rm-who">
                <div className="rm-row-name">{r.name}</div>
                <div className="mut tiny">
                  {nameTag(r.owner)} · {r.members.length} in · {r.members.filter((m) => m.focusing).length} focusing
                </div>
              </div>
              <button
                className="pill black sm"
                type="button"
                disabled={busy}
                onClick={() => void act(joinRoom(r.room_id), `You joined ${r.name}`)}
              >
                {room ? 'Switch' : 'Join'}
              </button>
            </div>
          ))
        )}
      </div>
    </section>
  )
}
