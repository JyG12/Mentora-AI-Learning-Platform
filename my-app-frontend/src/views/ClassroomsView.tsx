import { useState } from 'react'
import FolderCard from '../components/FolderCard'
import { deleteClassroom } from '../lib/classrooms'
import { useToast } from '../state/toastContext'
import { EditIcon, PlusIcon, SearchIcon, TrashIcon } from '../components/icons'
import CustomiseModuleModal from '../modals/CustomiseModuleModal'
import { useApp } from '../state/appContext'
import './ClassroomsView.css'

export default function ClassroomsView() {
  const { classrooms, setClassrooms, setMaterials, openClassroom, setModal } = useApp()
  const toast = useToast()
  const [query, setQuery] = useState('')
  const [sort, setSort] = useState<'recent' | 'name' | 'progress'>('recent')
  const [armed, setArmed] = useState<string | null>(null)
  const [customising, setCustomising] = useState<string | null>(null)

  const q = query.toLowerCase()
  const shown = classrooms
    .filter((c) => c.name.toLowerCase().includes(q) || c.code.toLowerCase().includes(q))
    .sort((a, b) =>
      sort === 'name' ? a.code.localeCompare(b.code) : sort === 'progress' ? b.progress - a.progress : 0
    )

  /* Delete a module and everything filed under it. Two clicks: the first arms
     the button, the second deletes. */
  const remove = async (id: string, moduleId: string) => {
    const result = await deleteClassroom(moduleId)
    setArmed(null)
    if (!result.ok) return toast(result.error)
    setClassrooms((list) => list.filter((c) => c.id !== id))
    setMaterials((list) => list.filter((m) => m.cid !== id))
    toast('Classroom deleted')
  }

  return (
    <section>
      <div className="toolbar">
        <div className="searchbar">
          <SearchIcon width={16} height={16} />
          <input
            placeholder="Search classrooms..."
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </div>
        <select className="field sort" value={sort} onChange={(e) => setSort(e.target.value as typeof sort)}>
          <option value="recent">Last accessed</option>
          <option value="name">Module code</option>
          <option value="progress">Most progress</option>
        </select>
        <button className="pill black" type="button" onClick={() => setModal('addModule')}>
          + Add Classroom
        </button>
      </div>

      <div className="folders-stage">
        {shown.map((c) => (
          <div className="folder-slot" key={c.id}>
            <FolderCard classroom={c} onOpen={openClassroom} />
            {c.moduleId && (
              /* One row, so the armed "Delete?" grows to the left and pushes
                 the edit button along rather than covering it. */
              <div className="folder-actions">
                <button
                  type="button"
                  className="pill sm white folder-edit"
                  title="Change this classroom's colour and icon"
                  aria-label={`Customise ${c.code}`}
                  onClick={() => setCustomising(c.id)}
                >
                  <EditIcon />
                </button>
                <button
                  type="button"
                  className={`pill sm folder-del${armed === c.id ? ' danger-solid armed' : ' white'}`}
                  title="Delete this classroom"
                  onClick={() => (armed === c.id ? void remove(c.id, c.moduleId as string) : setArmed(c.id))}
                  onBlur={() => setArmed(null)}
                >
                  {armed === c.id ? 'Delete?' : <TrashIcon />}
                </button>
              </div>
            )}
          </div>
        ))}
        <div className="if-wrap">
          <div className="if-add" onClick={() => setModal('addModule')}>
            <span className="plus">
              <PlusIcon />
            </span>
            <span>Add classroom</span>
          </div>
          <div className="if-meta">
            <div className="nm mut">Create a classroom</div>
          </div>
        </div>
      </div>

      <p className="if-hint">
        {classrooms.length
          ? 'Click a folder to open the classroom.'
          : 'No classrooms yet. Add one to upload your materials.'}
      </p>
      <CustomiseModuleModal
        classroom={classrooms.find((c) => c.id === customising) ?? null}
        onClose={() => setCustomising(null)}
      />
    </section>
  )
}
