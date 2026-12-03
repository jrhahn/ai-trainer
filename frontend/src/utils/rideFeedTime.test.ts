import { describe, expect, it } from 'vitest'
import { rideFeedTimestamp } from './rideFeedTime'
import type { RideMetricPoint } from '../store/useAppStore'

const ride = (overrides: Partial<RideMetricPoint>): RideMetricPoint =>
  ({ stravaActivityId: 1, activityDate: '2026-06-15', ...overrides }) as RideMetricPoint

describe('rideFeedTimestamp (ai-trainer-ops#351)', () => {
  it('places a ride at its end', () => {
    expect(rideFeedTimestamp(ride({ activityStartDatetime: '2026-06-15T08:00:00Z', durationSeconds: 3600 }))).toBe(
      '2026-06-15T09:00:00.000Z',
    )
  })

  it('reads a start time without an offset as local time', () => {
    const expected = new Date(2026, 5, 15, 8, 30).toISOString()
    expect(rideFeedTimestamp(ride({ activityStartDatetime: '2026-06-15T08:30:00garbage' }))).toBe(expected)
  })

  it('without a start time, takes when it was matched, else the end of its day, local time', () => {
    expect(rideFeedTimestamp(ride({ activityStartDatetime: null, matchedAt: '2026-06-15T17:30:00Z' }))).toBe(
      '2026-06-15T17:30:00.000Z',
    )
    const endOfDay = new Date(2026, 5, 15, 23, 59, 59).toISOString()
    expect(rideFeedTimestamp(ride({ activityStartDatetime: null }))).toBe(endOfDay)
    expect(rideFeedTimestamp(ride({ activityStartDatetime: 'not a date' }))).toBe(endOfDay)
  })
})
