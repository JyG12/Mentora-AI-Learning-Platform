import { useCallback, useState } from 'react'
import { DAY, today } from '../lib/format'
import { useApp } from '../state/appContext'
import { useNextEvent, type NextEvent } from '../state/useNextEvent'
import type { View } from '../types'
import { BellIcon, CalendarIcon, MenuIcon } from './icons'
import NotifsPanel from './NotifsPanel'
import StreakPopover from './StreakPopover'
import TimerPopover from './TimerPopover'
import './Topbar.css'

const TITLES: Record<View, string> = {
  home: 'Home',
  classrooms: 'My Classrooms',
  module: 'Module Overview',
  calendar: 'Study Calendar',
  deadlines: 'Tests & Deadlines',
  focus: 'Focus',
  friends: 'Friends',
  rooms: 'Study rooms',
  shop: 'Mascot shop',
}

/** "Now", "Today 14:00", "Tomorrow 09:00" or "Thu 26 Sep, 14:00". */
function when({ event, start, now }: NextEvent): string {
  if (now) return 'Now'
  const at = new Date(start)
  const midnight = new Date(at)
  midnight.setHours(0, 0, 0, 0)
  const days = Math.round((+midnight - today) / DAY)
  const day =
    days <= 0
      ? 'Today'
      : days === 1
        ? 'Tomorrow'
        : at.toLocaleDateString(undefined, { weekday: 'short', day: 'numeric', month: 'short' })
  if (event.all_day) return day
  const time = at.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' })
  return days > 1 ? `${day}, ${time}` : `${day} ${time}`
}

export default function Topbar() {
  const { view, navigate, railExpanded, toggleRail, unread, user, setModal, setCalMode } = useApp()
  const cal = useNextEvent()
  const [notifsOpen, setNotifsOpen] = useState(false)
  const closeNotifs = useCallback(() => setNotifsOpen(false), [])

  return (
    <header className="topbar">
      <div className="left">
        <button className="icon-btn" type="button" title={railExpanded ? 'Collapse menu' : 'Expand menu'} onClick={toggleRail}>
          <MenuIcon />
        </button>
        <h1>{TITLES[view]}</h1>
      </div>
      <div className="top-actions">
        <StreakPopover />
        <TimerPopover />
        {/* Like the bell: the badge is today's event count, shown once known
            and only when there is something on. */}
        <button
          className="icon-btn"
          type="button"
          title={
            cal === undefined
              ? 'Open today on the calendar'
              : `${cal.todayCount || 'No'} event${cal.todayCount === 1 ? '' : 's'} today` +
                (cal.next ? ` · Next: ${cal.next.event.title}, ${when(cal.next)}` : '')
          }
          aria-label={
            cal?.todayCount ? `${cal.todayCount} event${cal.todayCount === 1 ? '' : 's'} today, open the calendar` : 'Open the calendar'
          }
          onClick={() => {
            setCalMode('day')
            navigate('calendar')
          }}
        >
          <CalendarIcon />
          {!!cal?.todayCount && <span className="bdg">{cal.todayCount}</span>}
        </button>
        <button
          className="icon-btn"
          type="button"
          title="Notifications"
          aria-label={unread > 0 ? `Notifications, ${unread} to do` : 'Notifications'}
          aria-expanded={notifsOpen}
          onClick={() => setNotifsOpen((v) => !v)}
        >
          <BellIcon />
          {unread > 0 && <span className="bdg">{unread}</span>}
        </button>
        <button
          className="avatar"
          type="button"
          title="Profile & settings"
          onClick={() => setModal('settings')}
        >
          {user.avatarUrl ? <img src={user.avatarUrl} alt="" /> : (user.name[0] || 'O').toUpperCase()}
        </button>
      </div>
      <NotifsPanel open={notifsOpen} onClose={closeNotifs} />
    </header>
  )
}
