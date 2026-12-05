import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type DragEvent,
  type KeyboardEvent,
  type MutableRefObject,
} from 'react'
import { FileIcon, TrashIcon, UploadIcon } from '../../components/icons'
import { synthesiseDeck } from '../../lib/ai'
import {
  classroomFrom,
  deleteContent,
  fetchClassrooms,
  fetchQuestionStyles,
  materialsFrom,
  type QuestionStyles,
} from '../../lib/classrooms'
import { uid } from '../../lib/format'
import { MATERIAL_KINDS, groupByKind, materialKind, type MaterialKind } from '../../lib/materials'
import { extractText } from '../../lib/pdf'
import { isServiceUnavailable, plainReason, uploadDocument } from '../../lib/upload'
import PrepModal, { type PrepLogLine, type PrepStepState } from '../../modals/PrepModal'
import { useApp, useClassroom } from '../../state/appContext'
import { useToast } from '../../state/toastContext'
import type { Deck, Material, MaterialStatus, MaterialType } from '../../types'

const EMPTY_STEPS: PrepStepState[] = ['', '', '', '']
/** Below this many characters a PDF is almost certainly a scan, not text. */
const MIN_TEXT = 200

// Several files picked at once are read this many at a time; the backend
// runs three extraction jobs at once (ingestion_jobs.MAX_CONCURRENT_JOBS).
const PARALLEL_UPLOADS = 3

const NEEDS_TOPICS = 'Add the weekly topics first: upload the course outline, or type them in on the Course outline tab.'

/** What one row says while its file is being read, by step. */
const ROW_STEPS = ['Sending the file…', 'Reading the file…', 'Writing the quiz…', 'Saving…']

/** How an upload reports progress: the dialog for one file, its row for several. */
type UploadProgress = {
  start: (fileName: string) => void
  step: (i: number, st: PrepStepState) => void
  log: (text: string, cls?: PrepLogLine['cls']) => void
  /** What the backend says it is doing now. `replace` when it is the same
      stage further along ("Reading pages: 12 of 60"), so it updates in place. */
  progress: (text: string, replace: boolean) => void
  close: (delayMs: number) => void
}
/**
 * What the backend can read: Gemini takes PDFs, images and text, and docling
 * takes Word, PowerPoint and Excel (docling_extract.py). Office formats need
 * the backend's optional docling extras, which the deployed server does not
 * have; it answers those uploads with a clear message rather than failing.
 */
const ACCEPT =
  '.pdf,.txt,.md,.csv,.html,.htm,.png,.jpg,.jpeg,.webp,.docx,.pptx,.xlsx'

/**
 * Types the in-browser fallback can actually read (lib/pdf.ts is pdf.js plus
 * plain text). Falling back for anything else just turns a clear server
 * message into a confusing parse error.
 */
const BROWSER_READABLE = /\.(pdf|txt|md)$/i
/** Matches MAX_UPLOAD_BYTES on the backend, so an oversized file fails here instead of after the upload. */
const MAX_BYTES = 50 * 1024 * 1024
/**
 * One drop target per kind of material. Files dropped or picked here are
 * tagged with that kind, which the backend receives as content_type.
 */
function UploadSlot({
  kind,
  count,
  locked,
  onOpen,
  onFiles,
}: {
  kind: MaterialKind
  count: number
  /** Waiting for the weekly topics: shown dimmed, and a click explains why. */
  locked?: boolean
  onOpen: (type: MaterialType) => void
  onFiles: (files: FileList | null, kind: MaterialKind) => void
}) {
  const [dragging, setDragging] = useState(false)
  const onKey = (e: KeyboardEvent<HTMLDivElement>) => {
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault()
      onOpen(kind.id)
    }
  }
  return (
    <div
      className={`upload-slot${dragging ? ' drag' : ''}${locked ? ' locked' : ''}`}
      role="button"
      tabIndex={0}
      aria-label={`Upload ${kind.label.toLowerCase()}`}
      onClick={() => onOpen(kind.id)}
      onKeyDown={onKey}
      onDragOver={(e) => {
        e.preventDefault()
        setDragging(true)
      }}
      onDragLeave={() => setDragging(false)}
      onDrop={(e: DragEvent<HTMLDivElement>) => {
        e.preventDefault()
        setDragging(false)
        onFiles(e.dataTransfer.files, kind)
      }}
    >
      <span className="ic" style={{ background: kind.color }} aria-hidden="true">
        {kind.emoji}
      </span>
      <div className="info">
        <div className="nm">{kind.label}</div>
        <div className="meta">{locked ? 'Add the weekly topics first' : kind.hint}</div>
      </div>
      <span className={`slot-count${count ? ' has' : ''}`}>
        {count ? `${count} file${count === 1 ? '' : 's'}` : '+'}
      </span>
    </div>
  )
}

/**
 * The module's uploads. With `only`, just that kind's files and no slots: the
 * module page's setup steps open the file picker through `pickerRef` from
 * their own buttons, and the upload then runs here as usual.
 */
const UPLOAD_HIDDEN_KEY = 'mentora.uploadCardHidden'

export default function MaterialsTab({
  only,
  pickerRef,
}: {
  only?: MaterialType
  pickerRef?: MutableRefObject<((type: MaterialType) => void) | null>
} = {}) {
  const classroom = useClassroom()
  const {
    updateClassroom,
    setClassrooms,
    persistDeck,
    materials,
    setMaterials,
    pushNotif,
    setModTab,
    touchEvents,
    topics,
    refreshTopics,
  } = useApp()
  const toast = useToast()

  /* Whether the module has its weekly topics yet (read by ModuleView). Everything
     but the outline waits for them: notes are split by week and their questions
     written week by week, which needs to know what each week is about. Null
     while loading. */
  const hasTopics = classroom.moduleId ? (topics[classroom.moduleId] ?? null) : false
  const needsTopics = (kind: MaterialKind) => kind.id !== 'course_outline' && hasTopics === false

  // In whose style the questions are written. It comes from the module's
  // tutorials and past papers, read by the backend when they were uploaded, so
  // a quiz on lecture 4 asks the kind of question tutorial 3 did.
  const [styles, setStyles] = useState<QuestionStyles | null>(null)
  const loadStyles = useCallback(async (moduleId: string | undefined) => {
    if (!moduleId) return setStyles(null)
    const result = await fetchQuestionStyles(moduleId)
    setStyles(result.ok ? result.data : null)
  }, [])
  useEffect(() => {
    void loadStyles(classroom.moduleId)
  }, [classroom.moduleId, loadStyles])

  /* Re-read this classroom from the backend after an upload: the summary,
     teaching week and question styles it read, and any outcomes the outline
     suggested, all land without a page reload. */
  const reloadClassroom = useCallback(
    async (moduleId: string) => {
      const result = await fetchClassrooms()
      if (!result.ok) return
      const api = result.data.classrooms.find((c) => c.module_id === moduleId)
      if (!api) return
      const fresh = classroomFrom(api)
      setClassrooms((list) => list.map((c) => (c.moduleId === moduleId ? { ...c, ...fresh, id: c.id } : c)))
      const rows = materialsFrom(api).map((m) => ({ ...m, cid: classroom.id }))
      // Keep rows still being processed, and uploads that failed before the
      // backend stored anything (so they can be retried); replace the stored ones.
      setMaterials((list) => [
        ...rows,
        ...list.filter((m) => m.cid !== classroom.id || m.status === 'proc' || (m.status === 'error' && !m.contentId)),
      ])
      void loadStyles(moduleId)
    },
    [classroom.id, loadStyles, setClassrooms, setMaterials]
  )
  // One hidden file input per kind, so a click on a slot (or the syllabus
  // card) opens a picker already tagged with that kind.
  const inputs = useRef<Partial<Record<MaterialType, HTMLInputElement | null>>>({})
  const openPicker = useCallback((type: MaterialType) => inputs.current[type]?.click(), [])
  useEffect(() => {
    if (!pickerRef) return
    pickerRef.current = openPicker
    return () => {
      pickerRef.current = null
    }
  }, [pickerRef, openPicker])

  /* Delete an upload and everything made from it. Two clicks, like deleting a
     module: the first arms the button, the second deletes. A file the backend
     never stored (read in the browser only) just leaves the list. */
  /* The files behind this session's uploads, so one that failed can be sent
     again without picking it a second time. Gone on reload: the browser does
     not keep a file, so an older failed row can only be deleted. */
  const [picked, setPicked] = useState<Record<string, { file: File; kind: MaterialKind }>>({})
  const forgetFile = useCallback(
    (id: string) =>
      setPicked((files) => {
        const rest = { ...files }
        delete rest[id]
        return rest
      }),
    []
  )
  const [armed, setArmed] = useState<string | null>(null)
  // The upload card can be put away once the files are in; remembered per browser.
  const [uploadHidden, setUploadHidden] = useState(() => {
    try {
      return localStorage.getItem(UPLOAD_HIDDEN_KEY) === '1'
    } catch {
      return false
    }
  })
  const showUpload = (show: boolean) => {
    setUploadHidden(!show)
    try {
      localStorage.setItem(UPLOAD_HIDDEN_KEY, show ? '0' : '1')
    } catch {
      // Private window or blocked storage: it just resets next visit.
    }
  }
  const [deleting, setDeleting] = useState<string | null>(null)
  const removeFile = async (m: Material) => {
    if (armed !== m.id) return setArmed(m.id)
    setArmed(null)
    if (m.contentId && classroom.moduleId) {
      setDeleting(m.id)
      const result = await deleteContent(classroom.moduleId, m.contentId)
      setDeleting(null)
      if (!result.ok) return toast(result.error)
    }
    setMaterials((list) => list.filter((x) => x.id !== m.id))
    forgetFile(m.id)
    if (classroom.moduleId) await reloadClassroom(classroom.moduleId)
    toast(`Deleted ${m.name}`)
  }

  // Materials belong to the classroom they were uploaded into.
  const mine = useMemo(() => materials.filter((m) => m.cid === classroom.id), [materials, classroom.id])
  const groups = useMemo(
    () => groupByKind(mine).filter((g) => !only || g.kind.id === only),
    [mine, only]
  )
  const countOf = (type: MaterialType) => mine.filter((m) => m.type === type).length

  const [prepOpen, setPrepOpen] = useState(false)
  const [prepFile, setPrepFile] = useState('')
  const [steps, setSteps] = useState<PrepStepState[]>(EMPTY_STEPS)
  const [log, setLog] = useState<PrepLogLine[]>([])

  const setStep = useCallback((i: number, st: PrepStepState) => {
    setSteps((list) => list.map((s, idx) => (idx === i ? st : s)))
  }, [])
  const plog = useCallback((text: string, cls?: PrepLogLine['cls']) => {
    setLog((list) => [...list, { text, cls }])
  }, [])
  const plogProgress = useCallback((text: string, replace: boolean) => {
    setLog((list) => (replace && list.length ? [...list.slice(0, -1), { text }] : [...list, { text }]))
  }, [])
  const closePrep = useCallback(
    (delay: number) => window.setTimeout(() => setPrepOpen(false), delay),
    []
  )
  /* Where an upload reports its progress. One file gets the step-by-step
     dialog; several at once each get a live status line on their own row
     instead, since one dialog cannot follow three files. */
  const modalProgress: UploadProgress = useMemo(
    () => ({
      start: (name) => {
        setPrepFile(name)
        setSteps(EMPTY_STEPS)
        setLog([])
        setPrepOpen(true)
      },
      step: setStep,
      log: plog,
      progress: plogProgress,
      close: closePrep,
    }),
    [closePrep, plog, plogProgress, setStep]
  )
  const [live, setLive] = useState<Record<string, string>>({})
  const rowProgress = useCallback(
    (materialId: string): UploadProgress => ({
      start: () => setLive((l) => ({ ...l, [materialId]: 'Uploading…' })),
      step: (i, st) => {
        if (st === 'active') setLive((l) => ({ ...l, [materialId]: ROW_STEPS[i] ?? 'Working…' }))
      },
      log: (text, cls) => {
        if (cls === 'bad') setLive((l) => ({ ...l, [materialId]: text }))
      },
      progress: (text) => setLive((l) => ({ ...l, [materialId]: text })),
      close: () =>
        setLive((l) => {
          const rest = { ...l }
          delete rest[materialId]
          return rest
        }),
    }),
    []
  )

  const patchMaterial = useCallback(
    (id: string, patch: Partial<Material>) =>
      setMaterials((list) => list.map((m) => (m.id === id ? { ...m, ...patch } : m))),
    [setMaterials]
  )

  const processUpload = useCallback(
    async (file: File, materialId: string, kind: MaterialKind, ui: UploadProgress) => {
      ui.start(file.name)

      const fail = (step: number, message: string, status: MaterialStatus = 'error') => {
        ui.step(step, 'err')
        ui.log(message, 'bad')
        toast(message)
        patchMaterial(materialId, status === 'error' ? { status, error: plainReason(message) } : { status })
        ui.close(1600)
      }

      ui.step(0, 'active')
      if (file.size > MAX_BYTES) {
        fail(0, 'That file is larger than 50MB.')
        return
      }

      // 1. The backend runs the document through the ai service's extractor.
      //    If it is asleep or down, fall back to reading the file in the
      //    browser so the student is not stuck.
      ui.log(`Uploading ${file.name} as ${kind.label.toLowerCase()}…`)
      let text = ''
      let pages: number | undefined
      let source: Material['source'] = 'backend'
      // The classroom as it is after this upload: a classroom without a module gets its
      // module here, and the deck and outcomes below are saved under it.
      let room = classroom
      let contentId: string | undefined
      // The backend reads the document as a background job, so the progress
      // lines come from polling it rather than from one long request. The
      // first one arrives when the file has been sent.
      let stage = ''
      let lastMessage = ''
      // The reading stage ends between two polls, so the last count seen is
      // short of the total ("236 of 242"). Once the backend has moved on,
      // every page was read: say so.
      const finishPageCount = () => {
        const count = /^(Reading pages: )\d+ of (\d+)/.exec(lastMessage)
        if (count) ui.progress(`${count[1]}${count[2]} of ${count[2]}`, true)
        lastMessage = ''
      }
      const result = await uploadDocument(
        file,
        kind.id,
        { moduleId: classroom.moduleId, moduleCode: classroom.code },
        (message, status) => {
          if (!stage) {
            ui.step(0, 'done')
            ui.step(1, 'active')
          }
          if (status !== stage) finishPageCount()
          ui.progress(message, status === stage)
          stage = status
          lastMessage = message
        }
      )
      if (result.ok) finishPageCount()
      if (result.ok) {
        text = result.data.markdown || ''
        pages = result.data.pages
        ui.log(`Backend read ${pages ?? '?'} page${pages === 1 ? '' : 's'}.`)
        if (result.data.partial) ui.log('Only part of the document could be read.', 'bad')
        const f = result.data.formulas
        if (f && f.found) ui.log(`${f.filled} of ${f.found} equations read.`)
        if (result.data.stored) {
          ui.log(`Saved to ${result.data.module_code || classroom.code} and indexed in ${result.data.chunks ?? 0} passages.`)
          if (result.data.chunking_error) ui.log('Indexing failed: ' + result.data.chunking_error, 'bad')
          contentId = result.data.content_id
          // A classroom created in the browser now has a real module; later
          // uploads and Protege chats in this session use it.
          if (!classroom.moduleId && result.data.module_id) {
            room = { ...classroom, moduleId: result.data.module_id }
            updateClassroom(classroom.id, { moduleId: result.data.module_id })
          }
        } else if (result.data.storage_error) {
          ui.log(result.data.storage_error, 'bad')
        }
      } else if (isServiceUnavailable(result) && BROWSER_READABLE.test(file.name)) {
        ui.log(`Backend unavailable (${result.error}). Reading the file in your browser instead.`, 'bad')
        source = 'browser'
        try {
          text = await extractText(file)
        } catch (e) {
          fail(0, 'Could not read file: ' + (e as Error).message)
          return
        }
      } else {
        fail(stage ? 1 : 0, result.error)
        return
      }
      ui.step(0, 'done')

      if (text.length < MIN_TEXT) {
        fail(1, `Not enough extractable text (${text.length} chars). Try a text-based PDF.`)
        return
      }
      ui.step(1, 'done')
      ui.log(`Extracted ${text.length.toLocaleString()} characters from your document.`)
      ui.step(2, 'active')

      const excerpt = text.slice(0, 6000)
      updateClassroom(classroom.id, { extract: excerpt })
      patchMaterial(materialId, { extract: excerpt, pages, source, contentId })

      // A course outline is the plan, not quiz material: the backend has
      // already read it into the weekly plan, assessments and suggested
      // outcomes while it was being uploaded, so report that and stop.
      if (kind.id === 'course_outline') {
        ui.step(2, 'done')
        ui.step(3, 'active')
        if (result.ok && result.data.plan_built && result.data.plan) {
          const { weeks, assessments, outcomes_added: added } = result.data.plan
          ui.log(`Plan read: ${weeks} weeks, ${assessments} assessments` + (added ? `, ${added} learning outcomes` : '') + '.', 'ok')
          const cal = result.data.calendar
          if (cal && (cal.added || cal.moved || cal.removed)) {
            const changes = [
              cal.added && `${cal.added} added`,
              cal.moved && `${cal.moved} moved`,
              cal.removed && `${cal.removed} removed`,
            ].filter(Boolean)
            ui.log(`Calendar: ${changes.join(', ')}.`, 'ok')
            touchEvents()
            toast('📅 Outline read. Your calendar has been updated too. See the Course outline tab')
          } else {
            toast('📅 Outline read. See the Course outline tab')
          }
        } else if (result.ok && result.data.plan_error) {
          ui.log(result.data.plan_error, 'bad')
          toast('Outline saved, but it could not be read. Try "Read my course outline" on the Course outline tab')
        } else {
          ui.log('Outline saved. Read it on the Course outline tab to build the weekly plan.')
        }
        patchMaterial(materialId, { status: 'ready' })
        if (room.moduleId) {
          refreshTopics(room.moduleId)
          await reloadClassroom(room.moduleId)
        }
        ui.step(3, 'done')
        ui.close(1100)
        return
      }

      // 2. Synthesise the deck on the backend, then store it under the upload
      //    (questions) so it is there on the next login.
      let deck: Deck | null = null
      let via = ''
      ui.log('Mentora is writing questions from the document…')
      try {
        const built = await synthesiseDeck(text, {
          moduleId: room.moduleId,
          contentId,
          week: result.ok ? result.data.week_number : null,
          weekTo: result.ok ? result.data.week_to : null,
        })
        if (built.style?.examples?.length) {
          ui.log(`Modelled on ${built.style.examples.map((e) => e.title || 'a tutorial').join(', ')}: easier versions of their questions.`)
        } else if (built.style?.sources) {
          ui.log(`Question style taken from ${built.style.sources} tutorial/paper upload${built.style.sources === 1 ? '' : 's'}.`)
        }
        deck = built
        via = 'Mentora AI'
      } catch (e) {
        ui.log('AI synthesis failed: ' + (e as Error).message, 'bad')
      }

      // No on-device fallback: it produced fill-in-the-blank fragments of
      // title pages, which is worse than no deck. The upload is stored; the
      // student can press Re-synthesise once the AI is back.
      if (!deck || (!deck.mcq.length && !deck.fc.length)) {
        if (source === 'browser') {
          // Read in the browser because the backend was unreachable: nothing
          // was stored, so there is no upload to come back to.
          fail(2, 'The server could not be reached, so this file was not saved. Please upload it again in a moment.')
          return
        }
        fail(2, 'The upload is saved, but the AI could not write a quiz from it just now. Press "Re-synthesise deck" to try again.', 'ready')
        if (room.moduleId) await reloadClassroom(room.moduleId)
        return
      }

      ui.step(2, 'done')
      ui.step(3, 'active')
      ui.log('Building activities & outcomes…')

      const built = deck
      // Stored before the classroom is read back below: reading it back while
      // the save is still in flight returned no deck and wiped the new quiz.
      await persistDeck(room, built, contentId)
      patchMaterial(materialId, { status: 'ready', topics: built.topics.length || built.mcq.length })
      pushNotif({
        t: `Quiz ready: ${built.mcq.length} MCQs · ${built.fc.length} flashcards · ${built.sa.length} short answer (${classroom.code})`,
        s: `just now · synthesised from your ${kind.label.toLowerCase()}`,
        unread: true,
        ic: 'list',
        bg: '#ccf24f',
      })

      ui.step(3, 'done')
      ui.log(
        `Done via ${via}: ${built.mcq.length} MCQs, ${built.fc.length} cards, ${built.sa.length} short answer.`,
        'ok'
      )

      if (result.ok && result.data.analysed && result.data.analysis?.summary) {
        ui.log(`Filed in week ${result.data.week_number ?? '?'}: ${result.data.analysis.summary}`)
      }
      toast('🎉 Quiz synthesised from your document — open the Practice tab!')
      // The backend's summary, week and (for tutorials) question styles.
      if (room.moduleId) await reloadClassroom(room.moduleId)
      ui.close(1100)
    },
    [classroom, refreshTopics, patchMaterial, persistDeck, pushNotif, reloadClassroom, toast, touchEvents, updateClassroom]
  )

  const addFiles = useCallback(
    async (files: FileList | null, kind: MaterialKind) => {
      const arr = [...(files || [])]
      if (!arr.length) return
      if (kind.id !== 'course_outline' && hasTopics === false) {
        toast(NEEDS_TOPICS)
        return
      }
      const queue = arr.map((f) => ({ file: f, id: uid() }))
      setPicked((files) => ({ ...files, ...Object.fromEntries(queue.map(({ file, id }) => [id, { file, kind }])) }))
      setMaterials((list) => [
        ...queue.map(
          ({ file, id }): Material => ({
            id,
            cid: classroom.id,
            name: file.name,
            short: file.name.replace(/\.\w+$/, '').slice(0, 24),
            type: kind.id,
            status: 'proc',
            topics: 0,
            extract: '',
          })
        ),
        ...list,
      ])
      if (queue.length === 1) {
        await processUpload(queue[0].file, queue[0].id, kind, modalProgress)
        return
      }
      toast(`Reading ${queue.length} files, ${PARALLEL_UPLOADS} at a time`)
      // A classroom without a module gets one from its first upload; the rest
      // wait for it, so they are filed under that module rather than racing
      // to create their own.
      let next = 0
      if (!classroom.moduleId) {
        const first = queue[next++]
        await processUpload(first.file, first.id, kind, rowProgress(first.id))
      }
      const worker = async () => {
        while (next < queue.length) {
          const { file, id } = queue[next++]
          await processUpload(file, id, kind, rowProgress(id))
        }
      }
      await Promise.all(Array.from({ length: Math.min(PARALLEL_UPLOADS, queue.length) }, worker))
    },
    [classroom.id, classroom.moduleId, hasTopics, modalProgress, processUpload, rowProgress, setMaterials, toast]
  )

  const resynthesise = useCallback(async () => {
    // Every stored upload that questions are written from gets its deck
    // rewritten from its full text, which the backend holds. Without one
    // (nothing stored yet), fall back to the excerpt kept in the browser.
    const stored = mine.filter((m) => m.contentId && m.type !== 'course_outline' && m.status !== 'proc')
    const excerpt = mine.find((m) => m.extract)
    const sources: Array<Material | undefined> = stored.length ? stored : [excerpt]
    if (!stored.length && !(excerpt?.extract || classroom.extract)) {
      toast('Nothing to re-synthesise — upload a material first')
      return
    }
    setPrepFile('Re-synthesising ' + classroom.code)
    setSteps(EMPTY_STEPS)
    setLog([])
    setPrepOpen(true)
    setStep(2, 'active')

    let rebuilt = 0
    const total = { mcq: 0, fc: 0, sa: 0 }
    for (const source of sources) {
      plog(`Writing questions from ${source?.name || 'the stored text'}…`)
      try {
        const built = await synthesiseDeck(source?.extract || classroom.extract || '', {
          moduleId: classroom.moduleId,
          contentId: source?.contentId,
          week: source?.week,
        })
        if (built.style?.sources) plog(`Styled on ${built.style.sources} tutorial/paper upload(s).`)
        await persistDeck(classroom, built, source?.contentId)
        rebuilt++
        total.mcq += built.mcq.length
        total.fc += built.fc.length
        total.sa += built.sa.length
        plog(`${built.mcq.length} MCQs · ${built.fc.length} cards · ${built.sa.length} short answer.`, 'ok')
      } catch (e) {
        plog('AI failed: ' + (e as Error).message, 'bad')
      }
    }
    if (!rebuilt) {
      setStep(2, 'err')
      plog('Could not re-synthesise a deck.', 'bad')
      toast('Could not re-synthesise 😕')
      closePrep(1200)
      return
    }

    setStep(2, 'done')
    setStep(3, 'done')
    plog(`Deck rebuilt: ${total.mcq} MCQs · ${total.fc} cards · ${total.sa} short answer.`, 'ok')
    toast(rebuilt < sources.length ? 'Some files could not be re-synthesised' : 'Deck re-synthesised ✅')
    closePrep(1500)
  }, [classroom, closePrep, mine, persistDeck, plog, setStep, toast])

  const statusLabel = (m: Material) =>
    m.status === 'ready' ? 'Ready' : m.status === 'error' ? 'Failed' : 'Processing…'
  /* Send a failed upload again. It reports on its own row, like one of several. */
  const retry = useCallback(
    (m: Material) => {
      const again = picked[m.id]
      if (!again) return
      patchMaterial(m.id, { status: 'proc', error: undefined })
      void processUpload(again.file, m.id, again.kind, rowProgress(m.id))
    },
    [patchMaterial, picked, processUpload, rowProgress]
  )
  const metaLabel = (m: Material) => {
    const bits = [materialKind(m.type).label]
    if (m.week) bits.push(`week ${m.week}`)
    if (m.pages) bits.push(`${m.pages} page${m.pages === 1 ? '' : 's'}`)
    if (m.topics) bits.push(`${m.topics} topics extracted`)
    else if (m.status === 'error') bits.push('upload failed')
    else if (m.status === 'proc') bits.push('uploading')
    else bits.push('awaiting synthesis')
    if (m.source === 'browser') bits.push('read in browser')
    if (m.questionTypes?.length) bits.push('asks: ' + m.questionTypes.slice(0, 3).join(', '))
    return bits.join(' · ')
  }

  return (
    <div className={only ? 'mat-only' : undefined}>
      {!only && !uploadHidden && (
        /* One card: what to do, then a tile per kind of file. */
        <section className="card upload-card">
          <div className="upload-head">
            <div>
              <h3>Add {classroom.code} materials</h3>
              <p>
                {hasTopics === false
                  ? 'Start with the course outline, or type the weekly topics into the Course outline tab.'
                  : 'Drop a file onto its type, or click one to choose files.'}
              </p>
            </div>
            <button className="pill white sm" type="button" title="Put the upload card away" onClick={() => showUpload(false)}>
              Hide
            </button>
          </div>
          <div className="upload-grid">
            {MATERIAL_KINDS.map((kind) => (
              <UploadSlot
                key={kind.id}
                kind={kind}
                count={countOf(kind.id)}
                locked={needsTopics(kind)}
                onOpen={(type) => (needsTopics(kind) ? toast(NEEDS_TOPICS) : openPicker(type))}
                onFiles={(files, k) => void addFiles(files, k)}
              />
            ))}
          </div>
          <div className="upload-foot">
            <UploadIcon width={14} height={14} aria-hidden="true" />
            <span>
              PDFs work best, up to 50MB each.
              {hasTopics === false
                ? ''
                : styles?.sources
                  ? ` Quizzes copy the question style of your ${styles.sources} tutorial and paper upload${styles.sources === 1 ? '' : 's'}.`
                  : ' Add a tutorial or past paper and quizzes copy its question style.'}
            </span>
            {hasTopics === false && (
              <button className="pill white sm" type="button" onClick={() => setModTab('plan')}>
                Type the weekly topics in
              </button>
            )}
          </div>
        </section>
      )}

      {MATERIAL_KINDS.map((kind) => (
        <input
          key={kind.id}
          type="file"
          ref={(el) => {
            inputs.current[kind.id] = el
          }}
          accept={ACCEPT}
          multiple
          hidden
          onChange={(e) => {
            void addFiles(e.target.files, kind)
            e.target.value = ''
          }}
        />
      ))}

      {!only && (
        <div className="block-head">
          <h2>Materials</h2>
          <div className="btn-row">
            {uploadHidden && (
              <button className="pill black" type="button" onClick={() => showUpload(true)}>
                + Add materials
              </button>
            )}
            <button
              className="pill white"
              type="button"
              title="Write the quiz again from your uploads"
              onClick={() => void resynthesise()}
            >
              🔄 Re-synthesise deck
            </button>
            <span className="chip">{mine.length} files</span>
          </div>
        </div>
      )}

      <div className="tasks-col">
        {groups.length ? (
          groups.map(({ kind, items }) => (
            <div className="mat-group" key={kind.id}>
              <div className="mat-group-head">
                <span>
                  {kind.emoji} {kind.label}
                </span>
                <span className="chip">{items.length}</span>
              </div>
              {items.map((m) => (
                <div className="file-row" key={m.id}>
                  <span className="ic" style={{ background: kind.color }}>
                    <FileIcon />
                  </span>
                  <div className="info">
                    <div className="nm">{m.name}</div>
                    <div className="meta">{metaLabel(m)}</div>
                    {m.summary && <div className="meta summary">{m.summary}</div>}
                    {m.status === 'proc' && live[m.id] && <div className="meta">{live[m.id]}</div>}
                    {m.status === 'error' && (
                      <div className="meta why">
                        {m.error || 'This upload did not finish.'}
                        {!picked[m.id] && ' Delete it and upload the file again.'}
                      </div>
                    )}
                  </div>
                  <span className={`status ${m.status}`}>{statusLabel(m)}</span>
                  {m.status === 'error' && picked[m.id] && (
                    <button className="pill white" type="button" onClick={() => retry(m)}>
                      Retry
                    </button>
                  )}
                  {m.status !== 'proc' && (
                    <button
                      className={`pill ${armed === m.id ? 'danger-solid' : 'white danger'}`}
                      type="button"
                      disabled={deleting === m.id}
                      title="Delete this file, its quiz questions and anything read from it"
                      onClick={() => void removeFile(m)}
                      onBlur={() => setArmed((a) => (a === m.id ? null : a))}
                    >
                      {deleting === m.id ? 'Deleting…' : armed === m.id ? 'Confirm delete' : <TrashIcon />}
                    </button>
                  )}
                </div>
              ))}
            </div>
          ))
        ) : only ? null : (
          <div className="card empty">Nothing uploaded yet.</div>
        )}
      </div>

      <PrepModal open={prepOpen} fileName={prepFile} steps={steps} log={log} />
    </div>
  )
}
