import { useEffect, useState } from 'react'
import Modal from '../components/Modal'
import ModuleLookPicker, { type ModuleLook } from '../components/ModuleLookPicker'
import { updateClassroomLook } from '../lib/classrooms'
import { useApp } from '../state/appContext'
import { useToast } from '../state/toastContext'
import type { Classroom } from '../types'

/**
 * Pick a module's colour and icon. Saved on the modules row, so it shows on
 * the module page, its folder card, Home and the calendar everywhere.
 */
export default function CustomiseModuleModal({
  classroom,
  onClose,
}: {
  /** The module being customised; null keeps the dialog closed. */
  classroom: Classroom | null
  onClose: () => void
}) {
  const { updateClassroom } = useApp()
  const toast = useToast()
  const [look, setLook] = useState<ModuleLook>({ color: '#0b66c3', icon: 'screen' })
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    if (classroom) setLook({ color: classroom.color, icon: classroom.icon ?? 'screen' })
  }, [classroom])

  const save = async () => {
    if (!classroom || saving) return
    if (!classroom.moduleId) return toast('This module is not saved yet')
    setSaving(true)
    const result = await updateClassroomLook(classroom.moduleId, { color: look.color, icon: look.icon })
    setSaving(false)
    if (!result.ok) return toast(result.error)
    updateClassroom(classroom.id, { color: look.color, icon: look.icon })
    toast('Module updated')
    onClose()
  }

  return (
    <Modal open={!!classroom} onClose={onClose} dismissable={!saving}>
      <h3>Customise {classroom?.code}</h3>
      <p>Pick a colour and an icon for this module.</p>
      <ModuleLookPicker look={look} onChange={setLook} code={classroom?.code} disabled={saving} />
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
