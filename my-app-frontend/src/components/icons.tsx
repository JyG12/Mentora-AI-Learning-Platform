// Every inline SVG the app uses. Keeping them here means the views stay
// readable and the icons can be reused without duplicating path data.
import type { ComponentType, SVGProps } from 'react'
import type { IconName } from '../types'

type IconProps = SVGProps<SVGSVGElement>

const stroke = {
  viewBox: '0 0 24 24',
  fill: 'none',
  stroke: 'currentColor',
  strokeWidth: 1.8,
  strokeLinecap: 'round',
  strokeLinejoin: 'round',
} as const

export function ClockIcon(p: IconProps) {
  return (
    <svg {...stroke} {...p}>
      <circle cx="12" cy="12" r="9" />
      <path d="M12 7v5l3 2" />
    </svg>
  )
}

export function FileIcon(p: IconProps) {
  return (
    <svg {...stroke} {...p}>
      <path d="M6 2h8l4 4v16H6z" />
      <path d="M14 2v4h4" />
    </svg>
  )
}

export function ListIcon(p: IconProps) {
  return (
    <svg {...stroke} {...p}>
      <path d="M8 6h13M8 12h13M8 18h13M3.5 6h.01M3.5 12h.01M3.5 18h.01" />
    </svg>
  )
}

export function ChartIcon(p: IconProps) {
  return (
    <svg {...stroke} {...p}>
      <path d="M5 20v-6M11 20V6M17 20v-9M3 20h18" />
    </svg>
  )
}

export function PinIcon(p: IconProps) {
  return (
    <svg {...stroke} {...p}>
      <path d="M12 2v3M4.9 4.9l2.1 2.1M19.1 4.9 17 7M12 9a6 6 0 0 0-6 6v3l-2 3h16l-2-3v-3a6 6 0 0 0-6-6z" />
    </svg>
  )
}

export function EditIcon(p: IconProps) {
  return (
    <svg {...stroke} {...p}>
      <path d="m14 4 6 6-10 10H4v-6z" />
    </svg>
  )
}

export function TrashIcon(p: IconProps) {
  return (
    <svg {...stroke} {...p}>
      <path d="M4 7h16M9 7V4h6v3m-8 0 1 13h8l1-13" />
    </svg>
  )
}

export function DeadlineIcon(p: IconProps) {
  return (
    <svg {...stroke} {...p}>
      <path d="M6 2h8l4 4v16H6z" />
      <path d="M14 2v4h4M9 13h6M9 17h6" />
    </svg>
  )
}

export function HomeIcon(p: IconProps) {
  return (
    <svg {...stroke} {...p}>
      <path d="M3 10.5 12 3l9 7.5" />
      <path d="M5 9.5V21h14V9.5" />
    </svg>
  )
}

export function FolderIcon(p: IconProps) {
  return (
    <svg {...stroke} {...p}>
      <path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z" />
    </svg>
  )
}

export function CalendarIcon(p: IconProps) {
  return (
    <svg {...stroke} {...p}>
      <rect x="3" y="5" width="18" height="16" rx="2" />
      <path d="M3 9h18M8 3v4M16 3v4" />
    </svg>
  )
}

export function BellIcon(p: IconProps) {
  return (
    <svg {...stroke} {...p}>
      <path d="M6 9a6 6 0 1 1 12 0c0 5 2 6 2 6H4s2-1 2-6" />
      <path d="M10 20a2 2 0 0 0 4 0" />
    </svg>
  )
}

export function PlugIcon(p: IconProps) {
  return (
    <svg {...stroke} {...p}>
      <path d="M9 7V3m6 4V3M7 7h10v4a5 5 0 0 1-10 0zM12 16v5" />
    </svg>
  )
}

export function MenuIcon(p: IconProps) {
  return (
    <svg {...stroke} strokeWidth={2} {...p}>
      <path d="M4 6h16M4 12h16M4 18h16" />
    </svg>
  )
}

/** A filled lightning bolt, for the study streak. */
export function BoltIcon(p: IconProps) {
  return (
    <svg viewBox="0 0 24 24" fill="currentColor" stroke="currentColor" strokeWidth={1.2} strokeLinejoin="round" {...p}>
      <path d="M13.5 2 4.5 13.5h6L9.5 22l9-11.5h-6z" />
    </svg>
  )
}

export function ChevronDownIcon(p: IconProps) {
  return (
    <svg {...stroke} {...p}>
      <path d="m6 9 6 6 6-6" />
    </svg>
  )
}

export function TimerIcon(p: IconProps) {
  return (
    <svg {...stroke} strokeWidth={2} {...p}>
      <circle cx="12" cy="13" r="8" />
      <path d="M12 9v4l2.5 2.5M9 2h6" />
    </svg>
  )
}

export function FriendsIcon(p: IconProps) {
  return (
    <svg {...stroke} strokeWidth={2} {...p}>
      <circle cx="9" cy="8" r="3.5" />
      <path d="M2.5 20c.6-3.6 3.2-5.5 6.5-5.5s5.9 1.9 6.5 5.5" />
      <path d="M16 4.8a3.5 3.5 0 0 1 0 6.4M18 14.8c2 .7 3.2 2.4 3.5 5.2" />
    </svg>
  )
}

export function RoomIcon(p: IconProps) {
  return (
    <svg {...stroke} strokeWidth={2} {...p}>
      <path d="M4 21V5a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2v16M2 21h20" />
      <path d="M14 12.5v1" />
    </svg>
  )
}

export function UploadIcon(p: IconProps) {
  return (
    <svg {...stroke} strokeWidth={2} {...p}>
      <path d="M12 16V4m0 0 4 4m-4-4L8 8" />
      <path d="M4 20h16" />
    </svg>
  )
}

export function SearchIcon(p: IconProps) {
  return (
    <svg {...stroke} strokeWidth={2} {...p}>
      <circle cx="11" cy="11" r="7" />
      <path d="m20 20-3.5-3.5" />
    </svg>
  )
}

export function ChatIcon(p: IconProps) {
  return (
    <svg {...stroke} {...p}>
      <path d="M21 12a8 8 0 0 1-8 8H4l1.5-3.2A8 8 0 1 1 21 12z" />
    </svg>
  )
}

export function GridIcon(p: IconProps) {
  return (
    <svg {...stroke} {...p}>
      <rect x="4" y="4" width="7" height="7" rx="2" />
      <rect x="13" y="4" width="7" height="7" rx="2" />
      <rect x="4" y="13" width="7" height="7" rx="2" />
      <rect x="13" y="13" width="7" height="7" rx="2" />
    </svg>
  )
}

export function CardsIcon(p: IconProps) {
  return (
    <svg {...stroke} {...p}>
      <rect x="7" y="3" width="14" height="12" rx="2" />
      <path d="M3 8v11a2 2 0 0 0 2 2h12" />
    </svg>
  )
}

export function ScreenIcon(p: IconProps) {
  return (
    <svg {...stroke} {...p}>
      <rect x="3" y="4" width="18" height="12" rx="2" />
      <path d="M8 20h8m-4-4v4" />
    </svg>
  )
}

export function PlusIcon(p: IconProps) {
  return (
    <svg {...stroke} strokeWidth={2} {...p}>
      <path d="M12 5v14M5 12h14" />
    </svg>
  )
}

export function CheckIcon(p: IconProps) {
  return (
    <svg {...stroke} strokeWidth={3} {...p}>
      <path d="m5 13 4 4L19 7" />
    </svg>
  )
}

export function LockIcon(p: IconProps) {
  return (
    <svg {...stroke} {...p}>
      <rect x="5" y="11" width="14" height="10" rx="2" />
      <path d="M8 11V8a4 4 0 0 1 8 0v3" />
    </svg>
  )
}

/** The mascot in the home greeting. */
export function DogIcon(p: IconProps) {
  return (
    <svg viewBox="0 0 24 24" {...p}>
      <g fill="none" stroke="#161616" strokeWidth={1.5} strokeLinecap="round" strokeLinejoin="round">
        <path
          d="M12 2C8 2 5 5 5 9c0 2.5 1.5 4.5 3.5 5.5L7 21h10l-1.5-6.5C17.5 13.5 19 11.5 19 9c0-4-3-7-7-7z"
          fill="#fff"
          stroke="none"
        />
        <path d="M12 2C8 2 5 5 5 9c0 2.5 1.5 4.5 3.5 5.5L7 21h10l-1.5-6.5C17.5 13.5 19 11.5 19 9c0-4-3-7-7-7z" />
        <path d="M5 9c-1.5 0-3-1-3-3s1.5-3 3-3" />
        <path d="M19 9c1.5 0 3-1 3-3s-1.5-3-3-3" />
        <circle cx="9" cy="9" r="1" fill="#161616" />
        <circle cx="15" cy="9" r="1" fill="#161616" />
        <path
          d="M12 12c-1 0-2 .5-2 1.5S11 15 12 15s2-.5 2-1.5S13 12 12 12z"
          fill="#161616"
        />
      </g>
    </svg>
  )
}

export function PowerIcon(p: IconProps) {
  return (
    <svg {...stroke} {...p}>
      <path d="M12 4v8" />
      <path d="M7.5 7a7 7 0 1 0 9 0" />
    </svg>
  )
}

/* The Google "G". Deliberately off the shared stroke preset: it is a brand
   mark, so it keeps Google's own colours and fills. */
export function GoogleIcon(p: IconProps) {
  return (
    <svg viewBox="0 0 24 24" {...p}>
      <path
        fill="#4285f4"
        d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92a5.06 5.06 0 0 1-2.2 3.31v2.77h3.57c2.08-1.92 3.27-4.74 3.27-8.09z"
      />
      <path
        fill="#34a853"
        d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84A11 11 0 0 0 12 23z"
      />
      <path
        fill="#fbbc05"
        d="M5.84 14.1a6.6 6.6 0 0 1 0-4.2V7.06H2.18a11 11 0 0 0 0 9.88l3.66-2.84z"
      />
      <path
        fill="#ea4335"
        d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1a11 11 0 0 0-9.82 6.06l3.66 2.84c.87-2.6 3.3-4.52 6.16-4.52z"
      />
    </svg>
  )
}

export function RefreshIcon(p: IconProps) {
  return (
    <svg {...stroke} {...p}>
      <path d="M20 12a8 8 0 1 1-2.34-5.66" />
      <path d="M20 4v4.5h-4.5" />
    </svg>
  )
}

/** A side panel: shows or hides a list beside the content. */
export function PanelIcon(p: IconProps) {
  return (
    <svg {...stroke} {...p}>
      <rect x="3" y="4" width="18" height="16" rx="3" />
      <path d="M9 4v16" />
    </svg>
  )
}

/** Chat settings: three sliders. */
export function SlidersIcon(p: IconProps) {
  return (
    <svg {...stroke} {...p}>
      <path d="M4 6h9M17 6h3M4 12h3M11 12h9M4 18h11M19 18h1" />
      <circle cx="15" cy="6" r="2" />
      <circle cx="9" cy="12" r="2" />
      <circle cx="17" cy="18" r="2" />
    </svg>
  )
}

/** Icons the notification feed can reference by name. */
export const NOTIF_ICONS: Record<IconName, ComponentType<IconProps>> = {
  clock: ClockIcon,
  file: FileIcon,
  list: ListIcon,
  chart: ChartIcon,
  pin: PinIcon,
  edit: EditIcon,
  trash: TrashIcon,
}
