// Study rooms (routes/rooms.py): friends focusing together, each on their own
// timer. Every call answers with the whole page; polling GET is also how the
// backend knows the student is still in the room.
import { apiCall, type ApiResult } from './auth'
import { tzOffset } from './format'
import type { Person, Study } from './friends'

export type RoomTimer = {
  status: 'running' | 'paused' | 'idle'
  planned_minutes: number | null
  remaining_seconds: number | null
  ends_at: string | null
}

export type RoomMember = Person & Study & { is_me: boolean; joined_at: string; timer: RoomTimer }

export type Room = {
  room_id: string
  name: string
  is_owner: boolean
  owner: Person
  members: RoomMember[]
}

export type OpenRoom = {
  room_id: string
  name: string
  owner: Person
  members: (Pick<Person, 'name' | 'mascot' | 'avatar_url'> & { focusing: boolean })[]
}

export type RoomsPage = { room: Room | null; open: OpenRoom[] }

const q = () => `?tz_offset_minutes=${tzOffset()}`

export const fetchRooms = (): Promise<ApiResult<RoomsPage>> => apiCall<RoomsPage>(`/api/rooms${q()}`)

export const openRoom = (name: string): Promise<ApiResult<RoomsPage>> =>
  apiCall<RoomsPage>(`/api/rooms${q()}`, { method: 'POST', body: JSON.stringify({ name }) })

export const joinRoom = (id: string): Promise<ApiResult<RoomsPage>> =>
  apiCall<RoomsPage>(`/api/rooms/${encodeURIComponent(id)}/join${q()}`, { method: 'POST' })

export const leaveRoom = (): Promise<ApiResult<RoomsPage>> =>
  apiCall<RoomsPage>(`/api/rooms/leave${q()}`, { method: 'POST' })
