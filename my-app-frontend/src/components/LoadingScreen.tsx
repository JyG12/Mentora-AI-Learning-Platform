// Full-screen loader shown while a session is restored and while the
// dashboard's first data arrives, so students land on a filled page rather
// than one still loading in pieces.
import { useEffect, useState } from 'react'
import Lion from './Lion'
import { mascotHex, parseMascot } from './Mascot'
import './LoadingScreen.css'

/** The lion's entrance plays once per page load: when "Restoring your
 *  session" hands over to the app's loader, the lion just stays put. */
let lionEntered = false

export default function LoadingScreen({
  mascot,
  status,
  waited = 0,
  leaving = false,
}: {
  /** The profile's "<mascot>:<colour>". `undefined` = not known yet: the lion
   *  shows alone and its colour circle grows in once this arrives. `null` =
   *  known, none picked: lime. */
  mascot?: string | null
  /** What is loading right now, e.g. "Loading your modules…". */
  status: string
  /** Seconds spent waiting, so a sleeping server reads as waking, not stuck. */
  waited?: number
  /** True while the screen fades out over the ready app. */
  leaving?: boolean
}) {
  const [enter] = useState(() => !lionEntered)
  // Mounted a frame ago: lets the colour circle fade in even when the colour
  // is already known as the loader opens.
  const [painted, setPainted] = useState(false)
  useEffect(() => {
    lionEntered = true
    const h = requestAnimationFrame(() => setPainted(true))
    return () => cancelAnimationFrame(h)
  }, [])
  const showDisc = painted && mascot !== undefined

  return (
    <div className={`ntu-app boot-screen${leaving ? ' leaving' : ''}`} role="status" aria-live="polite">
      <div className="boot-brand">
        <span className="boot-dot" />
        Mentora <span className="boot-brand-sub">· NTU</span>
      </div>

      <div className="boot-center">
        <span className="boot-face">
          <span
            className={`boot-disc${showDisc ? ' on' : ''}`}
            style={mascot === undefined ? undefined : { background: mascotHex(parseMascot(mascot).color) }}
          />
          <span className={`boot-lion${enter ? ' enter' : ''}`}>
            <Lion size={118} />
          </span>
        </span>

        <h1 className="boot-title">Getting your study space ready</h1>
        <p className="boot-status" key={status}>
          {status}
        </p>
        <div className="boot-bar" aria-hidden="true">
          <i />
        </div>
        {waited >= 15 && (
          <p className="boot-note">
            The server sleeps when nobody is using it and takes up to a minute to wake. {waited}s so far…
          </p>
        )}
      </div>
    </div>
  )
}
