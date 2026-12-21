import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, render, screen } from '@testing-library/react'
import WeekProgressLine from './WeekProgressLine'
import { useAppStore } from '../store/useAppStore'
import type { RideMetricPoint, TrainingDay } from '../store/useAppStore'

// Wednesday 16 December 2026, midday: the week is Monday 14th to Sunday 20th.
const NOW = new Date(2026, 11, 16, 12)

function session(date: string, minutes: number, extra: Partial<TrainingDay> = {}): TrainingDay {
  return { date, workoutType: 'endurance', title: 'Ride', description: '', durationMinutes: minutes, ...extra }
}

function ride(id: number, date: string, minutes: number): RideMetricPoint {
  return {
    stravaActivityId: id,
    activityName: `Ride ${id}`,
    activityDate: date,
    activityStartDatetime: `${date}T07:00:00Z`,
    sportType: 'Ride',
    durationSeconds: minutes * 60,
  }
}

const PLAN = [
  session('2026-12-14', 60),
  session('2026-12-15', 90),
  session('2026-12-17', 60),
  session('2026-12-19', 90),
  session('2026-12-20', 0, { workoutType: 'rest', title: 'Rest' }),
]

function renderLine(plan: TrainingDay[], rides: RideMetricPoint[], language: 'de' | 'en' = 'de') {
  useAppStore.setState({ rideMetricsHistory: rides, uiLanguage: language })
  return render(<WeekProgressLine plan={plan} />)
}

describe('WeekProgressLine (ai-trainer-ops#391 U1)', () => {
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(NOW)
  })
  afterEach(() => {
    vi.useRealTimers()
    useAppStore.setState({ rideMetricsHistory: [], uiLanguage: 'auto' })
  })

  it('reads the week so far in German, as text with a bar named by it', () => {
    renderLine(PLAN, [ride(1, '2026-12-14', 70), ride(2, '2026-12-15', 120)])
    const line = screen.getByText(/Diese Woche/).closest('p')!
    expect(line).toHaveTextContent('Diese Woche 3 h 10 min von 5 h · 2 von 4 Einheiten')
    const bar = screen.getByRole('progressbar', { name: 'Diese Woche 3 h 10 min von 5 h · 2 von 4 Einheiten' })
    expect(bar).toHaveAttribute('aria-valuenow', '63')
    expect(bar).toHaveAttribute('aria-valuemax', '100')
  })

  it('reads the same in English', () => {
    renderLine(PLAN, [ride(1, '2026-12-14', 70), ride(2, '2026-12-15', 120)], 'en')
    expect(screen.getByTestId('week-progress')).toHaveTextContent('This week 3 h 10 min of 5 h · 2 of 4 sessions')
  })

  it('starts at zero before the first ride of the week', () => {
    renderLine(PLAN, [])
    expect(screen.getByTestId('week-progress')).toHaveTextContent('Diese Woche 0 min von 5 h · 0 von 4 Einheiten')
    expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '0')
  })

  it('shows the numbers past the plan with a full bar and nothing more', () => {
    renderLine(PLAN.slice(0, 1), [ride(1, '2026-12-14', 75), ride(2, '2026-12-16', 60)])
    expect(screen.getByTestId('week-progress')).toHaveTextContent('Diese Woche 2 h 15 min von 1 h · 1 von 1 Einheit')
    expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '100')
  })

  it('names a planned window in German decimals and fills the bar to its lower end', () => {
    renderLine([session('2026-12-14', 0, { durationMinMinutes: 150, durationMaxMinutes: 180 })], [ride(1, '2026-12-14', 75)])
    expect(screen.getByTestId('week-progress')).toHaveTextContent('Diese Woche 1 h 15 min von 2,5–3 h · 1 von 1 Einheit')
    expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '50')
  })

  it('without a planned session shows only the time done, and no bar', () => {
    renderLine([session('2026-12-16', 0, { workoutType: 'rest', title: 'Rest' })], [ride(1, '2026-12-16', 45)])
    expect(screen.getByTestId('week-progress')).toHaveTextContent(/^Diese Woche 45 min$/)
    expect(screen.queryByRole('progressbar')).not.toBeInTheDocument()
  })

  it('with sessions but no planned durations counts the sessions, and no bar', () => {
    renderLine([session('2026-12-16', 0)], [ride(1, '2026-12-16', 45)])
    expect(screen.getByTestId('week-progress')).toHaveTextContent(/^Diese Woche 45 min · 1 von 1 Einheit$/)
    expect(screen.queryByRole('progressbar')).not.toBeInTheDocument()
  })

  it('is not there with no plan and no ride this week', () => {
    renderLine([], [ride(1, '2026-12-13', 60)])
    expect(screen.queryByTestId('week-progress')).not.toBeInTheDocument()
  })

  it('moves when a ride comes in', () => {
    renderLine(PLAN, [])
    expect(screen.getByTestId('week-progress')).toHaveTextContent('0 min von 5 h · 0 von 4 Einheiten')
    act(() => useAppStore.setState({ rideMetricsHistory: [ride(1, '2026-12-14', 60)] }))
    expect(screen.getByTestId('week-progress')).toHaveTextContent('1 h von 5 h · 1 von 4 Einheiten')
  })
})
