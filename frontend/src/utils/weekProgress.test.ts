import { describe, expect, it } from 'vitest'
import type { RideMetricPoint, TrainingDay } from '../types/domain'
import { weekDates, weekProgress } from './weekProgress'

// Wednesday 16 December 2026: the week runs Monday 14th to Sunday 20th.
const TODAY = '2026-12-16'

function session(date: string, minutes: number | null, extra: Partial<TrainingDay> = {}): TrainingDay {
  return {
    date,
    workoutType: 'endurance',
    title: 'Ride',
    description: '',
    ...(minutes != null ? { durationMinutes: minutes } : {}),
    ...extra,
  } as TrainingDay
}

let nextId = 1
function ride(date: string, minutes: number, extra: Partial<RideMetricPoint> = {}): RideMetricPoint {
  const id = nextId++
  return {
    stravaActivityId: id,
    activityName: `Activity ${id}`,
    activityDate: date,
    activityStartDatetime: `${date}T${String(6 + (id % 12)).padStart(2, '0')}:00:00Z`,
    sportType: 'Ride',
    durationSeconds: minutes * 60,
    ...extra,
  }
}

describe('weekDates', () => {
  it('is Monday to Sunday of the week holding the day', () => {
    expect(weekDates(TODAY)).toEqual([
      '2026-12-14', '2026-12-15', '2026-12-16', '2026-12-17', '2026-12-18', '2026-12-19', '2026-12-20',
    ])
    // A Sunday belongs to the week before it, a Monday starts its own.
    expect(weekDates('2026-12-20')[0]).toBe('2026-12-14')
    expect(weekDates('2026-12-21')[0]).toBe('2026-12-21')
  })
})

describe('weekProgress (ai-trainer-ops#391 U1)', () => {
  it('sums the planned sessions and counts the matched ones as done', () => {
    const plan = [
      session('2026-12-14', 60),
      session('2026-12-15', 90),
      session('2026-12-17', 60),
      session('2026-12-19', 90),
    ]
    const rides = [ride('2026-12-14', 70), ride('2026-12-15', 120)]
    expect(weekProgress(plan, rides, TODAY)).toEqual({
      doneMinutes: 190,
      plannedMinutes: [300, 300],
      plannedSessions: 4,
      doneSessions: 2,
    })
  })

  it('leaves rest days out of the planned and the done', () => {
    const plan = [session('2026-12-14', 60), session('2026-12-15', 60, { workoutType: 'rest', completed: true })]
    const result = weekProgress(plan, [], TODAY)
    expect(result.plannedSessions).toBe(1)
    expect(result.doneSessions).toBe(0)
    expect(result.plannedMinutes).toEqual([60, 60])
  })

  it('adds an extra ride to the time but not to the sessions', () => {
    const plan = [session('2026-12-14', 60), session('2026-12-15', 60)]
    // An activity entered with "Add activity" is not the planned session (#47),
    // and a ride on a day with nothing planned matches nothing.
    const rides = [
      ride('2026-12-15', 45, { activitySource: 'logged', externalActivityId: '2026-12-15#100' }),
      ride('2026-12-16', 30),
    ]
    const result = weekProgress(plan, rides, TODAY)
    expect(result.doneMinutes).toBe(75)
    expect(result.doneSessions).toBe(0)
  })

  it('counts a two-a-day session only when its own slot was matched', () => {
    const plan = [session('2026-12-14', 60, { slot: 0 }), session('2026-12-14', 45, { slot: 1 })]
    const rides = [
      ride('2026-12-14', 50, { matchedPlanDate: '2026-12-14', matchedPlanSnapshot: { date: '2026-12-14', slot: 1 } }),
    ]
    const result = weekProgress(plan, rides, TODAY)
    expect(result.plannedSessions).toBe(2)
    expect(result.doneSessions).toBe(1)
  })

  it('counts a session ticked as completed', () => {
    const result = weekProgress([session('2026-12-17', 60, { completed: true })], [], TODAY)
    expect(result.doneSessions).toBe(1)
  })

  it('keeps only the days of this week', () => {
    const plan = [session('2026-12-13', 60), session('2026-12-21', 60), session('2026-12-20', 30)]
    const rides = [ride('2026-12-13', 60), ride('2026-12-21', 60), ride('2026-12-20', 40)]
    expect(weekProgress(plan, rides, TODAY)).toEqual({
      doneMinutes: 40,
      plannedMinutes: [30, 30],
      plannedSessions: 1,
      doneSessions: 1,
    })
  })

  it('sums a planned window end by end, and a session without a duration only as a session', () => {
    const plan = [
      session('2026-12-14', null, { durationMinMinutes: 150, durationMaxMinutes: 180 }),
      session('2026-12-15', 60),
      session('2026-12-16', null),
    ]
    const result = weekProgress(plan, [], TODAY)
    expect(result.plannedMinutes).toEqual([210, 240])
    expect(result.plannedSessions).toBe(3)
  })

  it('counts one activity once when two sources delivered it', () => {
    const start = '2026-12-14T07:00:00Z'
    const rides = [
      ride('2026-12-14', 60, { activityName: 'Morning Ride', activityStartDatetime: start, externalActivityId: 'i1' }),
      ride('2026-12-14', 60, { activityName: 'Morning Ride', activityStartDatetime: start }),
    ]
    expect(weekProgress([], rides, TODAY).doneMinutes).toBe(60)
  })

  it('is all zeros with no plan and no ride, and ignores a ride without a duration', () => {
    expect(weekProgress([], [ride('2026-12-14', 0)], TODAY)).toEqual({
      doneMinutes: 0,
      plannedMinutes: [0, 0],
      plannedSessions: 0,
      doneSessions: 0,
    })
  })
})
