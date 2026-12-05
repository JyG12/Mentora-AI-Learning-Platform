// The Friends page: the student's name#tag, adding friends by theirs,
// requests to answer, and a leaderboard of focus time among friends. Each
// friend shows today's focus time, their mascot's level, and a green dot
// while a block is running. Everything comes from /api/friends
// (lib/friends.ts); the page re-reads it every 30s while open so the dots
// keep up.
import { useCallback, useEffect, useState, type FormEvent } from 'react'
import GrowingMascot from '../components/GrowingMascot'
import {
  acceptRequest,
  fetchFriends,
  nameTag,
  PERIODS,
  removeFriend,
  renameHandle,
  sendRequest,
  type FriendsPage,
  type Period,
  type Person,
} from '../lib/friends'
import type { ApiResult } from '../lib/auth'
import { minutesLabel } from '../lib/focusTimer'
import { useToast } from '../state/toastContext'
import './FriendsView.css'

const REFRESH_MS = 30_000
const MEDALS = ['🥇', '🥈', '🥉']

function Face({ person, box = 44 }: { person: Person; box?: number }) {
  return person.avatar_url ? (
    <img className="fr-photo" src={person.avatar_url} alt="" width={box} height={box} />
  ) : (
    <GrowingMascot value={person.mascot} box={box} growth={null} gear={person.gear} />
  )
}

export default function FriendsView() {
  const toast = useToast()
  const [page, setPage] = useState<FriendsPage | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [adding, setAdding] = useState('')
  const [addError, setAddError] = useState<string | null>(null)
  const [renaming, setRenaming] = useState<string | null>(null)
  const [period, setPeriod] = useState<Period>('today')

  const load = useCallback(async () => {
    const result = await fetchFriends()
    if (result.ok) {
      setPage(result.data)
      setLoadError(null)
    } else setLoadError(result.error)
  }, [])

  useEffect(() => {
    void load()
    const h = window.setInterval(() => {
      if (document.visibilityState === 'visible') void load()
    }, REFRESH_MS)
    return () => window.clearInterval(h)
  }, [load])

  /** Run a change; the answer is the new page. */
  const change = async (call: Promise<ApiResult<FriendsPage>>): Promise<ApiResult<FriendsPage>> => {
    setBusy(true)
    const result = await call
    setBusy(false)
    if (result.ok) setPage(result.data)
    return result
  }

  const add = async (e: FormEvent) => {
    e.preventDefault()
    if (!adding.trim()) return
    const before = page?.friends.length ?? 0
    const result = await change(sendRequest(adding.trim()))
    if (!result.ok) return setAddError(result.error)
    setAdding('')
    // Asking someone who had already asked you makes you friends at once.
    toast(result.data.friends.length > before ? 'You are now friends 🎉' : 'Friend request sent')
  }

  const rename = async (e: FormEvent) => {
    e.preventDefault()
    if (renaming === null) return
    const result = await change(renameHandle(renaming.trim()))
    if (!result.ok) return toast(result.error)
    setRenaming(null)
    toast(`You are now ${nameTag(result.data.me)}`)
  }

  const copy = async () => {
    if (!page) return
    try {
      await navigator.clipboard.writeText(nameTag(page.me))
      toast('Copied your name#tag')
    } catch {
      toast(`Your name#tag is ${nameTag(page.me)}`)
    }
  }

  const act = async (call: Promise<ApiResult<FriendsPage>>, done: string) => {
    const result = await change(call)
    toast(result.ok ? done : result.error)
  }

  if (!page) {
    return (
      <section className="friends-page">
        <div className="card empty">
          {loadError ? (
            <>
              <p>{loadError}</p>
              <button className="pill white" type="button" onClick={() => void load()}>
                Try again
              </button>
            </>
          ) : (
            <p className="mut">Loading your friends…</p>
          )}
        </div>
      </section>
    )
  }

  const { me, friends, incoming, outgoing } = page
  const key = PERIODS.find((p) => p.id === period)!.key
  const board = [{ ...me, isMe: true, id: 'me' }, ...friends.map((f) => ({ ...f, isMe: false, id: f.friendship_id }))].sort(
    (a, b) => (b[key] as number) - (a[key] as number) || a.name.localeCompare(b.name)
  )

  return (
    <section className="friends-page">
      <div className="fr-top">
        <div className="card fr-me">
          <Face person={me} box={64} />
          <div className="fr-me-text">
            <div className="mut tiny">Your name#tag</div>
            {renaming === null ? (
              <div className="fr-tag-row">
                <span className="fr-tag">
                  {me.handle}
                  <span className="fr-tag-num">#{me.tag}</span>
                </span>
                <button className="pill white sm" type="button" onClick={copy}>
                  Copy
                </button>
                <button className="pill white sm" type="button" onClick={() => setRenaming(me.handle ?? '')}>
                  Change name
                </button>
              </div>
            ) : (
              <form className="fr-tag-row" onSubmit={rename}>
                <input
                  className="field fr-rename"
                  value={renaming}
                  onChange={(e) => setRenaming(e.target.value)}
                  maxLength={20}
                  autoFocus
                  aria-label="Name part of your name#tag"
                />
                <span className="fr-tag-num">#{me.tag}</span>
                <button className="pill black sm" type="submit" disabled={busy}>
                  Save
                </button>
                <button className="pill white sm" type="button" onClick={() => setRenaming(null)}>
                  Cancel
                </button>
              </form>
            )}
            <p className="mut tiny">
              {renaming === null
                ? 'Share it so friends can add you. Only friends can see your focus time.'
                : 'Letters, numbers and _ only. Your #tag stays the same unless someone already has that name with it.'}
            </p>
          </div>
        </div>

        <form className="card fr-add" onSubmit={add}>
          <h4>Add a friend</h4>
          <div className="fr-add-row">
            <input
              className="field"
              placeholder="name#1234"
              value={adding}
              onChange={(e) => {
                setAdding(e.target.value)
                setAddError(null)
              }}
              aria-label="Friend's name#tag"
            />
            <button className="pill black" type="submit" disabled={busy || !adding.trim()}>
              Send
            </button>
          </div>
          {addError && <p className="fr-error">{addError}</p>}
        </form>
      </div>

      {(incoming.length > 0 || outgoing.length > 0) && (
        <div className="card fr-requests">
          <h4>Friend requests</h4>
          {incoming.map((r) => (
            <div key={r.friendship_id} className="fr-row">
              <Face person={r} />
              <div className="fr-who">
                <div className="fr-name">{r.name}</div>
                <div className="mut tiny">{nameTag(r)} wants to be friends</div>
              </div>
              <button
                className="pill black sm"
                type="button"
                disabled={busy}
                onClick={() => void act(acceptRequest(r.friendship_id), `You and ${r.name} are now friends 🎉`)}
              >
                Accept
              </button>
              <button
                className="pill white sm"
                type="button"
                disabled={busy}
                onClick={() => void act(removeFriend(r.friendship_id), 'Request declined')}
              >
                Decline
              </button>
            </div>
          ))}
          {outgoing.map((r) => (
            <div key={r.friendship_id} className="fr-row">
              <Face person={r} />
              <div className="fr-who">
                <div className="fr-name">{r.name}</div>
                <div className="mut tiny">{nameTag(r)} · waiting for them to accept</div>
              </div>
              <button
                className="pill white sm"
                type="button"
                disabled={busy}
                onClick={() => void act(removeFriend(r.friendship_id), 'Request cancelled')}
              >
                Cancel
              </button>
            </div>
          ))}
        </div>
      )}

      <div className="fr-grid">
        <div className="card">
          <div className="fr-board-head">
            <h4>Leaderboard</h4>
            <div className="fr-periods" role="tablist">
              {PERIODS.map((p) => (
                <button
                  key={p.id}
                  type="button"
                  role="tab"
                  aria-selected={period === p.id}
                  className={period === p.id ? 'on' : ''}
                  onClick={() => setPeriod(p.id)}
                >
                  {p.label}
                </button>
              ))}
            </div>
          </div>
          <ol className="fr-board">
            {board.map((p, i) => (
              <li key={p.id} className={p.isMe ? 'me' : ''}>
                <span className="fr-rank">{(p[key] as number) > 0 && i < 3 ? MEDALS[i] : i + 1}</span>
                <Face person={p} box={36} />
                <span className="fr-name">{p.isMe ? 'You' : p.name}</span>
                <span className="fr-mins">{minutesLabel(p[key] as number)}</span>
              </li>
            ))}
          </ol>
          {friends.length === 0 && <p className="mut tiny">Add friends to see how you compare.</p>}
        </div>

        <div className="card">
          <h4>Friends{friends.length > 0 && ` · ${friends.length}`}</h4>
          {friends.length === 0 ? (
            <p className="mut">No friends yet. Send someone your name#tag, or add theirs above.</p>
          ) : (
            friends.map((f) => (
              <div key={f.friendship_id} className="fr-row">
                <span className="fr-face">
                  <Face person={f} />
                  {f.focusing && <span className="fr-live" title="Focusing now" />}
                </span>
                <div className="fr-who">
                  <div className="fr-name">{f.name}</div>
                  <div className="mut tiny">
                    {f.focusing ? <span className="fr-live-text">Focusing now · </span> : null}
                    {nameTag(f)} · Lv {f.level}
                  </div>
                </div>
                <div className="fr-today">
                  <div className="fr-mins">{minutesLabel(f.today_minutes)}</div>
                  <div className="mut tiny">today</div>
                </div>
                <button
                  className="fr-remove"
                  type="button"
                  title={`Remove ${f.name}`}
                  aria-label={`Remove ${f.name}`}
                  disabled={busy}
                  onClick={() => {
                    if (window.confirm(`Remove ${f.name} from your friends?`)) {
                      void act(removeFriend(f.friendship_id), `${f.name} removed`)
                    }
                  }}
                >
                  ×
                </button>
              </div>
            ))
          )}
        </div>
      </div>
    </section>
  )
}
