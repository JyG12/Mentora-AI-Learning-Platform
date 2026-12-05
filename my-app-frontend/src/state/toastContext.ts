import { createContext, useContext } from 'react'

export type ToastFn = (message: string) => void

export const ToastContext = createContext<ToastFn>(() => {})

/** Show a short-lived message at the bottom of the screen. */
export function useToast(): ToastFn {
  return useContext(ToastContext)
}
