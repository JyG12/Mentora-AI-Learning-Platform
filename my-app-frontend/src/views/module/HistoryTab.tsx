// History: the student's finished quizzes in this module, newest first, with
// a way back into the same weeks. It used to sit under the Practice tab as
// "Completed quizzes"; the week tiles there already show how each week
// stands, so the attempts themselves live here.
import { useEffect, useState } from 'react'
import { fetchQuizSessions, type QuizSession } from '../../lib/evaluation'
import { useApp, useClassroom } from '../../state/appContext'
import './HistoryTab.css'

const percent = (s: QuizSession) => (s.total ? Math.round((s.correct / s.total) * 100) : 0)

/** The weeks a stored quiz drew from, as a list (it stores the first and last). */
function weeksOf(s: QuizSession): number[] {
  if (!s.week_from) return []
  const to = s.week_to ?? s.week_from
  return Array.from({ length: to - s.week_from + 1 }, (_, i) => s.week_from! + i)
}

export default function HistoryTab() {
  const classroom = useClassroom()
  const { setModTab, setEvalWeeks } = useApp()
  const moduleId = classroom.moduleId
  const [sessions, setSessions] = useState<QuizSession[] | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (!moduleId) return
    let cancelled = false
    void fetchQuizSessions(moduleId).then((result) => {
      if (cancelled) return
      setSessions(result.ok ? result.data.sessions : [])
      setError(result.ok ? null : result.error)
    })
    return () => {
      cancelled = true
    }
  }, [moduleId])

  const practise = (weeks: number[]) => {
    if (weeks.length) setEvalWeeks(weeks)
    setModTab('eval')
  }

  if (!moduleId) return <div className="card empty">Upload a material first and your quiz history appears here.</div>
  if (sessions === null) return <div className="card empty">Loading your quizzes…</div>

  if (!sessions.length) {
    return (
      <div className="card empty">
        {error ? `Could not load your quizzes: ${error}` : 'No quizzes finished yet. Your scores will be listed here.'}
        <div className="btn-row center">
          <button className="pill black" type="button" onClick={() => setModTab('eval')}>
            Go to Practice
          </button>
        </div>
      </div>
    )
  }

  const scores = sessions.map(percent)
  const average = Math.round(scores.reduce((a, b) => a + b, 0) / scores.length)
  const best = Math.max(...scores)

  return (
    <div>
      <div className="history-stats">
        <div className="card history-stat">
          <strong>{sessions.length}</strong>
          <span className="mut t12">quiz{sessions.length === 1 ? '' : 'zes'} finished</span>
        </div>
        <div className="card history-stat">
          <strong>{average}%</strong>
          <span className="mut t12">average score</span>
        </div>
        <div className="card history-stat">
          <strong>{best}%</strong>
          <span className="mut t12">best score</span>
        </div>
      </div>

      <div className="block-head no-top">
        <h2>Past attempts</h2>
        <span className="chip">{sessions.length}</span>
      </div>
      <div className="tasks-col">
        {sessions.map((s) => {
          const pct = percent(s)
          const weeks = weeksOf(s)
          return (
            <div className="quiz-row" key={s.session_id}>
              <span className={`score-pill${pct >= 80 ? ' good' : pct < 50 ? ' low' : ''}`}>{pct}%</span>
              <div className="info">
                <div className="nm">{s.label || 'Quiz'}</div>
                <div className="mut t12">
                  {s.correct} of {s.total} correct ·{' '}
                  {new Date(s.finished_at).toLocaleString(undefined, {
                    day: 'numeric',
                    month: 'short',
                    hour: 'numeric',
                    minute: '2-digit',
                  })}
                </div>
              </div>
              {weeks.length > 0 && (
                <button className="pill white sm" type="button" title="Pick these weeks in Practice" onClick={() => practise(weeks)}>
                  Practise again
                </button>
              )}
            </div>
          )
        })}
      </div>
    </div>
  )
}
