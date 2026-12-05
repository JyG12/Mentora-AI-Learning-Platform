import { useState } from 'react'
import { fetchGoogleAuthUrl } from '../lib/googleCalendar'
import { useToast } from '../state/toastContext'
import { GoogleIcon } from './icons'

/* The "Sync Google Calendar" pill, shown wherever the student is not
   connected: the calendar's toolbar and Home. `reauthorize` is a grant we held
   and lost, which reads "Reconnect" and is drawn in yellow to stand out. */
export default function GoogleSyncButton({
  reauthorize = false,
  disabled = false,
}: {
  reauthorize?: boolean
  disabled?: boolean
}) {
  const toast = useToast()
  const [connecting, setConnecting] = useState(false)

  /* Hand the browser to Google's consent screen. The backend builds that URL,
     because it holds the client secret and signs the state tying the grant to
     this student, and Google returns to its callback rather than to us. */
  const connect = async () => {
    setConnecting(true)
    const result = await fetchGoogleAuthUrl(window.location.href)
    if (!result.ok) {
      setConnecting(false)
      return toast(result.error)
    }
    // Leaving the page. The button stays disabled so a slow redirect cannot be
    // clicked twice into two consent flows.
    window.location.assign(result.data.url)
  }

  return (
    <button
      className={`pill ${reauthorize ? 'yellow' : 'white'}`}
      type="button"
      onClick={connect}
      disabled={connecting || disabled}
    >
      <GoogleIcon />
      {connecting ? 'Connecting…' : reauthorize ? 'Reconnect Google' : 'Sync Google Calendar'}
    </button>
  )
}
