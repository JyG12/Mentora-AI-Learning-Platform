import { apiCall } from './auth'
import type { Task } from '../types'

type TaskRow = { task_id: string; title: string; meta: string; completed: boolean }
const taskFrom = (row: TaskRow): Task => ({ id: row.task_id, t: row.title, meta: row.meta, done: row.completed })

export async function fetchTasks(): Promise<Task[]> {
  const tasks: Task[] = []
  let more = true
  while (more) {
    const result = await apiCall<{ tasks: TaskRow[]; has_more: boolean }>(`/api/tasks?limit=100&offset=${tasks.length}`)
    if (!result.ok) throw new Error(result.error || 'Unable to load tasks.')
    tasks.push(...result.data.tasks.map(taskFrom))
    more = result.data.has_more && result.data.tasks.length > 0
  }
  return tasks
}

export async function createTask(title: string): Promise<Task> {
  const result = await apiCall<{ task: TaskRow }>('/api/tasks', {
    method: 'POST', body: JSON.stringify({ title, meta: 'added manually · 25m' }),
  })
  if (!result.ok) throw new Error(result.error || 'Unable to add task.')
  return taskFrom(result.data.task)
}

export async function updateTask(id: string, completed: boolean): Promise<Task> {
  const result = await apiCall<{ task: TaskRow }>(`/api/tasks/${encodeURIComponent(id)}`, {
    method: 'PATCH', body: JSON.stringify({ completed }),
  })
  if (!result.ok) throw new Error(result.error || 'Unable to update task.')
  return taskFrom(result.data.task)
}

export async function deleteTask(id: string): Promise<void> {
  const result = await apiCall(`/api/tasks/${encodeURIComponent(id)}`, { method: 'DELETE' })
  if (!result.ok) throw new Error(result.error || 'Unable to delete task.')
}

export async function importTasks(tasks: Task[]): Promise<void> {
  for (let start = 0; start < tasks.length; start += 500) {
    const result = await apiCall('/api/tasks/import', {
      method: 'POST', body: JSON.stringify({ tasks: tasks.slice(start, start + 500) }),
    })
    if (!result.ok) throw new Error(result.error || 'Unable to import saved tasks.')
  }
}
