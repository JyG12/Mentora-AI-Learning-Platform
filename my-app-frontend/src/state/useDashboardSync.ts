import { useEffect, useRef, useState } from 'react'
import { classroomFrom, fetchClassrooms, materialsFrom } from '../lib/classrooms'
import { fetchDashboard } from '../lib/dashboard'
import { deadlinesFrom, fetchDeadlines } from '../lib/deadlines'
import { fetchMastery, masteryFrom } from '../lib/evaluation'
import { useApp } from './appContext'
import { useToast } from './toastContext'

/**
 * Load the signed-in user's data from the backend once, when the dashboard
 * mounts, and fold it into app state: the profile from /api/dashboard and the
 * classrooms (with their outcomes, materials and decks) from /api/classrooms.
 * A user with no classrooms yet gets an empty list, not demo ones.
 * Returns true once that first batch has landed, whether or not it succeeded.
 */
export function useDashboardSync(onSessionExpired: () => void): boolean {
  const [ready, setReady] = useState(false)
  const { setUser, setClassrooms, setMaterials, setCurClassroomId, setMastery, setWeak, setDeadlines } = useApp()
  const toast = useToast()
  // Latest callbacks, read when the response lands, so a re-render with new
  // function identities does not refetch.
  const callbacks = useRef({ onSessionExpired, toast })
  useEffect(() => {
    callbacks.current = { onSessionExpired, toast }
  })

  useEffect(() => {
    // StrictMode mounts twice in dev; the flag stops a stale response from
    // landing after unmount.
    let cancelled = false

    void Promise.all([fetchDashboard(), fetchClassrooms(), fetchMastery()]).then(
      ([dashboard, rooms, progress]) => {
        if (cancelled) return
        setReady(true)
        for (const result of [dashboard, rooms, progress]) {
          if (result.ok) continue
          // apiCall already tried a token refresh, so the session is gone.
          if (result.status === 401 || result.status === 403) {
            callbacks.current.onSessionExpired()
            return
          }
          callbacks.current.toast(result.error)
        }

        if (dashboard.ok && dashboard.data.profile) {
          const profile = dashboard.data.profile
          setUser((u) => ({
            ...u,
            name: profile.full_name?.trim() || u.name,
            email: profile.user_email || u.email,
            year: typeof profile.year_of_study === 'number' ? `Year ${profile.year_of_study}` : u.year,
            course: profile.school?.trim() || u.course,
            goalMinutes: profile.daily_goal_minutes ?? u.goalMinutes,
            mascot: profile.mascot ?? u.mascot,
            avatarUrl: profile.avatar_url ?? u.avatarUrl,
          }))
        }

        if (rooms.ok) {
          const classrooms = rooms.data.classrooms.map(classroomFrom)
          setClassrooms(classrooms)
          setMaterials(rooms.data.classrooms.flatMap(materialsFrom))
          setCurClassroomId(classrooms[0]?.id ?? '')
        }

        // Real mastery from quiz attempts and teach-back sessions.
        if (progress.ok) {
          setMastery(masteryFrom(progress.data.mastery))
          setWeak(progress.data.weak ?? [])
        }
      },
    )

    // Dated assessments across every module, for Home's "Upcoming" and the
    // Deadlines page. Separate from the batch above: a failure here is only
    // an empty list, not a reason to bounce the student to login.
    void fetchDeadlines().then((result) => {
      if (cancelled || !result.ok) return
      setDeadlines(deadlinesFrom(result.data.deadlines))
    })

    return () => {
      cancelled = true
    }
    // useState setters never change, so this runs once per mount.
  }, [setUser, setClassrooms, setMaterials, setCurClassroomId, setMastery, setWeak, setDeadlines])

  return ready
}
