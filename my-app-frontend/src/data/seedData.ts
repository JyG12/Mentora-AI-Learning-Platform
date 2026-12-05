// Defaults for profile fields registration did not collect. Everything else
// (modules, tasks, deadlines, notifications) starts empty and comes from the
// backend or from what the student adds.
import type { User } from '../types'

export const seedUser: User = {
  name: 'Student',
  email: '',
  year: '',
  course: '',
  streak: 0,
}
