import { useState } from 'react'
import { classroomFrom, fetchClassrooms } from '../../lib/classrooms'
import { extractPlan } from '../../lib/plan'
import { EditIcon, TrashIcon } from '../../components/icons'
import { useApp, useClassroom } from '../../state/appContext'
import { useToast } from '../../state/toastContext'
import type { Outcome } from '../../types'

/** `embedded`: shown as a section of Course outline, which gives it its heading. */
export default function OutcomesTab({ embedded = false }: { embedded?: boolean }) {
  const classroom = useClassroom()
  const { persistOutcomes, setClassrooms } = useApp()
  const [extracting, setExtracting] = useState(false)
  const [clearing, setClearing] = useState(false)
  const toast = useToast()
  const [draft, setDraft] = useState('')
  const [editing, setEditing] = useState<number | null>(null)
  const [editText, setEditText] = useState('')

  const outcomes = classroom.outcomes
  // AI read these off the course outline; the student has not ruled on them yet.
  const suggested = outcomes.filter((o) => o.status === 'pending')
  const settled = outcomes.filter((o) => o.status !== 'pending')

  // Every change is the whole checklist: it lands in app state at once and is
  // saved to the classroom's learning_outcomes rows behind the scenes.
  const commit = (next: Outcome[]) => persistOutcomes(classroom, next)

  const add = () => {
    const v = draft.trim()
    if (!v) return
    commit([...outcomes, { t: v, done: false, status: 'confirmed', source: 'user' }])
    setDraft('')
  }

  /** Keep a suggestion: it becomes an outcome like any the student typed. */
  const confirm = (o: Outcome) =>
    commit(outcomes.map((x) => (x.id === o.id ? { ...x, status: 'confirmed' } : x)))
  const confirmAll = () =>
    commit(outcomes.map((x) => (x.status === 'pending' ? { ...x, status: 'confirmed' } : x)))

  /**
   * Drop a suggestion. The backend keeps it as a dismissed tombstone, which is
   * what stops the next reading of the outline suggesting it again.
   */
  const dismiss = (o: Outcome) => commit(outcomes.filter((x) => x.id !== o.id))

  const commitEdit = (i: number) => {
    const value = editText.trim()
    commit(outcomes.map((o) => (o === settled[i] ? { ...o, t: value || o.t } : o)))
    setEditing(null)
  }

  /* Read the course outline again on the backend; new outcomes arrive
     already accepted, to drop any that are wrong. Without an outline, fall back to the deck's topics. */
  const reExtract = async () => {
    if (extracting) return
    if (classroom.moduleId) {
      setExtracting(true)
      const result = await extractPlan(classroom.moduleId)
      if (result.ok) {
        const rooms = await fetchClassrooms()
        setExtracting(false)
        if (rooms.ok) {
          const api = rooms.data.classrooms.find((c) => c.module_id === classroom.moduleId)
          if (api) {
            const fresh = classroomFrom(api)
            setClassrooms((list) => list.map((c) => (c.id === classroom.id ? { ...c, outcomes: fresh.outcomes } : c)))
          }
        }
        toast(result.data.outcomes_added ? `${result.data.outcomes_added} new outcome${result.data.outcomes_added === 1 ? '' : 's'} added ✨` : 'Nothing new in your outline')
        return
      }
      setExtracting(false)
      if (result.status !== 400) {
        toast(result.error)
        return
      }
    }
    if (!classroom.deck) {
      toast('Upload your course outline or a material first')
      return
    }
    const have = new Set(outcomes.map((o) => o.t.toLowerCase()))
    const fresh = classroom.deck.topics.filter((t) => !have.has(t.toLowerCase()))
    commit([...fresh.map((t) => ({ t, done: false })), ...outcomes].slice(0, 10))
    toast('Outcomes refreshed from your quiz topics ✨')
  }

  return (
    <div>
      <div className="block-head no-top">
        {embedded ? <span /> : <h2>Extracted learning outcomes — {classroom.code}</h2>}
        <div className="btn-row">
          {outcomes.length > 0 && (
            <button
              className={`pill sm ${clearing ? 'danger-solid' : 'white'}`}
              type="button"
              title="Remove every outcome, then re-extract for a clean list"
              onClick={() => {
                if (!clearing) return setClearing(true)
                commit([])
                setClearing(false)
                toast('Outcomes cleared — re-extract to read them afresh')
              }}
              onBlur={() => setClearing(false)}
            >
              {clearing ? 'Clear all?' : 'Clear all'}
            </button>
          )}
          <button className="pill black" type="button" disabled={extracting} onClick={() => void reExtract()}>
            {extracting ? 'Reading your outline…' : '✨ Re-extract from outline'}
          </button>
        </div>
      </div>
      <p className="mut t12 outcomes-intro">
        Read from your course outline. Tick what you've covered, and edit, drop or add your own.
      </p>

      {suggested.length > 0 && (
        <div className="card suggest-card">
          <div className="suggest-head">
            <strong>From your course outline</strong>
            <span className="btn-row">
              <span className="chip">{suggested.length} to check</span>
              <button className="pill black sm" type="button" onClick={confirmAll}>
                Keep all
              </button>
            </span>
          </div>
          <p className="mut t12">
            Keep the ones that are right and drop the rest. Dropped ones will not come back.
          </p>
          {suggested.map((o) => (
            <div className="suggest-row" key={o.id ?? o.t}>
              <div className="txt">{o.t}</div>
              <div className="ops">
                <button className="pill white sm" type="button" onClick={() => dismiss(o)}>
                  Drop
                </button>
                <button className="pill black sm" type="button" onClick={() => confirm(o)}>
                  Keep
                </button>
              </div>
            </div>
          ))}
        </div>
      )}

      <div className="tasks-col">
        {settled.length ? (
          settled.map((o, i) => (
            <div className="out" key={o.id ?? `${i}-${o.t}`}>
              <input
                type="checkbox"
                checked={o.done}
                onChange={(e) => {
                  const done = e.target.checked
                  commit(outcomes.map((x) => (x === settled[i] ? { ...x, done } : x)))
                }}
              />
              <div className="body">
                <div className={`txt${o.done ? ' done' : ''}`}>
                  {editing === i ? (
                    <input
                      className="field"
                      autoFocus
                      value={editText}
                      onChange={(e) => setEditText(e.target.value)}
                      onBlur={() => commitEdit(i)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter') commitEdit(i)
                        if (e.key === 'Escape') setEditing(null)
                      }}
                    />
                  ) : (
                    o.t
                  )}
                </div>
                <div className="sub">subject: {classroom.code}</div>
              </div>
              <div className="ops">
                <button
                  type="button"
                  title="Edit"
                  onClick={() => {
                    setEditing(i)
                    setEditText(o.t)
                  }}
                >
                  <EditIcon />
                </button>
                <button
                  type="button"
                  title="Drop this outcome"
                  onClick={() => {
                    commit(outcomes.filter((x) => x !== settled[i]))
                    toast('Outcome dropped')
                  }}
                >
                  <TrashIcon />
                </button>
              </div>
            </div>
          ))
        ) : (
          <div className="card empty">
            No outcomes yet. Upload your course outline to add them.
          </div>
        )}
      </div>

      <div className="add-row">
        <input
          className="field"
          placeholder="Add a topic / outcome…"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter') add()
          }}
        />
        <button className="pill black" type="button" onClick={add}>
          Add
        </button>
      </div>
    </div>
  )
}
