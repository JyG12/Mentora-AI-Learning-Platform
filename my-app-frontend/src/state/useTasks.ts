import { useCallback, useEffect, useRef, useState } from 'react'
import { createTask, deleteTask, fetchTasks, importTasks, updateTask } from '../lib/tasks'
import { loadTasks, saveTasks } from '../lib/taskStorage'
import type { Task } from '../types'

/** Account data is authoritative. Failed requests never show an unsaved tick. */
export function useTasks(accountId: string) {
  const [tasks, setTasks] = useState<Task[]>([])
  const [tasksBusy, setBusy] = useState(true)
  const [tasksError, setError] = useState('')
  const [ready, setReady] = useState(false)
  const [browserTasks, setBrowserTasks] = useState(() => loadTasks(accountId, []))
  const locked = useRef(false)
  const mounted = useRef(false)

  useEffect(() => {
    mounted.current = true
    let cancelled = false
    void fetchTasks().then((rows) => {
      if (!cancelled) { setTasks(rows); setReady(true) }
    }).catch((error: unknown) => {
      if (!cancelled) setError(error instanceof Error ? error.message : 'Unable to load tasks.')
    }).finally(() => { if (!cancelled) setBusy(false) })
    return () => { cancelled = true; mounted.current = false }
  }, [])

  const run = useCallback(async (action: () => Promise<void>): Promise<boolean> => {
    if (locked.current) return false
    locked.current = true
    setBusy(true)
    setError('')
    try {
      await action()
      return true
    } catch (error) {
      if (mounted.current) setError(error instanceof Error ? error.message : 'Unable to save tasks.')
      return false
    } finally {
      locked.current = false
      if (mounted.current) setBusy(false)
    }
  }, [])

  const reloadTasks = () => run(async () => {
    const rows = await fetchTasks()
    if (mounted.current) { setTasks(rows); setReady(true) }
  })
  const addTask = (title: string) => run(async () => {
    const row = await createTask(title)
    if (mounted.current) setTasks((list) => [...list, row])
  })
  const setTaskCompleted = (id: string, done: boolean) => run(async () => {
    const row = await updateTask(id, done)
    if (mounted.current) setTasks((list) => list.map((task) => task.id === id ? row : task))
  })
  const removeTask = (id: string) => run(async () => {
    await deleteTask(id)
    if (mounted.current) setTasks((list) => list.filter((task) => task.id !== id))
  })
  const importBrowserTasks = () => run(async () => {
    await importTasks(browserTasks)
    const rows = await fetchTasks()
    // Clear the legacy source only after every import and the account read succeed.
    saveTasks(accountId, [])
    if (mounted.current) { setTasks(rows); setBrowserTasks([]); setReady(true) }
  })

  return { tasks, tasksBusy, tasksError, tasksReady: ready, reloadTasks, addTask,
    setTaskCompleted, removeTask, importBrowserTasks, browserTaskCount: browserTasks.length }
}
