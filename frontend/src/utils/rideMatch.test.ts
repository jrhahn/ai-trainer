import { describe, expect, it } from 'vitest'
import type { RideMetricPoint, TrainingDay } from '../types/domain'
import { computeMatchScore, deviationScore } from './rideMatch'

// The same table as `deviation_score` in backend/domain/plan_compliance.py
// (ai-trainer-ops#390): the fallback scorer must land on the backend's numbers.
const CURVE: Array<[number, number, number]> = [
  [0, 100, 100],
  [0.02, 100, 100],
  [0.05, 100, 100],
  [0.055, 100, 100],
  [0.07, 99, 99],
  [0.1, 93, 95],
  [0.15, 78, 85],
  [0.2, 63, 75],
  [0.3, 33, 55],
  [0.5, 0, 15],
]

describe('deviationScore', () => {
  it.each(CURVE)('at %f scores %i for power and %i for duration', (deviation, power, duration) => {
    expect(deviationScore(deviation, 300)).toBe(power)
    expect(deviationScore(deviation, 200)).toBe(duration)
  })

  it('never steps by more than a point', () => {
    const scores = Array.from({ length: 801 }, (_, i) => deviationScore(i / 1000, 300))
    for (let i = 1; i < scores.length; i++) {
      expect(scores[i - 1] - scores[i]).toBeGreaterThanOrEqual(0)
      expect(scores[i - 1] - scores[i]).toBeLessThanOrEqual(1)
    }
  })
})

describe('computeMatchScore on the gentle curve', () => {
  const plan: Partial<TrainingDay> = {
    workoutType: 'endurance',
    durationMinutes: 90,
    durationMinMinutes: 80,
    durationMaxMinutes: 100,
    targetPower: { low: 135, high: 180 },
  }

  it('gives a ride slightly over its power cap full marks', () => {
    const ride = { stravaActivityId: 1, sportType: 'Ride', durationSeconds: 90 * 60, normalizedPowerW: 184 } as RideMetricPoint
    expect(computeMatchScore(ride, plan)).toBe(100)
  })

  it('still scores a clearly harder ride clearly lower', () => {
    const ride = { stravaActivityId: 2, sportType: 'Ride', durationSeconds: 90 * 60, normalizedPowerW: 234 } as RideMetricPoint
    // Power 30 % over: 33, averaged with a duration inside the window.
    expect(computeMatchScore(ride, plan)).toBe(67)
  })
})
