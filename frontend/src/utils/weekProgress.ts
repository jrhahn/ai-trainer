import { addDays, startOfWeek } from 'date-fns'
import type { RideMetricPoint, TrainingDay } from '../types/domain'
import { sessionKey, sessionsForDate } from './planSessions'
import { loggedSessionKeys } from './sessionCompletion'
import { planDurationRange } from './planDuration'
import { dedupeRideMetricsByActivity } from './rideDedupe'
import { formatLocalDate, parseLocalDate } from './workout'

/**
 * The calendar week so far, for the dashboard's progress line (ai-trainer-ops#391 U1).
 *
 * Plain numbers, no grade: the time ridden against the time planned, and the
 * planned sessions done against those planned. The week is the athlete's own
 * Monday to Sunday, as the month calendar draws it.
 *
 * - A rest day is neither planned nor done.
 * - A session counts as done by the rule the rest of the dashboard uses
 *   (`loggedSessionKeys`): ticked, matched to its slot, or the one session of a
 *   date with a ride on it.
 * - Every activity of the week adds its time, matched or not: an extra ride is
 *   time on the bike, but not one of the planned sessions.
 */
export interface WeekProgress {
  /** Minutes recorded this week, every activity. */
  doneMinutes: number
  /** The planned window in minutes, summed over the week's sessions that have one. */
  plannedMinutes: [number, number]
  /** Planned sessions this week, rest days left out. */
  plannedSessions: number
  /** Planned sessions done. */
  doneSessions: number
}

/** Monday to Sunday of the week holding `today`, as local dates. */
export function weekDates(today: string): string[] {
  const monday = startOfWeek(parseLocalDate(today), { weekStartsOn: 1 })
  return Array.from({ length: 7 }, (_, index) => formatLocalDate(addDays(monday, index)))
}

export function weekProgress(plan: TrainingDay[], rides: RideMetricPoint[], today: string): WeekProgress {
  const dates = weekDates(today)
  const inWeek = new Set(dates)
  const weekRides = dedupeRideMetricsByActivity(rides.filter((ride) => inWeek.has(ride.activityDate)))

  let plannedSessions = 0
  let doneSessions = 0
  let plannedLo = 0
  let plannedHi = 0
  for (const date of dates) {
    const sessions = sessionsForDate(plan, date).filter((session) => session.workoutType !== 'rest')
    if (sessions.length === 0) continue
    const done = loggedSessionKeys(sessions, weekRides, date)
    for (const session of sessions) {
      plannedSessions += 1
      if (done.has(sessionKey(session))) doneSessions += 1
      const range = planDurationRange(session)
      if (range) {
        plannedLo += range[0]
        plannedHi += range[1]
      }
    }
  }

  const doneMinutes = weekRides.reduce((sum, ride) => {
    const seconds = ride.durationSeconds
    return typeof seconds === 'number' && Number.isFinite(seconds) && seconds > 0 ? sum + seconds / 60 : sum
  }, 0)

  return { doneMinutes, plannedMinutes: [plannedLo, plannedHi], plannedSessions, doneSessions }
}
