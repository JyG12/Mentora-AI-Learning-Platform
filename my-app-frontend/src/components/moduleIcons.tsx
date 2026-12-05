// The icons and colours a student can give a module. The names match the
// backend's MODULE_ICONS (routes/classrooms.py); no icon stored is 'screen'.
import type { ComponentType, ReactNode, SVGProps } from 'react'
import { ScreenIcon } from './icons'

type IconProps = SVGProps<SVGSVGElement>

const stroke = {
  viewBox: '0 0 24 24',
  fill: 'none',
  stroke: 'currentColor',
  strokeWidth: 1.8,
  strokeLinecap: 'round',
  strokeLinejoin: 'round',
} as const

const icon = (paths: ReactNode) =>
  function ModuleGlyph(p: IconProps) {
    return (
      <svg {...stroke} {...p}>
        {paths}
      </svg>
    )
  }

export const MODULE_ICONS: Array<{ id: string; label: string; Icon: ComponentType<IconProps> }> = [
  { id: 'screen', label: 'Screen', Icon: ScreenIcon },
  {
    id: 'book',
    label: 'Book',
    Icon: icon(
      <>
        <path d="M4 19.5V5a2 2 0 0 1 2-2h14v14H6a2 2 0 0 0-2 2.5z" />
        <path d="M4 19.5A2 2 0 0 0 6 21h14v-4" />
      </>
    ),
  },
  {
    id: 'flask',
    label: 'Lab',
    Icon: icon(
      <>
        <path d="M9 3h6M10 3v6L4.5 19a1.5 1.5 0 0 0 1.3 2.2h12.4a1.5 1.5 0 0 0 1.3-2.2L14 9V3" />
        <path d="M7 15h10" />
      </>
    ),
  },
  {
    id: 'atom',
    label: 'Science',
    Icon: icon(
      <>
        <circle cx="12" cy="12" r="1.6" />
        <ellipse cx="12" cy="12" rx="10" ry="4" />
        <ellipse cx="12" cy="12" rx="10" ry="4" transform="rotate(60 12 12)" />
        <ellipse cx="12" cy="12" rx="10" ry="4" transform="rotate(120 12 12)" />
      </>
    ),
  },
  {
    id: 'calculator',
    label: 'Maths',
    Icon: icon(
      <>
        <rect x="5" y="2" width="14" height="20" rx="2" />
        <path d="M8 6h8M8 11h.01M12 11h.01M16 11h.01M8 15h.01M12 15h.01M16 15v3M8 18.5h.01M12 18.5h.01" />
      </>
    ),
  },
  {
    id: 'code',
    label: 'Code',
    Icon: icon(<path d="m8 7-5 5 5 5M16 7l5 5-5 5M14 4l-4 16" />),
  },
  {
    id: 'chart',
    label: 'Data',
    Icon: icon(<path d="M3 3v18h18M7 15l4-4 3 3 6-6" />),
  },
  {
    id: 'globe',
    label: 'World',
    Icon: icon(
      <>
        <circle cx="12" cy="12" r="9" />
        <path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18" />
      </>
    ),
  },
  {
    id: 'brain',
    label: 'Mind',
    Icon: icon(
      <>
        <path d="M9 4a3 3 0 0 0-3 3 3 3 0 0 0-2 5 3 3 0 0 0 2 5 3 3 0 0 0 6 1V5a2 2 0 0 0-3-1z" />
        <path d="M15 4a3 3 0 0 1 3 3 3 3 0 0 1 2 5 3 3 0 0 1-2 5 3 3 0 0 1-6 1" />
      </>
    ),
  },
  {
    id: 'palette',
    label: 'Design',
    Icon: icon(
      <>
        <path d="M12 3a9 9 0 1 0 0 18c1.1 0 1.8-.9 1.5-1.9-.3-1 .4-2.1 1.5-2.1H17a4 4 0 0 0 4-4c0-5.5-4-10-9-10z" />
        <circle cx="7.5" cy="11" r="1" />
        <circle cx="10.5" cy="7" r="1" />
        <circle cx="15" cy="7.5" r="1" />
      </>
    ),
  },
  {
    id: 'music',
    label: 'Music',
    Icon: icon(
      <>
        <path d="M9 18V5l11-2v13" />
        <circle cx="6.5" cy="18" r="2.5" />
        <circle cx="17.5" cy="16" r="2.5" />
      </>
    ),
  },
  {
    id: 'gear',
    label: 'Engineering',
    Icon: icon(
      <>
        <circle cx="12" cy="12" r="3" />
        <path d="M12 2v3M12 19v3M4.9 4.9l2.1 2.1M17 17l2.1 2.1M2 12h3M19 12h3M4.9 19.1 7 17M17 7l2.1-2.1" />
      </>
    ),
  },
  {
    id: 'leaf',
    label: 'Nature',
    Icon: icon(
      <>
        <path d="M5 19C5 10 11 4 20 4c0 9-6 15-15 15z" />
        <path d="M5 19 13 11" />
      </>
    ),
  },
  {
    id: 'scale',
    label: 'Law',
    Icon: icon(
      <>
        <path d="M12 3v18M7 21h10M5 7h14M12 5l-7 2M12 5l7 2" />
        <path d="m5 7-3 7a3 3 0 0 0 6 0zM19 7l-3 7a3 3 0 0 0 6 0z" />
      </>
    ),
  },
  {
    id: 'briefcase',
    label: 'Business',
    Icon: icon(
      <>
        <rect x="3" y="7" width="18" height="13" rx="2" />
        <path d="M9 7V5a2 2 0 0 1 2-2h2a2 2 0 0 1 2 2v2M3 13h18" />
      </>
    ),
  },
  {
    id: 'pen',
    label: 'Writing',
    Icon: icon(<path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L8 18l-4 1 1-4z" />),
  },
]

export function ModuleIcon({ name, ...p }: { name?: string } & IconProps) {
  const found = MODULE_ICONS.find((i) => i.id === name) ?? MODULE_ICONS[0]
  return <found.Icon {...p} />
}

/** The module colours on offer: the backend's six defaults, then six more. */
export const MODULE_COLORS = [
  '#0b66c3',
  '#e08a00',
  '#1f9d57',
  '#7a4cc2',
  '#c2410c',
  '#0e7490',
  '#d50000',
  '#e67c73',
  '#f6bf26',
  '#33b679',
  '#3f51b5',
  '#616161',
]
