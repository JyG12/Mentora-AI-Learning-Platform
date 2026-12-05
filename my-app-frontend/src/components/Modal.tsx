import { useEffect, useState, type ReactNode } from 'react'
import './Modal.css'

const EXIT_MS = 220

type ModalProps = {
  open: boolean
  onClose: () => void
  /** Clicking the backdrop closes the modal unless this is false. */
  dismissable?: boolean
  /** A wider dialog, for content laid out in columns. */
  wide?: boolean
  /** Names the dialog for screen readers. */
  label?: string
  children: ReactNode
}

/** Centred dialog with the same fade/scale entrance the prototype used. */
export default function Modal({ open, onClose, dismissable = true, wide = false, label, children }: ModalProps) {
  const [mounted, setMounted] = useState(open)
  const [show, setShow] = useState(false)

  useEffect(() => {
    if (open) {
      setMounted(true)
      const frame = requestAnimationFrame(() => setShow(true))
      return () => cancelAnimationFrame(frame)
    }
    setShow(false)
    const t = window.setTimeout(() => setMounted(false), EXIT_MS)
    return () => window.clearTimeout(t)
  }, [open])

  if (!mounted) return null

  return (
    <div
      className={`modal-bg${show ? ' show' : ''}`}
      onClick={(e) => {
        if (dismissable && e.target === e.currentTarget) onClose()
      }}
    >
      <div className={`modal${wide ? ' wide' : ''}`} role="dialog" aria-modal="true" aria-label={label}>
        {children}
      </div>
    </div>
  )
}
