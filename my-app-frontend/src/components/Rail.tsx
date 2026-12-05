import type { CSSProperties } from 'react'
import ntuLogo from '../assets/ntu-logo.webp'
import { useApp } from '../state/appContext'
import type { View } from '../types'
import {
  CalendarIcon,
  DeadlineIcon,
  FolderIcon,
  FriendsIcon,
  HomeIcon,
  PowerIcon,
  RoomIcon,
  TimerIcon,
} from './icons'
import { railTone } from './Mascot'
import './Rail.css'

const NAV: Array<{ view: View; label: string; Icon: typeof HomeIcon }> = [
  { view: 'home', label: 'Home', Icon: HomeIcon },
  { view: 'classrooms', label: 'Classrooms', Icon: FolderIcon },
  { view: 'calendar', label: 'Calendar', Icon: CalendarIcon },
  { view: 'deadlines', label: 'Deadlines', Icon: DeadlineIcon },
  { view: 'focus', label: 'Focus', Icon: TimerIcon },
  { view: 'friends', label: 'Friends', Icon: FriendsIcon },
  { view: 'rooms', label: 'Study rooms', Icon: RoomIcon },
]

export default function Rail({ onLogout }: { onLogout: () => void }) {
  const { view, navigate, user } = useApp()

  return (
    <nav className="rail" style={railTone(user.mascot) as CSSProperties}>
      <div className="brand" onClick={() => navigate('home')}>
        <img
          className="brand-logo"
          src={ntuLogo}
          alt="Nanyang Technological University, Singapore"
          width={1028}
          height={396}
        />
        <span className="btxt">Mentora</span>
      </div>

      {NAV.map(({ view: v, label, Icon }) => (
        <button
          key={v}
          type="button"
          className={`nav${view === v ? ' active' : ''}`}
          onClick={() => navigate(v)}
        >
          <Icon className="icn" />
          <span className="label">{label}</span>
        </button>
      ))}

      <div className="spacer" />

      <button type="button" className="nav" onClick={onLogout}>
        <PowerIcon className="icn" />
        <span className="label">Log out</span>
      </button>
    </nav>
  )
}
