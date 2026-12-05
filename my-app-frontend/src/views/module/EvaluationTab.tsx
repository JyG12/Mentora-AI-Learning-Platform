import { useCallback, useEffect, useMemo, useState } from 'react'
import { markAnswer, masteryFrom, saveQuizSession } from '../../lib/evaluation'
import { fetchPlan, nextAssessment, type PlanAssessment } from '../../lib/plan'
import MathText from '../../components/MathText'
import { MascotFace } from '../../components/Mascot'
import { CardsIcon, EditIcon, ListIcon } from '../../components/icons'
import WeekPicker, { type WeekFilter, type WeekOption } from '../../components/WeekPicker'
import { formatWeeks } from '../../lib/format'
import { useApp, useClassroom } from '../../state/appContext'
import { useToast } from '../../state/toastContext'
import type { MCQ } from '../../types'
import './EvaluationTab.css'

type Mode = 'hub' | 'mcq' | 'fc' | 'sa'

// How many questions an MCQ quiz asks. A quiz is a fixed set that ends with a
// score, rather than cycling through the deck for ever, and its length is the
// same for everyone so scores compare: ten on one week, or five from each of
// several. Five is what a week needs answered before it can be ticked off
// (QUIZ_MIN_QUESTIONS in the backend's progress.py), so one quiz can tick
// every week it covers.
const QUIZ_QUESTIONS = 10
const PER_WEEK = 5
const MAX_QUIZ = 30

/** How long a quiz drawn from `pool` is; never more than the pool holds. */
function quizSize(pool: MCQ[], perWeek: boolean): number {
  const weeks = new Set(pool.map((q) => q.week ?? null)).size
  const wanted = perWeek && weeks > 1 ? Math.min(MAX_QUIZ, weeks * PER_WEEK) : QUIZ_QUESTIONS
  return Math.min(wanted, pool.length)
}

/* An option that points at the others by where they sit: its question only
   makes sense in the order it was written. */
const POSITIONAL = /\b(all|none|both|neither|any) of the (above|below|following)\b|\b(both|either|neither)\s+\(?[a-d]\)?\s+(and|or|nor)\s+\(?[a-d]\)?(?![a-z])|\boptions?\s+\(?[a-d1-4]\)?(?![a-z])/i

/** The question with its options in a new order, so a second attempt cannot
 *  be passed by remembering where the right answer was. */
function reorderOptions(q: MCQ): MCQ {
  if (q.o.some((option) => POSITIONAL.test(option))) return q
  const order = shuffled(q.o.map((_, i) => i))
  return { ...q, o: order.map((i) => q.o[i]), a: order.indexOf(q.a) }
}

/** A copy of the list in random order (Fisher-Yates). */
function shuffled<T>(list: T[]): T[] {
  const out = [...list]
  for (let i = out.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1))
    ;[out[i], out[j]] = [out[j], out[i]]
  }
  return out
}

/** `count` questions drawn in turn from each week in the pool, so every week
 *  picked is actually asked about: a plain shuffle of a long range can leave
 *  one out, and then that week could never be ticked off. */
function acrossWeeks(pool: MCQ[], count: number): MCQ[] {
  const byWeek = new Map<number | null, MCQ[]>()
  for (const q of shuffled(pool)) {
    const key = q.week ?? null
    byWeek.set(key, [...(byWeek.get(key) ?? []), q])
  }
  const groups = shuffled([...byWeek.values()])
  const out: MCQ[] = []
  for (let round = 0; out.length < Math.min(count, pool.length); round++) {
    for (const group of groups) {
      if (group[round] && out.length < count) out.push(group[round])
    }
  }
  return shuffled(out)
}

/** One MCQ quiz in progress: the questions it asks and when it began. */
type Quiz = { items: MCQ[]; startedAt: string; retry: boolean }

// The week picker can be put away, like Materials' upload card; remembered per browser.
const PICKER_HIDDEN_KEY = 'mentora.weekPickerHidden'

/* The three activities, one card each, from warm-up to the one that counts. Only the quiz counts towards a week's
   progress; the other two are practice. */
const MODES: Array<{ id: Exclude<Mode, 'hub'>; title: string; cta: string; bg: string; Icon: typeof ListIcon }> = [
  { id: 'fc', title: 'Flashcards', cta: 'Start flashcards', bg: '#ccf24f', Icon: CardsIcon },
  { id: 'sa', title: 'Worked problems', cta: 'Start problems', bg: '#f6d67b', Icon: EditIcon },
  { id: 'mcq', title: 'Quiz', cta: 'Start quiz', bg: '#aadde6', Icon: ListIcon },
]

export default function EvaluationTab() {
  const classroom = useClassroom()
  const {
    refreshWeekTodos,
    progress,
    refreshProgress,
    recordAnswer,
    setModTab,
    evalStart,
    setEvalStart,
    evalWeeks,
    setEvalWeeks,
    setMastery,
    setWeak,
    user,
    focusStats,
  } = useApp()
  const toast = useToast()

  const fullDeck = classroom.deck && classroom.deck.mcq.length ? classroom.deck : null
  const [mode, setMode] = useState<Mode>(evalStart ?? 'hub')

  // Which teaching week to quiz. Questions carry the week of the upload they
  // came from; the newest week is the default, "all" mixes every week.
  const weeks = useMemo(() => {
    if (!fullDeck) return [] as number[]
    const set = new Set<number>()
    for (const item of [...fullDeck.mcq, ...fullDeck.fc, ...fullDeck.sa]) if (item.week) set.add(item.week)
    return [...set].sort((a, b) => a - b)
  }, [fullDeck])
  const unweeked = useMemo(
    () => !!fullDeck && [...fullDeck.mcq, ...fullDeck.fc, ...fullDeck.sa].some((i) => !i.week),
    [fullDeck]
  )
  // Which weeks to practise: any set of them, with unassigned questions in or
  // out. The newest week is the default. Filters (not passed yet, taught so
  // far, the next assessment's weeks) narrow the set and can be combined.
  const [selected, setSelected] = useState<number[]>([])
  const [filters, setFilters] = useState<string[]>([])
  const [includeUnassigned, setIncludeUnassigned] = useState(true)
  const [pickerHidden, setPickerHidden] = useState(() => {
    try {
      return localStorage.getItem(PICKER_HIDDEN_KEY) === '1'
    } catch {
      return false
    }
  })
  const showPicker = (show: boolean) => {
    setPickerHidden(!show)
    try {
      localStorage.setItem(PICKER_HIDDEN_KEY, show ? '0' : '1')
    } catch {
      // Private window or blocked storage: it just resets next visit.
    }
  }
  // History's "Practise again" asks for particular weeks; they are read
  // once, as this tab opens, and then handed back.
  const [asked] = useState(evalWeeks)
  useEffect(() => {
    if (evalWeeks) setEvalWeeks(null)
  }, [evalWeeks, setEvalWeeks])
  useEffect(() => {
    const wanted = asked?.filter((w) => weeks.includes(w)) ?? []
    setSelected(wanted.length ? wanted : weeks.length ? [weeks[weeks.length - 1]] : [])
    setIncludeUnassigned(!weeks.length)
  }, [weeks, asked])

  /* Each week's tile carries how its quiz stands: best grade, passed or not,
     overdue. This used to be the Progress tab; it lives on the tiles now, so
     what is left and what to practise next are one view. Without progress (a
     module not saved yet, or the first load) the tiles still pick weeks. */
  const moduleId = classroom.moduleId
  useEffect(() => {
    if (moduleId) refreshProgress(moduleId)
  }, [moduleId, refreshProgress])
  const moduleProgress = moduleId ? progress[moduleId] : undefined
  const passMark = Math.round((moduleProgress?.thresholds.quiz_pass ?? 0.8) * 100)
  const currentWeek = moduleProgress?.current_week ?? null
  const weekOptions = useMemo<WeekOption[]>(
    () =>
      Array.from({ length: 13 }, (_, i) => {
        const number = i + 1
        const state = moduleProgress?.weeks.find((w) => w.week === number)
        const statusText = !state
          ? undefined
          : state.quiz.passed
            ? 'Passed'
            : state.quiz.attempted
              ? `${state.behind ? 'Overdue' : 'In progress'} · ${passMark}% to pass`
              : state.behind
                ? 'Overdue'
                : 'Not started'
        return {
          week: number,
          title: state?.title,
          status: state?.quiz.passed ? 'done' : state?.quiz.attempted ? 'part' : 'none',
          statusText,
          late: !!state?.behind && !state.quiz.passed,
          best: state?.best ?? null,
          disabled: weeks.includes(number) ? undefined : `Week ${number}: no questions yet`,
          current: currentWeek === number,
        }
      }),
    [moduleProgress, weeks, passMark, currentWeek]
  )
  const withQuiz = moduleProgress?.weeks.filter((w) => w.questions) ?? []
  const passedWeeks = withQuiz.filter((w) => w.quiz.passed).length
  const resetProgress = () => {
    setQuiz(null)
    setResults([])
    setMcqI(0)
    setPicked(null)
    setFcI(0)
    setFlipped(false)
    setSaI(0)
    setSaHits(null)
  }

  // The next assessment in this module's plan, for the banner and prep mode.
  const [upcoming, setUpcoming] = useState<PlanAssessment | null>(null)
  useEffect(() => {
    if (!classroom.moduleId) return
    let cancelled = false
    void fetchPlan(classroom.moduleId).then((r) => {
      if (!cancelled && r.ok) setUpcoming(nextAssessment(r.data.assessments))
    })
    return () => {
      cancelled = true
    }
  }, [classroom.moduleId])
  const prepCutoff = upcoming?.teaching_week ?? null

  /* The filters on offer. Each one is a test on a week; with several on, the
     weeks picked are those that pass every test. */
  const weekFilters = useMemo(() => {
    const list: Array<WeekFilter & { test: (w: WeekOption) => boolean }> = [
      {
        id: 'pending',
        label: 'Not passed yet',
        hint: `Weeks whose quiz you have not scored ${passMark}% on yet`,
        test: (w) => w.status !== 'done',
      },
    ]
    if (currentWeek) {
      list.push({
        id: 'sofar',
        label: `Taught so far (1–${currentWeek})`,
        hint: 'Weeks up to the one the semester is in now',
        test: (w) => w.week <= currentWeek,
      })
    }
    if (upcoming && prepCutoff) {
      list.push({
        id: 'prep',
        label: `For ${upcoming.name} (1–${prepCutoff})`,
        hint: `The weeks ${upcoming.name} covers`,
        test: (w) => w.week <= prepCutoff,
      })
    }
    return list
  }, [passMark, currentWeek, upcoming, prepCutoff])
  /** Turn filters on or off and pick the weeks that match all of them; with
   *  none on, every week that has questions. */
  const applyFilters = (ids: string[]) => {
    const tests = weekFilters.filter((f) => ids.includes(f.id))
    setFilters(ids)
    setSelected(weekOptions.filter((w) => !w.disabled && tests.every((f) => f.test(w))).map((w) => w.week))
    resetProgress()
  }
  const toggleFilter = (id: string) => applyFilters(filters.includes(id) ? filters.filter((f) => f !== id) : [...filters, id])
  const preparing = filters.includes('prep')

  const deck = useMemo(() => {
    if (!fullDeck) return null
    const keep = (i: { week?: number | null }) => (i.week ? selected.includes(i.week) : includeUnassigned)
    const d = { ...fullDeck, mcq: fullDeck.mcq.filter(keep), fc: fullDeck.fc.filter(keep), sa: fullDeck.sa.filter(keep) }
    return d
  }, [fullDeck, selected, includeUnassigned])
  const weekLabel =
    (preparing && upcoming ? `Prep: ${upcoming.name} · ` : '') +
    (selected.length
      ? formatWeeks(selected) + (includeUnassigned && unweeked ? ' + unassigned' : '')
      : includeUnassigned && unweeked
        ? 'Unassigned questions'
        : 'No weeks picked')
  const daysTo = (iso: string) => Math.round((+new Date(iso + 'T00:00:00') - new Date().setHours(0, 0, 0, 0)) / 86400000)

  // Another view (the Protege chat) can ask us to open straight into a mode.
  useEffect(() => {
    if (!evalStart) return
    setMode(evalStart)
    setEvalStart(null)
  }, [evalStart, setEvalStart])

  const [mcqI, setMcqI] = useState(0)
  const [picked, setPicked] = useState<number | null>(null)
  const [quiz, setQuiz] = useState<Quiz | null>(null)
  // Right or wrong for each question answered so far, in order.
  const [results, setResults] = useState<boolean[]>([])

  const startQuiz = useCallback(
    (pool: MCQ[], retry = false) => {
      const items = retry ? shuffled(pool) : acrossWeeks(pool, quizSize(pool, true))
      setQuiz({
        items: items.map(reorderOptions),
        startedAt: new Date().toISOString(),
        retry,
      })
      setResults([])
      setMcqI(0)
      setPicked(null)
    },
    []
  )
  // Entering MCQ mode (from the hub, or another view's shortcut) starts a quiz.
  useEffect(() => {
    if (mode === 'mcq' && !quiz && deck?.mcq.length) startQuiz(deck.mcq)
  }, [mode, quiz, deck, startQuiz])

  /* The last question is answered: store the result once, then show it. */
  const finishQuiz = async (finished: Quiz, answers: boolean[]) => {
    if (!classroom.moduleId) return
    const weeksAsked = finished.items.map((q) => q.week).filter((w): w is number => !!w)
    const result = await saveQuizSession({
      moduleId: classroom.moduleId,
      total: finished.items.length,
      correct: answers.filter(Boolean).length,
      weekFrom: weeksAsked.length ? Math.min(...weeksAsked) : null,
      weekTo: weeksAsked.length ? Math.max(...weeksAsked) : null,
      label: (finished.retry ? 'Retry · ' : '') + weekLabel,
      startedAt: finished.startedAt,
    })
    if (!result.ok) toast('Could not save this quiz to your history: ' + result.error)
    refreshWeekTodos()
    refreshProgress(classroom.moduleId)
  }

  const [fcI, setFcI] = useState(0)
  const [fcAgain, setFcAgain] = useState(0)
  const [flipped, setFlipped] = useState(false)

  const [saI, setSaI] = useState(0)
  const [saText, setSaText] = useState('')
  const [saHits, setSaHits] = useState<{ hit: string[]; miss: string[]; feedback?: string; score?: number } | null>(null)
  const [marking, setMarking] = useState(false)

  const fcCard = deck && fcI < deck.fc.length ? deck.fc[fcI] : null

  // "Again" and "Got it" are the student grading themselves, which is as good
  // a mastery signal as a marked answer for a flashcard.
  const markAgain = () => {
    if (!deck) return
    if (fcCard) {
      recordAnswer({ questionId: fcCard.id ?? '', score: 0, mode: 'flashcards' })
    }
    setFcAgain((n) => n + 1)
    setFcI((i) => i + 1)
    setFlipped(false)
  }
  const markGot = () => {
    if (fcCard) recordAnswer({ questionId: fcCard.id ?? '', score: 1, mode: 'flashcards' })
    setFcI((i) => i + 1)
    setFlipped(false)
  }

  // The card footer advertises 1 = again, 2 = got it.
  useEffect(() => {
    if (mode !== 'fc' || !fcCard) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === '1') markAgain()
      if (e.key === '2') markGot()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  })

  if (!deck) {
    return (
      <div>
        <div className="card eval-empty">
          {/* The student's chosen mascot; the orb until they pick one. */}
          <div style={{ display: 'flex', justifyContent: 'center', marginBottom: 18 }}>
            <MascotFace value={user.mascot} box={96} gear={focusStats?.mascot.gear} />
          </div>
          <h3>No quiz for this classroom yet</h3>
          <p className="mut t12">
            Upload lecture notes or past papers and Mentora writes the quiz, flashcards and problems from them.
          </p>
          <div className="btn-row center">
            <button className="pill black" type="button" onClick={() => setModTab('materials')}>
              Upload materials
            </button>
          </div>
        </div>
      </div>
    )
  }

  const mcq = quiz && mcqI < quiz.items.length ? quiz.items[mcqI] : null
  const quizDone = !!quiz && mcqI >= quiz.items.length
  const missed = quiz ? quiz.items.filter((_, i) => results[i] === false) : []
  const sa = saI < deck.sa.length ? deck.sa[saI] : null

  /* Mentora marks the answer on the backend against the model answer and
     records the attempt. If the AI is unavailable the browser's keyword
     check marks it instead, so the quiz never stalls. */
  const checkShortAnswer = async () => {
    if (!sa || marking) return
    const v = saText.trim()
    if (!v) {
      toast('Write an answer first')
      return
    }
    if (sa.id) {
      setMarking(true)
      const result = await markAnswer(sa.id, v)
      setMarking(false)
      if (result.ok) {
        setMastery(masteryFrom(result.data.mastery))
        setWeak(result.data.weak ?? [])
        setSaHits({ hit: result.data.covered, miss: result.data.missing, feedback: result.data.feedback, score: result.data.score })
        return
      }
      toast('AI marking unavailable, checking key ideas instead')
    }
    const lower = v.toLowerCase()
    const hit = sa.keys.filter((k) => lower.includes(k))
    const miss = sa.keys.filter((k) => !lower.includes(k))
    const ratio = sa.keys.length ? hit.length / sa.keys.length : 0
    // The share of key ideas covered is already a 0..1 score.
    recordAnswer({ questionId: sa.id ?? '', score: ratio, answer: v, mode: 'short_answer' })
    setSaHits({ hit, miss, score: ratio })
  }

  const ratio = saHits?.score ?? 0

  return (
    <div>
      {upcoming && mode === 'hub' && (
        <div className="card exam-banner">
          <div>
            <strong>Next up: {upcoming.name}</strong>
            <div className="mut t12">
              {upcoming.due_date
                ? `${new Date(upcoming.due_date + 'T00:00:00').toLocaleDateString(undefined, { weekday: 'short', day: 'numeric', month: 'short' })} · in ${daysTo(upcoming.due_date)} day${daysTo(upcoming.due_date) === 1 ? '' : 's'}`
                : upcoming.teaching_week
                  ? `Week ${upcoming.teaching_week} · date not set`
                  : 'date not set'}
              {upcoming.weight_percent != null && ` · ${upcoming.weight_percent}% of the grade`}
              {upcoming.format && ` · ${upcoming.format}`}
              {prepCutoff && ` · covers weeks 1–${prepCutoff}`}
            </div>
          </div>
          <div className="btn-row">
            {!upcoming.due_date && (
              <button className="pill white sm" type="button" onClick={() => setModTab('plan')}>
                Add the date
              </button>
            )}
            <button
              className={`pill sm ${preparing ? 'black' : 'yellow'}`}
              type="button"
              disabled={!prepCutoff}
              title={prepCutoff ? `Pick the weeks ${upcoming.name} covers` : 'Set its teaching week on the Course outline tab first'}
              onClick={() => (preparing ? toggleFilter('prep') : applyFilters(['prep']))}
            >
              {preparing ? 'Preparing ✓' : `Prepare for ${upcoming.name}`}
            </button>
          </div>
        </div>
      )}
      {mode === 'hub' && (
        <>
          {!pickerHidden && (
            <div className="card quiz-main">
              <div className="quiz-main-head">
                <div>
                  <h3>Choose the weeks to practise</h3>
                  <p className="mut t12">
                    Tap weeks to add or remove them, or turn on filters to narrow them down. A week is ticked once you
                    score {passMark}% on its quiz.
                  </p>
                </div>
                <div className="btn-row">
                  {withQuiz.length > 0 && (
                    <span className="chip">
                      {passedWeeks} of {withQuiz.length} week{withQuiz.length === 1 ? '' : 's'} passed
                    </span>
                  )}
                  {/* Week 1 comes from the academic calendar; without one there is no "now". */}
                  {moduleProgress?.semester_start && (
                    <span className="chip">{currentWeek ? `Now in week ${currentWeek}` : 'Between teaching weeks'}</span>
                  )}
                  <button className="pill white sm" type="button" title="Put the week picker away" onClick={() => showPicker(false)}>
                    Hide
                  </button>
                </div>
              </div>
              <WeekPicker
                weeks={weekOptions}
                selected={selected}
                passMark={passMark}
                filters={weekFilters}
                activeFilters={filters}
                onToggleFilter={toggleFilter}
                onChange={(next) => {
                  // A hand-picked set is no longer what the filters describe.
                  setFilters([])
                  setSelected(next)
                  resetProgress()
                }}
              />
              {unweeked && (
                <label className="check-row">
                  <input type="checkbox" checked={includeUnassigned} onChange={(e) => { setIncludeUnassigned(e.target.checked); resetProgress() }} />
                  include questions with no week
                </label>
              )}
            </div>
          )}

          {/* What the weeks above feed, right where the activities start. */}
          <div className={`quiz-main-sum${selected.length || (includeUnassigned && unweeked) ? '' : ' none'}`} role="status">
            <div>
              <span className="sum-eyebrow">Practising</span>
              <p>
                {selected.length || (includeUnassigned && unweeked) ? (
                  <>
                    <strong>{weekLabel}</strong>: the flashcards, worked problems and quiz below are all drawn from these
                    weeks.
                  </>
                ) : (
                  <>
                    <strong>No weeks picked yet.</strong> Choose weeks{pickerHidden ? '' : ' above'} and the flashcards,
                    worked problems and quiz below are drawn from them.
                  </>
                )}
              </p>
            </div>
            {pickerHidden && (
              <button className="pill black sm" type="button" onClick={() => showPicker(true)}>
                Change weeks
              </button>
            )}
          </div>

          <div className="eval-grid">
            {MODES.map(({ id, title, cta, bg, Icon }) => {
              const count = id === 'mcq' ? quizSize(deck.mcq, true) : id === 'fc' ? deck.fc.length : deck.sa.length
              const line =
                id === 'mcq'
                  ? `${count} multiple-choice question${count === 1 ? '' : 's'}`
                  : `${count} ${id === 'fc' ? 'card' : 'problem'}${count === 1 ? '' : 's'} · extra practice`
              const start = () => {
                if (id === 'mcq') startQuiz(deck.mcq)
                else if (id === 'sa') setSaHits(null)
                setMode(id)
              }
              return (
                <div className={`eval-card${id === 'mcq' ? ' primary' : ''}${count ? '' : ' off'}`} key={id}>
                  <span className="ic" style={{ background: bg }}>
                    <Icon width={24} height={24} />
                  </span>
                  <h3>{title}</h3>
                  <p>{count ? line : selected.length ? 'No questions for these weeks' : 'Pick at least one week'}</p>
                  {id === 'mcq' && <span className="chip counts">Counts towards progress</span>}
                  <button className={`pill ${id === 'mcq' ? 'black' : 'white'}`} type="button" disabled={!count} onClick={start}>
                    {cta}
                  </button>
                </div>
              )
            })}
          </div>
        </>
      )}

      {mode === 'mcq' && mcq && quiz && (
        <div className="qcard">
          <p className="mut tiny eyebrow">
            {weekLabel.toUpperCase()} · {quiz.retry ? 'RETRY · ' : ''}QUESTION {mcqI + 1} OF {quiz.items.length} ·{' '}
            {results.filter(Boolean).length} CORRECT
          </p>
          <p className="prompt"><MathText>{mcq.q}</MathText></p>
          <div>
            {mcq.o.map((o, i) => {
              const state =
                picked === null ? '' : i === mcq.a ? ' correct' : i === picked ? ' wrong' : ''
              return (
                <button
                  className={`qopt${state}`}
                  type="button"
                  key={i}
                  onClick={() => {
                    if (picked !== null) return
                    setPicked(i)
                    setResults((r) => [...r, i === mcq.a])
                    // 1 or 0: an MCQ is simply right or wrong.
                    recordAnswer({
                      questionId: mcq.id ?? '',
                      score: i === mcq.a ? 1 : 0,
                      answer: mcq.o[i],
                      mode: 'quiz',
                    })
                  }}
                >
                  <MathText>{o}</MathText>
                </button>
              )
            })}
          </div>
          {picked !== null && (
            <div className="explain">
              {picked === mcq.a ? '✅ Correct. ' : '❌ Not quite. '}
              <MathText>{mcq.ex}</MathText>
            </div>
          )}
          {picked !== null && (
            <div className="btn-row right">
              <button
                className="pill white"
                type="button"
                onClick={() => {
                  if (mcqI + 1 >= quiz.items.length) void finishQuiz(quiz, results)
                  setMcqI((i) => i + 1)
                  setPicked(null)
                }}
              >
                {mcqI + 1 >= quiz.items.length ? 'See my score →' : 'Next →'}
              </button>
            </div>
          )}
        </div>
      )}

      {mode === 'mcq' && quizDone && quiz && (
        <div className="qcard quiz-summary">
          <p className="mut tiny eyebrow">{weekLabel.toUpperCase()} · QUIZ COMPLETE</p>
          <p className="score">
            {results.filter(Boolean).length} / {quiz.items.length}
            <span className="mut"> · {Math.round((results.filter(Boolean).length / quiz.items.length) * 100)}%</span>
          </p>
          {missed.length > 0 ? (
            <>
              <p className="mut t12">To go over:</p>
              <ol className="missed">
                {missed.map((q, i) => (
                  <li key={q.id ?? i}>
                    <MathText>{q.q}</MathText>
                    <div className="mut t12">
                      Answer: <MathText>{q.o[q.a]}</MathText>
                    </div>
                  </li>
                ))}
              </ol>
            </>
          ) : (
            <p className="mut t12">Every one right 🎉</p>
          )}
          <div className="btn-row center">
            {missed.length > 0 && (
              <button className="pill white" type="button" onClick={() => startQuiz(missed, true)}>
                Retry the {missed.length} missed
              </button>
            )}
            <button className="pill black" type="button" onClick={() => startQuiz(deck.mcq)}>
              New quiz
            </button>
          </div>
        </div>
      )}

      {mode === 'fc' && deck.fc.length > 0 && (
        <div>
          <p className="mut t12 center">
            {fcCard
              ? `${weekLabel} · card ${fcI + 1} of ${deck.fc.length} · again queue: ${fcAgain}`
              : `deck complete ✅ · ${fcAgain} requeued`}
          </p>
          <div className="fc">
            <div
              className={`fc-inner${flipped ? ' flipped' : ''}`}
              onClick={() => setFlipped((f) => !f)}
            >
              <div className="fc-face q">
                <span className="tag2">Question</span>
                <p>{fcCard ? <MathText>{fcCard.q}</MathText> : 'Session complete'}</p>
              </div>
              <div className="fc-face a">
                <span className="tag2">Answer</span>
                <p>
                  {fcCard
                    ? fcCard.a.split(/\s*Applied:\s*/).map((part, i) =>
                        i === 0 ? (
                          <span key={i}><MathText>{part.replace(/^Concept:\s*/, '')}</MathText></span>
                        ) : (
                          <span key={i} className="fc-applied">
                            <b>Applied:</b> <MathText>{part}</MathText>
                          </span>
                        )
                      )
                    : 'Go back to modes to run through the deck again.'}
                </p>
              </div>
            </div>
          </div>
          <div className="btn-row center">
            <button className="pill white danger" type="button" onClick={markAgain}>
              Again (1)
            </button>
            <button className="pill black good" type="button" onClick={markGot}>
              Got it (2)
            </button>
          </div>
          <p className="mut tiny center hint">click card to flip · 1 again · 2 got it</p>
        </div>
      )}

      {mode === 'sa' && sa && (
        <div className="sa-card">
          <p className="mut tiny eyebrow">
            {weekLabel.toUpperCase()} · PROBLEM {saI + 1}/{deck.sa.length}
          </p>
          <p className="prompt"><MathText>{sa.q}</MathText></p>
          <textarea
            className="field"
            placeholder="Work it out here: show the steps and the final answer…"
            value={saText}
            onChange={(e) => setSaText(e.target.value)}
          />
          <div className="btn-row right">
            <button className="pill black" type="button" disabled={marking} onClick={() => void checkShortAnswer()}>
              {marking ? 'Mentora is marking…' : 'Check with Mentora'}
            </button>
          </div>
          {saHits && (
            <div className="explain">
              <b>
                Mentora: {ratio >= 0.8 ? 'excellent' : ratio >= 0.5 ? 'solid answer' : 'not quite yet'} ·{' '}
                {Math.round(ratio * 100)}%
              </b>
              {saHits.feedback && <> <MathText>{saHits.feedback}</MathText></>}
              {saHits.hit.length > 0 && <> Covered: {saHits.hit.join(', ')}.</>}
              {saHits.miss.length > 0 && <> Still to add: {saHits.miss.join(', ')}.</>}
              <br />
              <br />
              <i>Model: <MathText>{sa.model}</MathText></i>
            </div>
          )}
          {saHits && (
            <div className="btn-row right">
              <button
                className="pill white"
                type="button"
                onClick={() => {
                  setSaI((i) => i + 1)
                  setSaText('')
                  setSaHits(null)
                }}
              >
                {saI + 1 < deck.sa.length ? 'Next problem →' : 'Finish'}
              </button>
            </div>
          )}
        </div>
      )}

      {mode === 'sa' && !sa && deck.sa.length > 0 && (
        <div className="card empty">All {deck.sa.length} problems done ✅</div>
      )}

      {mode !== 'hub' && (
        <div className="btn-row center back-row">
          <button
            className="pill white"
            type="button"
            onClick={() => {
              setMode('hub')
              setQuiz(null)
              setResults([])
              setMcqI(0)
              setPicked(null)
              setFcI(0)
              setFcAgain(0)
              setFlipped(false)
              setSaI(0)
              setSaText('')
              setSaHits(null)
            }}
          >
            ← Back to modes
          </button>
        </div>
      )}
    </div>
  )
}
