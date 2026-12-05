import { useEffect, useState } from 'react'
import LoadingScreen from './components/LoadingScreen'
import Rail from './components/Rail'
import Topbar from './components/Topbar'
import { warmUpBackend, type AuthUser, type Profile } from './lib/auth'
import { reasonMessage } from './lib/googleCalendar'
import { seedUser } from './data/seedData'
import AddModuleModal from './modals/AddModuleModal'
import MascotModal from './modals/MascotModal'
import SettingsModal from './modals/SettingsModal'
import AppProvider from './state/AppProvider'
import ToastProvider from './state/ToastProvider'
import { useApp } from './state/appContext'
import { useToast } from './state/toastContext'
import { useDashboardSync } from './state/useDashboardSync'
import type { User } from './types'
import CalendarView from './views/CalendarView'
import ClassroomsView from './views/ClassroomsView'
import DeadlinesView from './views/DeadlinesView'
import FocusView from './views/FocusView'
import FriendsView from './views/FriendsView'
import RoomsView from './views/RoomsView'
import ShopView from './views/ShopView'
import HomeView from './views/HomeView'
import ModuleView from './views/ModuleView'
import './styles/theme.css'

/**
 * Seed the profile from the signed-in user. The registration fields live on the
 * backend's Profile row, not on the auth user, so prefer it and leave anything
 * registration did not collect blank. Profile is null right
 * after a fresh login, before the session has been re-read.
 */
function userFrom(user: AuthUser, profile: Profile | null): User {
  const email = user.email ?? profile?.user_email ?? seedUser.email
  const name =
    profile?.full_name?.trim() ||
    user.metadata.full_name?.trim() ||
    email.split('@')[0] ||
    seedUser.name
  return {
    name,
    email,
    year:
      typeof profile?.year_of_study === 'number'
        ? `Year ${profile.year_of_study}`
        : seedUser.year,
    course: profile?.school?.trim() || seedUser.course,
    streak: seedUser.streak,
    goalMinutes: profile?.daily_goal_minutes ?? undefined,
    mascot: profile?.mascot ?? undefined,
    avatarUrl: profile?.avatar_url ?? undefined,
  }
}

function CurrentView() {
  const { view } = useApp()
  switch (view) {
    case 'home':
      return <HomeView />
    case 'classrooms':
      return <ClassroomsView />
    case 'module':
      return <ModuleView />
    case 'calendar':
      return <CalendarView />
    case 'deadlines':
      return <DeadlinesView />
    case 'focus':
      return <FocusView />
    case 'friends':
      return <FriendsView />
    case 'rooms':
      return <RoomsView />
    case 'shop':
      return <ShopView />
  }
}

/** Render's free tier sleeps a service after 15 idle minutes and takes most
 *  of a minute to wake. While the app is open, a health ping every 5 minutes
 *  (through the frontend's proxy, so it reaches both services) keeps them up. */
const KEEP_AWAKE_MS = 5 * 60_000
/** Never hold the loader longer than this; the page shows its own errors. */
const BOOT_MAX_SECONDS = 90

/**
 * Cover the app with the loader until its first data is in: the profile and
 * classrooms, the to-dos, and (when Home is the first page) Home's stats and
 * this week's events. The app renders underneath so it loads meanwhile, then
 * the loader fades out over a filled page.
 */
function useBoot(synced: boolean): { phase: 'loading' | 'leaving' | 'done'; status: string; waited: number } {
  const { view, homeReady, tasksBusy, user } = useApp()
  const [phase, setPhase] = useState<'loading' | 'leaving' | 'done'>('loading')
  const [waited, setWaited] = useState(0)
  // tasksBusy goes true again on every later save; only the first load counts.
  const [tasksLoaded, setTasksLoaded] = useState(false)
  useEffect(() => {
    if (!tasksBusy) setTasksLoaded(true)
  }, [tasksBusy])

  const ready = synced && tasksLoaded && (homeReady || view !== 'home')

  useEffect(() => {
    if (phase !== 'loading') return
    if (ready || waited >= BOOT_MAX_SECONDS) {
      setPhase('leaving')
      return
    }
    const h = window.setTimeout(() => setWaited((s) => s + 1), 1000)
    return () => window.clearTimeout(h)
  }, [phase, ready, waited])

  useEffect(() => {
    if (phase !== 'leaving') return
    const h = window.setTimeout(() => setPhase('done'), 400)
    return () => window.clearTimeout(h)
  }, [phase])

  const first = user.name.split(' ')[0]
  const status = !synced
    ? `Loading your modules, ${first}…`
    : !tasksLoaded
      ? 'Fetching your to-dos…'
      : 'Building your dashboard…'
  return { phase, status, waited }
}

function Shell({ onLogout }: { onLogout: () => void }) {
  const { railExpanded, modal, setModal, navigate, user } = useApp()
  const toast = useToast()
  const synced = useDashboardSync(onLogout)
  const boot = useBoot(synced)

  useEffect(() => {
    const h = window.setInterval(() => {
      if (document.visibilityState === 'visible') warmUpBackend()
    }, KEEP_AWAKE_MS)
    // Coming back to the tab after a while: start the backend waking now,
    // before the student clicks anything.
    const onVisible = () => {
      if (document.visibilityState === 'visible') warmUpBackend()
    }
    document.addEventListener('visibilitychange', onVisible)
    return () => {
      window.clearInterval(h)
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [])

  /* Google sends the student back here with ?calendar=connected, or
     ?calendar=error&reason=... The app boots to Home on a fresh load, so say
     how it went, open the calendar they started from, and take the flag off
     the address bar; a reload should not repeat the message. */
  useEffect(() => {
    const params = new URLSearchParams(window.location.search)
    const outcome = params.get('calendar')
    if (!outcome) return
    toast(
      outcome === 'connected'
        ? 'Google Calendar connected ✓'
        : reasonMessage(params.get('reason'))
    )
    navigate('calendar')
    params.delete('calendar')
    params.delete('reason')
    const query = params.toString()
    window.history.replaceState(null, '', window.location.pathname + (query ? `?${query}` : ''))
  }, [navigate, toast])

  return (
    <div className={`app-grid${railExpanded ? ' expanded' : ''}`}>
      <Rail onLogout={onLogout} />
      <main>
        <Topbar />
        <CurrentView />
      </main>
      <SettingsModal open={modal === 'settings'} onClose={() => setModal(null)} />
      <MascotModal open={modal === 'mascot'} onClose={() => setModal(null)} />
      <AddModuleModal open={modal === 'addModule'} onClose={() => setModal(null)} />
      {boot.phase !== 'done' && (
        <LoadingScreen
          /* The colour is known once the profile has a mascot or the
             dashboard has loaded; before that the lion shows alone. */
          mascot={user.mascot ?? (synced ? null : undefined)}
          status={boot.status}
          waited={boot.waited}
          leaving={boot.phase === 'leaving'}
        />
      )}
    </div>
  )
}

/** The signed-in study platform: everything the prototype had, minus its mock login. */
export default function StudyApp({
  user,
  profile,
  onLogout,
}: {
  user: AuthUser
  profile: Profile | null
  onLogout: () => void
}) {
  return (
    <div className="ntu-app">
      <ToastProvider>
        <AppProvider key={user.id} accountId={user.id} initialUser={userFrom(user, profile)}>
          <Shell onLogout={onLogout} />
        </AppProvider>
      </ToastProvider>
    </div>
  )
}
