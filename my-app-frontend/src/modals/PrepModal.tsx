import Modal from '../components/Modal'
import { CheckIcon } from '../components/icons'
import './PrepModal.css'

export type PrepStepState = '' | 'active' | 'done' | 'err'
export type PrepLogLine = { text: string; cls?: 'ok' | 'bad' }

const STEPS = [
  'Sending the file',
  'Reading the pages',
  'Writing quiz · flashcards · short answer',
  'Building activities & outcomes',
]

/** Progress dialog shown while a document is read and turned into a deck. */
export default function PrepModal({
  open,
  fileName,
  steps,
  log,
}: {
  open: boolean
  fileName: string
  steps: PrepStepState[]
  log: PrepLogLine[]
}) {
  return (
    <Modal open={open} onClose={() => {}} dismissable={false}>
      <h3>Preparing your material…</h3>
      <p className="prep-file">{fileName}</p>
      <div>
        {STEPS.map((label, i) => (
          <div className={`pstep ${steps[i] || ''}`} key={label}>
            <span className="c">
              {steps[i] === 'done' ? <CheckIcon width={16} height={16} /> : String(i + 1).padStart(2, '0')}
            </span>
            {label}
          </div>
        ))}
      </div>
      <div className="explain prep-log">
        {log.map((line, i) => (
          <div className={line.cls} key={i}>
            › {line.text}
          </div>
        ))}
      </div>
    </Modal>
  )
}
