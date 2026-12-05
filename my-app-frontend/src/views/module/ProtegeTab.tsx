// Mentora AI (Protege mode): the student teaches, the AI learns.
//
// Laid out like any AI chat app: the student's chats on the left, the open
// chat on the right. In each chat the student's own mascot, the one picked on
// Home, asks the questions as a classmate (the lion in the code below). The
// student does not pick a topic: the app does (this week's first, then the
// weeks their quizzes say they are weak on), the same for every chat, so a
// chat is only a room of the history. The student answers by explaining; the
// backend (routes/protege.py) marks each answer against the module's
// materials, and once a topic has been taught well the lion moves on to the
// next by itself, that topic's score counting towards its week's mastery.
//
// Only one question waits at a time across all chats. "End chat" closes the
// live one and the lion recaps its key learning points; a past chat opens
// read-only on that recap, its conversation folded away. Deleting a chat
// wipes its text but its scores still count.
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import type { LionMood } from '../../components/Lion'
import { MascotFace } from '../../components/Mascot'
import MathText from '../../components/MathText'
import { PanelIcon, SlidersIcon, TrashIcon } from '../../components/icons'
import ChatSettingsModal from '../../modals/ChatSettingsModal'
import {
  DEFAULT_STATE,
  activeClassmates,
  classmateLook,
  farewellLine,
  fetchSettings,
  introLine,
  syncMembers,
  type SettingsState,
} from '../../lib/protegeSettings'
import {
  deleteChat,
  endChat,
  fetchChat,
  fetchChats,
  nextTopic,
  takeTurn,
  type Assessment,
  type ChatRecap,
  type ChatSummary,
  type ProtegeSession,
  type ProtegeTurnMessage,
} from '../../lib/protege'
import { useApp, useClassroom } from '../../state/appContext'
import { useToast } from '../../state/toastContext'
import './ProtegeTab.css'

/** Characters revealed per tick while the lion is talking (~45 a second). */
const TYPE_STEP = 2
const TYPE_TICK_MS = 45

/** "Week 3 · Diffusion", or just the topic when its week is unknown. */
function weekTopic(s: { topic: string; teaching_week: number | null }): string {
  return s.teaching_week ? `Week ${s.teaching_week} · ${s.topic}` : s.topic
}

function percent(value: number | null | undefined): number {
  return Math.round((value ?? 0) * 100)
}

/** Today / Yesterday / Earlier, like a chat app's list. */
function dayGroup(iso: string | null): string {
  if (!iso) return 'Earlier'
  const day = new Date(iso)
  const today = new Date()
  const start = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime()
  const days = Math.round((start(today) - start(day)) / 86_400_000)
  return days <= 0 ? 'Today' : days === 1 ? 'Yesterday' : 'Earlier'
}

function when(iso: string | null): string {
  if (!iso) return ''
  const d = new Date(iso)
  return dayGroup(iso) === 'Earlier'
    ? d.toLocaleDateString(undefined, { day: 'numeric', month: 'short' })
    : d.toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' })
}

/** The assessment the side panel shows, rebuilt from a stored topic. */
function assessmentOf(s: ProtegeSession): Assessment | null {
  if (s.understanding === null) return null
  return {
    understanding: s.understanding,
    accurate: !s.inaccuracies.length,
    inaccuracies: s.inaccuracies,
    gaps: s.gaps,
    complete: false,
    feedback: s.feedback,
  }
}

/** The lion's recap of a chat: per topic its score and key learning points. */
function RecapCard({ recap, mascot }: { recap: ChatRecap; mascot?: string }) {
  const explained = recap.topics.filter((t) => t.points.length)
  return (
    <div className="protege-recap">
      <div className="msg-row">
        <MascotFace value={mascot} box={30} />
        <div className="msg ai">{recap.intro}</div>
      </div>
      {explained.length > 0 && (
        <div className="recap-body">
          <h4>Key learning points</h4>
          {explained.map((t) => {
            const score = t.understanding === null ? null : percent(t.understanding)
            return (
              <div className="recap-topic" key={t.topic}>
                <div className="recap-topic-head">
                  <strong title={weekTopic(t)}>{weekTopic(t)}</strong>
                  <span className={`chip ${score === null ? 'skipped' : score >= 80 ? 'good' : 'part'}`}>
                    {score === null ? 'not answered' : `explained ${score}%`}
                  </span>
                </div>
                <ul>
                  {t.points.map((point, i) => (
                    <li key={i}>
                      <MathText>{point}</MathText>
                    </li>
                  ))}
                </ul>
              </div>
            )
          })}
          {recap.revisit.length > 0 && (
            <div className="recap-revisit">
              <strong>Worth revisiting</strong>
              <ul>
                {recap.revisit.map((r, i) => (
                  <li key={i}>{r}</li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
    </div>
  )
}

/** The chat list sits beside the chat on a wide screen; on a narrow one it
 *  is a drawer that closes once a chat is picked (ProtegeTab.css, 820px). */
const narrow = () => typeof window !== 'undefined' && window.matchMedia('(max-width: 820px)').matches

/** Where a typing message is: which topic and message, and how much shows.
 *  Several classmates' replies type in one after another. */
type Typing = { sessionId: string; index: number; shown: number }

/** The first message to type in: the first classmate message after the
 *  student's last answer (or the topic's opening question). */
function firstReply(session: ProtegeSession): number {
  const lastUser = session.transcript.map((m) => m.role).lastIndexOf('user')
  return session.transcript.findIndex((m, i) => i > lastUser && m.role === 'assistant')
}

/** Who said a classmate message: a1 for messages from before chat settings. */
const agentOf = (m: ProtegeTurnMessage) => m.agent || 'a1'

/** A join or leave shown only in this browser, when the backend cannot store it. */
type LocalEvent = { key: string; chatId: string | null; kind: 'join' | 'leave'; agent: string; name: string; content: string }

/** "Sam joined the chat" / "Priya left the chat", above what they say. */
function EventLine({ kind, name }: { kind: 'join' | 'leave'; name: string }) {
  return (
    <div className={`protege-event ${kind}`}>
      {name} {kind === 'join' ? 'joined' : 'left'} the chat
    </div>
  )
}

export default function ProtegeTab() {
  const classroom = useClassroom()
  const { refreshMastery, setModTab, user, focusStats } = useApp()
  // The student's own mascot (the first classmate) wears what they bought.
  const gear = focusStats?.mascot.gear
  const toast = useToast()
  const moduleId = classroom.moduleId

  const [chats, setChats] = useState<ChatSummary[]>([])
  const [chatId, setChatId] = useState<string | null>(null)
  // The open chat's topics, oldest first.
  const [segments, setSegments] = useState<ProtegeSession[]>([])
  const [loading, setLoading] = useState(true)
  const [opening, setOpening] = useState(false)
  const [listOpen, setListOpen] = useState(() => !narrow())
  const [nothing, setNothing] = useState<string | null>(null)
  const [assessment, setAssessment] = useState<Assessment | null>(null)
  const [draft, setDraft] = useState('')
  const [busy, setBusy] = useState(false)
  const [asking, setAsking] = useState(false)
  const [nextError, setNextError] = useState<string | null>(null)
  const [typing, setTyping] = useState<Typing | null>(null)
  // The open chat's recap (once it has ended), the lion "saying" it, and
  // whether a past chat's conversation is unfolded.
  const [recap, setRecap] = useState<ChatRecap | null>(null)
  const [ended, setEnded] = useState(false)
  const [ending, setEnding] = useState(false)
  const [speaking, setSpeaking] = useState(false)
  const [showAll, setShowAll] = useState(false)
  // Delete takes two clicks, like deleting a material.
  const [armed, setArmed] = useState<string | null>(null)
  const threadRef = useRef<HTMLDivElement | null>(null)
  const appRef = useRef<HTMLDivElement | null>(null)
  // Chat settings: who the classmates are. The defaults until they load.
  const [settings, setSettings] = useState<SettingsState>(DEFAULT_STATE)
  const [settingsOpen, setSettingsOpen] = useState(false)
  useEffect(() => {
    if (!moduleId) return
    let cancelled = false
    void fetchSettings(moduleId).then((result) => {
      if (!cancelled && result.ok) setSettings(result.data)
    })
    return () => {
      cancelled = true
    }
  }, [moduleId])
  // Who is in the chat: the header shows them, even in preview.
  const group = activeClassmates(settings.settings)
  // Who the chat last showed as members, to tell who joined or left when the
  // settings close; null until the settings have loaded.
  const [members, setMembers] = useState<string[] | null>(null)
  const [localEvents, setLocalEvents] = useState<LocalEvent[]>([])
  useEffect(() => {
    setMembers((m) => m ?? activeClassmates(settings.settings).map((c) => c.id))
  }, [settings])
  const nameFor = (m: ProtegeTurnMessage) =>
    m.name || settings.settings.classmates.find((c) => c.id === agentOf(m))?.name || 'Mentora'

  const last = segments[segments.length - 1]
  const active = last?.status === 'active' ? last : null
  const mood: LionMood = typing || speaking ? 'talking' : busy || asking || ending ? 'thinking' : 'idle'
  // Who is typing now, for the header: their face talks, the others listen.
  const typingMessage = typing
    ? segments.find((s) => s.session_id === typing.sessionId)?.transcript[typing.index]
    : undefined
  const speaker = typingMessage ? agentOf(typingMessage) : null
  // Names a group chat's messages; a chat of one needs no labels.
  const groupChat =
    group.length > 1 || segments.some((s) => s.transcript.some((m) => m.role === 'assistant' && agentOf(m) !== 'a1'))

  const loadChats = useCallback(async () => {
    if (!moduleId) return
    const result = await fetchChats(moduleId)
    if (result.ok) setChats(result.data.chats)
  }, [moduleId])

  /** Have the classmates "say" their new messages: each types in while its
   *  face talks. `from`: start at this message rather than after the last answer. */
  const say = useCallback((session: ProtegeSession, from?: number) => {
    const index =
      from === undefined
        ? firstReply(session)
        : session.transcript.findIndex((m, i) => i >= from && m.role === 'assistant')
    if (index >= 0) setTyping({ sessionId: session.session_id, index, shown: 0 })
  }, [])

  // Reveal the typing message a few characters at a time, then the next
  // classmate's, until all of this turn's replies are in.
  useEffect(() => {
    if (!typing) return
    const session = segments.find((s) => s.session_id === typing.sessionId)
    const full = session?.transcript[typing.index]?.content ?? ''
    if (typing.shown >= full.length) {
      const next = session?.transcript.findIndex((m, i) => i > typing.index && m.role === 'assistant') ?? -1
      setTyping(next > typing.index ? { sessionId: typing.sessionId, index: next, shown: 0 } : null)
      return
    }
    const timer = window.setTimeout(
      () => setTyping((t) => (t ? { ...t, shown: t.shown + TYPE_STEP } : t)),
      TYPE_TICK_MS
    )
    return () => window.clearTimeout(timer)
  }, [typing, segments])

  /** Ask the next topic: in the live chat, in a new chat, or (skip) instead of this one. */
  const ask = useCallback(
    async (options: { skip?: boolean; newChat?: boolean }) => {
      if (!moduleId) return
      setAsking(true)
      setNextError(null)
      setTyping(null)
      const result = await nextTopic(moduleId, options)
      setAsking(false)
      if (!result.ok) {
        if (result.status === 409) setNothing(result.error)
        else setNextError(result.error)
        return
      }
      const session = result.data.session
      setNothing(null)
      setAssessment(null)
      if (narrow()) setListOpen(false)
      setRecap(null)
      setEnded(false)
      setShowAll(false)
      setSegments((list) =>
        // Staying in the open chat: close its topic and add the new one.
        // A new chat starts the view afresh.
        list.length && list[0].chat_id === session.chat_id
          ? [
              ...list.map((s) =>
                s.status === 'active'
                  ? { ...s, status: options.skip || s.understanding === null ? ('abandoned' as const) : ('complete' as const) }
                  : s
              ),
              session,
            ]
          : [session]
      )
      setChatId(session.chat_id)
      say(session)
      void loadChats()
    },
    [moduleId, say, loadChats]
  )

  const openChat = useCallback(
    async (id?: string) => {
      if (!moduleId) return null
      setOpening(true)
      setTyping(null)
      setNextError(null)
      const result = await fetchChat(moduleId, id)
      setOpening(false)
      if (narrow()) setListOpen(false)
      if (!result.ok) {
        toast(result.error)
        return null
      }
      setChatId(result.data.chat_id)
      setSegments(result.data.segments)
      setRecap(result.data.summary)
      setEnded(result.data.ended)
      setShowAll(false)
      const current = result.data.segments[result.data.segments.length - 1]
      setAssessment(current?.status === 'active' ? assessmentOf(current) : null)
      return result.data
    },
    [moduleId, toast]
  )

  // Open the tab: the list, then the chat with a question waiting. With
  // nothing waiting the lion starts a new chat (an ended one is not carried
  // on), so there is always a question to answer.
  useEffect(() => {
    if (!moduleId) {
      setLoading(false)
      return
    }
    let cancelled = false
    void (async () => {
      setLoading(true)
      const list = await fetchChats(moduleId)
      if (cancelled) return
      const known = list.ok ? list.data.chats : []
      setChats(known)
      const opened = known.some((c) => c.active) ? await openChat() : null
      if (cancelled) return
      setLoading(false)
      if (!opened || opened.ended) void ask({ newChat: true })
    })()
    return () => {
      cancelled = true
    }
    // Runs once per module; ask and openChat only change with it.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [moduleId])

  /* The chat fills the window below the tabs, like a chat app, so the page
     itself never needs scrolling: the thread scrolls inside it instead. */
  useLayoutEffect(() => {
    const box = appRef.current
    if (!box) return
    const fit = () => {
      const top = box.getBoundingClientRect().top + window.scrollY
      box.style.setProperty('--fit-h', `${Math.max(440, window.innerHeight - top - 24)}px`)
    }
    fit()
    // Once more after the first paint, when fonts and the header have settled.
    const frame = window.requestAnimationFrame(fit)
    window.addEventListener('resize', fit)
    return () => {
      window.cancelAnimationFrame(frame)
      window.removeEventListener('resize', fit)
    }
  }, [moduleId])

  // Follow the conversation to the bottom.
  useLayoutEffect(() => {
    const box = threadRef.current
    if (box) box.scrollTop = box.scrollHeight
  }, [segments, typing, chatId, localEvents])

  /** End the live chat: the lion thinks, then says its recap. */
  const finish = async () => {
    if (!moduleId || !active) return
    setEnding(true)
    setTyping(null)
    const result = await endChat(moduleId)
    setEnding(false)
    void loadChats()
    // The topic is closed whatever happened to the recap.
    setSegments((list) =>
      list.map((s) =>
        s.status === 'active' ? { ...s, status: s.understanding === null ? ('abandoned' as const) : ('complete' as const) } : s
      )
    )
    setAssessment(null)
    setEnded(true)
    setShowAll(true)
    if (!result.ok) {
      toast(result.error)
      return
    }
    refreshMastery()
    setRecap(result.data.summary)
    setSpeaking(true)
    window.setTimeout(() => setSpeaking(false), 2200)
  }

  /* The settings closed: whoever was added joins the live chat and
     introduces themselves, whoever was removed says goodbye. The backend
     writes and keeps those messages; without its support they show here. */
  const closeSettings = async (saved: Promise<void>) => {
    setSettingsOpen(false)
    const now = activeClassmates(settings.settings)
    const before = members ?? now.map((c) => c.id)
    const joined = now.filter((c) => !before.includes(c.id))
    const left = before
      .filter((id) => !now.some((c) => c.id === id))
      .map((id) => settings.settings.classmates.find((c) => c.id === id))
      .filter((c): c is NonNullable<typeof c> => !!c)
    setMembers(now.map((c) => c.id))
    if (!joined.length && !left.length) return
    if (!active) {
      if (joined.length) toast(`${joined.map((c) => c.name).join(' and ')} will join your next chat.`)
      return
    }
    await saved
    const result = settings.offline || !moduleId ? null : await syncMembers(moduleId)
    if (result?.ok) {
      const from = segments.find((s) => s.session_id === result.data.session.session_id)?.transcript.length ?? 0
      setSegments((list) => list.map((s) => (s.session_id === result.data.session.session_id ? result.data.session : s)))
      say(result.data.session, from)
      return
    }
    if (result && !result.ok) toast(result.error)
    const stamp = Date.now()
    setLocalEvents((list) => [
      ...list,
      ...left.map((c, i) => ({ key: `${stamp}-l${i}`, chatId, kind: 'leave' as const, agent: c.id, name: c.name, content: farewellLine() })),
      ...joined.map((c, i) => ({
        key: `${stamp}-j${i}`,
        chatId,
        kind: 'join' as const,
        agent: c.id,
        name: c.name,
        content: introLine(c, settings.catalogue),
      })),
    ])
  }

  const remove = async (chat: ChatSummary) => {
    if (!moduleId) return
    if (armed !== chat.chat_id) return setArmed(chat.chat_id)
    setArmed(null)
    const result = await deleteChat(moduleId, chat.chat_id)
    if (!result.ok) return toast(result.error)
    setChats((list) => list.filter((c) => c.chat_id !== chat.chat_id))
    toast('Chat deleted. What you explained still counts towards your progress.')
    if (chat.chat_id === chatId) {
      // The open chat went: back to the live one, or a new one.
      if (chat.active) void ask({ newChat: true })
      else {
        const live = chats.find((c) => c.active && c.chat_id !== chat.chat_id)
        if (live) void openChat(live.chat_id)
        else void ask({ newChat: true })
      }
    }
  }

  const send = async () => {
    const text = draft.trim()
    if (!text || busy || !active) return
    setDraft('')
    setBusy(true)
    const sessionId = active.session_id
    setSegments((list) =>
      list.map((s) => (s.session_id === sessionId ? { ...s, transcript: [...s.transcript, { role: 'user', content: text }] } : s))
    )
    const result = await takeTurn(sessionId, text)
    setBusy(false)
    if (!result.ok) {
      toast(result.error)
      // Give the answer back so it is not lost.
      setDraft(text)
      setSegments((list) =>
        list.map((s) => (s.session_id === sessionId ? { ...s, transcript: s.transcript.slice(0, -1) } : s))
      )
      return
    }
    const { session, finished, next, next_error: nextFailure } = result.data
    setSegments((list) => [...list.map((s) => (s.session_id === sessionId ? session : s)), ...(next ? [next] : [])])
    if (finished) {
      refreshMastery()
      setAssessment(null)
      void loadChats()
      if (next) say(next)
      else setNextError(nextFailure || 'The next question could not be written.')
    } else {
      setAssessment(result.data.assessment)
      say(session)
    }
  }

  if (!moduleId) {
    return (
      <div className="card empty">
        Upload this module's materials first, then Mentora can ask you about them.
        <div className="btn-row center">
          <button className="pill white" type="button" onClick={() => setModTab('materials')}>
            Go to Materials
          </button>
        </div>
      </div>
    )
  }

  const groups = ['Today', 'Yesterday', 'Earlier']
    .map((label) => ({ label, items: chats.filter((c) => dayGroup(c.updated_at) === label) }))
    .filter((g) => g.items.length)
  const pending = busy || asking || ending || !!typing
  // A past chat opens on its recap, its conversation folded away.
  const folded = ended && !!recap && !showAll

  return (
    <div className={`protege-app${listOpen ? ' list-open' : ''}`} ref={appRef}>
      <aside className="protege-list" aria-label="Your chats">
        <button className="pill black protege-new" type="button" disabled={pending} onClick={() => void ask({ newChat: true })}>
          + New chat
        </button>
        {groups.map((g) => (
          <div className="protege-list-group" key={g.label}>
            <div className="protege-list-head">{g.label}</div>
            {g.items.map((c) => (
              <div className={`protege-list-item${c.chat_id === chatId ? ' open' : ''}`} key={c.chat_id}>
                <button
                  type="button"
                  className="open-chat"
                  disabled={pending || opening}
                  onClick={() => void openChat(c.chat_id)}
                  title={c.title}
                >
                  <span className="t">{c.title}</span>
                  <span className="m">
                    {c.active ? <b>In progress</b> : `${c.topics} topic${c.topics === 1 ? '' : 's'}`} · {when(c.updated_at)}
                  </span>
                </button>
                <button
                  type="button"
                  className={`del${armed === c.chat_id ? ' armed' : ''}`}
                  disabled={pending}
                  title="Delete this chat. What you explained still counts towards your progress."
                  aria-label={`Delete chat: ${c.title}`}
                  onClick={() => void remove(c)}
                  onBlur={() => setArmed((a) => (a === c.chat_id ? null : a))}
                >
                  {armed === c.chat_id ? 'Delete?' : <TrashIcon width={14} height={14} />}
                </button>
              </div>
            ))}
          </div>
        ))}
        {!chats.length && !loading && <p className="mut t12">Your chats will appear here.</p>}
      </aside>

      <section className="protege-main">
        <header className="protege-head">
          <button
            className={`protege-icon-btn${listOpen ? ' on' : ''}`}
            type="button"
            aria-expanded={listOpen}
            aria-label={listOpen ? 'Hide your chats' : 'Show your chats'}
            title={listOpen ? 'Hide your chats' : 'Show your chats'}
            onClick={() => setListOpen((o) => !o)}
          >
            <PanelIcon width={18} height={18} aria-hidden="true" />
          </button>
          {/* The classmates: the one typing talks, everyone thinks while marking. */}
          <div
            className={`protege-faces${group.length > 1 ? ' many' : ''}`}
            aria-label={`Your classmate${group.length > 1 ? 's' : ''}: ${group.map((c) => c.name).join(', ')}`}
          >
            {group.map((c, i) => (
              <MascotFace
                key={c.id}
                value={classmateLook(c.id, user.mascot)}
                gear={c.id === 'a1' ? gear : undefined}
                box={group.length > 1 ? 50 : 72}
                mood={speaker ? (speaker === c.id ? 'talking' : 'idle') : mood === 'talking' ? (i === 0 ? 'talking' : 'idle') : mood}
              />
            ))}
          </div>
          <div className="protege-now">
            <span className="protege-says" aria-live="polite">
              {speaking
                ? 'Recapping…'
                : typingMessage
                  ? `${nameFor(typingMessage)} is asking…`
                  : ending
                    ? 'Writing the recap…'
                    : mood === 'thinking'
                      ? 'Thinking…'
                      : active
                        ? group.length > 1
                          ? `${group.map((c) => c.name).join(', ')} are listening`
                          : 'Listening'
                        : 'Chat ended'}
            </span>
            {active ? (
              <>
                <strong title={weekTopic(active)}>{weekTopic(active)}</strong>
                {active.why && <span className="chip why">{active.why}</span>}
              </>
            ) : (
              <span className="mut t12">{recap ? 'Here are the key learning points from this chat.' : 'This chat has ended.'}</span>
            )}
          </div>
          {active && assessment && (
            <div className="protege-score" title={assessment.gaps.length ? `Still to cover: ${assessment.gaps.join('; ')}` : undefined}>
              <div className="teach-bar-head">
                <span className="t12">Explained</span>
                <strong className="t12">{percent(assessment.understanding)}%</strong>
              </div>
              <div className="bar">
                <i style={{ width: percent(assessment.understanding) + '%' }} />
              </div>
            </div>
          )}
          <div className="btn-row">
            <button
              className="pill white sm protege-settings-btn"
              type="button"
              title="Choose your classmates and how they talk"
              onClick={() => setSettingsOpen(true)}
            >
              <SlidersIcon width={14} height={14} aria-hidden="true" />
              Chat settings
            </button>
            {active && (
              <>
                <button className="pill white sm" type="button" disabled={pending} onClick={() => void ask({ skip: true })}>
                  Ask me something else
                </button>
                <button className="pill black sm" type="button" disabled={pending} onClick={() => void finish()}>
                  End chat
                </button>
              </>
            )}
          </div>
        </header>

        <div className="protege-thread" ref={threadRef}>
          {(loading || opening) && <p className="mut t12 center">Opening your chat…</p>}
          {nothing && (
            <div className="card empty">
              {nothing}
              <div className="btn-row center">
                <button className="pill white" type="button" onClick={() => setModTab('materials')}>
                  Go to Materials
                </button>
              </div>
            </div>
          )}

          {folded && recap && <RecapCard recap={recap} mascot={user.mascot} />}
          {folded && (
            <div className="btn-row center">
              <button className="pill white sm" type="button" onClick={() => setShowAll(true)}>
                Show full conversation
              </button>
            </div>
          )}

          {!folded && segments.map((s) => (
            <div className="protege-segment" key={s.session_id}>
              <div className="protege-divider">
                <span title={weekTopic(s)}>{weekTopic(s)}</span>
                {s.why && <em>{s.why}</em>}
              </div>
              {s.transcript.map((m, i) => {
                const isTyping = typing?.sessionId === s.session_id && typing.index === i
                // Classmates still waiting their turn to type are not shown yet.
                if (typing?.sessionId === s.session_id && i > typing.index) return null
                if (m.role === 'user') {
                  return (
                    <div className="msg user" key={i}>
                      <MathText>{m.content}</MathText>
                    </div>
                  )
                }
                return (
                  <div className="msg-group" key={i}>
                  {m.event && <EventLine kind={m.event} name={nameFor(m)} />}
                  <div className="msg-row">
                    <MascotFace value={classmateLook(agentOf(m), user.mascot)} box={30} />
                    <div className="msg-col">
                      {groupChat && <span className="msg-name">{nameFor(m)}</span>}
                      <div className="msg ai">
                        {/* Plain text while it types: half a formula cannot be typeset. */}
                        {isTyping ? m.content.slice(0, typing.shown) : <MathText>{m.content}</MathText>}
                      </div>
                    </div>
                  </div>
                  </div>
                )
              })}
              {s.status === 'complete' && <div className="protege-result done">Explained {percent(s.understanding)}% ✓</div>}
              {s.status === 'abandoned' && <div className="protege-result">Moved on</div>}
            </div>
          ))}

          {!folded &&
            localEvents
              .filter((e) => e.chatId === chatId)
              .map((e, i) => (
                <div className="msg-group local" key={e.key} style={{ animationDelay: `${i * 0.6}s` }}>
                  <EventLine kind={e.kind} name={e.name} />
                  <div className="msg-row">
                    <MascotFace value={classmateLook(e.agent, user.mascot)} box={30} />
                    <div className="msg-col">
                      <span className="msg-name">{e.name}</span>
                      <div className="msg ai">{e.content}</div>
                    </div>
                  </div>
                </div>
              ))}

          {!folded && ended && recap && <RecapCard recap={recap} mascot={user.mascot} />}
          {ending && (
            <div className="msg-row">
              <MascotFace value={user.mascot} box={30} gear={gear} />
              <div className="msg ai thinking">Going over what you taught me…</div>
            </div>
          )}

          {active && assessment && (assessment.inaccuracies.length > 0 || assessment.gaps.length > 0) && (
            <div className="protege-hint">
              {assessment.inaccuracies.length > 0 && (
                <p className="t12 teach-warn">Worth checking: {assessment.inaccuracies.join('; ')}</p>
              )}
              {assessment.gaps.length > 0 && <p className="mut t12">Still to cover: {assessment.gaps.join('; ')}</p>}
            </div>
          )}
          {busy && (
            <div className="msg-row">
              <MascotFace value={user.mascot} box={30} gear={gear} />
              <div className="msg ai thinking">Thinking about what you said…</div>
            </div>
          )}
          {asking && !loading && <p className="mut t12 center">Picking the next topic…</p>}
          {nextError && !asking && (
            <div className="btn-row center">
              <span className="t12 teach-warn">{nextError}</span>
              <button className="pill white sm" type="button" onClick={() => void ask({})}>
                Ask me something
              </button>
            </div>
          )}
        </div>

        {active || asking || loading ? (
          <div className="chat-in">
            <textarea
              className="field teach-input"
              placeholder={active ? 'Explain it in your own words…' : 'Waiting for a question…'}
              value={draft}
              disabled={!active}
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={(e) => {
                // Enter sends, Shift+Enter is a new line: explanations run long.
                if (e.key === 'Enter' && !e.shiftKey) {
                  e.preventDefault()
                  void send()
                }
              }}
            />
            <button className="pill black" type="button" disabled={busy || !active || !draft.trim()} onClick={() => void send()}>
              {busy ? 'Listening…' : 'Send'}
            </button>
          </div>
        ) : (
          segments.length > 0 && (
            <div className="protege-continue">
              <span className="mut t12">This chat has ended.</span>
              <button className="pill black" type="button" disabled={pending} onClick={() => void ask({ newChat: true })}>
                + New chat
              </button>
            </div>
          )
        )}
      </section>

      <ChatSettingsModal
        open={settingsOpen}
        onClose={(saved) => void closeSettings(saved)}
        moduleId={moduleId}
        state={settings}
        onChange={setSettings}
        userMascot={user.mascot}
      />
    </div>
  )
}
