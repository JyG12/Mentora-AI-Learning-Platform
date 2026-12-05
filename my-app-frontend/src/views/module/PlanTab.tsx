// Course outline: when the assessments fall and what each teaching week covers.
// AI reads it off the course outline and the student corrects it, which is the
// charter's "editable checklist for student confirmation".
//
// Weekly topics come first: they are what a module is set up from (lecture
// notes are sorted into weeks by them), and a student typing the plan in by
// hand does them before the assessments. A date set here is the same one on
// the calendar (the backend keeps an assessment and its event as one), so it
// is only ever typed in one place. Week 1 itself is the school's, read from
// the academic calendar, so it is not asked for here.
//
// Everything AI reads is accepted as it arrives; the student only steps in to
// fix a row. A row they have edited is stored confirmed, and re-reading the
// outline never overwrites it, so correcting the plan is always safe.
import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react'
import {
  ASSESSMENT_KINDS,
  extractPlan,
  fetchPlan,
  savePlan,
  type AssessmentKind,
  type PlanAssessment,
  type PlanWeek,
} from '../../lib/plan'
import { EditIcon } from '../../components/icons'
import { fmtD, midnightOf } from '../../lib/format'
import { useApp, useClassroom } from '../../state/appContext'
import { useToast } from '../../state/toastContext'
import './PlanTab.css'

const TEACHING_WEEKS = 13

/** A blank row for every teaching week, so the table is always the full term. */
function fullTerm(weeks: PlanWeek[]): PlanWeek[] {
  const byWeek = new Map(weeks.map((w) => [w.teaching_week, w]))
  return Array.from({ length: TEACHING_WEEKS }, (_, i) => {
    const number = i + 1
    return (
      byWeek.get(number) ?? {
        teaching_week: number,
        lecture_topic: '',
        tutorial_topic: '',
        lecture_content_id: null,
        tutorial_content_id: null,
        confirmed: false,
      }
    )
  })
}

const KIND_LABEL: Record<AssessmentKind, string> = {
  quiz: 'Quiz',
  midterm: 'Midterm',
  final: 'Final exam',
  assignment: 'Assignment',
  project: 'Project',
  tutorial: 'Tutorial',
  other: 'Other',
}

/** Soonest first, so the list reads like the term; undated ones wait at the end. */
function byDate(list: PlanAssessment[]): PlanAssessment[] {
  return [...list].sort((a, b) => {
    if (!a.due_date || !b.due_date) return a.due_date ? -1 : b.due_date ? 1 : 0
    return a.due_date.localeCompare(b.due_date)
  })
}

type Draft = Pick<PlanAssessment, 'name' | 'kind' | 'due_date' | 'weight_percent' | 'format'>

/* One assessment opened for editing: every field labelled, saved together,
   so the closed list stays plain text. */
function AssessmentEditor({
  item,
  onSave,
  onCancel,
  onRemove,
}: {
  item: PlanAssessment
  onSave: (draft: Draft) => void
  onCancel: () => void
  onRemove: () => void
}) {
  const [draft, setDraft] = useState<Draft>({
    name: item.name,
    kind: item.kind,
    due_date: item.due_date,
    weight_percent: item.weight_percent,
    format: item.format,
  })
  // Kept as typed, so "12." can become "12.5"; read as a number on save.
  const [weightText, setWeightText] = useState(item.weight_percent == null ? '' : String(item.weight_percent))
  const set = (patch: Partial<Draft>) => setDraft((d) => ({ ...d, ...patch }))
  const submit = (e: FormEvent) => {
    e.preventDefault()
    const weight = weightText.trim() === '' ? null : Number(weightText)
    onSave({
      ...draft,
      name: draft.name.trim() || item.name,
      // Two decimal places at most, as the database keeps them.
      weight_percent: weight == null || !Number.isFinite(weight) ? null : Math.round(weight * 100) / 100,
    })
  }

  return (
    <form
      className="assess-editor"
      onSubmit={submit}
      onKeyDown={(e) => e.key === 'Escape' && onCancel()}
    >
      <label className="wide">
        <span>Name</span>
        <input className="field" autoFocus value={draft.name} onChange={(e) => set({ name: e.target.value })} />
      </label>
      <label>
        <span>Type</span>
        <select className="field" value={draft.kind} onChange={(e) => set({ kind: e.target.value as AssessmentKind })}>
          {ASSESSMENT_KINDS.map((k) => (
            <option key={k} value={k}>
              {KIND_LABEL[k]}
            </option>
          ))}
        </select>
      </label>
      <label>
        <span>Date</span>
        <input
          className={`field${draft.due_date ? '' : ' needs'}`}
          type="date"
          value={draft.due_date ?? ''}
          onChange={(e) => set({ due_date: e.target.value || null })}
        />
      </label>
      <label>
        <span>Weight (% of grade)</span>
        <input
          className="field"
          type="number"
          inputMode="decimal"
          min={0}
          max={100}
          step={0.01}
          placeholder="e.g. 12.5"
          value={weightText}
          onChange={(e) => setWeightText(e.target.value)}
        />
      </label>
      <label className="wide">
        <span>Format (optional)</span>
        <input
          className="field"
          placeholder="e.g. MCQ, closed book, 1 hour"
          value={draft.format}
          onChange={(e) => set({ format: e.target.value })}
        />
      </label>
      <div className="assess-actions wide">
        <button className="pill white sm danger" type="button" onClick={onRemove}>
          Remove
        </button>
        <span className="spacer" />
        <button className="pill white sm" type="button" onClick={onCancel}>
          Cancel
        </button>
        <button className="pill black sm" type="submit">
          Save
        </button>
      </div>
    </form>
  )
}

/* One teaching week opened for editing, in the same shape as an assessment.
   Only the lecture topic is asked for; a tutorial topic read off the outline
   is kept as it is. */
function WeekEditor({
  week,
  last,
  onSave,
  onCancel,
}: {
  week: PlanWeek
  /** In the setup steps each save moves on to the next week, so it says so. */
  last?: boolean | null
  onSave: (lectureTopic: string) => void
  onCancel: () => void
}) {
  const [topic, setTopic] = useState(week.lecture_topic)
  const submit = (e: FormEvent) => {
    e.preventDefault()
    onSave(topic.trim())
  }

  return (
    <form className="assess-editor" onSubmit={submit} onKeyDown={(e) => e.key === 'Escape' && onCancel()}>
      <label className="wide">
        <span>Week {week.teaching_week} lecture topic</span>
        <input
          className="field"
          autoFocus
          placeholder="e.g. Hypothesis testing"
          value={topic}
          onChange={(e) => setTopic(e.target.value)}
        />
      </label>
      <div className="assess-actions wide">
        <span className="spacer" />
        <button className="pill white sm" type="button" onClick={onCancel}>
          Cancel
        </button>
        <button className="pill black sm" type="submit">
          {last === false ? 'Save, next week →' : 'Save'}
        </button>
      </div>
    </form>
  )
}

/**
 * With `topicsOnly`, just the weekly topics, opened on week 1 and moving to the
 * next week on each save: the module page's setup steps use it to type them in.
 */
export default function PlanTab({ topicsOnly = false }: { topicsOnly?: boolean } = {}) {
  const classroom = useClassroom()
  const { setModTab, progress, refreshProgress, refreshWeekTodos, touchEvents, markTopics } = useApp()
  const toast = useToast()
  const moduleId = classroom.moduleId

  const [weeks, setWeeks] = useState<PlanWeek[]>([])
  const [assessments, setAssessments] = useState<PlanAssessment[]>([])
  const [loading, setLoading] = useState(true)
  const [reading, setReading] = useState(false)
  const [editing, setEditing] = useState<number | null>(topicsOnly ? 1 : null)
  // The assessment open for editing; the rest stay as plain rows.
  const [open, setOpen] = useState<string | null>(null)
  // No outline to read them from: show the empty term so they can be typed in.
  const [typing, setTyping] = useState(topicsOnly)

  const load = useCallback(async () => {
    if (!moduleId) {
      setLoading(false)
      return
    }
    setLoading(true)
    const result = await fetchPlan(moduleId)
    setLoading(false)
    if (!result.ok) {
      toast(result.error)
      return
    }
    setWeeks(result.data.weeks)
    setAssessments(result.data.assessments)
    markTopics(moduleId, result.data.weeks)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [moduleId])

  useEffect(() => {
    void load()
  }, [load])

  /* Which teaching week it is (from the academic calendar) arrives with the
     module's progress. */
  const term = moduleId ? progress[moduleId] : undefined

  /* Read it here too: the Progress tab is not always opened first. */
  useEffect(() => {
    if (moduleId) refreshProgress(moduleId)
  }, [moduleId, refreshProgress])

  /* Dates changed here are on the calendar and in this week's to-dos too. */
  const datesChanged = () => {
    touchEvents()
    refreshWeekTodos()
  }

  const readOutline = async () => {
    if (!moduleId || reading) return
    setReading(true)
    const result = await extractPlan(moduleId)
    setReading(false)
    if (!result.ok) {
      toast(result.error)
      return
    }
    setWeeks(result.data.weeks)
    setAssessments(result.data.assessments)
    markTopics(moduleId, result.data.weeks)
    datesChanged()
    const added = result.data.outcomes_added
    toast(
      `Read your outline: ${result.data.weeks.length} weeks, ${result.data.assessments.length} assessments` +
        (added ? `, ${added} new outcomes` : '')
    )
  }

  /* Saves can overlap when weeks are typed in quickly; only the newest
     reply replaces the list, so an older one cannot undo a later week. */
  const weekSave = useRef(0)
  const saveWeek = async (week: PlanWeek) => {
    // Typing the term in: straight on to the next week.
    setEditing(topicsOnly && week.teaching_week < TEACHING_WEEKS ? week.teaching_week + 1 : null)
    if (!moduleId) return
    // Shown at once: the reply can take a few seconds, and until then the
    // row would still say it has no topic, as if Save did nothing.
    setWeeks((list) => [
      ...list.filter((w) => w.teaching_week !== week.teaching_week),
      { ...week, confirmed: true },
    ])
    const seq = ++weekSave.current
    const result = await savePlan(moduleId, {
      weeks: [
        {
          teaching_week: week.teaching_week,
          lecture_topic: week.lecture_topic,
          tutorial_topic: week.tutorial_topic,
        },
      ],
    })
    if (!result.ok) {
      toast(`Week ${week.teaching_week} was not saved: ${result.error}`)
      if (seq === weekSave.current) void load()
      return
    }
    if (seq !== weekSave.current) return
    setWeeks(result.data.weeks)
    setAssessments(result.data.assessments)
    markTopics(moduleId, result.data.weeks)
  }

  const saveAssessment = async (item: PlanAssessment, patch: Partial<PlanAssessment>) => {
    if (!moduleId) return
    const next = { ...item, ...patch }
    setAssessments((list) => list.map((a) => (a.assessment_id === item.assessment_id ? next : a)))
    const result = await savePlan(moduleId, {
      assessments: [
        {
          assessment_id: next.assessment_id,
          name: next.name,
          kind: next.kind,
          teaching_week: next.teaching_week,
          due_date: next.due_date,
          weight_percent: next.weight_percent,
          format: next.format,
        },
      ],
    })
    if (!result.ok) {
      toast(result.error)
      return
    }
    setAssessments(result.data.assessments)
    datesChanged()
    const cal = result.data.calendar
    if (cal && (cal.added || cal.moved)) toast(cal.added ? 'Added to your calendar 📅' : 'Calendar updated 📅')
  }

  const removeAssessment = async (item: PlanAssessment) => {
    if (!moduleId) return
    const result = await savePlan(moduleId, {
      assessments: [{ assessment_id: item.assessment_id, delete: true }],
    })
    if (!result.ok) {
      toast(result.error)
      return
    }
    setAssessments(result.data.assessments)
    datesChanged()
    toast('Assessment removed')
  }

  const addAssessment = async () => {
    if (!moduleId) return
    const result = await savePlan(moduleId, {
      assessments: [{ name: 'New assessment', kind: 'other' }],
    })
    if (!result.ok) {
      toast(result.error)
      return
    }
    const known = new Set(assessments.map((a) => a.assessment_id))
    setAssessments(result.data.assessments)
    const added = result.data.assessments.find((a) => !known.has(a.assessment_id))
    if (added) setOpen(added.assessment_id)
  }

  if (!moduleId) {
    return (
      <div className="card empty">
        Upload a material first and this module's course info appears here.
      </div>
    )
  }

  const allWeeks = fullTerm(weeks)
  const undated = assessments.filter((a) => !a.due_date)

  const weeklyTopics = (
    <>
      <div className="block-head no-top">
        <h2>Weekly topics</h2>
      </div>
      {weeks.length === 0 && !typing ? (
        <div className="card empty">
          No weekly topics yet. Upload your course outline and they are read from it, or type them in.
          Lecture notes, tutorials and papers can be uploaded once the weeks have topics.
          <div className="btn-row center">
            <button className="pill white" type="button" onClick={() => setModTab('materials')}>
              Upload outline
            </button>
            <button
              className="pill white"
              type="button"
              onClick={() => {
                setTyping(true)
                setEditing(1)
              }}
            >
              Type them in
            </button>
          </div>
        </div>
      ) : (
        <div className="assess-list">
          {allWeeks.map((week) =>
            editing === week.teaching_week ? (
              <WeekEditor
                key={week.teaching_week}
                week={week}
                last={topicsOnly ? week.teaching_week === TEACHING_WEEKS : null}
                onSave={(lectureTopic) => void saveWeek({ ...week, lecture_topic: lectureTopic })}
                onCancel={() => setEditing(null)}
              />
            ) : (
              <button
                key={week.teaching_week}
                type="button"
                className="assess-item week-item"
                onClick={() => setEditing(week.teaching_week)}
              >
                <span className="assess-when">
                  <strong>Week {week.teaching_week}</strong>
                </span>
                <span className="assess-main">
                  <strong className={week.lecture_topic ? '' : 'mut'}>
                    {week.lecture_topic || 'No lecture topic yet'}
                  </strong>
                  {week.tutorial_topic && <span className="mut">Tutorial: {week.tutorial_topic}</span>}
                </span>
                <EditIcon className="assess-edit" width={15} height={15} />
              </button>
            )
          )}
        </div>
      )}
    </>
  )

  if (topicsOnly) return loading ? <div className="card empty">Loading…</div> : weeklyTopics

  return (
    <div>
      <div className="block-head no-top">
        <div className="plan-title">
          <h2>Course outline — {classroom.code}</h2>
          {term?.current_week && <span className="chip">Now in week {term.current_week}</span>}
        </div>
        <button className="pill black" type="button" disabled={reading} onClick={() => void readOutline()}>
          {reading ? 'Reading your outline…' : '✨ Read my course outline'}
        </button>
      </div>
      <p className="mut t12 plan-intro">
        Read from your course outline. Fix anything that is wrong; your edits are kept when the outline is read again.
      </p>

      {loading && <div className="card empty">Loading…</div>}

      {!loading && (
        <>
          {weeklyTopics}
          <div className="block-head">
            <h2>Assessments & exam dates</h2>
            <button className="pill white" type="button" onClick={() => void addAssessment()}>
              + Add
            </button>
          </div>
          {undated.length > 0 && (
            <div className="card alert-card">
              <strong>📅 {undated.length === 1 ? 'One assessment needs a date' : `${undated.length} assessments need dates`}:</strong>{' '}
              {undated.map((a) => a.name).join(', ')}. Open {undated.length === 1 ? 'it' : 'them'} below to put{' '}
              {undated.length === 1 ? 'it' : 'them'} on your calendar.
            </div>
          )}
          {assessments.length === 0 ? (
            <div className="card empty">No assessments yet. Add one, or upload your course outline.</div>
          ) : (
            <div className="assess-list">
              {byDate(assessments).map((item) =>
                open === item.assessment_id ? (
                  <AssessmentEditor
                    key={item.assessment_id}
                    item={item}
                    onSave={(draft) => {
                      setOpen(null)
                      void saveAssessment(item, draft)
                    }}
                    onCancel={() => setOpen(null)}
                    onRemove={() => {
                      setOpen(null)
                      void removeAssessment(item)
                    }}
                  />
                ) : (
                  <button
                    key={item.assessment_id}
                    type="button"
                    className="assess-item"
                    onClick={() => setOpen(item.assessment_id)}
                  >
                    <span className={`assess-when${item.due_date ? '' : ' needs'}`}>
                      <strong>{item.due_date ? fmtD(midnightOf(item.due_date)) : 'No date'}</strong>
                      <span>{item.teaching_week ? `Week ${item.teaching_week}` : item.due_date ? '' : 'Add one'}</span>
                    </span>
                    <span className="assess-main">
                      <strong>{item.name || 'Untitled assessment'}</strong>
                      <span className="mut">
                        {[KIND_LABEL[item.kind], item.format].filter(Boolean).join(' · ')}
                      </span>
                    </span>
                    <span className={`assess-wt${item.weight_percent === null ? ' mut' : ''}`}>
                      {item.weight_percent === null ? '—' : `${item.weight_percent}%`}
                    </span>
                    <EditIcon className="assess-edit" width={15} height={15} />
                  </button>
                )
              )}
            </div>
          )}
          <p className="mut tiny plan-hint">
            Click an assessment to edit it. Dates here and on your calendar are the same: change one and the other follows.
          </p>

        </>
      )}
    </div>
  )
}
