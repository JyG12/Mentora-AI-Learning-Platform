import { daysTo, fmtD } from '../lib/format'
import type { Deadline } from '../types'
import { ClockIcon, FileIcon, ListIcon } from './icons'
import './DeadlineRow.css'

function countdown(date: number): { cls: string; label: string } {
  const dd = daysTo(date)
  const cls = dd <= 1 ? 'soon' : dd <= 7 ? 'ok' : 'far'
  const label = dd < 0 ? Math.abs(dd) + 'd overdue' : dd === 0 ? 'today' : 'in ' + dd + 'd'
  return { cls, label }
}

/** "09:00", in the 24-hour form the calendar uses. */
function clock(t: number): string {
  const d = new Date(t)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${pad(d.getHours())}:${pad(d.getMinutes())}`
}

export default function DeadlineRow({ deadline }: { deadline: Deadline }) {
  const { cls, label } = countdown(deadline.date)
  const Icon =
    deadline.type === 'Exam' ? FileIcon : deadline.type === 'Revision' ? ClockIcon : ListIcon

  return (
    <div className="dl">
      <span className="ic">
        <Icon />
      </span>
      <div className="info">
        <div className="nm">{deadline.name}</div>
        <div className="sub">
          {deadline.eventType ?? deadline.type} · {fmtD(deadline.date)}
          {deadline.allDay === false && deadline.startsAt != null && ` · ${clock(deadline.startsAt)}`}
          {deadline.weightPercent != null && ` · ${deadline.weightPercent}%`}
          {deadline.inferred && ' · date estimated from the week'}
          {deadline.source === 'google' && ' · Google'}
        </div>
      </div>
      <span className={`count ${cls}`}>{label}</span>
    </div>
  )
}
