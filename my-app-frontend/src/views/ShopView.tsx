// The mascot shop: spend the coins finished focus blocks earn on things for
// the mascot. The blob (components/Blob.tsx) can be dressed head to toe --
// eyes, mouth, outfits, glasses -- and every mascot can wear hats, neck
// items, things to hold, backgrounds and colours. Basic eyes, mouths and a
// tee are free. Each tile shows the item on the student's own mascot (on a
// blob, for the blob's own items). Bought items are kept and can be worn or
// taken off at any time; some need a level first. Everything comes from
// /api/shop (lib/shop.ts); after a change the app's focus stats are re-read
// so the mascot on Home matches.
import { useCallback, useEffect, useState } from 'react'
import { BLOB_DEFAULTS } from '../components/Blob'
import GrowingMascot from '../components/GrowingMascot'
import { parseMascot } from '../components/Mascot'
import type { GearSlot } from '../components/MascotGear'
import { updateProfile, type ApiResult } from '../lib/auth'
import { BLOB_SLOTS, buyItem, equipItem, fetchShop, REQUIRED, SLOT_LABELS, type ShopItem, type ShopPage } from '../lib/shop'
import { useApp } from '../state/appContext'
import { useToast } from '../state/toastContext'
import './ShopView.css'

export default function ShopView() {
  const toast = useToast()
  const { user, setUser, refreshFocus, navigate } = useApp()
  const [shop, setShop] = useState<ShopPage | null>(null)
  const [error, setError] = useState<string | null>(null)
  const mine = parseMascot(user.mascot)
  const isBlob = mine.name === 'blob'
  const [slot, setSlot] = useState<GearSlot>(isBlob ? 'eyes' : 'hat')
  const [busy, setBusy] = useState<string | null>(null)

  const load = useCallback(async () => {
    const result = await fetchShop()
    if (result.ok) setShop(result.data)
    else setError(result.error)
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  const act = async (id: string, call: Promise<ApiResult<ShopPage>>, done: string) => {
    setBusy(id)
    const result = await call
    setBusy(null)
    if (!result.ok) return toast(result.error)
    setShop(result.data)
    toast(done)
    void refreshFocus()
  }

  const becomeBlob = async () => {
    setBusy('blob')
    const result = await updateProfile({ mascot: `blob:${mine.color}` })
    setBusy(null)
    if (!result.ok) return toast(result.error)
    setUser((u) => ({ ...u, mascot: result.data.profile.mascot ?? undefined }))
    toast('Say hi to your blob 👋')
  }

  if (!shop) {
    return (
      <section className="shop-page">
        <div className="card empty">
          {error ? (
            <>
              <p>{error}</p>
              <button className="pill white" type="button" onClick={() => void load()}>
                Try again
              </button>
            </>
          ) : (
            <p className="mut">Opening the shop…</p>
          )}
        </div>
      </section>
    )
  }

  const owned = new Set(shop.owned)
  const worn = (s: GearSlot) => shop.gear[s] ?? (isBlob ? BLOB_DEFAULTS[s] : undefined)
  const blobTab = BLOB_SLOTS.includes(slot)

  const tile = (item: ShopItem) => {
    const wearing = worn(item.slot) === item.id
    const have = item.free || owned.has(item.id)
    const locked = !have && shop.level < item.level
    const short = item.price - shop.coins.balance
    const wearable = !item.blob || isBlob
    let button
    if (wearing) {
      button = REQUIRED.includes(item.slot) ? (
        <span className="shop-worn">Wearing ✓</span>
      ) : (
        <button className="pill black sm" type="button" disabled={!!busy} onClick={() => void act(item.id, equipItem(item.slot, null), `Took off the ${item.name.toLowerCase()}`)}>
          Wearing ✓
        </button>
      )
    } else if (have) {
      button = (
        <button
          className="pill white sm"
          type="button"
          disabled={!!busy || !wearable}
          title={wearable ? undefined : 'Only the blob can wear this'}
          onClick={() => void act(item.id, equipItem(item.slot, item.id), `Wearing the ${item.name.toLowerCase()}`)}
        >
          {item.free ? 'Free · Wear' : 'Wear'}
        </button>
      )
    } else if (locked) {
      button = (
        <button className="pill white sm" type="button" disabled>
          🔒 Level {item.level}
        </button>
      )
    } else {
      button = (
        <button
          className="pill yellow sm"
          type="button"
          disabled={!!busy || short > 0}
          title={short > 0 ? `${short} more coins needed` : undefined}
          onClick={() => void act(item.id, buyItem(item.id), `Bought the ${item.name.toLowerCase()} 🎉`)}
        >
          🪙 {item.price}
        </button>
      )
    }
    // Shown on the student's mascot, or on a blob for what only a blob wears.
    const look = item.blob ? `blob:${mine.color}` : user.mascot
    const preview = item.blob || isBlob ? { ...shop.gear, [item.slot]: item.id } : { [item.slot]: item.id }
    return (
      <div key={item.id} className={`shop-tile${wearing ? ' wearing' : ''}${locked ? ' locked' : ''}`}>
        <div className="shop-preview">
          <GrowingMascot value={look} box={64} growth={null} gear={preview} scene />
        </div>
        <div className="shop-name">{item.name}</div>
        {button}
      </div>
    )
  }

  return (
    <section className="shop-page">
      <div className="card shop-hero">
        <GrowingMascot value={user.mascot} box={120} growth={null} gear={shop.gear} scene />
        <div className="shop-hero-text">
          <h2>Mascot shop</h2>
          <div className="shop-coins">
            🪙 <strong>{shop.coins.balance}</strong> coins
          </div>
          <p className="mut tiny">
            Finished focus blocks earn 1 coin per 5 minutes, plus 2 for finishing (25 minutes earns 7). Level{' '}
            {shop.level} · higher levels unlock fancier things.
          </p>
          <button className="pill white sm" type="button" onClick={() => navigate('focus')}>
            ← Back to Focus
          </button>
        </div>
      </div>

      <div className="card">
        <div className="shop-tabs" role="tablist">
          {SLOT_LABELS.map((s) => (
            <button key={s.slot} type="button" role="tab" aria-selected={slot === s.slot} className={slot === s.slot ? 'on' : ''} onClick={() => setSlot(s.slot)}>
              {s.label}
            </button>
          ))}
        </div>
        {blobTab && !isBlob && (
          <div className="shop-blob-note">
            <span>Eyes, mouths, outfits and glasses are for the blob, the mascot you can dress up.</span>
            <button className="pill black sm" type="button" disabled={!!busy} onClick={() => void becomeBlob()}>
              Switch to the blob
            </button>
          </div>
        )}
        <div className="shop-grid">{shop.items.filter((i) => i.slot === slot).map(tile)}</div>
      </div>
    </section>
  )
}
