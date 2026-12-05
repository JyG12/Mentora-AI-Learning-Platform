import { useEffect, useState } from 'react'
import Modal from '../components/Modal'
import ModuleLookPicker, { type ModuleLook } from '../components/ModuleLookPicker'
import { MODULE_COLORS } from '../components/moduleIcons'
import { classroomFrom, createClassroom } from '../lib/classrooms'
import { useApp } from '../state/appContext'
import { useToast } from '../state/toastContext'

/**
 * Add a module. It is a modules row on the backend: /api/classrooms creates it
 * in the user's workspace and returns it, so it is there on the next login.
 * The dialog stays open and locked while the save is in flight, and a failed
 * save keeps what the student typed.
 */
export default function AddModuleModal({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { classrooms, setClassrooms, setCurClassroomId, navigate } = useApp()
  const toast = useToast()
  const [name, setName] = useState('')
  const [code, setCode] = useState('')
  const [look, setLook] = useState<ModuleLook>({ color: MODULE_COLORS[0], icon: 'screen' })
  const [saving, setSaving] = useState(false)

  // Start blank each time the dialog opens, on the next colour in the set.
  useEffect(() => {
    if (!open) return
    setName('')
    setCode('')
    setLook({ color: MODULE_COLORS[classrooms.length % 6], icon: 'screen' })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open])

  const close = () => {
    if (!saving) onClose()
  }

  const save = async () => {
    const n = name.trim()
    const c = code.trim()
    if (!n) {
      toast('Give the module a name')
      return
    }
    // Codes are unique per student, and the course code is what they know it by.
    if (!c) {
      toast('Give the module a code')
      return
    }
    if (saving) return
    setSaving(true)
    const result = await createClassroom({ name: n, code: c, color: look.color, icon: look.icon })
    setSaving(false)
    if (!result.ok) {
      toast(result.error)
      return
    }
    const room = classroomFrom(result.data.classroom)
    setClassrooms((list) => [...list, room])
    setCurClassroomId(room.id)
    toast('Classroom added — now drop some materials in 📚')
    onClose()
    navigate('classrooms')
  }

  return (
    <Modal open={open} onClose={close} dismissable={!saving}>
      <form
        onSubmit={(e) => {
          e.preventDefault()
          void save()
        }}
      >
        <h3>Add a classroom</h3>
        <p>One place for a module's materials, quizzes and Protege.</p>

        <label className="lbl flush">Module name</label>
        <input
          className="field"
          placeholder="e.g. Industrial Engineering 101"
          value={name}
          disabled={saving}
          autoFocus
          onChange={(e) => setName(e.target.value)}
        />

        <label className="lbl">Module code</label>
        <input
          className="field"
          placeholder="e.g. IE-101"
          value={code}
          disabled={saving}
          onChange={(e) => setCode(e.target.value)}
        />

        <div className="add-look">
          <ModuleLookPicker look={look} onChange={setLook} code={code.trim().toUpperCase() || undefined} disabled={saving} />
        </div>

        <div className="btnrow">
          <button className="pill white" type="button" disabled={saving} onClick={close}>
            Cancel
          </button>
          <button className="pill black" type="submit" disabled={saving}>
            {saving ? 'Adding…' : 'Add classroom'}
          </button>
        </div>
      </form>
    </Modal>
  )
}
