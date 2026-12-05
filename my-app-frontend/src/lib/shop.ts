// The mascot shop (routes/shop.py): focus coins spent on things for the
// mascot to wear. Every call answers with the whole shop plus the focus
// stats, so the mascot on Home and the Focus page redraws straight away.
import type { Gear, GearSlot } from '../components/MascotGear'
import { apiCall, type ApiResult } from './auth'
import type { Coins, FocusStats } from './focus'
import { tzOffset } from './format'

export type ShopItem = {
  id: string
  slot: GearSlot
  name: string
  price: number
  level: number
  /** Everyone's without buying. */
  free: boolean
  /** Only the blob mascot can wear it. */
  blob: boolean
}

export type ShopPage = {
  coins: Coins
  level: number
  owned: string[]
  gear: Gear
  items: ShopItem[]
  stats: FocusStats
}

export const SLOT_LABELS: { slot: GearSlot; label: string }[] = [
  { slot: 'eyes', label: 'Eyes' },
  { slot: 'mouth', label: 'Mouth' },
  { slot: 'outfit', label: 'Outfits' },
  { slot: 'face', label: 'Glasses' },
  { slot: 'hat', label: 'Hats' },
  { slot: 'neck', label: 'Neck' },
  { slot: 'held', label: 'Held' },
  { slot: 'background', label: 'Backgrounds' },
  { slot: 'color', label: 'Colours' },
]

/** The slots only the blob has; it always has some eyes and a mouth. */
export const BLOB_SLOTS: GearSlot[] = ['eyes', 'mouth', 'outfit', 'face']
export const REQUIRED: GearSlot[] = ['eyes', 'mouth']

const q = () => `?tz_offset_minutes=${tzOffset()}`

export const fetchShop = (): Promise<ApiResult<ShopPage>> => apiCall<ShopPage>(`/api/shop${q()}`)

export const buyItem = (item_id: string): Promise<ApiResult<ShopPage>> =>
  apiCall<ShopPage>(`/api/shop/buy${q()}`, { method: 'POST', body: JSON.stringify({ item_id }) })

/** Wear `item_id` in `slot`, or take the slot off with null. */
export const equipItem = (slot: GearSlot, item_id: string | null): Promise<ApiResult<ShopPage>> =>
  apiCall<ShopPage>(`/api/shop/equip${q()}`, { method: 'POST', body: JSON.stringify({ slot, item_id }) })
