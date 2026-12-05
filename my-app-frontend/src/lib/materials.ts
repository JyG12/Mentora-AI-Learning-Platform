// The kinds of document a classroom accepts. One upload slot per kind so the
// backend knows what it is ingesting (the value is its content_type enum) and
// can fill the matching detail table: course outlines feed learning outcomes,
// lecture notes feed quizzes, past papers feed exam prep, and so on.
import type { Material, MaterialType } from '../types'

export type MaterialKind = {
  id: MaterialType
  label: string
  /** Short line under the label in the upload slot. */
  hint: string
  /** Icon tile colour, also used in the file list. */
  color: string
  emoji: string
}

export const MATERIAL_KINDS: MaterialKind[] = [
  {
    id: 'course_outline',
    label: 'Course outline',
    hint: 'Sets your weeks, assessments and outcomes',
    color: '#ccf24f',
    emoji: '🗂️',
  },
  {
    id: 'lecture_notes',
    label: 'Lecture notes',
    hint: 'Slides or notes; become your quiz',
    color: '#aadde6',
    emoji: '📖',
  },
  {
    id: 'tutorial',
    label: 'Tutorial',
    hint: 'Sets the style of your quiz questions',
    color: '#d9d4f7',
    emoji: '✏️',
  },
  {
    id: 'quiz',
    label: 'Quiz',
    hint: 'A past class quiz',
    color: '#f6b8a8',
    emoji: '📝',
  },
  {
    id: 'midterm',
    label: 'Midterm paper',
    hint: 'Past midterm papers',
    color: '#f6d67b',
    emoji: '📄',
  },
  {
    id: 'final',
    label: 'Final paper',
    hint: 'Past final exam papers',
    color: '#f0b0d6',
    emoji: '🎓',
  },
]

const BY_ID = Object.fromEntries(MATERIAL_KINDS.map((k) => [k.id, k])) as Record<MaterialType, MaterialKind>

export function materialKind(type: MaterialType): MaterialKind {
  return BY_ID[type] ?? MATERIAL_KINDS[1]
}

export function isMaterialType(value: string): value is MaterialType {
  return value in BY_ID
}

/** Materials of one classroom, grouped in slot order; empty kinds are omitted. */
export function groupByKind(materials: Material[]): Array<{ kind: MaterialKind; items: Material[] }> {
  return MATERIAL_KINDS.map((kind) => ({
    kind,
    items: materials.filter((m) => m.type === kind.id),
  })).filter((g) => g.items.length > 0)
}
