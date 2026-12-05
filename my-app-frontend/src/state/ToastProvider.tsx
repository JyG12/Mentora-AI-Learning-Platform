import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { ToastContext, type ToastFn } from './toastContext'
import './ToastProvider.css'

const DURATION = 2600

export default function ToastProvider({ children }: { children: ReactNode }) {
  const [message, setMessage] = useState('')
  const [visible, setVisible] = useState(false)
  const timerRef = useRef<number | null>(null)

  const toast = useCallback<ToastFn>((m) => {
    if (timerRef.current !== null) window.clearTimeout(timerRef.current)
    setMessage(m)
    setVisible(true)
    timerRef.current = window.setTimeout(() => setVisible(false), DURATION)
  }, [])

  useEffect(
    () => () => {
      if (timerRef.current !== null) window.clearTimeout(timerRef.current)
    },
    []
  )

  return (
    <ToastContext.Provider value={toast}>
      {children}
      <div className={`app-toast${visible ? ' show' : ''}`}>{message}</div>
    </ToastContext.Provider>
  )
}
