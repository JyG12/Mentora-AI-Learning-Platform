import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type ComponentType,
} from 'react'
import ntuLogo from '../assets/ntu-logo.webp'
import LoadingScreen from '../components/LoadingScreen'
import Lion from '../components/Lion'
import {
  type AuthUser,
  type Profile,
  STRONG_PASSWORD,
  forgotPassword,
  getAccessToken,
  checkSession,
  getSession,
  login,
  register,
  signOut,
  warmUpBackend,
} from '../lib/auth'
import './LoginPage.css'

type View = 'login' | 'register' | 'forgot'
type Session = { user: AuthUser; profile?: Profile | null }
type ToastType = 'default' | 'error' | 'success'

const STEP_NAMES = ['Account', 'Studies', 'Preferences']
const TOTAL_STEPS = STEP_NAMES.length
const SCHOOLS = ['Engineering', 'Science', 'Business', 'Humanities', 'Medicine']
const YEARS = ['Year 1', 'Year 2', 'Year 3', 'Year 4']
const GOALS = ['25 minutes', '50 minutes', '75 minutes']

/** What the mascot says above each form. */
const BUBBLES: Record<View, string> = {
  login: 'Welcome back! Ready for a session?',
  register: "Hi, I'm your study buddy. Let's set you up!",
  forgot: 'Happens to the best of us. Let me help.',
}

/** A password box with a show/hide toggle, so a typo can be checked. */
function PasswordInput({
  id,
  value,
  onChange,
  autoComplete,
}: {
  id: string
  value: string
  onChange: (value: string) => void
  autoComplete: string
}) {
  const [shown, setShown] = useState(false)
  return (
    <div className="pass-wrap">
      <input
        id={id}
        type={shown ? 'text' : 'password'}
        className="login-input"
        autoComplete={autoComplete}
        value={value}
        onChange={(e) => onChange(e.target.value)}
      />
      <button
        type="button"
        className="pass-toggle"
        aria-label={shown ? 'Hide password' : 'Show password'}
        aria-pressed={shown}
        onClick={() => setShown((v) => !v)}
      >
        {shown ? 'Hide' : 'Show'}
      </button>
    </div>
  )
}

/** A mastery ring like Home's, drawn for the preview card. */
function PreviewRing({ pct }: { pct: number }) {
  const r = 15
  const c = 2 * Math.PI * r
  return (
    <svg className="fc-ring" viewBox="0 0 36 36" width="40" height="40" aria-hidden="true">
      <circle cx="18" cy="18" r={r} fill="none" stroke="#efede3" strokeWidth="4" />
      <circle
        cx="18"
        cy="18"
        r={r}
        fill="none"
        stroke="#161616"
        strokeWidth="4"
        strokeLinecap="round"
        strokeDasharray={`${(c * pct) / 100} ${c}`}
        transform="rotate(-90 18 18)"
      />
    </svg>
  )
}

/** The left half of the landing page: the default mascot, the orb on lime,
 *  ringed by small previews of what Mentora does, so the page shows the app
 *  rather than describing it. The previews are illustrations, not data. */
function LandingHero({ bubble }: { bubble: string }) {
  return (
    <aside className="landing-hero">
      <div className="hero-brand">
        <span className="hero-dot" />
        Mentora <span className="hero-brand-sub">· NTU</span>
      </div>

      <div className="hero-stage">
        <div className="hero-orbit" aria-hidden="true">
          <div className="float-card fc-plan">
            <span className="fc-tag">Smart Planner</span>
            <b>Hypothesis testing</b>
            <small>Tomorrow · 2:00 pm · 60 min</small>
          </div>
          <div className="float-card fc-mastery">
            <PreviewRing pct={72} />
            <span>
              <b>72%</b>
              <small>Week 6 mastery</small>
            </span>
          </div>
          <div className="float-card fc-streak">
            🔥 <b>5-day</b> streak
          </div>
          <div className="float-card fc-teach">
            <small>Teach-back</small>
            “So the p-value is the chance of seeing this if…”
          </div>
        </div>

        <div className="hero-center">
          <div className="hero-bubble" key={bubble}>
            {bubble}
          </div>
          <div className="hero-mascot">
            <span className="hero-ring r1" />
            <span className="hero-ring r2" />
            <span className="hero-face">
              <Lion size={170} />
            </span>
          </div>
        </div>
      </div>

      <div className="hero-copy">
        <h2>
          Revise smarter, <em>not longer.</em>
        </h2>
        <p>
          Mentora plans your revision around your timetable, quizzes you on what is slipping, and has you teach it
          back until it sticks.
        </p>
      </div>
    </aside>
  )
}

export default function LoginPage({
  authedView: AuthedView,
}: {
  /** Rendered in place of the login screen once a session exists. */
  authedView?: ComponentType<{
    user: AuthUser
    profile: Profile | null
    onLogout: () => void
  }>
}) {
  const [view, setView] = useState<View>('login')
  const [session, setSession] = useState<Session | null>(null)
  // True while a stored token is being verified with the backend, so the login
  // form does not flash in front of an already-signed-in visitor.
  const [checking, setChecking] = useState(() => Boolean(getAccessToken()))

  // Login fields
  const [liEmail, setLiEmail] = useState('')
  const [liPassword, setLiPassword] = useState('')
  const [liLoading, setLiLoading] = useState(false)

  // Forgot fields
  const [fpEmail, setFpEmail] = useState('')
  const [fpLoading, setFpLoading] = useState(false)

  // Register fields
  const [rgName, setRgName] = useState('')
  const [rgEmail, setRgEmail] = useState('')
  const [rgPass, setRgPass] = useState('')
  const [rgPass2, setRgPass2] = useState('')
  const [rgSchool, setRgSchool] = useState(SCHOOLS[0])
  const [rgYear, setRgYear] = useState(YEARS[0])
  const [rgGoal, setRgGoal] = useState(GOALS[0])
  const [rgTime, setRgTime] = useState('19:00')
  const [rgLoading, setRgLoading] = useState(false)

  // Stepper
  const [curStep, setCurStep] = useState(1)
  const stepBusyRef = useRef(false)
  const viewportRef = useRef<HTMLDivElement | null>(null)
  const panelRefs = useRef<Array<HTMLDivElement | null>>([null, null, null])

  // Logout loading
  const [logoutLoading, setLogoutLoading] = useState(false)

  // Toast
  const [toast, setToast] = useState<{ message: string; type: ToastType; visible: boolean }>({
    message: '',
    type: 'default',
    visible: false,
  })
  const toastTimerRef = useRef<number | null>(null)

  const showToast = useCallback((message: string, type: ToastType = 'default', duration = 3500) => {
    if (toastTimerRef.current !== null) window.clearTimeout(toastTimerRef.current)
    setToast({ message, type, visible: true })
    toastTimerRef.current = window.setTimeout(() => {
      setToast((t) => ({ ...t, visible: false }))
    }, duration)
  }, [])

  // A stored token is verified with the backend on load, so an
  // already-signed-in visitor goes straight to the signed-in view. When the
  // backend cannot be reached (it sleeps on Render's free tier and takes most
  // of a minute to wake) the session is kept and the check is retried, with
  // a message, instead of dropping a signed-in student onto the login form.
  const [waking, setWaking] = useState(0)
  useEffect(() => {
    if (!getAccessToken()) {
      warmUpBackend()
      return
    }
    let cancelled = false
    let attempts = 0
    const RETRY_MS = 5000
    const MAX_ATTEMPTS = 36 // three minutes of trying before giving up
    const attempt = () => {
      attempts += 1
      void checkSession().then((check) => {
        if (cancelled) return
        if (check.state === 'ok') {
          setSession({ user: check.user, profile: check.profile })
          setChecking(false)
          return
        }
        if (check.state === 'expired' || attempts >= MAX_ATTEMPTS) {
          setChecking(false)
          return
        }
        setWaking(attempts)
        window.setTimeout(attempt, RETRY_MS)
      })
    }
    attempt()
    return () => {
      cancelled = true
    }
  }, [])

  // Initialize panel visibility once refs are attached.
  useLayoutEffect(() => {
    panelRefs.current.forEach((p, i) => {
      if (p) p.hidden = i !== 0
    })
  }, [])

  // Reset stepper whenever the register view opens.
  useEffect(() => {
    if (view !== 'register') return
    setCurStep(1)
    stepBusyRef.current = false
    panelRefs.current.forEach((p, i) => {
      if (!p) return
      p.hidden = i !== 0
      p.style.transform = ''
      p.style.opacity = ''
    })
    if (viewportRef.current) viewportRef.current.style.height = ''
  }, [view])

  const validateStep = useCallback(
    (n: number): boolean => {
      if (n === 1) {
        const name = rgName.trim()
        const em = rgEmail.trim()
        if (!name || !em) {
          showToast('Please enter your full name and email', 'error')
          return false
        }
        if (!em.includes('@')) {
          showToast('Please enter a valid email address', 'error')
          return false
        }
        if (!STRONG_PASSWORD.test(rgPass)) {
          showToast(
            'Password must be 8+ characters with a number, an uppercase and a lowercase letter',
            'error'
          )
          return false
        }
        if (rgPass !== rgPass2) {
          showToast('Passwords do not match', 'error')
          return false
        }
      }
      return true
    },
    [rgName, rgEmail, rgPass, rgPass2, showToast]
  )

  const goToStep = useCallback(
    (n: number, dir: number) => {
      if (stepBusyRef.current || n === curStep || n < 1 || n > TOTAL_STEPS) return
      if (dir > 0 && !validateStep(curStep)) return

      const vp = viewportRef.current
      const oldP = panelRefs.current[curStep - 1]
      const newP = panelRefs.current[n - 1]
      if (!vp || !oldP || !newP) return

      stepBusyRef.current = true
      const oldH = vp.offsetHeight

      const outAnim = oldP.animate(
        [
          { transform: 'translateX(0)', opacity: 1 },
          { transform: `translateX(${dir > 0 ? -24 : 24}px)`, opacity: 0 },
        ],
        { duration: 150, easing: 'ease-in' }
      )
      outAnim.onfinish = () => {
        oldP.hidden = true
        newP.hidden = false

        vp.style.height = 'auto'
        const newH = vp.offsetHeight
        vp.style.height = oldH + 'px'
        void vp.offsetHeight

        newP.style.transform = `translateX(${dir > 0 ? 24 : -24}px)`
        newP.style.opacity = '0'
        vp.style.height = newH + 'px'

        const inAnim = newP.animate(
          [
            { transform: `translateX(${dir > 0 ? 24 : -24}px)`, opacity: 0 },
            { transform: 'translateX(0)', opacity: 1 },
          ],
          { duration: 280, easing: 'cubic-bezier(0.33,1,0.68,1)' }
        )
        inAnim.onfinish = () => {
          newP.style.transform = ''
          newP.style.opacity = ''
          stepBusyRef.current = false
        }

        setCurStep(n)
      }
    },
    [curStep, validateStep]
  )

  const handleLogin = async (e: React.FormEvent) => {
    e.preventDefault()
    const email = liEmail.trim().toLowerCase()
    const password = liPassword
    if (!email || !password) {
      showToast('Enter your email and password', 'error')
      return
    }
    setLiLoading(true)
    const result = await login(email, password)
    if (!result.ok) {
      showToast(result.error, 'error')
      setLiLoading(false)
      return
    }
    showToast('Log in successful! Redirecting...', 'success')
    // /api/login only returns the auth user. The registration details (name,
    // school, year) live on the profile row that /api/me returns, and the app
    // seeds its greeting and settings from them, so read the full session
    // before handing over rather than showing the demo student's details.
    const full = await getSession()
    setLiLoading(false)
    setSession(full ? { user: full.user, profile: full.profile } : { user: result.data.user })
  }

  const handleRegister = async () => {
    if (curStep < TOTAL_STEPS) {
      goToStep(curStep + 1, 1)
      return
    }
    if (!validateStep(1)) {
      goToStep(1, -1)
      return
    }
    if (rgLoading) return

    const fullName = rgName.trim()
    const email = rgEmail.trim().toLowerCase()
    const password = rgPass

    // The backend creates the Auth0 user and the public.users profile row
    // from these fields.
    setRgLoading(true)
    const result = await register({
      name: fullName,
      email,
      password,
      school: rgSchool,
      year: rgYear,
      goal: rgGoal,
      time: rgTime,
    })
    setRgLoading(false)

    if (!result.ok) {
      showToast(result.error, 'error')
      return
    }

    if (result.data.confirmation_required || !result.data.user) {
      showToast(
        `Almost there, ${fullName.split(' ')[0]}! Check your inbox for a confirmation link, then log in.`,
        'success',
        8000
      )
      setLiEmail(email)
      setLiPassword('')
      setView('login')
      return
    }

    const user = result.data.user
    showToast(`Welcome aboard, ${fullName.split(' ')[0]}!`, 'success')
    setTimeout(() => setSession({ user }), 1800)
  }

  // Auth0 emails a reset link; the new password is chosen on Auth0's reset
  // page, after which the user comes back here to log in.
  const handleForgot = async (e: React.FormEvent) => {
    e.preventDefault()
    const email = fpEmail.trim().toLowerCase()
    if (!email || !email.includes('@')) {
      showToast('Enter your email address', 'error')
      return
    }
    setFpLoading(true)
    const result = await forgotPassword(email)
    setFpLoading(false)
    if (!result.ok) {
      showToast(result.error, 'error')
      return
    }
    // The backend deliberately does not reveal whether the account exists.
    showToast('If an account exists for that email, a reset link is on its way.', 'success', 7000)
    setLiEmail(email)
    setView('login')
  }

  const handleLogout = async () => {
    setLogoutLoading(true)
    await signOut()
    setLogoutLoading(false)
    setSession(null)
    setLiPassword('')
    setView('login')
  }

  const openForgot = () => {
    setFpEmail(liEmail.trim())
    setView('forgot')
  }

  return (
    <div className="login-root">
      {session ? (
        AuthedView ? (
          <AuthedView
            user={session.user}
            profile={session.profile ?? null}
            onLogout={handleLogout}
          />
        ) : (
        <main id="app-view">
          <div className="login-card">
            <div className="ntu-lockup">
              <img
                className="ntu-logo"
                src={ntuLogo}
                alt="Nanyang Technological University, Singapore"
                width={1028}
                height={396}
              />
            </div>
            <h1>You're signed in</h1>
            <p className="who">
              Signed in as <b>{session?.user?.email ?? ''}</b>
            </p>
            <button
              type="button"
              className="logout-btn"
              onClick={handleLogout}
              disabled={logoutLoading}
            >
              Log out
            </button>
          </div>
        </main>
        )
      ) : checking ? (
        <LoadingScreen
          status={waking > 0 && waking < 3 ? 'Reconnecting to the server…' : 'Restoring your session…'}
          waited={waking * 5}
        />
      ) : (
        <div id="login-screen">
          <LandingHero bubble={BUBBLES[view]} />
          <div className="landing-form">
            <div className="login-card">
              {view === 'login' && (
                <form onSubmit={handleLogin} noValidate>
                  <h1>Welcome back</h1>
                  <p className="sub">Log in to pick up where you left off.</p>
                  <label className="lbl" htmlFor="li-email">
                    Email
                  </label>
                  <input
                    id="li-email"
                    type="email"
                    className="login-input"
                    autoComplete="email"
                    placeholder="you@e.ntu.edu.sg"
                    value={liEmail}
                    onChange={(e) => setLiEmail(e.target.value)}
                  />
                  <div className="lbl-row">
                    <label className="lbl" htmlFor="li-pass">
                      Password
                    </label>
                    <button type="button" className="text-btn" onClick={openForgot}>
                      Forgot password?
                    </button>
                  </div>
                  <PasswordInput
                    id="li-pass"
                    autoComplete="current-password"
                    value={liPassword}
                    onChange={setLiPassword}
                  />
                  <button type="submit" className="login-btn" disabled={liLoading}>
                    {liLoading ? 'Logging in…' : 'Log in'}
                  </button>
                  <p className="switch">
                    New to Mentora?{' '}
                    <button type="button" className="text-btn strong" onClick={() => setView('register')}>
                      Create an account
                    </button>
                  </p>
                </form>
              )}

              {view === 'forgot' && (
                <form onSubmit={handleForgot} noValidate>
                  <h1>Reset your password</h1>
                  <p className="sub">We'll email you a link to choose a new one.</p>
                  <label className="lbl" htmlFor="fp-email">
                    Email
                  </label>
                  <input
                    id="fp-email"
                    type="email"
                    className="login-input"
                    autoComplete="email"
                    placeholder="you@e.ntu.edu.sg"
                    value={fpEmail}
                    onChange={(e) => setFpEmail(e.target.value)}
                    autoFocus
                  />
                  <button type="submit" className="login-btn" disabled={fpLoading}>
                    {fpLoading ? 'Sending…' : 'Send reset link'}
                  </button>
                  <p className="switch">
                    <button type="button" className="text-btn strong" onClick={() => setView('login')}>
                      ← Back to log in
                    </button>
                  </p>
                </form>
              )}

              {view === 'register' && (
                <form
                  noValidate
                  onSubmit={(e) => {
                    e.preventDefault()
                    void handleRegister()
                  }}
                >
                  <h1>Create your account</h1>
                  <p className="sub">Three quick steps, and Mentora fits itself to you.</p>

                  <div className="stepper">
                    {/* A labelled progress bar: each step can be clicked to go back to it. */}
                    <div className="indicators">
                      {STEP_NAMES.map((name, i) => {
                        const n = i + 1
                        const state = n === curStep ? ' active' : n < curStep ? ' complete' : ''
                        return (
                          <button
                            key={name}
                            type="button"
                            className={`s-ind${state}`}
                            aria-current={n === curStep ? 'step' : undefined}
                            onClick={() => goToStep(n, n > curStep ? 1 : -1)}
                          >
                            <i />
                            <span>
                              {n}. {name}
                            </span>
                          </button>
                        )
                      })}
                    </div>

                    <div className="step-viewport" ref={viewportRef}>
                      <div
                        className="step-panel"
                        ref={(el) => {
                          panelRefs.current[0] = el
                        }}
                      >
                        <label className="lbl" htmlFor="rg-name">
                          Full name
                        </label>
                        <input
                          id="rg-name"
                          type="text"
                          className="login-input"
                          autoComplete="name"
                          value={rgName}
                          onChange={(e) => setRgName(e.target.value)}
                        />
                        <label className="lbl" htmlFor="rg-email">
                          Email
                        </label>
                        <input
                          id="rg-email"
                          type="email"
                          className="login-input"
                          autoComplete="email"
                          placeholder="you@e.ntu.edu.sg"
                          value={rgEmail}
                          onChange={(e) => setRgEmail(e.target.value)}
                        />
                        <label className="lbl" htmlFor="rg-pass">
                          Password
                        </label>
                        <PasswordInput
                          id="rg-pass"
                          autoComplete="new-password"
                          value={rgPass}
                          onChange={setRgPass}
                        />
                        <p className="hint">8 or more characters, with a number, an uppercase and a lowercase letter.</p>
                        <label className="lbl" htmlFor="rg-pass2">
                          Confirm password
                        </label>
                        <PasswordInput
                          id="rg-pass2"
                          autoComplete="new-password"
                          value={rgPass2}
                          onChange={setRgPass2}
                        />
                      </div>

                      <div
                        className="step-panel"
                        ref={(el) => {
                          panelRefs.current[1] = el
                        }}
                      >
                        <label className="lbl" htmlFor="rg-school">
                          School
                        </label>
                        <select
                          id="rg-school"
                          className="field"
                          value={rgSchool}
                          onChange={(e) => setRgSchool(e.target.value)}
                        >
                          {SCHOOLS.map((s) => (
                            <option key={s}>{s}</option>
                          ))}
                        </select>
                        <label className="lbl" htmlFor="rg-year">
                          Year of study
                        </label>
                        <select
                          id="rg-year"
                          className="field"
                          value={rgYear}
                          onChange={(e) => setRgYear(e.target.value)}
                        >
                          {YEARS.map((y) => (
                            <option key={y}>{y}</option>
                          ))}
                        </select>
                      </div>

                      <div
                        className="step-panel"
                        ref={(el) => {
                          panelRefs.current[2] = el
                        }}
                      >
                        <div className="two-col">
                          <div>
                            <label className="lbl" htmlFor="rg-goal">
                              Daily focus goal
                            </label>
                            <select
                              id="rg-goal"
                              className="field"
                              value={rgGoal}
                              onChange={(e) => setRgGoal(e.target.value)}
                            >
                              {GOALS.map((g) => (
                                <option key={g}>{g}</option>
                              ))}
                            </select>
                          </div>
                          <div>
                            <label className="lbl" htmlFor="rg-time">
                              Daily reminder
                            </label>
                            <input
                              id="rg-time"
                              type="time"
                              className="login-input"
                              value={rgTime}
                              onChange={(e) => setRgTime(e.target.value)}
                            />
                          </div>
                        </div>

                        <dl className="review-box">
                          <div className="row">
                            <dt>Name</dt>
                            <dd>{rgName.trim() || '—'}</dd>
                          </div>
                          <div className="row">
                            <dt>Email</dt>
                            <dd>{rgEmail.trim() || '—'}</dd>
                          </div>
                          <div className="row">
                            <dt>School</dt>
                            <dd>
                              {rgSchool} · {rgYear}
                            </dd>
                          </div>
                          <div className="row">
                            <dt>Plan</dt>
                            <dd>
                              {rgGoal} a day · reminder at {rgTime}
                            </dd>
                          </div>
                        </dl>
                      </div>
                    </div>

                    <div className="step-footer">
                      <button
                        type="button"
                        className={`step-back${curStep === 1 ? ' hide' : ''}`}
                        onClick={() => goToStep(curStep - 1, -1)}
                      >
                        ← Back
                      </button>
                      <button type="submit" className="step-next" disabled={rgLoading}>
                        {rgLoading
                          ? 'Creating account…'
                          : curStep === TOTAL_STEPS
                            ? 'Create account'
                            : 'Continue'}
                      </button>
                    </div>
                  </div>
                  <p className="switch">
                    Already have an account?{' '}
                    <button type="button" className="text-btn strong" onClick={() => setView('login')}>
                      Log in
                    </button>
                  </p>
                </form>
              )}
            </div>
            <p className="landing-foot">Built for NTU students · Follows the academic calendar · Syncs with Google Calendar</p>
          </div>
        </div>
      )}

      <div className={`toast${toast.visible ? ' show' : ''} ${toast.type}`}>{toast.message}</div>
    </div>
  )
}
