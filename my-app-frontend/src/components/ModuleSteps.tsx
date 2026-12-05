import type { Classroom, Material } from '../types'
import { CheckIcon, LockIcon } from './icons'
import './ModuleSteps.css'

/* A module is set up in order: its weekly topics (from the outline or typed
   into Course outline), then lecture notes read against those weeks. Only then
   do the study tabs have anything to show, so until both are done the
   module page shows these steps instead of its tabs. */

export type ModuleSetup = {
  /** Null while the module's plan is being read. */
  topics: boolean | null
  notes: boolean
  /** Lecture notes uploaded but still being read. */
  notesReading: boolean
  /** Null while unknown: nothing is shown or locked until it is. */
  unlocked: boolean | null
}

export function moduleSetup(
  classroom: Classroom,
  materials: Material[],
  topics: Record<string, boolean>
): ModuleSetup {
  const mine = materials.filter((m) => m.cid === classroom.id && m.type === 'lecture_notes')
  const hasTopics = classroom.moduleId ? (topics[classroom.moduleId] ?? null) : false
  // A module that already has questions was set up before these steps existed.
  const notes = mine.some((m) => m.status === 'ready') || !!classroom.deck?.mcq.length
  return {
    topics: hasTopics,
    notes,
    notesReading: !notes && mine.some((m) => m.status === 'proc'),
    unlocked: hasTopics === null ? null : hasTopics && notes,
  }
}

/** What the current step asks for, in one sentence. */
function nextStep(setup: ModuleSetup): string {
  if (!setup.topics) {
    return 'Upload the course outline, or type the weekly topics into the Course outline tab. Your notes are sorted into weeks using them.'
  }
  if (setup.notesReading) {
    return 'Your lecture notes are being read. Practice, Mentora AI and History open when they are done.'
  }
  return 'Upload your lecture slides or notes. Each week gets its own quiz questions from its pages.'
}

export type StepAction = { label: string; primary?: boolean; onClick: () => void }

export default function ModuleSteps({ setup, actions }: { setup: ModuleSetup; actions: StepAction[] }) {
  const done = Number(!!setup.topics) + Number(setup.notes)
  const steps = [
    { name: 'Weekly topics', hint: 'Course outline or typed in', state: setup.topics ? 'done' : 'now' },
    {
      name: 'Lecture notes',
      hint: setup.notesReading ? 'Being read…' : 'Slides or notes',
      state: setup.notes ? 'done' : setup.topics ? 'now' : 'todo',
    },
    { name: 'Study', hint: 'Practice, Mentora AI, History', state: 'locked' },
  ]
  return (
    <div className="mod-steps">
      <div className="ms-head">
        <h2>Set up this module</h2>
        <span className="ms-count">{done} of 2 done</span>
      </div>
      <ol className="ms-track">
        {steps.map((s, i) => (
          <li key={s.name} className={`ms-step ${s.state}`}>
            <span className="c" aria-hidden="true">
              {s.state === 'done' ? (
                <CheckIcon width={14} height={14} />
              ) : s.state === 'locked' ? (
                <LockIcon width={14} height={14} />
              ) : (
                i + 1
              )}
            </span>
            <span className="t">
              <b>{s.name}</b>
              <small>{s.hint}</small>
            </span>
          </li>
        ))}
      </ol>
      <div className="ms-next">
        <p>{nextStep(setup)}</p>
        {actions.length > 0 && (
          <div className="btn-row">
            {actions.map((a) => (
              <button key={a.label} type="button" className={`pill ${a.primary ? 'black' : 'white'}`} onClick={a.onClick}>
                {a.label}
              </button>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}
