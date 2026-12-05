import { useEffect, useRef, useState } from 'react'
import { useApp } from '../state/appContext'
import { useToast } from '../state/toastContext'
import type { MaterialType, ModTab } from '../types'
import { EditIcon } from '../components/icons'
import { ModuleIcon } from '../components/moduleIcons'
import CustomiseModuleModal from '../modals/CustomiseModuleModal'
import { textOn } from '../lib/eventColors'
import ModuleSteps, { moduleSetup, type StepAction } from '../components/ModuleSteps'
import MaterialsTab from './module/MaterialsTab'
import PlanTab from './module/PlanTab'
import EvaluationTab from './module/EvaluationTab'
import ProtegeTab from './module/ProtegeTab'
import HistoryTab from './module/HistoryTab'
import './ModuleView.css'

const TABS: Array<{ id: ModTab; label: string }> = [
  { id: 'materials', label: 'Materials' },
  { id: 'plan', label: 'Course outline' },
  { id: 'eval', label: 'Practice' },
  { id: 'protege', label: 'Mentora AI' },
  { id: 'history', label: 'History' },
]

export default function ModuleView() {
  const { classroom, modTab, setModTab, navigate, setModal, materials, topics, refreshTopics } = useApp()
  const toast = useToast()
  const moduleId = classroom?.moduleId
  useEffect(() => {
    if (moduleId) refreshTopics(moduleId)
  }, [moduleId, refreshTopics])

  /* Until a module is set up its page is just the steps and what the current
     one needs: the study tabs would have nothing in them yet. Typing the
     topics in is per module, so opening another starts on its steps. */
  const [typingFor, setTypingFor] = useState<string | null>(null)
  const [customising, setCustomising] = useState(false)
  // Opens the file picker of the uploads shown under the steps.
  const pickerRef = useRef<((type: MaterialType) => void) | null>(null)

  const setup = classroom ? moduleSetup(classroom, materials, topics) : null
  const unlocked = setup?.unlocked ?? null

  /* The moment the last step is done, open the quizzes it unlocked. */
  const wasLocked = useRef<{ id: string; locked: boolean } | null>(null)
  useEffect(() => {
    if (!classroom || unlocked === null) return
    const before = wasLocked.current
    wasLocked.current = { id: classroom.id, locked: !unlocked }
    if (unlocked && before?.id === classroom.id && before.locked) {
      setTypingFor(null)
      setModTab('eval')
      toast('Module set up: your quizzes are ready')
    }
  }, [classroom, unlocked, setModTab, toast])

  if (!classroom || !setup) {
    return (
      <section>
        <div className="card empty">
          No classroom open.{' '}
          <button className="pill black" type="button" onClick={() => setModal('addModule')}>
            + Add Classroom
          </button>
        </div>
      </section>
    )
  }

  const settingUp = setup.unlocked === false
  const typing = typingFor === classroom.id
  const pick = (type: MaterialType) => () => {
    setTypingFor(null)
    pickerRef.current?.(type)
  }
  const actions: StepAction[] = !settingUp
    ? []
    : !setup.topics
      ? [
          { label: 'Upload course outline', primary: true, onClick: pick('course_outline') },
          ...(typing ? [] : [{ label: 'Type the topics in', onClick: () => setTypingFor(classroom.id) }]),
        ]
      : setup.notesReading
        ? []
        : [{ label: 'Upload lecture notes', primary: true, onClick: pick('lecture_notes') }]

  return (
    <section>
      <div className="crumb">
        <button type="button" onClick={() => navigate('classrooms')}>
          ← My Classrooms
        </button>
        <span>/</span>
        <span>{classroom.name}</span>
      </div>

      <div className="mod-head">
        <button
          type="button"
          className="ic"
          style={{ background: classroom.color, color: textOn(classroom.color) }}
          title="Change this module's colour and icon"
          aria-label={`Customise ${classroom.code}`}
          onClick={() => setCustomising(true)}
        >
          <ModuleIcon name={classroom.icon} width={26} height={26} />
          <span className="ic-edit" aria-hidden="true">
            <EditIcon width={12} height={12} />
          </span>
        </button>
        <div className="mod-title">
          <h1>
            {classroom.name} · {classroom.code}
          </h1>
        </div>
      </div>

      {settingUp && <ModuleSteps setup={setup} actions={actions} />}

      {settingUp ? (
        <div className="ms-panel">
          {/* This step's uploads, as they are read; the buttons above add to them. */}
          <MaterialsTab only={setup.topics ? 'lecture_notes' : 'course_outline'} pickerRef={pickerRef} />
          {typing && (
            <>
              <PlanTab topicsOnly />
              {/* Under the weeks: it is what you press once they are typed in. */}
              <div className="btn-row ms-typing-done">
                {setup.topics ? (
                  <button type="button" className="pill black" onClick={() => setTypingFor(null)}>
                    Done: upload lecture notes →
                  </button>
                ) : (
                  <button type="button" className="pill white" onClick={() => setTypingFor(null)}>
                    Cancel
                  </button>
                )}
              </div>
            </>
          )}
        </div>
      ) : (
        <>
          <div className="mod-tabs">
            <div className="cal-mode">
              {TABS.map((t) => (
                <button
                  key={t.id}
                  type="button"
                  className={modTab === t.id ? 'on' : ''}
                  onClick={() => setModTab(t.id)}
                >
                  {t.label}
                </button>
              ))}
            </div>
          </div>

          {modTab === 'materials' && <MaterialsTab />}
          {modTab === 'plan' && <PlanTab />}
          {modTab === 'eval' && <EvaluationTab />}
          {modTab === 'protege' && <ProtegeTab />}
          {modTab === 'history' && <HistoryTab />}
        </>
      )}
      <CustomiseModuleModal classroom={customising ? classroom : null} onClose={() => setCustomising(false)} />
    </section>
  )
}
