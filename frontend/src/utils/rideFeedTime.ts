import type { RideMetricPoint } from '../store/useAppStore'
import { parseLocalDate } from './workout'

/** Where an activity sits in the coach feed (ai-trainer-ops#351): when it ended,
 *  so the coach's word about it comes after it. Without a start time, midday of
 *  its day in the athlete's own time zone. */
export function rideFeedTimestamp(ride: RideMetricPoint): string {
  const start = parseStart(ride.activityStartDatetime)
  if (start != null) return new Date(start + (ride.durationSeconds ?? 0) * 1000).toISOString()
  const day = parseLocalDate(ride.activityDate)
  day.setHours(12, 0, 0, 0)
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
