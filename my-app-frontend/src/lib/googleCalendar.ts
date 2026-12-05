// The student's Google Calendar connection.
//
// The browser never talks to Google and never holds a Google token. It asks
// the backend for a consent URL and follows it; Google returns the student to
// the backend's callback, which owns the client secret, exchanges the code and
// stores the refresh token. The backend then merges Google's events into
// /api/calendar/events itself -- there is no second list to reconcile here.
import { apiCall, type ApiResult } from './auth'

/** How the connection is doing, as every calendar fetch reports it. */
export type GoogleState = {
  connected: boolean
  email?: string | null
  /** The student revoked us at Google: connecting again is the only fix. */
  reauthorize?: boolean
  /** Google could not be reached this time; the events are the last copy. */
  stale?: boolean
}

export type GoogleStatus = GoogleState & { connected_at?: string | null }

export type GoogleAuthUrl = { url: string }

/** The only place we are willing to hand the browser to afterwards. */
const CONSENT_PREFIX = 'https://accounts.google.com/'

/**
 * Why a consent round trip came back unhappy, in words for a student.
 *
 * Not a closed set: the backend passes Google's own OAuth error code straight
 * through, so anything from admin_policy_enforced to something unreleased can
 * turn up. Unknown codes fall back to the general line rather than guessing.
 * `denied` is the older backend's spelling of access_denied; both are mapped
 * so this works against whichever version is deployed.
 */
const REASONS: Record<string, string> = {
  access_denied: 'Google Calendar was not connected — you declined access.',
  denied: 'Google Calendar was not connected — you declined access.',
  admin_policy_enforced:
    'Your Google administrator does not allow this app to use Calendar.',
  no_code: 'Google did not complete the connection. Please try again.',
  unavailable: 'Google could not be reached. Please try again.',
  not_configured: 'Google Calendar is not set up on this server yet.',
}

export function reasonMessage(reason: string | null): string {
  return (reason && REASONS[reason]) || 'Google Calendar could not be connected.'
}

/**
 * Start the OAuth flow. The POST is authenticated, so the backend can tie the
 * `state` it signs (and later the refresh token) to this student. `return_to`
 * tells it where to send the browser once Google has called its callback, and
 * must be on an origin the backend allows or it answers 400.
 */
export async function fetchGoogleAuthUrl(returnTo: string): Promise<ApiResult<GoogleAuthUrl>> {
  const result = await apiCall<GoogleAuthUrl>('/api/integrations/google/connect', {
    method: 'POST',
    body: JSON.stringify({ return_to: returnTo }),
  })
  // Never trust the shape of a response, and never leave the app for anywhere
  // but Google's consent screen: a proxy error page or a misconfigured backend
  // would otherwise send the student somewhere unexpected.
  if (result.ok && !String(result.data.url ?? '').startsWith(CONSENT_PREFIX)) {
    return { ...result, ok: false, error: 'Unexpected response from the server.' }
  }
  return result
}

export async function fetchGoogleStatus(): Promise<ApiResult<GoogleStatus>> {
  return apiCall<GoogleStatus>('/api/integrations/google')
}

/** Revoke the grant at Google and forget the tokens. */
export async function disconnectGoogle(): Promise<ApiResult<{ connected: boolean }>> {
  return apiCall<{ connected: boolean }>('/api/integrations/google', { method: 'DELETE' })
}
