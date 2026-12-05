import type { Task } from '../types'

function key(userId: string): string {
  return `study:tasks:v1:${userId}`
}

export function loadTasks(userId: string, fallback: Task[]): Task[] {
  try {
    const raw = localStorage.getItem(key(userId))
    if (raw === null) return fallback
    const value: unknown = JSON.parse(raw)
    if (Array.isArray(value) && value.every((task: unknown) => {
      if (!task || typeof task !== 'object') return false
      const row = task as Record<string, unknown>
      return typeof row.id === 'string' && typeof row.t === 'string'
        && typeof row.meta === 'string' && typeof row.done === 'boolean'
    })) return value as Task[]
  } catch {
    // Unavailable storage or malformed data should not prevent opening the app.
  }
  return fallback
}

export function saveTasks(userId: string, tasks: Task[]): boolean {
  try {
    localStorage.setItem(key(userId), JSON.stringify(tasks))
    return true
  } catch {
    return false
  }
}
