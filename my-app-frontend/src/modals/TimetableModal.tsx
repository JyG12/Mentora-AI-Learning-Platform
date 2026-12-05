import { useEffect, useState } from 'react'
import Modal from '../components/Modal'
import { importTimetable, type TimetableImported } from '../lib/timetable'

/**
 * Import timetable: upload (or paste) what STARS shows, and the classes go
 * straight onto the calendar. Importing again replaces the classes an earlier
 * import added, so it is also how a student updates them after add/drop.
 */
export default function TimetableModal({
  open,
  googleConnected,
  onClose,
  onImported,
}: {
  open: boolean
  googleConnected: boolean
  onClose: () => void
  onImported: (result: TimetableImported) => void
}) {
  const [file, setFile] = useState<File | null>(null)
  const [text, setText] = useState('')
  const [addModules, setAddModules] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    if (!open) return
    setFile(null)
    setText('')
    setError('')
    setBusy(false)
  }, [open])

  const run = async () => {
    const source = file ?? text.trim()
    if (!source) return setError('Choose a screenshot or PDF, or paste the timetable text.')
    setBusy(true)
    setError('')
    const result = await importTimetable(source, addModules)
    setBusy(false)
    if (!result.ok) return setError(result.error)
    onImported(result.data)
  }

  return (
    <Modal open={open} onClose={onClose} dismissable={!busy}>
      <h3>Import timetable</h3>
      <p>
        In STARS, open <strong>Check/Print Courses Registered</strong> (or your timetable) and take a screenshot or save
        it as a PDF. Each class is added to your calendar every week it runs, skipping recess week. If anything comes out
        wrong, just edit that event.
      </p>
      {googleConnected && (
        <p className="mut tiny">
          Your Google Calendar is connected, so these classes go there too. If your timetable is already in Google
          Calendar, you don't need to import it — it shows up here already.
        </p>
      )}

      <label className="lbl">Screenshot or PDF</label>
      <input
        className="field"
        type="file"
        accept="image/png,image/jpeg,image/webp,image/heic,application/pdf"
        onChange={(e) => setFile(e.target.files?.[0] ?? null)}
        disabled={busy}
      />

      <label className="lbl">…or paste the timetable text</label>
      <textarea
        className="field notes"
        placeholder="Select the table in STARS, copy it, and paste it here"
        value={text}
        onChange={(e) => setText(e.target.value)}
        disabled={busy || !!file}
      />

      <label className="check-row">
        <input type="checkbox" checked={addModules} onChange={(e) => setAddModules(e.target.checked)} disabled={busy} />
        Add a classroom for any course I don't have yet
      </label>
      <p className="mut tiny">Importing again later replaces these classes, so you can re-import after add/drop.</p>

      {error && <p className="tt-warn">{error}</p>}

      <div className="btnrow">
        <button className="pill white" type="button" onClick={onClose} disabled={busy}>
          Cancel
        </button>
        <button className="pill black" type="button" onClick={() => void run()} disabled={busy || (!file && !text.trim())}>
          {busy ? 'Adding your classes…' : 'Import'}
        </button>
      </div>
    </Modal>
  )
}
