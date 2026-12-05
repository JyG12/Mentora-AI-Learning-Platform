// The focus timer's blocks, kept by the backend (routes/focus.py) so study
// time adds up across devices and survives a reload. The browser only draws
// the countdown: the server decides how long a block has run, and every
// answer carries the student's stats so the mascot can grow straight away.
import { apiCall, type ApiResult } from './auth'
import type { Gear } from '../components/MascotGear'
import { tzOffset } from './format'

export type FocusStatus = 'running' | 'paused' | 'completed' | 'abandoned'

export type FocusSession = {
  session_id: string
  module_id: string | null
  planned_minutes: number
  status: FocusStatus
  focused_seconds: number
  remaining_seconds: number
  /** When a running block will finish, ISO; null while paused. */
  ends_at: string | null
}

export type MascotGrowth = {
  level: number
  xp: number
  /** XP at which this level began, and at which the next one does. */
  level_xp: number
  next_level_xp: number
  /** A block was given up since the last one finished, today. */
  sleepy: boolean
  /** What it is wearing from the shop (lib/shop.ts). */
  gear: Gear
}

export type Coins = { earned: number; spent: number; balance: number }

export type FocusStats = {
  today_minutes: number
  week_minutes: number
  total_minutes: number
  completed_today: number
  /** The last 14 days, oldest first; today is last. */
  days: { date: string; minutes: number }[]
  /** This week's minutes per module, most first; module_id null is "no module". */
  modules: { module_id: string | null; module_code: string; minutes: number }[]
  mascot: MascotGrowth
  coins: Coins
}

export type FocusState = { session: FocusSession | null; stats: FocusStats }

const q = () => `?tz_offset_minutes=${tzOffset()}`

export const fetchFocus = (): Promise<ApiResult<FocusState>> => apiCall<FocusState>(`/api/focus${q()}`)

export const startFocus = (minutes: number, moduleId: string | null): Promise<ApiResult<FocusState>> =>
  apiCall<FocusState>(`/api/focus/start${q()}`, {
    method: 'POST',
    body: JSON.stringify({ minutes, module_id: moduleId }),
  })

export type FocusAction = 'pause' | 'resume' | 'finish' | 'give-up'

export const focusAction = (id: string, action: FocusAction): Promise<ApiResult<FocusState>> =>
  apiCall<FocusState>(`/api/focus/${encodeURIComponent(id)}/${action}${q()}`, { method: 'POST' })

/** The rules, as focus.py has them, for the page to explain. */
export const GIVE_UP_XP = 10
export const coinsFor = (minutes: number): number => Math.floor(minutes / 5) + 2
