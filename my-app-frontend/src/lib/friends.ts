// Friends, kept by the backend (routes/friends.py): the student's name#tag,
// their friends and requests, and how long each friend has focused. Every
// call answers with the whole Friends page, so the page just shows the
// latest answer.
import type { Gear } from '../components/MascotGear'
import { apiCall, type ApiResult } from './auth'
import { tzOffset } from './format'

export type Person = {
  name: string
  handle: string | null
  tag: string | null
  /** The profile's "<mascot>:<colour>". */
  mascot: string | null
  avatar_url: string | null
  /** What their mascot is wearing from the shop. */
  gear: Gear
}

export type Study = {
  today_minutes: number
  week_minutes: number
  total_minutes: number
  level: number
  /** A focus block is running right now. */
  focusing: boolean
}

export type Friend = Person & Study & { friendship_id: string; since: string }
export type FriendRequest = Person & { friendship_id: string; sent_at: string }

export type FriendsPage = {
  me: Person & Study
  friends: Friend[]
  incoming: FriendRequest[]
  outgoing: FriendRequest[]
}

const q = () => `?tz_offset_minutes=${tzOffset()}`

export const nameTag = (p: Pick<Person, 'handle' | 'tag'>): string => (p.handle ? `${p.handle}#${p.tag}` : '')

export const fetchFriends = (): Promise<ApiResult<FriendsPage>> => apiCall<FriendsPage>(`/api/friends${q()}`)

export const renameHandle = (handle: string): Promise<ApiResult<FriendsPage>> =>
  apiCall<FriendsPage>(`/api/friends/me${q()}`, { method: 'PATCH', body: JSON.stringify({ handle }) })

export const sendRequest = (name_tag: string): Promise<ApiResult<FriendsPage>> =>
  apiCall<FriendsPage>(`/api/friends/requests${q()}`, { method: 'POST', body: JSON.stringify({ name_tag }) })

export const acceptRequest = (id: string): Promise<ApiResult<FriendsPage>> =>
  apiCall<FriendsPage>(`/api/friends/${encodeURIComponent(id)}/accept${q()}`, { method: 'POST' })

/** Decline a request, cancel one sent, or unfriend. */
export const removeFriend = (id: string): Promise<ApiResult<FriendsPage>> =>
  apiCall<FriendsPage>(`/api/friends/${encodeURIComponent(id)}${q()}`, { method: 'DELETE' })

export type Period = 'today' | 'week' | 'all'

export const PERIODS: { id: Period; label: string; key: keyof Study }[] = [
  { id: 'today', label: 'Today', key: 'today_minutes' },
  { id: 'week', label: 'This week', key: 'week_minutes' },
  { id: 'all', label: 'All time', key: 'total_minutes' },
]
