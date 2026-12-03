import type { RideMetricPoint } from '../store/useAppStore'
import { parseLocalDate } from './workout'

/** Where an activity sits in the coach feed (ai-trainer-ops#351): when it ended,
 *  so the coach's word about it comes after it. Without a start time (an entered
 *  activity), when the app matched it to the plan, else the end of its day in
 *  the athlete's own time zone: today's entry then stays with today's newest
 *  words instead of slipping above them (ai-trainer-ops#353). */
export function rideFeedTimestamp(ride: RideMetricPoint): string {
  const start = parseStart(ride.activityStartDatetime)
  if (start != null) return new Date(start + (ride.durationSeconds ?? 0) * 1000).toISOString()
  const matched = parseStart(ride.matchedAt)
  if (matched != null) return new Date(matched).toISOString()
  const day = parseLocalDate(ride.activityDate)
  day.setHours(23, 59, 59, 0)
  return day.toISOString()
}

// Strava gives an offset, a device file sometimes a local time with none.
function parseStart(value: string | null | undefined): number | null {
  if (!value) return null
  const parsed = Date.parse(value)
  if (!Number.isNaN(parsed)) return parsed
  const localShape = Date.parse(value.slice(0, 19))
  return Number.isNaN(localShape) ? null : localShape
}
