// The NTU academic calendar (routes/academic_calendar.py on the backend).
//
// An admin enters NTU's calendar once a year; every student reads the same
// one. The calendar views use it to say which week a day falls in:
// 5-11 Oct 2026 is "Week 8 · AY26/27 S1".
//
// It is a few semesters of ~17 weeks, so it is fetched once per session and
// looked up locally as the student pages through months and weeks.
//
// The same call brings Singapore's public holidays, which the backend keeps
// up to date from data.gov.sg (public_holidays.py): every day of the year,
// replacement days included, with no upload needed.
import { useEffect, useState } from 'react'
import { apiCall } from './auth'
import { midnightOf } from './format'

export type WeekType = 'orientation' | 'teaching' | 'recess' | 'revision' | 'exam'

type ApiWeek = {
  position: number
  week_type: WeekType
  teaching_week: number | null
  label: string
  start_date: string
  end_date: string
}

type ApiSemester = {
  semester_id: string
  academic_year: string
  name: string
  short: string
  start_date: string
  end_date: string
  weeks: ApiWeek[]
  holidays: { name: string; date: string }[]
}

/** One week of term, at midnight timestamps like every other date in the app. */
export type AcademicWeek = {
  start: number
  end: number
  type: WeekType
  teachingWeek: number | null
  /** "Week 8", "Recess Week", "Exam Week 2". */
  label: string
  /** "AY26/27 S1". */
  semester: string
}

export type Holiday = { date: number; name: string }

export type AcademicCalendar = {
  weekOn: (t: number) => AcademicWeek | null
  holidayOn: (t: number) => Holiday | null
  /** Holidays from start to end (inclusive midnights), in date order. */
  holidaysBetween: (start: number, end: number) => Holiday[]
}

const EMPTY: AcademicCalendar = { weekOn: () => null, holidayOn: () => null, holidaysBetween: () => [] }

function build(semesters: ApiSemester[], publicHolidays: { name: string; date: string }[]): AcademicCalendar {
  const weeks: AcademicWeek[] = semesters.flatMap((s) =>
    s.weeks.map((w) => ({
      start: midnightOf(w.start_date),
      end: midnightOf(w.end_date),
      type: w.week_type,
      teachingWeek: w.teaching_week,
      label: w.label,
      semester: s.short,
    }))
  )
  // The official list wins; the NTU calendar's own entries only fill dates it
  // lacks. Two holidays on one day share it: "Hari Raya Puasa / Good Friday".
  const holidays = new Map<number, Holiday>()
  const add = (h: { name: string; date: string }) => {
    const t = midnightOf(h.date)
    const have = holidays.get(t)
    if (!have) holidays.set(t, { date: t, name: h.name })
    else if (!have.name.split(' / ').includes(h.name)) have.name += ' / ' + h.name
  }
  publicHolidays.forEach(add)
  for (const s of semesters) for (const h of s.holidays) if (!holidays.has(midnightOf(h.date))) add(h)
  const ordered = [...holidays.values()].sort((a, b) => a.date - b.date)
  return {
    weekOn: (t) => weeks.find((w) => w.start <= t && t <= w.end) ?? null,
    holidayOn: (t) => holidays.get(t) ?? null,
    holidaysBetween: (start, end) => ordered.filter((h) => h.date >= start && h.date <= end),
  }
}

let cached: Promise<AcademicCalendar> | null = null

/** The calendar, fetched once. A failed or empty fetch is not cached as
 *  final: the next view to ask tries again. */
export function loadAcademicCalendar(): Promise<AcademicCalendar> {
  if (!cached) {
    cached = apiCall<{ semesters: ApiSemester[]; public_holidays?: { name: string; date: string }[] }>(
      '/api/academic-calendar'
    ).then((result) => {
      const semesters = result.ok ? (result.data.semesters ?? []) : []
      // public_holidays is absent on backends from before it existed.
      const publicHolidays = result.ok ? (result.data.public_holidays ?? []) : []
      if (!semesters.length && !publicHolidays.length) {
        cached = null
        return EMPTY
      }
      return build(semesters, publicHolidays)
    })
  }
  return cached
}

/** For components: answers null for every day until the calendar arrives,
 *  and for days outside any semester (vacations, or no calendar uploaded). */
export function useAcademicCalendar(): AcademicCalendar {
  const [calendar, setCalendar] = useState<AcademicCalendar>(EMPTY)
  useEffect(() => {
    let live = true
    void loadAcademicCalendar().then((c) => {
      if (live) setCalendar(c)
    })
    return () => {
      live = false
    }
  }, [])
  return calendar
}

/** "Week 8 · AY26/27 S1". */
export function weekTitle(w: AcademicWeek): string {
  return `${w.label} · ${w.semester}`
}

/** The short tag for a month-grid cell: "W8", "W0", "Recess", "Exam". */
export function weekTag(w: AcademicWeek): string {
  if (w.teachingWeek !== null) return `W${w.teachingWeek}`
  if (w.type === 'recess') return 'Recess'
  if (w.type === 'revision') return 'Revision'
  if (w.type === 'exam') return 'Exam'
  return 'Orient.'
}
