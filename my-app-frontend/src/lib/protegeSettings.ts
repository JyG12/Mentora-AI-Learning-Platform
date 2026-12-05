// Mentora AI chat settings: how many classmates the student teaches at once,
// and each one's name, personality, length and push. The backend owns them
// (routes/protege.py, GET/PATCH/DELETE /api/protege/settings; the contract is
// MENTORA_SETTINGS.md in the backend repo) and turns every choice into prompt
// wording, so the overlay shows plain choices, never model parameters.
//
// Until the backend has these routes the overlay still opens on the copy of
// the defaults and catalogue below, marked `offline`, so nothing breaks.
import { apiCall, type ApiResult } from './auth'
import type { ProtegeSession } from './protege'
import { MASCOTS, MASCOT_COLORS, parseMascot } from '../components/Mascot'

/** The most classmates a chat can have: three voices is already a lively
 *  group, and more would bury the student's own answers. */
export const MAX_CLASSMATES = 3

export type Classmate = {
  /** a1-a3, always in this order. a1 is drawn as the student's own mascot. */
  id: string
  name: string
  personality: string
  /** 1 short, 2 normal, 3 detailed. */
  length: number
  /** 1 gentle, 2 normal, 3 tough. */
  challenge: number
}

export type ChatSettings = {
  /** How many classmates take part: the first N of `classmates`. */
  agents: number
  /** 0..1, the classmates' temperature, shown as Focused / Balanced / Playful. */
  creativity: number
  /** Answers before a topic closes and the next opens. */
  turns_per_topic: number
  /** Always all three, so lowering `agents` loses nothing. */
  classmates: Classmate[]
}

export type Catalogue = {
  /** `intro`: how a classmate with this personality introduces themselves
   *  on joining a chat, after "Hi, I'm <name>!". */
  personalities: Array<{ id: string; label: string; description: string; example: string; intro?: string }>
  lengths: Array<{ id: number; label: string }>
  challenges: Array<{ id: number; label: string; description: string }>
  creativity: Array<{ max: number; label: string }>
}

export type SettingsState = {
  settings: ChatSettings
  defaults: ChatSettings
  limits: { agents: [number, number]; creativity: [number, number]; turns_per_topic: [number, number]; name_max: number }
  catalogue: Catalogue
  /** The backend has no settings routes yet: changes are not saved. */
  offline?: boolean
}

/** A partial update: top-level keys, and classmates matched by id. */
export type SettingsPatch = Partial<Omit<ChatSettings, 'classmates'>> & {
  classmates?: Array<Partial<Classmate> & { id: string }>
}

// -- the built-in copy (keep in step with MENTORA_SETTINGS.md) ---------------

const DEFAULTS: ChatSettings = {
  agents: 1,
  creativity: 0.7,
  turns_per_topic: 6,
  classmates: [
    { id: 'a1', name: 'Mentora', personality: 'curious', length: 2, challenge: 2 },
    { id: 'a2', name: 'Sam', personality: 'sceptic', length: 2, challenge: 2 },
    { id: 'a3', name: 'Priya', personality: 'precise', length: 2, challenge: 2 },
  ],
}

const FALLBACK: SettingsState = {
  settings: DEFAULTS,
  defaults: DEFAULTS,
  limits: { agents: [1, MAX_CLASSMATES], creativity: [0, 1], turns_per_topic: [2, 10], name_max: 20 },
  catalogue: {
    personalities: [
      { id: 'curious', label: 'Curious', description: 'Friendly and keen. Asks about the main idea you have not explained yet.', example: 'Ooh, what does that actually mean?', intro: "I'm curious about everything, so expect lots of questions!" },
      { id: 'sceptic', label: 'Sceptical', description: 'Politely doubts you. Asks why it is true, and about edge cases.', example: 'But why would that be true every time?', intro: "Fair warning: I'll keep asking why until I'm convinced." },
      { id: 'precise', label: 'Precise', description: 'Wants the exact definition, formula, units or steps.', example: "What's the exact formula for that?", intro: "I like things exact, so I'll ask for definitions and formulas." },
      { id: 'connector', label: 'Big picture', description: 'Links it to other weeks and to real-world examples.', example: 'Is that like what we did in week 3?', intro: "I'll try to link what you teach to the rest of the course." },
      { id: 'beginner', label: 'Beginner', description: 'Totally new to it. Needs it in simple words, with an example.', example: 'Sorry, can you say that more simply?', intro: "I'm totally new to this, so please keep it simple!" },
      { id: 'devil', label: "Devil's advocate", description: 'Suggests a plausible wrong idea and asks you to correct it.', example: "Couldn't it just be the other way round?", intro: "I'll suggest wrong ideas now and then. Your job is to set me straight!" },
    ],
    lengths: [
      { id: 1, label: 'Short' },
      { id: 2, label: 'Normal' },
      { id: 3, label: 'Detailed' },
    ],
    challenges: [
      { id: 1, label: 'Gentle', description: 'Encouraging, simple questions.' },
      { id: 2, label: 'Normal', description: 'Like a classmate who is paying attention.' },
      { id: 3, label: 'Tough', description: 'Pushes for reasons and precise answers.' },
    ],
    creativity: [
      { max: 0.3, label: 'Focused' },
      { max: 0.75, label: 'Balanced' },
      { max: 1, label: 'Playful' },
    ],
  },
}

/** The defaults, for a chat whose settings have not loaded. */
export const DEFAULT_STATE = FALLBACK

function valid(data: Partial<SettingsState>): data is SettingsState {
  return !!data.settings && Array.isArray(data.settings.classmates) && !!data.catalogue && !!data.limits
}

/** A missing route (404/405) means a backend from before settings. */
const missingRoute = (status: number) => status === 404 || status === 405

// -- the API -----------------------------------------------------------------

/** Hold a backend's settings to MAX_CLASSMATES, whatever it allows. */
function capped(state: SettingsState): SettingsState {
  const max = Math.min(state.limits.agents[1], MAX_CLASSMATES)
  return {
    ...state,
    limits: { ...state.limits, agents: [state.limits.agents[0], max] },
    settings: {
      ...state.settings,
      agents: Math.min(state.settings.agents, max),
      classmates: state.settings.classmates.slice(0, max),
    },
  }
}

export async function fetchSettings(moduleId: string): Promise<ApiResult<SettingsState>> {
  const result = await apiCall<SettingsState>(`/api/protege/settings?module_id=${encodeURIComponent(moduleId)}`)
  if (result.ok && valid(result.data)) return { ...result, data: capped(result.data) }
  // The route is there but the module is not ours: a real 404 says so.
  if (!result.ok && missingRoute(result.status) && !/module/i.test(result.error)) {
    return { ok: true, data: { ...FALLBACK, offline: true }, error: '', status: 200 }
  }
  return result.ok ? { ...result, ok: false, error: 'Unexpected response from the server.' } : result
}

export type SaveResult = ApiResult<SettingsState & { field?: string }>

export async function patchSettings(moduleId: string, patch: SettingsPatch): Promise<SaveResult> {
  const result = await apiCall<SettingsState & { field?: string }>('/api/protege/settings', {
    method: 'PATCH',
    body: JSON.stringify({ module_id: moduleId, settings: patch }),
  })
  if (result.ok && !valid(result.data)) return { ...result, ok: false, error: 'Unexpected response from the server.' }
  return result.ok ? { ...result, data: capped(result.data) } : result
}

export async function resetSettings(moduleId: string): Promise<ApiResult<SettingsState>> {
  const result = await apiCall<SettingsState>(`/api/protege/settings?module_id=${encodeURIComponent(moduleId)}`, {
    method: 'DELETE',
  })
  return result.ok && valid(result.data) ? { ...result, data: capped(result.data) } : result
}

export type MembersResult = {
  /** The live topic with the join and leave messages added to its transcript. */
  session: ProtegeSession
  joined: string[]
  left: string[]
}

/**
 * Tell the live chat its classmates changed. The backend compares the chat's
 * members with the settings and adds a "joined" message (an in-character
 * introduction) or a "left" message (a goodbye) for each change. null when
 * the backend has no such route yet: the caller shows them locally instead.
 */
export async function syncMembers(moduleId: string): Promise<ApiResult<MembersResult> | null> {
  const result = await apiCall<MembersResult>('/api/protege/chat/members', {
    method: 'POST',
    body: JSON.stringify({ module_id: moduleId }),
    timeoutMs: 60000,
  })
  if (!result.ok && missingRoute(result.status) && !/module|chat/i.test(result.error)) return null
  return result
}

/** What a classmate says on joining, when the backend does not write it. */
export function introLine(c: Classmate, catalogue: Catalogue): string {
  const intro = catalogue.personalities.find((p) => p.id === c.personality)?.intro
  return `Hi, I'm ${c.name}!${intro ? ' ' + intro : ''}`
}

/** What a classmate says on leaving, when the backend does not write it. */
export const farewellLine = () => "I'll leave you to it. Thanks for teaching me, see you next time!"

// -- helpers -----------------------------------------------------------------

/** Apply a patch locally, the same merge the backend does. */
export function applyPatch(settings: ChatSettings, patch: SettingsPatch): ChatSettings {
  const { classmates, ...top } = patch
  return {
    ...settings,
    ...top,
    classmates: settings.classmates.map((c) => ({ ...c, ...(classmates?.find((p) => p.id === c.id) ?? {}) })),
  }
}

/** Merge two patches, the later winning, classmates by id. */
export function mergePatch(a: SettingsPatch, b: SettingsPatch): SettingsPatch {
  const byId = new Map<string, Partial<Classmate> & { id: string }>()
  for (const c of [...(a.classmates ?? []), ...(b.classmates ?? [])]) byId.set(c.id, { ...byId.get(c.id), ...c })
  const out: SettingsPatch = { ...a, ...b }
  if (byId.size) out.classmates = [...byId.values()]
  else delete out.classmates
  return out
}

export const activeClassmates = (s: ChatSettings) => s.classmates.slice(0, s.agents)

/** "Focused", "Balanced" or "Playful" for a creativity value. */
export function creativityLabel(value: number, catalogue: Catalogue): string {
  return (catalogue.creativity.find((c) => value <= c.max + 1e-9) ?? catalogue.creativity[catalogue.creativity.length - 1])?.label ?? ''
}

/** Why a name cannot be used, or null. Same rules as the backend. */
export function nameProblem(name: string, id: string, all: Classmate[], max: number): string | null {
  const trimmed = name.trim()
  if (!trimmed) return 'Give them a name.'
  if (trimmed.length > max) return `At most ${max} characters.`
  if (!/^[\p{L}\p{N} '-]+$/u.test(trimmed)) return 'Letters, numbers, spaces, apostrophes and hyphens only.'
  if (/^(student|me|you)$/i.test(trimmed)) return 'That name is taken by you.'
  if (all.some((c) => c.id !== id && c.name.trim().toLowerCase() === trimmed.toLowerCase())) return 'Another classmate has that name.'
  return null
}

/**
 * How a classmate is drawn, as a mascot value ("<mascot>:<colour>"). a1 is
 * the student's own mascot; the others take the remaining mascots and
 * colours in turn, so no two in a chat look alike.
 */
export function classmateLook(id: string, userMascot?: string | null): string {
  const own = parseMascot(userMascot)
  if (id === 'a1' || !id) return `${own.name}:${own.color}`
  const index = Math.max(0, Number(id.slice(1)) - 2)
  const order = ['fox', 'owl', 'bear', 'cat', 'dog', 'lion', 'orb']
  const names = order.filter((n) => n !== own.name && MASCOTS.some((m) => m.id === n))
  const colors = ['yellow', 'teal', 'lilac', 'white', 'lime'].filter(
    (c) => c !== own.color && MASCOT_COLORS.some((m) => m.id === c)
  )
  return `${names[index % names.length]}:${colors[index % colors.length]}`
}
