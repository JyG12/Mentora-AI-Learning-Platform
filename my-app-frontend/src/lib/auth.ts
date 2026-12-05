// All auth goes through the Flask backend, which owns the Auth0 calls. The
// page posts the form fields to /api/*, stores the returned tokens, and sends
// the token as a Bearer header on later requests. The browser never talks to
// Auth0 or Supabase directly.
//
// API_BASE is empty on purpose: the Vite dev server and server.js both proxy
// /api/* to the backend. The storage keys are shared with the trial website,
// which reads the same tokens after the hand-off; keep them identical.
const API_BASE = ''
const TOKEN_KEY = 'authToken'
const REFRESH_KEY = 'authRefreshToken'

// 8+ characters with at least one number, one lowercase and one uppercase letter.
export const STRONG_PASSWORD = /^(?=.*\d)(?=.*[a-z])(?=.*[A-Z]).{8,}$/

export type AuthUser = {
  id: string
  email: string | null
  email_confirmed: boolean
  metadata: { full_name?: string | null }
}

export type Session = {
  token: string
  refresh_token: string | null
  expires_at: number | null
  user: AuthUser
}

export type Profile = {
  user_id: string
  user_email: string
  full_name: string | null
  school: string | null
  year_of_study: number | null
  first_module: string | null
  daily_goal_minutes: number | null
  reminder_time: string | null
  mascot?: string | null
  /** Public URL of the profile photo in Supabase Storage; null when none. */
  avatar_url?: string | null
}

export type ApiResult<T = unknown> = {
  ok: boolean
  data: T
  error: string
  status: number
}

const storage = {
  get(key: string): string {
    try {
      return localStorage.getItem(key) ?? ''
    } catch {
      return ''
    }
  },
  save(session: { token?: string; refresh_token?: string | null }) {
    try {
      if (session.token) localStorage.setItem(TOKEN_KEY, session.token)
      if (session.refresh_token) localStorage.setItem(REFRESH_KEY, session.refresh_token)
    } catch {
      /* private mode: the session just won't survive a reload */
    }
  },
  clear() {
    try {
      localStorage.removeItem(TOKEN_KEY)
      localStorage.removeItem(REFRESH_KEY)
    } catch {
      /* ignore */
    }
  },
}

export function getAccessToken(): string {
  return storage.get(TOKEN_KEY)
}

type CallOptions = RequestInit & {
  /** Send the stored token (default true) and retry once after a refresh on 401. */
  auth?: boolean
  /** Give up after this long (default 60s, enough to wait out a Render cold start). */
  timeoutMs?: number
}

async function rawCall<T>(endpoint: string, options: CallOptions): Promise<ApiResult<T>> {
  const { auth = true, timeoutMs = 60000, ...fetchOptions } = options
  const headers: Record<string, string> = {
    // A FormData body sets its own multipart Content-Type, boundary included.
    ...(fetchOptions.body instanceof FormData ? {} : { 'Content-Type': 'application/json' }),
    Accept: 'application/json',
    ...(fetchOptions.headers as Record<string, string> | undefined),
  }
  const token = auth ? getAccessToken() : ''
  if (token) headers.Authorization = `Bearer ${token}`

  // Generous on purpose: the backend runs on Render's free tier and can take
  // 30-50s to wake from sleep, and server.js gives the proxy the same 60s.
  const controller = new AbortController()
  const timeoutId = setTimeout(() => controller.abort(), timeoutMs)

  try {
    const response = await fetch(`${API_BASE}${endpoint}`, {
      method: 'GET',
      ...fetchOptions,
      headers,
      signal: controller.signal,
    })
    clearTimeout(timeoutId)
    const data = (await response.json().catch(() => ({}))) as T & {
      error?: string
      message?: string
    }
    return {
      ok: response.ok,
      data: data as T,
      error: data.error ?? data.message ?? `Server returned status ${response.status}`,
      status: response.status,
    }
  } catch (err) {
    clearTimeout(timeoutId)
    if (err instanceof Error && err.name === 'AbortError') {
      return {
        ok: false,
        data: {} as T,
        error: 'The server took too long to respond. It may be waking up; please try again.',
        status: 0,
      }
    }
    return {
      ok: false,
      data: {} as T,
      error: 'Unable to connect to service. Check your internet connection.',
      status: 0,
    }
  }
}

/**
 * Wake the backend. Render's free tier spins it down after 15 minutes idle and
 * it takes 30-50s to come back, so the login page pings it as soon as it
 * mounts: by the time the user has typed their password the server is usually
 * up, instead of the first submit eating the whole cold start. Fire and forget.
 */
export function warmUpBackend(): void {
  void rawCall('/api/health', { auth: false })
}

/** Swap the refresh token for new tokens. False when the user must log in again. */
export async function refreshTokens(): Promise<boolean> {
  const refresh_token = storage.get(REFRESH_KEY)
  if (!refresh_token) return false
  const result = await rawCall<Session>('/api/refresh', {
    method: 'POST',
    body: JSON.stringify({ refresh_token }),
    auth: false,
  })
  if (!result.ok || !result.data.token) return false
  storage.save(result.data)
  return true
}

export async function apiCall<T = unknown>(
  endpoint: string,
  options: CallOptions = {}
): Promise<ApiResult<T>> {
  let result = await rawCall<T>(endpoint, options)
  if (result.status === 401 && options.auth !== false && (await refreshTokens())) {
    result = await rawCall<T>(endpoint, options)
  }
  return result
}

export async function login(email: string, password: string): Promise<ApiResult<Session>> {
  const result = await rawCall<Session>('/api/login', {
    method: 'POST',
    body: JSON.stringify({ email, password }),
    auth: false,
  })
  if (result.ok) storage.save(result.data)
  // Auth0 rate-limits repeated failed logins, and that 429 can reach us
  // without a JSON body, leaving only "Server returned status 429". While the
  // block lasts even the right password is refused, so ask them to wait
  // rather than calling the password wrong.
  if (result.status === 429) result.error = 'Too many attempts. Please wait a moment and try again.'
  return result
}

export type RegisterFields = {
  name: string
  email: string
  password: string
  school: string
  year: string
  goal: string
  time: string
}

export type RegisterResponse = Partial<Session> & {
  confirmation_required: boolean
  message?: string
  user?: AuthUser
}

export async function register(fields: RegisterFields): Promise<ApiResult<RegisterResponse>> {
  const result = await rawCall<RegisterResponse>('/api/register', {
    method: 'POST',
    body: JSON.stringify(fields),
    auth: false,
  })
  if (result.ok && result.data.token) storage.save(result.data)
  return result
}

export async function forgotPassword(email: string): Promise<ApiResult<{ message?: string }>> {
  return rawCall('/api/forgot-password', {
    method: 'POST',
    body: JSON.stringify({ email }),
    auth: false,
  })
}

/** The signed-in user (verified with the backend), or null. */
export type SessionCheck =
  | { state: 'ok'; user: AuthUser; profile: Profile | null }
  /** The stored token is dead or the email unverified: the login form is right. */
  | { state: 'expired' }
  /** No usable answer (backend asleep, proxy error, offline): the session may well be fine. */
  | { state: 'unreachable'; error: string }

/** Verify the stored session with the backend, saying *why* when it cannot. */
export async function checkSession(): Promise<SessionCheck> {
  if (!getAccessToken()) return { state: 'expired' }
  const result = await apiCall<{ user: AuthUser; profile: Profile | null }>('/api/me', { timeoutMs: 90000 })
  if (result.ok && result.data.user) return { state: 'ok', user: result.data.user, profile: result.data.profile }
  // 401: the token is dead and a refresh could not revive it. 403: the token
  // is valid but the email is unverified, and the backend will not serve the
  // app until it is. Either way the stored session is useless; forget it so
  // the visitor gets a clean login form (and, on 403, the "confirm your
  // email" message when they try).
  if (result.status === 401 || result.status === 403) {
    storage.clear()
    return { state: 'expired' }
  }
  // Anything else (a sleeping Render backend, a 502 from the proxy, no
  // network) keeps the tokens: the caller should wait and try again rather
  // than show a login form to someone who is still signed in.
  return { state: 'unreachable', error: result.error }
}

export async function getSession(): Promise<{ user: AuthUser; profile: Profile | null } | null> {
  const check = await checkSession()
  return check.state === 'ok' ? { user: check.user, profile: check.profile } : null
}

/** Revoke the refresh token and forget the session locally. Never fails. */
export async function signOut(): Promise<void> {
  const refresh_token = storage.get(REFRESH_KEY)
  await rawCall('/api/logout', {
    method: 'POST',
    body: JSON.stringify(refresh_token ? { refresh_token } : {}),
  })
  storage.clear()
}

export type ProfilePatch = Partial<{
  full_name: string
  school: string
  year_of_study: number | string | null
  first_module: string
  daily_goal_minutes: number | null
  reminder_time: string | null
  mascot: string | null
}>

/** Upload a profile photo (POST /api/me/avatar); the profile comes back with its avatar_url. */
export function uploadAvatar(image: Blob): Promise<ApiResult<{ profile: Profile }>> {
  const body = new FormData()
  body.append('file', image, 'avatar.jpg')
  return apiCall<{ profile: Profile }>('/api/me/avatar', { method: 'POST', body })
}

/** Remove the profile photo (DELETE /api/me/avatar). */
export function deleteAvatar(): Promise<ApiResult<{ profile: Profile }>> {
  return apiCall<{ profile: Profile }>('/api/me/avatar', { method: 'DELETE' })
}

/** Save profile fields to the backend's users row. Only the fields sent change. */
export function updateProfile(patch: ProfilePatch): Promise<ApiResult<{ user: AuthUser; profile: Profile }>> {
  return apiCall<{ user: AuthUser; profile: Profile }>('/api/me', {
    method: 'PATCH',
    body: JSON.stringify(patch),
  })
}
