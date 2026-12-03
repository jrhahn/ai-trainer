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

  it('falls back to midday of its day, local time', () => {
    expect(rideFeedTimestamp(ride({ activityStartDatetime: null }))).toBe(new Date(2026, 5, 15, 12).toISOString())
    expect(rideFeedTimestamp(ride({ activityStartDatetime: 'not a date' }))).toBe(new Date(2026, 5, 15, 12).toISOString())
  })
})
