import { useEffect, useState } from 'react'
import Modal from '../components/Modal'
import { deleteAvatar, updateProfile, uploadAvatar, type Profile } from '../lib/auth'
import { useApp } from '../state/appContext'
import { useToast } from '../state/toastContext'

const YEARS = ['Year 1', 'Year 2', 'Year 3', 'Year 4']
const GOALS = [30, 45, 60, 90, 120]
/** Larger than any phone photo; it is shrunk before it is sent anyway. */
const MAX_PHOTO_BYTES = 15 * 1024 * 1024
const PHOTO_PX = 512

/** The middle square of an image, PHOTO_PX across, as a JPEG. */
async function squarePhoto(file: File): Promise<Blob> {
  const bitmap = await createImageBitmap(file)
  const side = Math.min(bitmap.width, bitmap.height)
  const canvas = document.createElement('canvas')
  canvas.width = canvas.height = Math.min(PHOTO_PX, side)
  const ctx = canvas.getContext('2d')
  if (!ctx) throw new Error('no canvas')
  ctx.drawImage(
    bitmap,
    (bitmap.width - side) / 2,
    (bitmap.height - side) / 2,
    side,
    side,
    0,
    0,
    canvas.width,
    canvas.height
  )
  bitmap.close()
  return new Promise((resolve, reject) =>
    canvas.toBlob((b) => (b ? resolve(b) : reject(new Error('encode failed'))), 'image/jpeg', 0.9)
  )
}

/**
 * Profile and settings, saved to the backend's users row (PATCH /api/me),
 * opened from the top bar's avatar. The email is Auth0's and is shown but not
 * editable. The daily goal is what the revision planner uses as its block
 * length. The photo goes up on Save (POST /api/me/avatar) after being cropped
 * to a square here. The mascot has its own dialog (MascotModal).
 */
export default function SettingsModal({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { user, setUser } = useApp()
  const toast = useToast()

  const [name, setName] = useState(user.name)
  const [year, setYear] = useState(user.year)
  const [course, setCourse] = useState(user.course)
  const [goal, setGoal] = useState(user.goalMinutes ?? 60)
  // A newly picked photo waiting for Save, or the current one marked for removal.
  const [photo, setPhoto] = useState<{ blob: Blob; url: string } | null>(null)
  const [removePhoto, setRemovePhoto] = useState(false)
  const [saving, setSaving] = useState(false)
  const shownPhoto = photo?.url ?? (removePhoto ? '' : user.avatarUrl ?? '')

  // Let go of the preview's object URL once it is replaced or the dialog closes.
  useEffect(() => () => {
    if (photo) URL.revokeObjectURL(photo.url)
  }, [photo])

  const pickPhoto = async (file: File) => {
    if (!/^image\/(png|jpeg|webp)$/.test(file.type)) return toast('Choose a PNG, JPEG or WebP image')
    if (file.size > MAX_PHOTO_BYTES) return toast('That image is over 15 MB')
    try {
      const blob = await squarePhoto(file)
      setPhoto({ blob, url: URL.createObjectURL(blob) })
      setRemovePhoto(false)
    } catch {
      toast('Could not read that image')
    }
  }

  // Re-prime from the live profile each time the dialog opens.
  useEffect(() => {
    if (!open) return
    setName(user.name)
    setYear(user.year)
    setCourse(user.course)
    setGoal(user.goalMinutes ?? 60)
    setPhoto(null)
    setRemovePhoto(false)
  }, [open, user])

  const save = async () => {
    if (!name.trim()) return toast('Your name cannot be empty')
    if (saving) return
    setSaving(true)
    // The photo first: if it fails, nothing else is saved and the dialog stays open.
    let avatar: Profile | null = null
    if (photo || removePhoto) {
      const sent = photo ? await uploadAvatar(photo.blob) : await deleteAvatar()
      if (!sent.ok) {
        setSaving(false)
        return toast(sent.status === 404 ? 'Profile photos are not available yet' : sent.error)
      }
      avatar = sent.data.profile
    }
    const result = await updateProfile({
      full_name: name.trim(),
      school: course.trim(),
      year_of_study: year || null,
      daily_goal_minutes: goal,
    })
    setSaving(false)
    if (!result.ok) {
      if (avatar) setUser((u) => ({ ...u, avatarUrl: avatar.avatar_url ?? undefined }))
      return toast(result.error)
    }
    const p = result.data.profile
    setUser((u) => ({
      ...u,
      name: p.full_name?.trim() || u.name,
      year: typeof p.year_of_study === 'number' ? `Year ${p.year_of_study}` : '',
      course: p.school?.trim() || '',
      goalMinutes: p.daily_goal_minutes ?? undefined,
      mascot: p.mascot ?? undefined,
      avatarUrl: (avatar ? avatar.avatar_url : p.avatar_url) ?? undefined,
    }))
    toast('Profile saved ✅')
    onClose()
  }

  return (
    <Modal open={open} onClose={onClose} dismissable={!saving}>
      <h3>Profile &amp; settings</h3>
      <p>Used for your greeting, the planner's block length and your reminders.</p>

      <label className="lbl flush">Profile photo</label>
      <div className="photo-row">
        <span className="photo-preview" aria-hidden>
          {shownPhoto ? <img src={shownPhoto} alt="" /> : (name.trim()[0] || 'O').toUpperCase()}
        </span>
        <div className="btn-row">
          <label className={`pill white sm${saving ? ' is-disabled' : ''}`}>
            {shownPhoto ? 'Change photo' : 'Upload photo'}
            <input
              type="file"
              accept="image/png,image/jpeg,image/webp"
              hidden
              disabled={saving}
              onChange={(e) => {
                const file = e.target.files?.[0]
                e.target.value = ''
                if (file) void pickPhoto(file)
              }}
            />
          </label>
          {shownPhoto && (
            <button
              className="pill white sm"
              type="button"
              disabled={saving}
              onClick={() => {
                setPhoto(null)
                setRemovePhoto(true)
              }}
            >
              Remove
            </button>
          )}
        </div>
      </div>
      <p className="mut t12">PNG, JPEG or WebP. Cropped to a square and shown in the top bar.</p>

      <label className="lbl">Full name</label>
      <input className="field" value={name} onChange={(e) => setName(e.target.value)} disabled={saving} />

      <label className="lbl">Email address</label>
      <input className="field" type="email" value={user.email} readOnly disabled title="Your sign-in email" />

      <label className="lbl">Year of study</label>
      <select className="field" value={year} onChange={(e) => setYear(e.target.value)} disabled={saving}>
        <option value="">Select your year</option>
        {YEARS.map((y) => (
          <option key={y}>{y}</option>
        ))}
      </select>

      <label className="lbl">Course</label>
      <input
        className="field"
        placeholder="e.g. B.Eng Industrial Engineering"
        value={course}
        onChange={(e) => setCourse(e.target.value)}
        disabled={saving}
      />

      <label className="lbl">Daily study goal</label>
      <select className="field" value={goal} onChange={(e) => setGoal(Number(e.target.value))} disabled={saving}>
        {GOALS.map((g) => (
          <option key={g} value={g}>
            {g} minutes a day
          </option>
        ))}
      </select>
      <p className="mut t12">The revision planner makes each day's block this long.</p>

      <div className="btnrow">
        <button className="pill white" type="button" onClick={onClose} disabled={saving}>
          Cancel
        </button>
        <button className="pill black" type="button" onClick={() => void save()} disabled={saving}>
          {saving ? 'Saving…' : 'Save changes'}
        </button>
      </div>
    </Modal>
  )
}
