// Chat settings for Mentora AI: how many classmates, how creative they are,
// how long a topic runs, and a card per classmate (name, personality, length,
// push). Every control is a plain choice; the backend turns it into prompt
// wording. Changes save as they are made and apply from the classmates' next
// message, so "Done" only closes the overlay.
import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import Modal from '../components/Modal'
import { MascotFace } from '../components/Mascot'
import {
  activeClassmates,
  applyPatch,
  classmateLook,
  creativityLabel,
  mergePatch,
  nameProblem,
  patchSettings,
  resetSettings,
  type Classmate,
  type SettingsPatch,
  type SettingsState,
} from '../lib/protegeSettings'
import './ChatSettingsModal.css'

const SAVE_DELAY_MS = 450

type Status = { kind: 'idle' | 'saving' | 'saved' } | { kind: 'error'; message: string; field?: string }

export default function ChatSettingsModal({
  open,
  onClose,
  moduleId,
  state,
  onChange,
  userMascot,
}: {
  open: boolean
  /** `saved` settles once the last change has reached the server. */
  onClose: (saved: Promise<void>) => void
  moduleId: string
  state: SettingsState
  /** The settings as they now stand, for the chat behind the overlay. */
  onChange: (next: SettingsState) => void
  userMascot?: string
}) {
  const { settings, catalogue, limits, offline } = state
  const [status, setStatus] = useState<Status>({ kind: 'idle' })
  // Names as typed, kept even while invalid so the student can fix them.
  const [drafts, setDrafts] = useState<Record<string, string>>({})
  const [confirmReset, setConfirmReset] = useState(false)

  // The latest state for callbacks, and the changes not sent yet.
  const latest = useRef(state)
  useEffect(() => {
    latest.current = state
  }, [state])
  const pending = useRef<SettingsPatch | null>(null)
  const timer = useRef<number | null>(null)

  const flush = useCallback(async () => {
    if (timer.current) window.clearTimeout(timer.current)
    timer.current = null
    const patch = pending.current
    if (!patch || latest.current.offline) return
    pending.current = null
    setStatus({ kind: 'saving' })
    const result = await patchSettings(moduleId, patch)
    if (!result.ok) {
      setStatus({ kind: 'error', message: result.error, field: result.data?.field })
      return
    }
    // Only take the server's copy when nothing newer is waiting, or it would
    // undo what the student has changed since.
    if (!pending.current) onChange({ ...result.data, offline: false })
    setStatus({ kind: 'saved' })
  }, [moduleId, onChange])

  const update = (patch: SettingsPatch) => {
    onChange({ ...latest.current, settings: applyPatch(latest.current.settings, patch) })
    if (latest.current.offline) return
    pending.current = pending.current ? mergePatch(pending.current, patch) : patch
    if (timer.current) window.clearTimeout(timer.current)
    timer.current = window.setTimeout(() => void flush(), SAVE_DELAY_MS)
  }
  const updateClassmate = (id: string, change: Partial<Classmate>) => update({ classmates: [{ id, ...change }] })

  const close = () => {
    const saved = flush()
    setConfirmReset(false)
    onClose(saved)
  }

  // Escape closes, like the backdrop.
  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') close()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  })

  // Whatever is still waiting goes out if the tab is left with it open.
  useEffect(() => () => void flush(), [flush])

  const reset = async () => {
    if (!confirmReset) return setConfirmReset(true)
    setConfirmReset(false)
    setDrafts({})
    pending.current = null
    if (offline) {
      onChange({ ...state, settings: state.defaults })
      return
    }
    setStatus({ kind: 'saving' })
    const result = await resetSettings(moduleId)
    if (!result.ok) return setStatus({ kind: 'error', message: result.error })
    onChange({ ...result.data, offline: false })
    setStatus({ kind: 'saved' })
  }

  const active = activeClassmates(settings)
  const fieldError = (field: string) => (status.kind === 'error' && status.field === field ? status.message : null)

  return (
    <Modal open={open} onClose={close} wide label="Chat settings">
      <div className="cs">
        <div className="cs-head">
          <div>
            <h3>Chat settings</h3>
            <p>Choose who you teach and how they talk. Changes apply from their next message.</p>
          </div>
          <button className="cs-x" type="button" aria-label="Close chat settings" onClick={close}>
            ✕
          </button>
        </div>

        {offline && (
          <div className="cs-note warn">
            Preview only: the server has not been updated for chat settings yet, so these changes are not saved and
            the chat still uses one classmate.
          </div>
        )}

        <section className="cs-group" aria-label="The group">
          <Slider
            label="Classmates"
            value={settings.agents}
            min={limits.agents[0]}
            max={limits.agents[1]}
            step={1}
            shown={String(settings.agents)}
            hint="How many classmates you teach at once. They take turns asking."
            ends={[`${limits.agents[0]}`, `${limits.agents[1]}`]}
            onChange={(v) => update({ agents: v })}
          >
            <span className="cs-faces" aria-hidden="true">
              {active.map((c) => (
                <MascotFace key={c.id} value={classmateLook(c.id, userMascot)} box={26} />
              ))}
            </span>
          </Slider>
          <Slider
            label="Creativity"
            value={settings.creativity}
            min={limits.creativity[0]}
            max={limits.creativity[1]}
            step={0.1}
            shown={creativityLabel(settings.creativity, catalogue)}
            hint="Focused classmates stick closely to the topic; playful ones word things more freely."
            ends={['Focused', 'Playful']}
            onChange={(v) => update({ creativity: Math.round(v * 10) / 10 })}
          />
          <Slider
            label="Answers per topic"
            value={settings.turns_per_topic}
            min={limits.turns_per_topic[0]}
            max={limits.turns_per_topic[1]}
            step={1}
            shown={String(settings.turns_per_topic)}
            hint="At most this many answers before they move on, sooner if you have explained it well."
            ends={[`${limits.turns_per_topic[0]}`, `${limits.turns_per_topic[1]}`]}
            onChange={(v) => update({ turns_per_topic: v })}
          />
        </section>

        <div className="cs-cards">
          {active.map((c) => {
            const draft = drafts[c.id] ?? c.name
            const problem = nameProblem(draft, c.id, settings.classmates, limits.name_max)
            const personality = catalogue.personalities.find((p) => p.id === c.personality)
            const twin = active.find((o) => o.id !== c.id && o.personality === c.personality && o.id < c.id)
            const serverName = fieldError(`classmates.${c.id}.name`)
            return (
              <div className="card cs-card" key={c.id}>
                <div className="cs-card-head">
                  <MascotFace value={classmateLook(c.id, userMascot)} box={44} />
                  <label className="cs-name">
                    <span className="sr-only">Name</span>
                    <input
                      className={`field${problem || serverName ? ' bad' : ''}`}
                      value={draft}
                      maxLength={limits.name_max + 5}
                      aria-invalid={!!(problem || serverName)}
                      onChange={(e) => {
                        const next = e.target.value
                        setDrafts((d) => ({ ...d, [c.id]: next }))
                        if (!nameProblem(next, c.id, settings.classmates, limits.name_max)) {
                          updateClassmate(c.id, { name: next.trim() })
                        }
                      }}
                      onBlur={() => {
                        // A name left invalid goes back to the last good one.
                        if (problem) setDrafts((d) => ({ ...d, [c.id]: c.name }))
                      }}
                    />
                    {c.id === 'a1' && <span className="cs-tag">Your mascot</span>}
                  </label>
                </div>
                {(problem || serverName) && <p className="cs-err">{problem || serverName}</p>}

                <label className="cs-field">
                  <span>Personality</span>
                  <select
                    className="field"
                    value={c.personality}
                    onChange={(e) => updateClassmate(c.id, { personality: e.target.value })}
                  >
                    {catalogue.personalities.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.label}
                      </option>
                    ))}
                  </select>
                </label>
                {personality && (
                  <div className="cs-persona">
                    <p>{personality.description}</p>
                    <q>{personality.example}</q>
                  </div>
                )}
                {twin && <p className="cs-warn">Same personality as {twin.name}: they may sound alike.</p>}

                <Choice
                  label="Length"
                  value={c.length}
                  options={catalogue.lengths.map((l) => ({ id: l.id, label: l.label }))}
                  onChange={(length) => updateClassmate(c.id, { length })}
                />
                <Choice
                  label="Push"
                  value={c.challenge}
                  options={catalogue.challenges.map((ch) => ({ id: ch.id, label: ch.label, title: ch.description }))}
                  hint={catalogue.challenges.find((ch) => ch.id === c.challenge)?.description}
                  onChange={(challenge) => updateClassmate(c.id, { challenge })}
                />
              </div>
            )
          })}
        </div>

        <p className="cs-note">
          Your answers are marked the same way whatever you pick here: these only change how your classmates talk.
        </p>

        <div className="cs-foot">
          <span className={`cs-status ${status.kind}`} role="status">
            {offline
              ? 'Not saved (preview)'
              : status.kind === 'saving'
                ? 'Saving…'
                : status.kind === 'saved'
                  ? 'Saved ✓'
                  : status.kind === 'error' && !status.field
                    ? `Could not save: ${status.message}`
                    : status.kind === 'error'
                      ? 'Could not save: see above'
                      : 'Changes save as you go'}
          </span>
          <div className="btn-row">
            <button
              className={`pill sm ${confirmReset ? 'danger-solid' : 'white'}`}
              type="button"
              onBlur={() => setConfirmReset(false)}
              onClick={() => void reset()}
            >
              {confirmReset ? 'Reset everything?' : 'Reset to defaults'}
            </button>
            <button className="pill black" type="button" onClick={close}>
              Done
            </button>
          </div>
        </div>
      </div>
    </Modal>
  )
}

function Slider({
  label,
  value,
  min,
  max,
  step,
  shown,
  hint,
  ends,
  onChange,
  children,
}: {
  label: string
  value: number
  min: number
  max: number
  step: number
  shown: string
  hint: string
  ends: [string, string]
  onChange: (value: number) => void
  children?: ReactNode
}) {
  return (
    <label className="cs-slider">
      <span className="cs-slider-top">
        <span className="cs-label">{label}</span>
        {children}
        <strong>{shown}</strong>
      </span>
      <input
        type="range"
        min={min}
        max={max}
        step={step}
        value={value}
        aria-valuetext={shown}
        onChange={(e) => onChange(Number(e.target.value))}
      />
      <span className="cs-ends" aria-hidden="true">
        <span>{ends[0]}</span>
        <span>{ends[1]}</span>
      </span>
      <span className="cs-hint">{hint}</span>
    </label>
  )
}

function Choice({
  label,
  value,
  options,
  hint,
  onChange,
}: {
  label: string
  value: number
  options: Array<{ id: number; label: string; title?: string }>
  hint?: string
  onChange: (id: number) => void
}) {
  return (
    <div className="cs-field">
      <span>{label}</span>
      <div className="cs-choice" role="radiogroup" aria-label={label}>
        {options.map((o) => (
          <button
            key={o.id}
            type="button"
            role="radio"
            aria-checked={value === o.id}
            className={value === o.id ? 'on' : ''}
            title={o.title}
            onClick={() => onChange(o.id)}
          >
            {o.label}
          </button>
        ))}
      </div>
      {hint && <span className="cs-hint">{hint}</span>}
    </div>
  )
}
