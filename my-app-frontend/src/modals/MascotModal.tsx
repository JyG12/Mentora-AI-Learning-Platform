import { useEffect, useState } from 'react'
import Modal from '../components/Modal'
import { MASCOTS, MASCOT_COLORS, MascotFace, parseMascot } from '../components/Mascot'
import { updateProfile } from '../lib/auth'
import { useApp } from '../state/appContext'
import { useToast } from '../state/toastContext'

/**
 * Just the mascot and its colour, opened from the pencil on Home's mascot.
 * Saved to the profile's mascot field as "<mascot>:<colour>" (PATCH /api/me).
 */
export default function MascotModal({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { user, setUser } = useApp()
  const toast = useToast()
  const [mascot, setMascot] = useState(parseMascot(user.mascot))
  const [saving, setSaving] = useState(false)

  // Re-prime from the live profile each time the dialog opens.
  useEffect(() => {
    if (open) setMascot(parseMascot(user.mascot))
  }, [open, user])

  const save = async () => {
    if (saving) return
    setSaving(true)
    const result = await updateProfile({ mascot: `${mascot.name}:${mascot.color}` })
    setSaving(false)
    if (!result.ok) return toast(result.error)
    setUser((u) => ({ ...u, mascot: result.data.profile.mascot ?? undefined }))
    toast('Mascot saved ✅')
    onClose()
  }

  return (
    <Modal open={open} onClose={onClose} dismissable={!saving}>
      <h3>Your mascot</h3>
      <p>Shown beside your greeting on Home, and it colours the sidebar.</p>

      <div className="mascot-pick" role="radiogroup" aria-label="Mascot">
        {MASCOTS.map((m) => (
          <label key={m.id} className="mascot-opt" title={m.label}>
            <input
              type="radio"
              name="mascot"
              checked={mascot.name === m.id}
              onChange={() => setMascot((v) => ({ ...v, name: m.id }))}
              disabled={saving}
              aria-label={m.label}
            />
            <MascotFace value={`${m.id}:${mascot.color}`} box={46} />
          </label>
        ))}
      </div>
      <div className="color-pick mascot-colors" role="radiogroup" aria-label="Mascot colour">
        <div className="color-row">
          {MASCOT_COLORS.map((c) => (
            <label key={c.id} className="swatch" title={c.label} style={{ background: c.hex }}>
              <input
                type="radio"
                name="mascot-color"
                checked={mascot.color === c.id}
                onChange={() => setMascot((v) => ({ ...v, color: c.id }))}
                disabled={saving}
                aria-label={c.label}
              />
            </label>
          ))}
        </div>
      </div>

      <div className="btnrow">
        <button className="pill white" type="button" onClick={onClose} disabled={saving}>
          Cancel
        </button>
        <button className="pill black" type="button" onClick={() => void save()} disabled={saving}>
          {saving ? 'Saving…' : 'Save'}
        </button>
      </div>
    </Modal>
  )
}
