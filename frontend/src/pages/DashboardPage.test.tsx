import type { ReactNode } from 'react'
import { afterAll, afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import DashboardPage from './DashboardPage'
import {
  buildMatchCoachPrompt,
  computeMatchScore,
  matchScoreLabel,
} from '../utils/rideMatch'
import { useAppStore } from '../store/useAppStore'
import type { RideMetricPoint, RiderAssessment, TrainingDay, UserProfile } from '../store/useAppStore'
import { formatLocalDate } from '../utils/workout'
import { useStravaSync } from '../hooks/useStravaSync'
import { accountKey } from '../lib/storage'
import { getPlan, setPlan } from '../queries/plan'
import { setProfile } from '../queries/profile'

// ---------------------------------------------------------------------------
// Hoisted mocks
// ---------------------------------------------------------------------------

const {
  mockProcessPendingFeedbacks,
  mockRefreshLoginSummary,
  mockRefreshTrainingStatus,
  mockSetRideLegs,
  mockUseImportProgress,
  mockDeleteManualActivity,
  mockFetchWorkoutLogs,
  mockFetchRides,
  mockFetchMetrics,
  mockSaveWorkoutLog,
  mockRateCompletedWorkout,
  mockFetchPredictions,
} = vi.hoisted(() => ({
  mockFetchPredictions: vi.fn(),
  mockSaveWorkoutLog: vi.fn(),
  mockRateCompletedWorkout: vi.fn(),
  mockDeleteManualActivity: vi.fn(),
  mockFetchWorkoutLogs: vi.fn(),
  mockFetchRides: vi.fn(),
  mockFetchMetrics: vi.fn(),
  mockProcessPendingFeedbacks: vi.fn(),
  mockRefreshLoginSummary: vi.fn(),
  mockRefreshTrainingStatus: vi.fn(),
  mockSetRideLegs: vi.fn(),
  mockUseImportProgress: vi.fn(),
}))

vi.mock('../services/ai', () => ({
  processPendingFeedbacks: mockProcessPendingFeedbacks,
  refreshLoginSummary: mockRefreshLoginSummary,
  refreshTrainingStatus: mockRefreshTrainingStatus,
  rateCompletedWorkout: mockRateCompletedWorkout,
  fetchSeasonPlan: vi.fn().mockResolvedValue([]),
  writeWeekGoals: vi.fn(),
  // The rebuild offer (ai-trainer-ops#158): nothing moved.
  fetchPlanInputsChanged: vi.fn().mockResolvedValue({ changed: false, reasons: [] }),
  generateTrainingPlan: vi.fn(),
}))

vi.mock('../services/user', () => ({
  setRideLegs: mockSetRideLegs,
  deleteManualActivity: mockDeleteManualActivity,
  fetchWorkoutLogs: mockFetchWorkoutLogs,
  updateManualActivity: vi.fn(),
  fetchRideMetricsHistory: mockFetchRides,
  fetchMetricsHistory: mockFetchMetrics,
  addManualActivity: vi.fn(),
  saveWorkoutLog: mockSaveWorkoutLog,
  fetchTrainingPlan: vi.fn().mockResolvedValue([]),
  fetchAthletePredictions: mockFetchPredictions,
  saveTrainingPlan: vi.fn(),
}))

vi.mock('../hooks/useStravaSync', () => ({ useStravaSync: vi.fn(() => ({ analysisStatus: 'idle', analysisError: '' })) }))

vi.mock('../hooks/useImportProgress', () => ({
  useImportProgress: mockUseImportProgress,
}))

const idleImportProgress = {
  status: 'idle' as const,
  total: 0,
  processed: 0,
  imported: 0,
  skipped: 0,
  failedActivities: [],
  error: '',
}

const stravaConnection = { athleteId: 123, athleteName: 'Test Athlete' }

vi.mock('../components/ProgressionChart', () => ({
  default: () => <div data-testid="progression-chart" />,
}))

vi.mock('../components/PlanChangesPanel', () => ({
  default: () => <div data-testid="plan-changes-panel" />,
}))

vi.mock('../components/TrainingCalendar', () => ({
  default: () => <div data-testid="training-calendar" />,
}))

vi.mock('../components/AIChat', () => ({
  // The activities render as the feed would: by time, oldest first, the ones
  // awaiting an answer after them (ai-trainer-ops#351).
  default: ({
    className,
    onAddActivity,
    onAddRace,
    activities = [],
    activitiesAwaitingAnswer = [],
  }: {
    className?: string
    onAddActivity?: () => void
    onAddRace?: () => void
    activities?: { id: string; timestamp: string; node: ReactNode }[]
    activitiesAwaitingAnswer?: { id: string; node: ReactNode }[]
  }) => (
    <div data-testid="ai-chat" data-class={className}>
      {onAddActivity && (
        <button type="button" onClick={onAddActivity}>
          mock add activity
        </button>
      )}
      {onAddRace && (
        <button type="button" onClick={onAddRace}>
          mock add race
        </button>
      )}
      {[...activities]
        .sort((a, b) => a.timestamp.localeCompare(b.timestamp))
        .map((a) => (
          <div key={a.id} data-testid="feed-slot" data-timestamp={a.timestamp}>
            {a.node}
          </div>
        ))}
      {activitiesAwaitingAnswer.map((a) => (
        <div key={a.id} data-testid="awaiting-slot">
          {a.node}
        </div>
      ))}
    </div>
  ),
}))

vi.mock('../components/PredictionScoreboard', () => ({
  default: () => <div data-testid="prediction-scoreboard-stub" />,
}))

vi.mock('../components/AthletePerformanceModelCard', () => ({
  default: () => <div data-testid="performance-model-card" />,
}))

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

// Per account since ai-trainer-ops#269; the store's athlete is test@example.com.
const PREV_LOGIN_KEY = accountKey('ai_trainer_previous_login', 'test@example.com')

// The clock is pinned to a Wednesday, and the tests below derive every date
// from it (#656).
//
// `WeekStrip` used to render Monday–Sunday of the *current* calendar week, so
// on a Sunday "tomorrow" was next Monday and not in the strip at all: the four
// tests that click tomorrow's chip could not find it, and this file went red
// every Sunday regardless of what the branch changed. The strip is a rolling
// window since #672, starting today since ai-trainer-ops#338, so `today` through
// `threeDaysFromNow` are in it on every weekday — the pinned clock now only
// keeps the dates themselves stable.
//
// Only `Date` is faked. Faking timers wholesale would break `userEvent` and
// `waitFor`, which the suite leans on heavily.
//
// The suite's setup starts every test on today's midday (ai-trainer-ops#291),
// so this file's clock is set again before each of its tests, after that.
const PINNED_NOW = new Date('2026-06-24T09:00:00')
vi.useFakeTimers({ toFake: ['Date'] })
vi.setSystemTime(PINNED_NOW)
beforeEach(() => vi.setSystemTime(PINNED_NOW))
afterAll(() => vi.useRealTimers())

const today = formatLocalDate(new Date())
const yesterday = formatLocalDate(new Date(Date.now() - 1 * 24 * 60 * 60 * 1000))
const twoDaysAgo = formatLocalDate(new Date(Date.now() - 2 * 24 * 60 * 60 * 1000))
const tomorrow = formatLocalDate(new Date(Date.now() + 1 * 24 * 60 * 60 * 1000))
const dayAfterTomorrow = formatLocalDate(new Date(Date.now() + 2 * 24 * 60 * 60 * 1000))
const threeDaysFromNow = formatLocalDate(new Date(Date.now() + 3 * 24 * 60 * 60 * 1000))
const fourDaysAgo = formatLocalDate(new Date(Date.now() - 4 * 24 * 60 * 60 * 1000))
const sixDaysAgo = formatLocalDate(new Date(Date.now() - 6 * 24 * 60 * 60 * 1000))

/** The week strip's accessible name for a day, e.g. "Tuesday — Rest" (#634).
 *  Derived rather than hard-coded, since which weekday `tomorrow` lands on
 *  depends on when the suite runs. */
const weekdayOf = (date: string, label: string) =>
  // A chip's label goes on with the title and duration (ai-trainer-ops#90).
  new RegExp(`^${new Date(`${date}T00:00:00`).toLocaleDateString(undefined, { weekday: 'long' })} — ${label}\\b`)

let rideIdCounter = 1
function makeRide(overrides: Partial<RideMetricPoint> & { activityDate: string }): RideMetricPoint {
  return {
    stravaActivityId: rideIdCounter++,
    sportType: 'Ride',
    activityName: 'Test Ride',
    durationSeconds: 3600,
    ...overrides,
  }
}

const baseProfile = {
  name: 'Test Athlete',
  email: 'test@example.com',
  bikeType: 'road' as const,
  trainingGoal: 'general_fitness' as const,
  weeklyHours: 8,
  followsTrainingPlan: false,
  fitnessLevel: 'intermediate' as const,
}

// The plan and the profile are react-query's now (ai-trainer-ops#273); the helper still takes them.
function setupStore({
  trainingPlan = [],
  userProfile = baseProfile,
  ...overrides
}: Partial<ReturnType<typeof useAppStore.getState>> & {
  trainingPlan?: TrainingDay[]
  userProfile?: UserProfile | null
} = {}) {
  setPlan(trainingPlan)
  setProfile(userProfile)
  useAppStore.setState({
    authToken: 'test-token',
    rideMetricsHistory: [],
    riderAssessment: null,
    stravaConnection: null,
    isExpertMode: false,
    ...overrides,
  })
}

function assessmentWithStatus(
  overrides: Partial<RiderAssessment> = {}
): RiderAssessment {
  return {
    riderType: 'allrounder',
    notes: '',
    trainingStatusLabel: 'On track',
    trainingStatusTone: 'positive',
    trainingStatusRationale: 'Every planned session is done.',
    ...overrides,
  }
}

/** Opens the Today bar: the week and the day's details (ai-trainer-ops#353). */
async function openTodayBar() {
  const bar = await screen.findByTestId('today-bar')
  const toggle = within(bar).getAllByRole('button')[0]
  if (toggle.getAttribute('aria-expanded') !== 'true') await userEvent.click(toggle)
}

/** Opens "Calendar & season", where everything that is not the day went. */
async function openOverview() {
  await openTodayBar()
  await userEvent.click(screen.getByRole('button', { name: 'Calendar & season' }))
  return screen.getByRole('dialog', { name: 'Calendar & season' })
}

function renderDashboard(
  // The dashboard logs sessions through a mutation now (#52), as it would in
  // the app, where main.tsx provides the client. Shared between two renders,
  // it is the app's cache across two visits.
  queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } }),
) {
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter>
        <DashboardPage />
      </MemoryRouter>
    </QueryClientProvider>
  )
}

// ---------------------------------------------------------------------------
// Test lifecycle
// ---------------------------------------------------------------------------

beforeEach(() => {
  useAppStore.getState().resetAll()
  localStorage.clear()
  vi.clearAllMocks()
  mockProcessPendingFeedbacks.mockResolvedValue('')
  mockRefreshLoginSummary.mockResolvedValue(null)
  mockRefreshTrainingStatus.mockResolvedValue(null)
  mockSetRideLegs.mockResolvedValue({ stravaActivityId: 0, ride: null })
  mockUseImportProgress.mockReturnValue(idleImportProgress)
})

// ---------------------------------------------------------------------------
// Recent activities section
// ---------------------------------------------------------------------------

describe('DashboardPage — recent rides', () => {
  it('greets by first name', () => {
    setupStore({ userProfile: { ...baseProfile, name: 'Anna Test' } })
    renderDashboard()
    // End-anchored. The trailing space these patterns used to need was the
    // waving emoji's, removed in ai-trainer-ops#51.7 — an accident of the
    // markup that the assertion had quietly come to depend on.
    expect(screen.getByRole('heading', { level: 1 }).textContent).toMatch(
      /^Good (morning|afternoon|evening), Anna!$/
    )
  })

  // The clock above is pinned to 09:00, so this file only ever greeted the
  // morning. The afternoon and the evening counted as covered only when another
  // file rendered the page at that hour, and the coverage moved with the time
  // of day CI ran.
  it.each([
    ['11:59', 'Good morning'],
    ['12:00', 'Good afternoon'],
    ['16:59', 'Good afternoon'],
    ['17:00', 'Good evening'],
  ])('greets at %s with "%s"', (time, greeting) => {
    vi.setSystemTime(new Date(`2026-06-24T${time}:00`))
    try {
      setupStore({ userProfile: { ...baseProfile, name: 'Anna Test' } })
      renderDashboard()
      expect(screen.getByRole('heading', { level: 1 }).textContent).toBe(`${greeting}, Anna!`)
    } finally {
      vi.setSystemTime(PINNED_NOW)
    }
  })

  it('greets without a comma before the profile has loaded', () => {
    setupStore({ userProfile: null })
    renderDashboard()
    expect(screen.getByRole('heading', { level: 1 }).textContent).toMatch(
      /^Good (morning|afternoon|evening)!$/
    )
  })

  it.each(['', '   '])('greets without a dangling comma when the name is %j (ai-trainer-ops#40)', (name) => {
    setupStore({ userProfile: { ...baseProfile, name } })
    renderDashboard()
    const heading = screen.getByRole('heading', { level: 1 }).textContent ?? ''
    expect(heading).toMatch(/^Good (morning|afternoon|evening)!$/)
    expect(heading).not.toContain(',')
  })

  it('renders a ride from yesterday inside the 3-day window', async () => {
    setupStore({
      rideMetricsHistory: [makeRide({ activityDate: yesterday, activityName: 'Morning Ride' })],
    })
    renderDashboard()
    expect(await screen.findByText('Morning Ride')).toBeInTheDocument()
  })

  it('renders a ride from today', async () => {
    setupStore({
      rideMetricsHistory: [makeRide({ activityDate: today, activityName: "Today's Ride" })],
    })
    renderDashboard()
    expect(await screen.findByText("Today's Ride")).toBeInTheDocument()
  })

  it('does not render a ride older than 3 days by default', async () => {
    setupStore({
      rideMetricsHistory: [makeRide({ activityDate: fourDaysAgo, activityName: 'Old Ride' })],
    })
    renderDashboard()
    // wait for effects to settle, then assert absence
    await waitFor(() => {
      expect(screen.queryByText('Old Ride')).not.toBeInTheDocument()
    })
  })

  it('formats the duration of a ride', async () => {
    setupStore({
      rideMetricsHistory: [
        makeRide({ activityDate: yesterday, activityName: 'Long Ride', durationSeconds: 5400 }),
      ],
    })
    renderDashboard()
    expect(await screen.findByText('1 h 30 min')).toBeInTheDocument()
  })

  it('shows weather temperature for a ride', async () => {
    setupStore({
      rideMetricsHistory: [
        makeRide({
          activityDate: yesterday,
          activityName: 'Chilly Ride',
          weatherTemperatureC: 4.3,
          weatherCondition: 'cloudy',
        }),
      ],
    })
    renderDashboard()
    expect(await screen.findByText('4°C')).toBeInTheDocument()
  })

  it('names the weather in the title, translated, and falls back to "Weather" without a condition', async () => {
    setupStore({
      rideMetricsHistory: [
        makeRide({ activityDate: yesterday, activityName: 'Grey Ride', weatherTemperatureC: 9, weatherCondition: 'partly_cloudy' }),
        makeRide({ activityDate: yesterday, activityName: 'Unknown Sky', stravaActivityId: 4242, weatherTemperatureC: 12 }),
      ],
    })
    renderDashboard()

    expect((await screen.findByText('9°C')).closest('[title]')).toHaveAttribute('title', 'partly cloudy')
    expect(screen.getByText('12°C').closest('[title]')).toHaveAttribute('title', 'Weather')
  })

  it('renders the sport type label', async () => {
    setupStore({
      rideMetricsHistory: [makeRide({ activityDate: yesterday, sportType: 'VirtualRide' })],
    })
    renderDashboard()
    expect(await screen.findByText('virtualride')).toBeInTheDocument()
  })

  it('deduplicates duplicate imported activity rows before rendering', async () => {
    setupStore({
      rideMetricsHistory: [
        makeRide({
          activityDate: today,
          activityName: 'weighttrainingKrafttraining',
          stravaActivityId: 7629419622326427000,
          externalActivityId: 'i157147093',
        }),
        makeRide({
          activityDate: today,
          activityName: 'weighttrainingKrafttraining',
          stravaActivityId: Number('7629419622326427463'),
          externalActivityId: 'i157147093',
        }),
      ],
    })
    renderDashboard()

    expect(await screen.findByText('weighttrainingKrafttraining')).toBeInTheDocument()
    expect(screen.getAllByText('weighttrainingKrafttraining')).toHaveLength(1)
  })

  it('deduplicates identical visible activity rows even when imported ids differ', async () => {
    setupStore({
      rideMetricsHistory: [
        makeRide({
          activityDate: today,
          activityName: 'weighttrainingKrafttraining',
          sportType: 'WeightTraining',
          durationSeconds: 2220,
          stravaActivityId: 7629419622326427000,
          externalActivityId: 'intervals-activity-a',
        }),
        makeRide({
          activityDate: today,
          activityName: 'weighttrainingKrafttraining',
          sportType: 'WeightTraining',
          durationSeconds: 2220,
          stravaActivityId: Number('7629419622326427463'),
          externalActivityId: 'intervals-activity-b',
        }),
      ],
    })
    renderDashboard()

    expect(await screen.findByText('weighttrainingKrafttraining')).toBeInTheDocument()
    expect(screen.getAllByText('weighttrainingKrafttraining')).toHaveLength(1)
    expect(screen.getByText('37 min')).toBeInTheDocument()
  })

  it('deduplicates same-day ride rows when source sport labels and start metadata differ', async () => {
    setupStore({
      rideMetricsHistory: [
        makeRide({
          activityDate: today,
          activityName: 'Darmstadt Mountain Biking',
          sportType: 'Ride',
          durationSeconds: 3 * 60 * 60,
          activityStartDatetime: `${today}T08:03:21+02:00`,
          stravaActivityId: 9101,
          externalActivityId: 'strava-ride-9101',
        }),
        makeRide({
          activityDate: today,
          activityName: 'Darmstadt Mountain Biking',
          sportType: 'MountainBikeRide',
          durationSeconds: 3 * 60 * 60 + 12,
          activityStartDatetime: `${today}T08:03:00`,
          stravaActivityId: 9102,
          externalActivityId: 'intervals-ride-9102',
        }),
      ],
    })
    renderDashboard()

    expect(await screen.findByText('Darmstadt Mountain Biking')).toBeInTheDocument()
    expect(screen.getAllByText('Darmstadt Mountain Biking')).toHaveLength(1)
    expect(screen.getByText('3 h')).toBeInTheDocument()
  })

  it('deduplicates same-day ride rows when imported durations drift', async () => {
    setupStore({
      rideMetricsHistory: [
        makeRide({
          activityDate: today,
          activityName: 'Darmstadt Mountain Biking',
          sportType: 'MountainBikeRide',
          durationSeconds: 96 * 60,
          activityStartDatetime: `${today}T08:03:21+02:00`,
          stravaActivityId: 9211,
          externalActivityId: 'strava-ride-9211',
        }),
        makeRide({
          activityDate: today,
          activityName: 'Darmstadt Mountain Biking',
          sportType: 'cycling',
          durationSeconds: 99 * 60,
          activityStartDatetime: `${today}T08:05:00`,
          stravaActivityId: 9212,
          externalActivityId: 'intervals-ride-9212',
        }),
        makeRide({
          activityDate: yesterday,
          activityName: 'Darmstadt Road Cycling',
          sportType: 'Ride',
          durationSeconds: 193 * 60,
          activityStartDatetime: `${yesterday}T09:00:00+02:00`,
          stravaActivityId: 9221,
          externalActivityId: 'strava-ride-9221',
        }),
        makeRide({
          activityDate: yesterday,
          activityName: 'Darmstadt Road Cycling',
          sportType: 'cycling',
          durationSeconds: 205 * 60,
          activityStartDatetime: `${yesterday}T09:08:00`,
          stravaActivityId: 9222,
          externalActivityId: 'intervals-ride-9222',
        }),
      ],
    })
    renderDashboard()

    expect(await screen.findByText('Darmstadt Mountain Biking')).toBeInTheDocument()
    expect(screen.getAllByText('Darmstadt Mountain Biking')).toHaveLength(1)
    expect(screen.getAllByText('Darmstadt Road Cycling')).toHaveLength(1)
  })

  it('deduplicates contained same-day ride imports and keeps the longer ride', async () => {
    setupStore({
      rideMetricsHistory: [
        makeRide({
          activityDate: today,
          activityName: 'Darmstadt Mountain Biking',
          sportType: 'MountainBikeRide',
          durationSeconds: 63 * 60,
          activityStartDatetime: `${today}T09:04:00`,
          stravaActivityId: 9231,
          externalActivityId: 'intervals-ride-9231',
        }),
        makeRide({
          activityDate: today,
          activityName: 'Darmstadt Road Cycling',
          sportType: 'cycling',
          durationSeconds: 205 * 60,
          activityStartDatetime: `${today}T09:00:00`,
          stravaActivityId: 9232,
          externalActivityId: 'strava-ride-9232',
        }),
      ],
    })
    renderDashboard()

    expect(await screen.findByText('Darmstadt Road Cycling')).toBeInTheDocument()
    expect(screen.queryByText('Darmstadt Mountain Biking')).not.toBeInTheDocument()
    expect(screen.getByText('3 h 25 min')).toBeInTheDocument()
  })

  it('keeps same-day equal-duration rides separate when start times differ', async () => {
    setupStore({
      rideMetricsHistory: [
        makeRide({
          activityDate: today,
          activityName: 'FIT Cycling',
          sportType: 'cycling',
          durationSeconds: 60 * 60,
          activityStartDatetime: `${today}T08:00:00+00:00`,
          stravaActivityId: 9201,
          externalActivityId: 'fit-ride-9201',
        }),
        makeRide({
          activityDate: today,
          activityName: 'FIT Cycling',
          sportType: 'cycling',
          durationSeconds: 60 * 60,
          activityStartDatetime: `${today}T10:00:00+00:00`,
          stravaActivityId: 9202,
          externalActivityId: 'fit-ride-9202',
        }),
      ],
    })
    renderDashboard()

    expect(await screen.findAllByText('FIT Cycling')).toHaveLength(2)
  })
})

// ---------------------------------------------------------------------------
// "new" badge logic
// ---------------------------------------------------------------------------

describe('DashboardPage — a failed sync', () => {
  afterEach(() => {
    vi.mocked(useStravaSync).mockReturnValue({
      stravaActivities: [],
      analysisStatus: 'idle',
      analysisError: '',
      newActivitiesCount: 0,
    })
  })

  it('says why the rides are not coming (ai-trainer-ops#95)', () => {
    vi.mocked(useStravaSync).mockReturnValue({
      stravaActivities: [],
      analysisStatus: 'error',
      analysisError: 'Strava refused access. Connect Strava again in Settings.',
      newActivitiesCount: 0,
    })
    setupStore()
    renderDashboard()

    expect(screen.getByRole('alert')).toHaveTextContent('Strava refused access. Connect Strava again in Settings.')
  })
})

describe('DashboardPage — "new" badge', () => {
  it("keeps one account's last login from another on the same browser (ai-trainer-ops#269)", async () => {
    // Account A was here two days ago; B signs in on the same browser. Before
    // this the key had no account, so B read A's last login as their own.
    const twoDaysAgo = new Date(Date.now() - 2 * 24 * 60 * 60 * 1000).toISOString()
    localStorage.setItem('ai_trainer_previous_login', twoDaysAgo)
    localStorage.setItem(
      accountKey('ai_trainer_previous_login', 'a@example.com'),
      new Date(Date.now() - 2 * 24 * 60 * 60 * 1000).toISOString(),
    )
    localStorage.setItem(accountKey('ai_trainer_summary_refresh_activity_ids', 'a@example.com'), 'latest-activity-v6:strava:1')
    setupStore({
      rideMetricsHistory: [makeRide({ activityDate: yesterday, activityName: 'B Ride' })],
    })
    renderDashboard()

    expect(await screen.findByText('B Ride')).toBeInTheDocument()
    expect(screen.queryByText('new')).not.toBeInTheDocument()
    // B starts their own record, and A's stays as it was.
    expect(localStorage.getItem(PREV_LOGIN_KEY)).not.toBeNull()
    expect(localStorage.getItem(accountKey('ai_trainer_summary_refresh_activity_ids', 'test@example.com'))).toBeNull()
    expect(localStorage.getItem(accountKey('ai_trainer_summary_refresh_activity_ids', 'a@example.com'))).toBe('latest-activity-v6:strava:1')
  })

  it('shows "new" badge for a ride after the previous login date', async () => {
    localStorage.setItem(PREV_LOGIN_KEY, new Date(Date.now() - 2 * 24 * 60 * 60 * 1000).toISOString())
    setupStore({
      rideMetricsHistory: [makeRide({ activityDate: yesterday, activityName: 'Fresh Ride' })],
    })
    renderDashboard()
    expect(await screen.findByText('new')).toBeInTheDocument()
  })

  it('does not show "new" badge when there is no previous login (first visit)', async () => {
    setupStore({
      rideMetricsHistory: [makeRide({ activityDate: yesterday, activityName: 'First Visit Ride' })],
    })
    renderDashboard()
    expect(await screen.findByText('First Visit Ride')).toBeInTheDocument()
    expect(screen.queryByText('new')).not.toBeInTheDocument()
  })

  it('does not show "new" badge for a ride before the previous login date', async () => {
    // login happened after the ride
    localStorage.setItem(PREV_LOGIN_KEY, new Date().toISOString())
    setupStore({
      rideMetricsHistory: [makeRide({ activityDate: twoDaysAgo, activityName: 'Old Ride' })],
    })
    renderDashboard()
    expect(await screen.findByText('Old Ride')).toBeInTheDocument()
    expect(screen.queryByText('new')).not.toBeInTheDocument()
  })
})

// ---------------------------------------------------------------------------
// 7-day window extension
// ---------------------------------------------------------------------------

describe('DashboardPage — 7-day window extension', () => {
  it('extends window to 7 days when a new activity exists between 3 and 7 days ago', async () => {
    // previous login was 6 days ago → activity 4 days ago is "new"
    localStorage.setItem(PREV_LOGIN_KEY, new Date(Date.now() - 6 * 24 * 60 * 60 * 1000).toISOString())
    setupStore({
      rideMetricsHistory: [
        makeRide({ activityDate: fourDaysAgo, activityName: 'Extended Window Ride' }),
      ],
    })
    renderDashboard()
    expect(await screen.findByText('Extended Window Ride')).toBeInTheDocument()
    expect(screen.getByText('new')).toBeInTheDocument()
  })

  it('does not extend window when the activity beyond 3 days is not new', async () => {
    // previous login was yesterday → activity 4 days ago is NOT new
    localStorage.setItem(PREV_LOGIN_KEY, new Date(Date.now() - 1 * 24 * 60 * 60 * 1000).toISOString())
    setupStore({
      rideMetricsHistory: [
        makeRide({ activityDate: fourDaysAgo, activityName: 'Old Out-of-Window Ride' }),
        makeRide({ activityDate: yesterday, activityName: 'Recent Ride' }),
      ],
    })
    renderDashboard()
    expect(await screen.findByText('Recent Ride')).toBeInTheDocument()
    expect(screen.queryByText('Old Out-of-Window Ride')).not.toBeInTheDocument()
  })

  it('does not extend window when there is no previous login', async () => {
    setupStore({
      rideMetricsHistory: [
        makeRide({ activityDate: fourDaysAgo, activityName: 'Far Ride' }),
        makeRide({ activityDate: yesterday, activityName: 'Close Ride' }),
      ],
    })
    renderDashboard()
    expect(await screen.findByText('Close Ride')).toBeInTheDocument()
    expect(screen.queryByText('Far Ride')).not.toBeInTheDocument()
  })

  it('keeps window at 3 days when activity beyond 3 days is on exactly the previous login date', async () => {
    // previous login was exactly sixDaysAgo — activity also sixDaysAgo:
    // sixDaysAgo >= sevenDaysAgo ✓  |  sixDaysAgo < threeDaysAgo ✓  |  sixDaysAgo >= sixDaysAgo ✓
    // → should extend window
    localStorage.setItem(
      PREV_LOGIN_KEY,
      new Date(Date.now() - 6 * 24 * 60 * 60 * 1000).toISOString()
    )
    setupStore({
      rideMetricsHistory: [makeRide({ activityDate: sixDaysAgo, activityName: 'Six-Day-Old Ride' })],
    })
    renderDashboard()
    expect(await screen.findByText('Six-Day-Old Ride')).toBeInTheDocument()
  })
})

// ---------------------------------------------------------------------------
// Upcoming sub-label
// ---------------------------------------------------------------------------

describe('DashboardPage — Activities section layout', () => {
  it('refreshes a complete but stale login summary when new rides are present', async () => {
    localStorage.setItem(PREV_LOGIN_KEY, new Date(Date.now() - 1 * 24 * 60 * 60 * 1000).toISOString())
    mockProcessPendingFeedbacks.mockResolvedValue(
      'Updated summary with the latest ride.\n- Recent activity: Today is now included.'
    )
    setupStore({
      riderAssessment: {
        riderType: 'allrounder',
        notes: '',
        loginSummary: 'Old but complete summary.\n- Recent activity: Yesterday only.',
      },
      rideMetricsHistory: [
        makeRide({
          activityDate: today,
          activityName: 'Fresh Dashboard Ride',
          stravaActivityId: 9001,
        }),
      ],
    })

    renderDashboard()

    await waitFor(() => {
      expect(mockProcessPendingFeedbacks).toHaveBeenCalledWith('test-token', [9001])
      expect(screen.getByText('Updated summary with the latest ride.')).toBeInTheDocument()
    })
  })

  it('refreshes a stale summary for visible recent rides even after the previous login marker moved on', async () => {
    localStorage.setItem(PREV_LOGIN_KEY, new Date().toISOString())
    mockProcessPendingFeedbacks.mockResolvedValue(
      'Updated summary after revisiting the dashboard.\n- Latest activity: Oberursel MTB is included.'
    )
    setupStore({
      riderAssessment: {
        riderType: 'allrounder',
        notes: '',
        loginSummary: 'Old but complete summary.\n- Recent activity: Mittelberg Hiking.',
      },
      rideMetricsHistory: [
        makeRide({
          activityDate: today,
          activityName: 'Oberursel (Taunus) Mountain Biking',
          stravaActivityId: 9002,
        }),
      ],
    })

    renderDashboard()

    await waitFor(() => {
      expect(mockProcessPendingFeedbacks).toHaveBeenCalledWith('test-token', [9002])
      expect(screen.getByText('Updated summary after revisiting the dashboard.')).toBeInTheDocument()
    })
  })

  it('summarizes only the latest visible recent ride when older visible rides exist', async () => {
    localStorage.setItem(PREV_LOGIN_KEY, new Date().toISOString())
    mockProcessPendingFeedbacks.mockResolvedValue(
      'Updated summary after latest ride.\n- Latest activity: Oberursel MTB is included.'
    )
    setupStore({
      riderAssessment: {
        riderType: 'allrounder',
        notes: '',
        loginSummary: 'Old summary.\n- Recent activity: Mittelberg Hiking.',
      },
      rideMetricsHistory: [
        makeRide({
          activityDate: twoDaysAgo,
          activityName: 'Mittelberg Hiking',
          stravaActivityId: 8001,
        }),
        makeRide({
          activityDate: today,
          activityStartDatetime: `${today}T15:00:00`,
          activityName: 'Oberursel (Taunus) Mountain Biking',
          stravaActivityId: 9004,
        }),
      ],
    })

    renderDashboard()

    await waitFor(() => {
      expect(mockProcessPendingFeedbacks).toHaveBeenCalledWith('test-token', [9004])
      expect(mockProcessPendingFeedbacks).not.toHaveBeenCalledWith('test-token', [8001, 9004])
    })
  })

  it('uses external activity ids for summary refresh when available', async () => {
    mockProcessPendingFeedbacks.mockResolvedValue(
      'Summary refreshed.\n- Latest activity: Oberursel MTB.'
    )
    setupStore({
      riderAssessment: {
        riderType: 'allrounder',
        notes: '',
        loginSummary: 'Old summary.\n- Latest activity: Mittelberg Hiking.',
      },
      rideMetricsHistory: [
        makeRide({
          activityDate: today,
          activityName: 'Oberursel (Taunus) Mountain Biking',
          stravaActivityId: 7629419622326427000,
          externalActivityId: 'i157147093',
        }),
      ],
    })

    renderDashboard()

    await waitFor(() => {
      expect(mockProcessPendingFeedbacks).toHaveBeenCalledWith('test-token', ['i157147093'])
    })
  })

  it('waits for the profile before it refreshes the summary (review of #1062)', async () => {
    setupStore({
      userProfile: null,
      riderAssessment: {
        riderType: 'allrounder',
        notes: '',
        loginSummary: 'Old summary.\n- Latest activity: Mittelberg Hiking.',
      },
      rideMetricsHistory: [makeRide({ activityDate: today, activityName: 'Profile Pending Ride', stravaActivityId: 9004 })],
    })

    renderDashboard()

    await screen.findByText('Profile Pending Ride')
    expect(mockProcessPendingFeedbacks).not.toHaveBeenCalled()
    expect(localStorage.getItem(accountKey('ai_trainer_summary_refresh_activity_ids', ''))).toBeNull()
    expect(localStorage.getItem('ai_trainer_summary_refresh_activity_ids')).toBeNull()
  })

  it('keeps the refreshed summary per account', async () => {
    mockProcessPendingFeedbacks.mockResolvedValue('Fresh summary.')
    setupStore({
      riderAssessment: { riderType: 'allrounder', notes: '', loginSummary: 'Old summary.\n- Latest activity: X.' },
      rideMetricsHistory: [makeRide({ activityDate: today, activityName: 'Mine', stravaActivityId: 9005 })],
    })

    renderDashboard()

    await waitFor(() =>
      expect(localStorage.getItem(accountKey('ai_trainer_summary_refresh_activity_ids', 'test@example.com'))).toBe(
        'latest-activity-v6:strava:9005',
      ),
    )
    expect(localStorage.getItem('ai_trainer_summary_refresh_activity_ids')).toBeNull()
  })

  it('does not refresh again once the visible recent activity set was summarized', async () => {
    localStorage.setItem(accountKey('ai_trainer_summary_refresh_activity_ids', 'test@example.com'), 'latest-activity-v6:strava:9003')
    setupStore({
      riderAssessment: {
        riderType: 'allrounder',
        notes: '',
        loginSummary: 'Already refreshed summary.\n- Latest activity: Oberursel MTB.',
      },
      rideMetricsHistory: [
        makeRide({
          activityDate: today,
          activityName: 'Oberursel (Taunus) Mountain Biking',
          stravaActivityId: 9003,
        }),
      ],
    })

    renderDashboard()

    await waitFor(() => {
      expect(screen.getByText('Already refreshed summary.')).toBeInTheDocument()
    })
    expect(mockProcessPendingFeedbacks).not.toHaveBeenCalled()
  })

  it('renders JSON login summaries as formatted text instead of raw JSON', async () => {
    setupStore({
      riderAssessment: {
        riderType: 'allrounder',
        notes: '',
        loginSummary: JSON.stringify({
          intro: 'Great to see your recent effort.',
          bullets: [
            '- Ride Category: Your latest mountain bike ride was demanding.',
            '- Next Steps: Prioritize rest and recovery.',
          ],
        }),
      },
    })
    renderDashboard()

    expect(await screen.findByText('Great to see your recent effort.')).toBeInTheDocument()
    expect(screen.getByText('Ride Category:')).toBeInTheDocument()
    expect(screen.getByText('Your latest mountain bike ride was demanding.')).toBeInTheDocument()
    expect(screen.queryByText(/"intro"/)).not.toBeInTheDocument()
  })

  // The upcoming-plan preview that used to live under "Activities" is gone —
  // WeekStrip shows the same days without truncating their names, and this
  // section is now only rides that actually happened.
  it('shows upcoming plan days in the week strip, not in the rides list', async () => {
    const planDay: TrainingDay = {
      date: tomorrow,
      workoutType: 'endurance',
      title: 'Easy Z2',
      description: 'Zone 2 ride',
      durationMinutes: 60,
    }
    setupStore({
      rideMetricsHistory: [makeRide({ activityDate: yesterday })],
      trainingPlan: [planDay],
    })
    renderDashboard()
    await openTodayBar()
    expect(await screen.findByText('Your week')).toBeInTheDocument()
    expect(screen.queryByText('Upcoming')).not.toBeInTheDocument()
  })

  // The plan used to reach the dashboard only through the rides list, so an
  // athlete who had ridden nothing yet saw no plan either.  The two are now
  // independent: the week is shown because a plan exists, not because a ride does.
  it('shows the week even when no ride has been logged yet', async () => {
    const planDay: TrainingDay = {
      date: tomorrow,
      workoutType: 'endurance',
      title: 'Easy Z2',
      description: 'Zone 2 ride',
      durationMinutes: 60,
    }
    setupStore({
      rideMetricsHistory: [],
      trainingPlan: [planDay],
    })
    renderDashboard()
    await openTodayBar()
    expect(await screen.findByText('Your week')).toBeInTheDocument()
    // Selecting tomorrow surfaces it in the hero, which is a stronger claim than
    // the old link check: the plan reached the dashboard *and* is readable there.
    await userEvent.click(screen.getByRole('button', { name: weekdayOf(tomorrow, 'Endurance') }))
    expect(await screen.findByRole('heading', { name: 'Easy Z2' })).toBeInTheDocument()
    // ...and no empty "Recent activities" shell above it.
    expect(screen.queryByText('Recent activities')).not.toBeInTheDocument()
  })

  it('renders nothing when there are no rides and no plan', async () => {
    setupStore({ rideMetricsHistory: [], trainingPlan: [] })
    renderDashboard()
    await waitFor(() => {
      expect(screen.queryByText('Recent activities')).not.toBeInTheDocument()
    })
  })

  it('puts every recent activity into the coach feed, in time order (ai-trainer-ops#351)', async () => {
    setupStore({
      rideMetricsHistory: [
        makeRide({ activityDate: yesterday, activityName: 'Fresh Ride', stravaActivityId: 1 }),
        makeRide({ activityDate: twoDaysAgo, activityName: 'Older Ride', stravaActivityId: 2 }),
      ],
    })
    renderDashboard()

    const chat = await screen.findByTestId('ai-chat')
    const cards = await within(chat).findAllByTestId('feed-activity')
    expect(cards.map((card) => within(card).getByTestId('activity-name').textContent)).toEqual([
      expect.stringContaining('Older Ride'),
      expect.stringContaining('Fresh Ride'),
    ])
    // Stacked: the feed is narrow, so the name is not cut to "Fr…".
    expect(within(cards[1]).getByTestId('activity-name')).not.toHaveClass('truncate')
    expect(screen.queryByText('Recent activities')).not.toBeInTheDocument()
  })
})

// ---------------------------------------------------------------------------
// First screen vs "More" (ai-trainer-ops#68)
// ---------------------------------------------------------------------------

describe('DashboardPage — the coach first, the rest one tap away', () => {
  it('keeps a ride that needs an answer above the input, tinted, and the others in the feed', async () => {
    setupStore({
      rideMetricsHistory: [
        makeRide({ activityDate: yesterday, activityName: 'Settled Ride', stravaActivityId: 1 }),
        makeRide({
          activityDate: today,
          activityName: 'Unclear Ride',
          stravaActivityId: 2,
          purposeQuestionOpen: true,
        }),
      ],
    })
    const { container } = renderDashboard()

    const awaiting = await screen.findByTestId('awaiting-slot')
    expect(within(awaiting).getByText('Unclear Ride')).toBeInTheDocument()
    expect(within(awaiting).getByText('Needs your answer')).toBeInTheDocument()
    expect(within(awaiting).getByTestId('feed-activity')).toHaveAttribute('data-awaits-answer', 'yes')
    const settled = screen.getByTestId('feed-slot')
    expect(within(settled).getByText('Settled Ride')).toBeInTheDocument()
    expect(within(settled).getByTestId('feed-activity')).not.toHaveAttribute('data-awaits-answer')
    // Each once, and none of them on the page outside the coach any more.
    expect(screen.getAllByText('Unclear Ride')).toHaveLength(1)
    expect(screen.queryByRole('heading', { name: 'Your latest activity' })).not.toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Needs your answer' })).not.toBeInTheDocument()
    expect(container.querySelector('details')?.contains(screen.getByText('Settled Ride')) ?? false).toBe(false)
  })

  it('keeps an answered ride where it was for the rest of the visit, no longer tinted', async () => {
    setupStore({
      rideMetricsHistory: [
        makeRide({ activityDate: today, activityName: 'Unclear Ride', stravaActivityId: 2, purposeQuestionOpen: true }),
      ],
    })
    renderDashboard()
    await screen.findByText('Needs your answer')

    act(() => {
      useAppStore.setState({
        rideMetricsHistory: [
          makeRide({ activityDate: today, activityName: 'Unclear Ride', stravaActivityId: 2, purposeQuestionOpen: false }),
        ],
      })
    })

    const awaiting = screen.getByTestId('awaiting-slot')
    expect(within(awaiting).getByText('Unclear Ride')).toBeInTheDocument()
    expect(within(awaiting).queryByText('Needs your answer')).not.toBeInTheDocument()
    expect(screen.queryByTestId('feed-slot')).not.toBeInTheDocument()
  })

  it('shows no empty "More" to an athlete without history', () => {
    mockFetchPredictions.mockResolvedValue({ predictions: [], accuracy: { evaluated: 0, correct: 0 } })
    setupStore({ rideMetricsHistory: [] })
    const { container } = renderDashboard()
    expect(container.querySelector('details')).toBeNull()
  })

  it('leaves the track record out for 19 checked predictions, which give no hit rate yet', async () => {
    mockFetchPredictions.mockResolvedValue({
      predictions: [],
      accuracy: { evaluated: 19, correct: 19, accuracy: null, hitRateFrom: 20 },
    })
    setupStore({ rideMetricsHistory: [] })
    renderDashboard()
    await waitFor(() => expect(mockFetchPredictions).toHaveBeenCalled())
    const overview = await openOverview()
    expect(within(overview).queryByTestId('prediction-scoreboard-stub')).toBeNull()
  })

  it('keeps scored predictions reachable without other rides', async () => {
    // A hit rate comes from 20 checked predictions on (ai-trainer-ops#383).
    mockFetchPredictions.mockResolvedValue({ predictions: [], accuracy: { evaluated: 20, correct: 15, accuracy: 0.75 } })
    setupStore({ rideMetricsHistory: [] })
    renderDashboard()
    const overview = await openOverview()
    expect(within(overview).getByTestId('prediction-scoreboard-stub')).toBeInTheDocument()
  })

  it('offers "Add activity" and "Add race" from the "+" beside the chat (ai-trainer-ops#353)', async () => {
    setupStore({})
    renderDashboard()
    // The mocked chat hands its two callbacks to buttons of its own.
    await userEvent.click(screen.getByRole('button', { name: 'mock add race' }))
    const dialog = screen.getByRole('dialog', { name: 'Add race' })
    expect(within(dialog).getByLabelText('Date')).toHaveValue('')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Close dialog' }))
    expect(screen.queryByRole('dialog', { name: 'Add race' })).not.toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: 'mock add activity' }))
    expect(screen.getByRole('heading', { name: 'Log an activity' })).toBeInTheDocument()
  })
})

// ---------------------------------------------------------------------------
// ProgressionChart visibility
// ---------------------------------------------------------------------------

describe('DashboardPage — ProgressionChart', () => {
  // A diagnostic, not a daily read.  #619 promoted it onto the front page and
  // #621 put it back: the default view answers what is on, how it has gone and
  // how to reach the coach, and form curves are none of those.
  it('does not render ProgressionChart in normal mode', async () => {
    setupStore({ isExpertMode: false })
    renderDashboard()
    await openOverview()
    await waitFor(() => {
      expect(screen.queryByTestId('progression-chart')).not.toBeInTheDocument()
    })
  })

  it('renders ProgressionChart when expert mode is on', async () => {
    setupStore({ isExpertMode: true })
    renderDashboard()
    const overview = await openOverview()
    expect(await within(overview).findByTestId('progression-chart')).toBeInTheDocument()
  })
})

describe('DashboardPage — PlanChangesPanel', () => {
  it('does not render the plan-changes panel in normal mode', async () => {
    setupStore({ isExpertMode: false })
    renderDashboard()
    await openOverview()
    await waitFor(() => {
      expect(screen.queryByTestId('plan-changes-panel')).not.toBeInTheDocument()
    })
  })

  it('renders the plan-changes panel when expert mode is on', async () => {
    setupStore({ isExpertMode: true })
    renderDashboard()
    const overview = await openOverview()
    expect(await within(overview).findByTestId('plan-changes-panel')).toBeInTheDocument()
  })
})

// The calendar reaches the page through "Calendar & season" in the Today bar
// and nowhere else (#621, ai-trainer-ops#353).
describe('DashboardPage — TrainingCalendar', () => {
  const planned: TrainingDay = {
    date: today,
    workoutType: 'endurance',
    title: 'Zone 2',
    description: 'Steady',
    durationMinutes: 90,
  }

  it('keeps the calendar off the page until it is asked for', async () => {
    setupStore({ isExpertMode: true, trainingPlan: [planned] })
    renderDashboard()
    await openTodayBar()
    expect(await screen.findByText('Your week')).toBeInTheDocument()
    expect(screen.queryByTestId('training-calendar')).not.toBeInTheDocument()
  })

  it('opens the calendar in "Calendar & season" from the Today bar', async () => {
    setupStore({ trainingPlan: [planned] })
    renderDashboard()

    const dialog = await openOverview()
    expect(within(dialog).getByTestId('training-calendar')).toBeInTheDocument()
  })

  it('closes the calendar again on Escape', async () => {
    setupStore({ trainingPlan: [planned] })
    renderDashboard()

    await openOverview()
    await userEvent.keyboard('{Escape}')

    expect(screen.queryByRole('dialog', { name: 'Calendar & season' })).not.toBeInTheDocument()
    expect(screen.queryByTestId('training-calendar')).not.toBeInTheDocument()
  })
})

describe('DashboardPage — athlete performance model', () => {
  it('does not render the performance model card in normal mode', async () => {
    setupStore({ isExpertMode: false })
    renderDashboard()
    await openOverview()
    await waitFor(() => {
      expect(screen.queryByTestId('performance-model-card')).not.toBeInTheDocument()
    })
  })

  it('renders the performance model card when expert mode is on', async () => {
    setupStore({ isExpertMode: true })
    renderDashboard()
    const overview = await openOverview()
    expect(await within(overview).findByTestId('performance-model-card')).toBeInTheDocument()
  })
})

// ---------------------------------------------------------------------------
// Plan comparison row & score badge
// ---------------------------------------------------------------------------

describe('DashboardPage — plan comparison row', () => {
  it('shows plan title and score badge for a matched ride', async () => {
    const matchedRide = makeRide({
      activityDate: yesterday,
      activityName: 'Evening Ride',
      durationSeconds: 3600,
      normalizedPowerW: 290,
      planMatchStatus: 'auto_matched',
      matchedPlanSnapshot: {
        title: 'Tempo Intervals',
        workoutType: 'tempo',
        durationMinutes: 60,
        targetPower: { low: 270, high: 310 },
      },
    })
    setupStore({ rideMetricsHistory: [matchedRide] })
    renderDashboard()

    expect(await screen.findByText('planned:')).toBeInTheDocument()
    expect(screen.getByText(/Tempo Intervals/)).toBeInTheDocument()
    // Score badge should show a label
    const badge = await screen.findByTitle('Why this rating?')
    expect(['Perfect', 'Solid', 'Close', 'Off plan', 'Needs work', '?']).toContain(badge.textContent)
  })

  it('shows when no planned workout can be found for an activity date', async () => {
    const unmatchedRide = makeRide({
      activityDate: yesterday,
      activityName: 'Free Ride',
      planMatchStatus: 'unmatched',
      matchedPlanSnapshot: null,
    })
    setupStore({ rideMetricsHistory: [unmatchedRide] })
    renderDashboard()

    expect(await screen.findByText('Free Ride')).toBeInTheDocument()
    expect(screen.getByText('planned:')).toBeInTheDocument()
    expect(screen.getByText('No planned workout found')).toBeInTheDocument()
    expect(screen.queryByTitle('Why this rating?')).not.toBeInTheDocument()
  })

  it('falls back to the same-date training plan when the ride has no matched snapshot', async () => {
    const plannedRide = makeRide({
      activityDate: yesterday,
      activityName: 'Morning Mountain Bike Ride',
      planMatchStatus: 'unmatched',
      matchedPlanSnapshot: null,
    })
    setupStore({
      rideMetricsHistory: [plannedRide],
      trainingPlan: [
        {
          date: yesterday,
          workoutType: 'endurance',
          title: 'Endurance Base Ride',
          description: 'Keep it steady',
          durationMinutes: 90,
          completed: true,
        },
        {
          date: today,
          workoutType: 'rest',
          title: 'Complete Rest Day',
          description: 'No training planned',
          durationMinutes: 0,
        },
      ],
    })
    renderDashboard()

    expect(await screen.findByText('planned:')).toBeInTheDocument()
    expect(screen.getByText('planned:').parentElement).toHaveTextContent('Endurance Base Ride')
  })

  it('ignores stale matched snapshots from a different planned date', async () => {
    const rideWithStaleSnapshot = makeRide({
      activityDate: yesterday,
      activityName: 'Afternoon Ride',
      planMatchStatus: 'auto_matched',
      matchedPlanDate: today,
      matchedPlanSnapshot: {
        date: today,
        title: 'Complete Rest Day',
        workoutType: 'rest',
        durationMinutes: 0,
      },
    })
    setupStore({
      rideMetricsHistory: [rideWithStaleSnapshot],
      trainingPlan: [
        {
          date: yesterday,
          workoutType: 'endurance',
          title: 'Endurance Base Ride',
          description: 'Keep it steady',
          durationMinutes: 90,
          completed: true,
        },
        {
          date: today,
          workoutType: 'rest',
          title: 'Complete Rest Day',
          description: 'No training planned',
          durationMinutes: 0,
        },
      ],
    })
    renderDashboard()

    expect(await screen.findByText('planned:')).toBeInTheDocument()
    expect(screen.getByText('planned:').parentElement).toHaveTextContent('Endurance Base Ride')
  })

  it('shows the planned row for unmatched rides with same-day plan context', async () => {
    const restDayRide = makeRide({
      activityDate: yesterday,
      activityName: 'Bonus Spin',
      planMatchStatus: 'unmatched',
      matchedPlanDate: yesterday,
      matchedPlanSnapshot: {
        title: 'Complete Rest Day',
        workoutType: 'rest',
        durationMinutes: 0,
      },
    })
    setupStore({ rideMetricsHistory: [restDayRide] })
    renderDashboard()

    expect(await screen.findByText('planned:')).toBeInTheDocument()
    expect(screen.getByText(/Complete Rest Day/)).toBeInTheDocument()
    expect(screen.getByTitle('Why this rating?')).toHaveTextContent('OK')
  })

  it('uses the current same-date training plan over an older matched snapshot', async () => {
    const rideWithOldSnapshot = makeRide({
      activityDate: yesterday,
      activityName: 'Friday Mountain Bike Ride',
      planMatchStatus: 'auto_matched',
      matchedPlanDate: yesterday,
      matchedPlanSnapshot: {
        date: yesterday,
        title: 'Complete Rest Day',
        workoutType: 'rest',
        durationMinutes: 0,
      },
    })
    setupStore({
      rideMetricsHistory: [rideWithOldSnapshot],
      trainingPlan: [
        {
          date: yesterday,
          workoutType: 'recovery',
          title: 'Easy Recovery Spin',
          description: 'Keep it easy',
          durationMinutes: 45,
          completed: true,
        },
      ],
    })
    renderDashboard()

    expect(await screen.findByText('planned:')).toBeInTheDocument()
    expect(screen.getByText('planned:').parentElement).toHaveTextContent('Easy Recovery Spin')
    expect(screen.getByText('planned:').parentElement).not.toHaveTextContent('Complete Rest Day')
  })

  it('shows the logged ride and the plan it matched, without a duplicate upcoming list', async () => {
    const todaysRide = makeRide({
      activityDate: today,
      activityName: 'Today Ride',
      planMatchStatus: 'auto_matched',
      matchedPlanDate: today,
      matchedPlanSnapshot: {
        date: today,
        title: 'Complete Rest Day',
        workoutType: 'rest',
        durationMinutes: 0,
      },
    })
    setupStore({
      rideMetricsHistory: [todaysRide],
      trainingPlan: [
        {
          date: today,
          workoutType: 'recovery',
          title: 'Today Recovery Spin',
          description: 'Easy spin',
          durationMinutes: 45,
        },
        {
          date: tomorrow,
          workoutType: 'intervals',
          title: 'Tomorrow VO2 Max Intervals',
          description: 'Hard intervals',
          durationMinutes: 60,
        },
        {
          date: dayAfterTomorrow,
          workoutType: 'rest',
          title: 'Rest Day',
          description: 'Recover',
          durationMinutes: 0,
        },
        {
          date: threeDaysFromNow,
          workoutType: 'endurance',
          title: 'Endurance Ride',
          description: 'Zone 2',
          durationMinutes: 90,
        },
      ],
    })
    renderDashboard()

    expect(await screen.findByText('Today Ride')).toBeInTheDocument()
    // Today's plan appears on the matched ride card and in the closed Today
    // bar; opened, the bar adds the hero heading and the week-strip chip.
    expect(screen.getAllByText(/Today Recovery Spin/)).toHaveLength(2)
    await openTodayBar()
    expect(screen.getAllByText(/Today Recovery Spin/)).toHaveLength(4)
    // The upcoming preview is gone; the week strip carries those days instead,
    // so each future session is named once rather than in two competing lists.
    expect(screen.queryByText('Upcoming')).not.toBeInTheDocument()
    expect(screen.getAllByText(/Tomorrow VO2 Max Intervals/)).toHaveLength(1)
    expect(screen.getByText('Your week')).toBeInTheDocument()
    // Not listed a second time, but one click away in the hero (#634).
    await userEvent.click(screen.getByRole('button', { name: weekdayOf(tomorrow, 'Intervals') }))
    expect(
      await screen.findByRole('heading', { name: 'Tomorrow VO2 Max Intervals' })
    ).toBeInTheDocument()
  })

  it('clicking the score badge explains it, and the coach is one tap further (ai-trainer-ops#390)', async () => {
    const matchedRide = makeRide({
      activityDate: yesterday,
      activityName: 'Hill Repeats',
      durationSeconds: 3600,
      planMatchStatus: 'auto_matched',
      matchScore: 100,
      matchLabel: 'Perfect',
      matchComponents: [
        { kind: 'duration', actual: 60, low: 60, high: 60, unit: 'min', score: 100, weight: 1, verdict: 'within' },
      ],
      matchedPlanSnapshot: {
        title: 'Hill Session',
        workoutType: 'intervals',
        durationMinutes: 60,
      },
    })
    setupStore({ rideMetricsHistory: [matchedRide] })
    renderDashboard()

    const badge = await screen.findByTitle('Why this rating?')
    expect(badge).toHaveAttribute('aria-expanded', 'false')
    fireEvent.click(badge)

    expect(badge).toHaveAttribute('aria-expanded', 'true')
    const explanation = await screen.findByTestId('rating-explanation')
    expect(explanation).toHaveTextContent('Why "Perfect" (100%)')
    expect(explanation).toHaveTextContent('Duration 60 min, inside the planned 60 min.')
    // Opening the explanation asks the coach nothing by itself.
    expect(useAppStore.getState().pendingCoachMessage).toBeNull()
    // And the card's edge takes the rating's calm tone.
    expect(screen.getByTestId('feed-activity')).toHaveAttribute('data-rating-tone', 'positive')

    fireEvent.click(screen.getByRole('button', { name: 'Ask the coach about it' }))
    const msg = useAppStore.getState().pendingCoachMessage
    expect(msg).toContain('Hill Repeats')
    expect(msg).toContain('Hill Session')
    expect(msg).toContain('Duration 60 min, inside the planned 60 min.')

    fireEvent.click(badge)
    expect(screen.queryByTestId('rating-explanation')).not.toBeInTheDocument()
  })
})

// ---------------------------------------------------------------------------
// computeMatchScore — unit tests
// ---------------------------------------------------------------------------

describe('computeMatchScore — rest/no-target plan', () => {
  // A plan that triggers isRestOrNoTargetPlan: workoutType 'rest' (LLM may assign this to Active Recovery)
  const restPlanWithDuration: Partial<TrainingDay> = { workoutType: 'rest', durationMinutes: 45 }
  const restPlanNoData: Partial<TrainingDay> = { workoutType: 'rest' }

  it('returns ~0 for a 5h25m ride vs a 45-min rest plan (TSS null)', () => {
    const ride = { stravaActivityId: 1, sportType: 'MountainBikeRide', durationSeconds: 19500 } as RideMetricPoint
    const score = computeMatchScore(ride, restPlanWithDuration)
    expect(score).toBe(0)
  })

  it('returns 80 when TSS ≤ 30 on a rest plan', () => {
    const ride = { stravaActivityId: 2, sportType: 'Ride', durationSeconds: 2700, tss: 20 } as RideMetricPoint
    const score = computeMatchScore(ride, restPlanNoData)
    expect(score).toBe(80)
  })

  it('returns 90 (no-data fallback) for a rest plan with no duration data on either side', () => {
    const ride = { stravaActivityId: 3, sportType: 'Ride' } as RideMetricPoint
    const score = computeMatchScore(ride, restPlanNoData)
    expect(score).toBe(90)
  })

  it('returns close to 100 for a ride matching planned duration with no TSS', () => {
    // 44 min on a 45-min plan — should score high (ratio ≈ 0.978)
    const ride = { stravaActivityId: 4, sportType: 'Ride', durationSeconds: 2640 } as RideMetricPoint
    const score = computeMatchScore(ride, restPlanWithDuration)
    expect(score).toBeGreaterThanOrEqual(95)
  })

  it('label for score=0 on rest plan is "Too much", not "OK"', () => {
    const ride = { stravaActivityId: 5, sportType: 'MountainBikeRide', durationSeconds: 19500 } as RideMetricPoint
    const score = computeMatchScore(ride, restPlanWithDuration)
    expect(matchScoreLabel(score, restPlanWithDuration)).toBe('Too much')
  })

  it('label for score=90 on rest plan with no data is "OK"', () => {
    const ride = { stravaActivityId: 6, sportType: 'Ride' } as RideMetricPoint
    const score = computeMatchScore(ride, restPlanNoData)
    expect(matchScoreLabel(score, restPlanNoData)).toBe('OK')
  })

  it('scores an in-window ride on a duration range as fully on-target (#368)', () => {
    // 2.75 h ride vs a 2.5–3 h endurance window → any in-range duration is on-target.
    const rangePlan: Partial<TrainingDay> = {
      workoutType: 'rest',
      durationMinutes: 165,
      durationMinMinutes: 150,
      durationMaxMinutes: 180,
    }
    const ride = { stravaActivityId: 9, sportType: 'Ride', durationSeconds: 165 * 60 } as RideMetricPoint
    expect(computeMatchScore(ride, rangePlan)).toBe(100)
  })
})

describe('computeMatchScore — strength plan', () => {
  const strengthPlan: Partial<TrainingDay> = { workoutType: 'strength', durationMinutes: 60 }

  it('scores purely on duration completion', () => {
    const ride = { stravaActivityId: 10, sportType: 'WeightTraining', durationSeconds: 30 * 60 } as RideMetricPoint
    // 30 min of a 60-min plan → 50 %.
    expect(computeMatchScore(ride, strengthPlan)).toBe(50)
  })

  it('caps a longer-than-planned session at 100 %', () => {
    const ride = { stravaActivityId: 11, sportType: 'WeightTraining', durationSeconds: 90 * 60 } as RideMetricPoint
    expect(computeMatchScore(ride, strengthPlan)).toBe(100)
  })
})

describe('computeMatchScore — endurance plan', () => {
  const endurancePlan: Partial<TrainingDay> = {
    workoutType: 'endurance',
    title: 'Long Endurance Ride with Climbing Focus',
    durationMinutes: 180,
  }

  it('rates a 3h25 ride against a 3h endurance plan as solid, not too much', () => {
    const ride = {
      stravaActivityId: 7,
      sportType: 'Ride',
      durationSeconds: 205 * 60,
      tss: 140,
    } as RideMetricPoint
    const score = computeMatchScore(ride, endurancePlan)
    // 14 % over: past the 5 % tolerance, on the gentle curve (ai-trainer-ops#390).
    expect(score).toBe(87)
    expect(matchScoreLabel(score, endurancePlan)).toBe('Solid')
  })

  it('anchors coach match prompts to the displayed label and score', () => {
    const ride = {
      stravaActivityId: 8,
      activityName: 'Darmstadt Road Cycling',
      sportType: 'Ride',
      durationSeconds: 205 * 60,
    } as RideMetricPoint
    const score = computeMatchScore(ride, endurancePlan)
    const prompt = buildMatchCoachPrompt(ride, endurancePlan, score)

    expect(prompt).toContain('The app shows "Solid (87%)"')
    // The rule against invented data-quality causes is the coach prompt's
    // (backend prompts.py), not words in the athlete's message (ai-trainer-ops#338).
    expect(prompt).not.toContain('do not invent data-quality causes')
  })
})

describe('DashboardPage — leg-feel control', () => {
  it('persists a leg-feel tap and optimistically updates the store', async () => {
    setupStore({
      rideMetricsHistory: [makeRide({ stravaActivityId: 555, activityDate: yesterday })],
    })
    renderDashboard()

    const heavy = await screen.findByRole('button', { name: 'Legs felt Heavy' })
    fireEvent.click(heavy)

    expect(mockSetRideLegs).toHaveBeenCalledWith('test-token', 555, 'heavy', undefined)
    await waitFor(() =>
      expect(useAppStore.getState().rideMetricsHistory[0].feelLegs).toBe('heavy'),
    )
  })

  it('forwards the external id so intervals rides resolve server-side (#441)', async () => {
    setupStore({
      rideMetricsHistory: [
        makeRide({
          stravaActivityId: 557,
          externalActivityId: 'i84213307',
          activityDate: yesterday,
        }),
      ],
    })
    renderDashboard()

    const heavy = await screen.findByRole('button', { name: 'Legs felt Heavy' })
    fireEvent.click(heavy)

    expect(mockSetRideLegs).toHaveBeenCalledWith('test-token', 557, 'heavy', 'i84213307')
  })

  it('clears the rating when the active feel is tapped again', async () => {
    setupStore({
      rideMetricsHistory: [
        makeRide({ stravaActivityId: 556, activityDate: yesterday, feelLegs: 'fresh' }),
      ],
    })
    renderDashboard()

    const fresh = await screen.findByRole('button', { name: 'Legs felt Fresh' })
    fireEvent.click(fresh)

    expect(mockSetRideLegs).toHaveBeenCalledWith('test-token', 556, null, undefined)
    await waitFor(() =>
      expect(useAppStore.getState().rideMetricsHistory[0].feelLegs).toBeNull(),
    )
  })

  it('reverts the optimistic update when the request fails', async () => {
    mockSetRideLegs.mockRejectedValueOnce(new Error('network'))
    setupStore({
      rideMetricsHistory: [makeRide({ stravaActivityId: 557, activityDate: yesterday })],
    })
    renderDashboard()

    const normal = await screen.findByRole('button', { name: 'Legs felt Normal' })
    fireEvent.click(normal)

    await waitFor(() =>
      expect(useAppStore.getState().rideMetricsHistory[0].feelLegs ?? null).toBeNull(),
    )
  })
})

// ---------------------------------------------------------------------------
// Strava analysis progress
// ---------------------------------------------------------------------------

describe('DashboardPage — Strava analysis progress', () => {
  it('shows the analysis progress bar while an import is running', async () => {
    mockUseImportProgress.mockReturnValue({
      ...idleImportProgress,
      status: 'running',
      total: 10,
      processed: 4,
    })
    setupStore({ stravaConnection })
    renderDashboard()

    expect(await screen.findByText('Activity analysis')).toBeInTheDocument()
    expect(screen.getByText('4 of 10 activities analysed')).toBeInTheDocument()
  })

  it('surfaces the error message when the import fails', async () => {
    mockUseImportProgress.mockReturnValue({
      ...idleImportProgress,
      status: 'error',
      total: 10,
      processed: 3,
      error: 'Strava rate limit exceeded',
    })
    setupStore({ stravaConnection })
    renderDashboard()

    expect(await screen.findByText('Strava rate limit exceeded')).toBeInTheDocument()
    expect(screen.getByText('3 of 10 activities analysed')).toBeInTheDocument()
  })

  it('does not show the progress bar when Strava is not connected', async () => {
    mockUseImportProgress.mockReturnValue({
      ...idleImportProgress,
      status: 'running',
      total: 10,
      processed: 4,
    })
    setupStore({ stravaConnection: null })
    renderDashboard()

    await waitFor(() => {
      expect(screen.queryByText('Activity analysis')).not.toBeInTheDocument()
    })
  })
})

// ---------------------------------------------------------------------------
// Login summary loading state
// ---------------------------------------------------------------------------

describe('DashboardPage — failures it says rather than swallows (ai-trainer-ops#272)', () => {
  it('says when the training summary cannot be loaded', async () => {
    mockRefreshLoginSummary.mockRejectedValue(new Error('down'))
    setupStore({ riderAssessment: { riderType: 'allrounder', notes: '', loginSummary: '' } })
    renderDashboard()

    await waitFor(() =>
      expect(useAppStore.getState().notice).toBe(
        'Your training summary could not be loaded. It tries again on your next visit.',
      ),
    )
  })

  it('says when the training status cannot be loaded', async () => {
    mockRefreshTrainingStatus.mockRejectedValue(new Error('down'))
    setupStore({ riderAssessment: { riderType: 'allrounder', notes: '', loginSummary: 'A summary.' } })
    renderDashboard()

    await waitFor(() =>
      expect(useAppStore.getState().notice).toBe(
        'Your training status could not be loaded. Reload the page to try again.',
      ),
    )
  })

  it('says when the summary cannot take in the latest ride', async () => {
    mockRefreshTrainingStatus.mockResolvedValue(null)
    mockProcessPendingFeedbacks.mockRejectedValue(new Error('down'))
    setupStore({
      riderAssessment: { riderType: 'allrounder', notes: '', loginSummary: 'Old summary.\n- Latest activity: X.' },
      rideMetricsHistory: [makeRide({ activityDate: today, activityName: 'Fresh', stravaActivityId: 9101 })],
    })
    renderDashboard()

    await waitFor(() =>
      expect(useAppStore.getState().notice).toBe(
        'Your training summary could not be updated with your latest ride. It tries again on your next visit.',
      ),
    )
  })
})

describe('DashboardPage — the model is asked once per five minutes (ai-trainer-ops#277)', () => {
  // The file runs on a fixed clock (see the top); these tests move it on and
  // put it back.
  let start = 0
  beforeEach(() => {
    start = Date.now()
  })
  afterEach(() => {
    vi.setSystemTime(start)
  })

  it('asks for a missing summary once for two dashboards within five minutes', async () => {
    // Still short after the refresh, so every dashboard would ask again.
    mockRefreshLoginSummary.mockResolvedValue('Too short.')
    setupStore({ riderAssessment: { riderType: 'allrounder', notes: '', loginSummary: '' } })
    const cache = new QueryClient({ defaultOptions: { queries: { retry: false } } })

    renderDashboard(cache).unmount()
    await waitFor(() => expect(mockRefreshLoginSummary).toHaveBeenCalledTimes(1))
    await waitFor(() => expect(useAppStore.getState().riderAssessment?.loginSummary).toBe('Too short.'))

    vi.setSystemTime(start + 4 * 60 * 1000)
    const second = renderDashboard(cache)
    // The card shows the short text as its intro and as the raw summary.
    expect((await second.findAllByText('Too short.')).length).toBeGreaterThan(0)
    expect(mockRefreshLoginSummary).toHaveBeenCalledTimes(1)
    second.unmount()

    vi.setSystemTime(start + 6 * 60 * 1000)
    renderDashboard(cache)
    await waitFor(() => expect(mockRefreshLoginSummary).toHaveBeenCalledTimes(2))
  })

  it('asks the model once after a ride that cleared the summary: the ride refresh writes it', async () => {
    // Since #245 every ride clears the summary, and the dashboard asked twice.
    mockProcessPendingFeedbacks.mockResolvedValue('Two rides this week.\n- Latest activity: Fresh, easy and steady, as planned.')
    setupStore({
      riderAssessment: { riderType: 'allrounder', notes: '', loginSummary: '' },
      rideMetricsHistory: [makeRide({ activityDate: today, activityName: 'Fresh', stravaActivityId: 9101 })],
    })
    renderDashboard()

    await waitFor(() => expect(mockProcessPendingFeedbacks).toHaveBeenCalledTimes(1))
    await waitFor(() => expect(useAppStore.getState().riderAssessment?.loginSummary).toContain('Two rides this week.'))
    expect(mockRefreshLoginSummary).not.toHaveBeenCalled()
  })

  it('asks for the summary itself when the ride refresh brings none', async () => {
    mockProcessPendingFeedbacks.mockRejectedValue(new Error('down'))
    setupStore({
      riderAssessment: { riderType: 'allrounder', notes: '', loginSummary: '' },
      rideMetricsHistory: [makeRide({ activityDate: today, activityName: 'Fresh', stravaActivityId: 9101 })],
    })
    renderDashboard()

    await waitFor(() => expect(mockRefreshLoginSummary).toHaveBeenCalledTimes(1))
    expect(mockProcessPendingFeedbacks).toHaveBeenCalledTimes(1)
  })

  it('asks again at once for a summary it wrote when something clears it (review of #1107)', async () => {
    mockRefreshLoginSummary.mockResolvedValue('Two rides this week.\n- Latest activity: Fresh, easy and steady, as planned.')
    setupStore({ riderAssessment: { riderType: 'allrounder', notes: '', loginSummary: '' } })
    renderDashboard()
    await waitFor(() => expect(useAppStore.getState().riderAssessment?.loginSummary).toContain('Two rides this week.'))
    expect(mockRefreshLoginSummary).toHaveBeenCalledTimes(1)

    // A sync clears it, well within the five minutes.
    act(() => {
      const current = useAppStore.getState().riderAssessment!
      useAppStore.getState().setRiderAssessment({ ...current, loginSummary: undefined })
    })
    await waitFor(() => expect(mockRefreshLoginSummary).toHaveBeenCalledTimes(2))
  })

  it('takes in a ride whose refresh brings no summary once for two dashboards within five minutes', async () => {
    mockProcessPendingFeedbacks.mockResolvedValue('')
    setupStore({
      riderAssessment: { riderType: 'allrounder', notes: '', loginSummary: 'Old summary.\n- Latest activity: X.' },
      rideMetricsHistory: [makeRide({ activityDate: today, activityName: 'Fresh', stravaActivityId: 9101 })],
    })
    const cache = new QueryClient({ defaultOptions: { queries: { retry: false } } })

    const first = renderDashboard(cache)
    await waitFor(() => expect(mockProcessPendingFeedbacks).toHaveBeenCalledTimes(1))
    first.unmount()

    vi.setSystemTime(start + 4 * 60 * 1000)
    const second = renderDashboard(cache)
    // Long enough for a second call to arrive, had the mount started one.
    await new Promise((resolve) => setTimeout(resolve, 100))
    expect(mockProcessPendingFeedbacks).toHaveBeenCalledTimes(1)
    second.unmount()
  })

  it('asks a failed ride refresh again only after five minutes (review of #1113)', async () => {
    mockProcessPendingFeedbacks.mockRejectedValue(new Error('down'))
    setupStore({
      riderAssessment: { riderType: 'allrounder', notes: '', loginSummary: 'Old summary.\n- Latest activity: X.' },
      rideMetricsHistory: [makeRide({ activityDate: today, activityName: 'Fresh', stravaActivityId: 9101 })],
    })
    const cache = new QueryClient({ defaultOptions: { queries: { retry: false } } })

    const first = renderDashboard(cache)
    await waitFor(() => expect(mockProcessPendingFeedbacks).toHaveBeenCalledTimes(1))
    first.unmount()

    vi.setSystemTime(start + 4 * 60 * 1000)
    const second = renderDashboard(cache)
    await new Promise((resolve) => setTimeout(resolve, 100))
    expect(mockProcessPendingFeedbacks).toHaveBeenCalledTimes(1)
    second.unmount()

    vi.setSystemTime(start + 6 * 60 * 1000)
    renderDashboard(cache)
    await waitFor(() => expect(mockProcessPendingFeedbacks).toHaveBeenCalledTimes(2))
  })

  it('asks for a summary that failed again only after five minutes', async () => {
    mockRefreshLoginSummary.mockRejectedValue(new Error('down'))
    setupStore({ riderAssessment: { riderType: 'allrounder', notes: '', loginSummary: '' } })
    const cache = new QueryClient({ defaultOptions: { queries: { retry: false } } })

    const first = renderDashboard(cache)
    await waitFor(() => expect(mockRefreshLoginSummary).toHaveBeenCalledTimes(1))
    first.unmount()

    vi.setSystemTime(start + 4 * 60 * 1000)
    const second = renderDashboard(cache)
    await new Promise((resolve) => setTimeout(resolve, 100))
    expect(mockRefreshLoginSummary).toHaveBeenCalledTimes(1)
    second.unmount()

    vi.setSystemTime(start + 6 * 60 * 1000)
    renderDashboard(cache)
    await waitFor(() => expect(mockRefreshLoginSummary).toHaveBeenCalledTimes(2))
  })

  it('asks for a missing status badge once for two dashboards within five minutes', async () => {
    mockRefreshTrainingStatus.mockResolvedValue(null)
    setupStore({ riderAssessment: assessmentWithStatus({ trainingStatusLabel: undefined }) })
    const cache = new QueryClient({ defaultOptions: { queries: { retry: false } } })

    const first = renderDashboard(cache)
    await waitFor(() => expect(mockRefreshTrainingStatus).toHaveBeenCalledTimes(1))
    first.unmount()

    vi.setSystemTime(start + 4 * 60 * 1000)
    const second = renderDashboard(cache)
    await new Promise((resolve) => setTimeout(resolve, 100))
    expect(mockRefreshTrainingStatus).toHaveBeenCalledTimes(1)
    second.unmount()
  })
})

describe('DashboardPage — login summary loading', () => {
  it('shows the loading placeholder while the summary is being prepared', async () => {
    // A never-resolving refresh keeps summaryLoading true so the placeholder renders.
    mockRefreshLoginSummary.mockReturnValue(new Promise(() => {}))
    setupStore({
      riderAssessment: { riderType: 'allrounder', notes: '', loginSummary: '' },
    })
    renderDashboard()

    expect(await screen.findByText('Preparing your training summary…')).toBeInTheDocument()
  })
})

// ---------------------------------------------------------------------------
// Today's status strip (#417)
// ---------------------------------------------------------------------------

describe("DashboardPage — Today's status strip", () => {
  const planDay = (overrides: Partial<TrainingDay> & { date: string }): TrainingDay => ({
    workoutType: 'endurance',
    title: 'Session',
    description: '',
    durationMinutes: 60,
    ...overrides,
  })

  // Today and tomorrow moved out of this grey line: today into the hero card,
  // the rest of the week into WeekStrip. The assertions follow them.
  it("shows today's planned session when nothing is logged yet", async () => {
    setupStore({
      trainingPlan: [planDay({ date: today, workoutType: 'tempo', title: 'Sweet Spot' })],
    })
    renderDashboard()
    await openTodayBar()
    expect(await screen.findByRole('heading', { name: 'Sweet Spot' })).toBeInTheDocument()
  })

  it('shows the rest day as the session for today', async () => {
    setupStore({
      trainingPlan: [planDay({ date: today, workoutType: 'rest', title: 'Rest Day' })],
    })
    renderDashboard()
    await openTodayBar()
    expect(await screen.findByRole('heading', { name: 'Rest Day' })).toBeInTheDocument()
  })

  it("marks today's session done once an activity is logged, even unticked", async () => {
    setupStore({
      trainingPlan: [planDay({ date: today, workoutType: 'intervals', title: 'VO2 Efforts' })],
      rideMetricsHistory: [makeRide({ activityDate: today, activityName: 'Morning Intervals' })],
    })
    renderDashboard()
    await openTodayBar()
    expect(await screen.findByRole('heading', { name: 'VO2 Efforts' })).toBeInTheDocument()
    expect(screen.getByText('Done')).toBeInTheDocument()
  })

  it('shows the rest of the week as its own days', async () => {
    setupStore({
      trainingPlan: [planDay({ date: tomorrow, workoutType: 'rest', title: 'Rest Day' })],
    })
    renderDashboard()
    await openTodayBar()
    expect(await screen.findByText('Your week')).toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: weekdayOf(tomorrow, 'Rest') }))

    expect(await screen.findByRole('heading', { name: 'Rest Day' })).toBeInTheDocument()
  })

  // The class #648 is about: every view that turns a plan into "the day" has
  // dropped the second session at least once. This is the integration point.
  it('shows both sessions of a two-a-day, and marks the week strip', async () => {
    setupStore({
      trainingPlan: [
        planDay({ date: today, slot: 0, workoutType: 'intervals', title: 'Morning intervals' }),
        planDay({ date: today, slot: 1, workoutType: 'recovery', title: 'Evening spin' }),
      ],
    })
    renderDashboard()
    await openTodayBar()

    expect(await screen.findByRole('heading', { name: 'Morning intervals' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Evening spin' })).toBeInTheDocument()
    expect(screen.getByText('2 sessions')).toBeInTheDocument()
  })

  it('leaves the dashboard alone when a day is picked', async () => {
    setupStore({
      trainingPlan: [
        planDay({ date: today, workoutType: 'intervals', title: 'VO2 Efforts' }),
        planDay({ date: tomorrow, workoutType: 'rest', title: 'Rest Day' }),
      ],
    })
    renderDashboard()
    await openTodayBar()
    expect(await screen.findByRole('heading', { name: 'VO2 Efforts' })).toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: weekdayOf(tomorrow, 'Rest') }))

    // The hero swapped; the page around it did not go anywhere (#634).
    expect(await screen.findByRole('heading', { name: 'Rest Day' })).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'VO2 Efforts' })).not.toBeInTheDocument()
    expect(screen.getByText('Your week')).toBeInTheDocument()
    expect(screen.getByTestId('ai-chat')).toBeInTheDocument()
  })

  it('renders the coach-authored status badge verbatim', async () => {
    setupStore({
      trainingPlan: [planDay({ date: yesterday, workoutType: 'endurance' })],
      riderAssessment: assessmentWithStatus({
        trainingStatusLabel: 'Ahead of plan',
        trainingStatusTone: 'positive',
      }),
    })
    renderDashboard()
    await openTodayBar()
    expect(await screen.findByText('Ahead of plan')).toBeInTheDocument()
  })

  // The card is white whatever the tone, and the verdict is its word, once
  // (#623; owner's review, 2026-10-24: no tinted cards).
  const summaryCard = () =>
    screen.getByText('Your recent training summary').closest('div.rounded-2xl')!

  it.each(['positive', 'caution', 'alert', undefined] as const)('draws the summary white for the %s tone', async (tone) => {
    setupStore({
      riderAssessment: assessmentWithStatus({
        trainingStatusLabel: 'Missed two',
        trainingStatusTone: tone,
      }),
    })
    renderDashboard()
    await openTodayBar()
    await screen.findByText('Your recent training summary')

    expect(summaryCard()).toHaveClass('bg-white')
    expect(summaryCard().className).not.toMatch(/bg-(emerald|amber|red)-/)
  })

  it('shows the verdict as a word on screen', async () => {
    setupStore({
      riderAssessment: assessmentWithStatus({
        trainingStatusLabel: 'Missed two',
        trainingStatusTone: 'caution',
      }),
    })
    renderDashboard()
    await openTodayBar()

    expect(await screen.findByText('Missed two')).not.toHaveClass('sr-only')
  })

  it("exposes the coach's reason as the summary's tooltip", async () => {
    // The athlete asks "why?" of the colour; the same rationale also goes into
    // the coach's prompt, so both answers come from one source (#499).
    setupStore({
      riderAssessment: assessmentWithStatus({
        trainingStatusLabel: 'On track',
        trainingStatusRationale: 'You completed both hard sessions this week.',
      }),
    })
    renderDashboard()
    await openTodayBar()
    await screen.findByText('Your recent training summary')

    expect(summaryCard()).toHaveAttribute(
      'title',
      'You completed both hard sessions this week.'
    )
  })

  it('never derives a status from plan adherence in the browser', async () => {
    // The old local `done / due` heuristic produced "Slightly behind" from exactly
    // this data while the coach knew nothing about it (#499). With no stored badge
    // the segment must simply be absent rather than locally invented.
    setupStore({
      trainingPlan: [
        planDay({ date: yesterday, workoutType: 'endurance', completed: true }),
        planDay({ date: twoDaysAgo, workoutType: 'intervals', completed: false }),
      ],
      riderAssessment: assessmentWithStatus({ trainingStatusLabel: undefined }),
    })
    renderDashboard()
    await openTodayBar()
    expect(screen.queryByText('Slightly behind')).not.toBeInTheDocument()
    expect(screen.queryByText('On track')).not.toBeInTheDocument()
    expect(screen.queryByText('Behind plan')).not.toBeInTheDocument()
  })

  it('asks the backend for a badge when none is stored', async () => {
    mockRefreshTrainingStatus.mockResolvedValue({
      label: 'On track',
      tone: 'positive',
      rationale: 'Everything the plan asked for is done.',
    })
    setupStore({
      trainingPlan: [planDay({ date: yesterday, workoutType: 'endurance' })],
      riderAssessment: assessmentWithStatus({ trainingStatusLabel: undefined }),
    })
    renderDashboard()
    await openTodayBar()
    expect(await screen.findByText('On track')).toBeInTheDocument()
    expect(mockRefreshTrainingStatus).toHaveBeenCalledWith('test-token')
  })

  it('does not re-request a badge that is already stored', async () => {
    setupStore({
      riderAssessment: assessmentWithStatus({ trainingStatusLabel: 'On track' }),
    })
    renderDashboard()
    await openTodayBar()
    expect(await screen.findByText('On track')).toBeInTheDocument()
    expect(mockRefreshTrainingStatus).not.toHaveBeenCalled()
  })

  it('omits the training-status segment when the athlete has no assessment', async () => {
    setupStore({
      trainingPlan: [
        planDay({ date: today, workoutType: 'endurance', title: 'Base Ride' }),
        planDay({ date: yesterday, workoutType: 'rest', title: 'Rest Day' }),
      ],
    })
    renderDashboard()
    await openTodayBar()
    expect(await screen.findByRole('heading', { name: 'Base Ride' })).toBeInTheDocument()
    expect(screen.queryByText('On track')).not.toBeInTheDocument()
    expect(screen.queryByText('Slightly behind')).not.toBeInTheDocument()
    expect(screen.queryByText('Behind plan')).not.toBeInTheDocument()
  })

  it('renders no status strip when there is no plan', async () => {
    setupStore({ trainingPlan: [] })
    renderDashboard()
    await openTodayBar()
    // Dashboard still mounts…
    expect(await screen.findByTestId('ai-chat')).toBeInTheDocument()
    // …but none of the strip's segments appear.
    expect(screen.queryByText(/^Today:/)).not.toBeInTheDocument()
    expect(screen.queryByText(/^Tomorrow:/)).not.toBeInTheDocument()
    expect(screen.queryByText('On track')).not.toBeInTheDocument()
  })
})

// ---------------------------------------------------------------------------
// Activities the athlete enters by hand (ai-trainer-ops#47)
// ---------------------------------------------------------------------------

describe('DashboardPage — entered activities', () => {
  const day = formatLocalDate(new Date())

  function entered(slot: number, overrides: Partial<RideMetricPoint> = {}): RideMetricPoint {
    return makeRide({
      activityDate: day,
      sportType: 'running',
      activityName: 'Logged session',
      activitySource: 'logged',
      externalActivityId: `${day}#${slot}`,
      durationSeconds: 2700,
      ...overrides,
    })
  }

  beforeEach(() => {
    mockFetchRides.mockResolvedValue([])
    mockFetchMetrics.mockResolvedValue([])
    mockDeleteManualActivity.mockResolvedValue(undefined)
  })

  it('offers "Add activity" even without a plan', async () => {
    setupStore({ trainingPlan: [] })
    renderDashboard()
    await userEvent.click(screen.getByRole('button', { name: 'mock add activity' }))
    expect(screen.getByRole('heading', { name: 'Log an activity' })).toBeInTheDocument()
  })

  it('shows two runs entered on one day as two activities', () => {
    setupStore({ rideMetricsHistory: [entered(100), entered(101)] })
    renderDashboard()
    expect(screen.getAllByText('Entered by you')).toHaveLength(2)
  })

  it('deletes an entered activity and refreshes the list', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    setupStore({ rideMetricsHistory: [entered(100)] })
    renderDashboard()

    await userEvent.click(screen.getByRole('button', { name: /Delete the running you entered/ }))

    await waitFor(() => expect(mockDeleteManualActivity).toHaveBeenCalledWith('test-token', day, 100))
    await waitFor(() => expect(useAppStore.getState().rideMetricsHistory).toEqual([]))
  })

  it('opens an entered activity for editing with what was entered', async () => {
    mockFetchWorkoutLogs.mockResolvedValue({
      [`${day}#100`]: { actualDurationMinutes: 45, perceivedEffort: 4, notes: 'hills', completedAt: '', sport: 'running' },
    })
    setupStore({ rideMetricsHistory: [entered(100)] })
    renderDashboard()

    await userEvent.click(screen.getByRole('button', { name: /Edit the running you entered/ }))

    expect(await screen.findByRole('heading', { name: 'Edit activity' })).toBeInTheDocument()
    expect(screen.getByLabelText('Duration (minutes)')).toHaveValue(45)
    expect(screen.getByLabelText(/Notes/)).toHaveValue('hills')
    expect(screen.getByRole('button', { name: /Run/ })).toHaveAttribute('aria-pressed', 'true')
  })

  it("prefills a ride's heart rate and normalized power (ai-trainer-ops#169)", async () => {
    mockFetchWorkoutLogs.mockResolvedValue({
      [`${day}#100`]: {
        actualDurationMinutes: 60,
        perceivedEffort: 3,
        notes: '',
        completedAt: '',
        sport: 'cycling',
        averageHeartRate: 142,
        normalizedPower: 200,
      },
    })
    setupStore({ rideMetricsHistory: [entered(100, { sportType: 'cycling' })] })
    renderDashboard()

    await userEvent.click(screen.getByRole('button', { name: /Edit the cycling you entered/ }))

    expect(await screen.findByLabelText(/Normalized power/)).toHaveValue(200)
    expect(screen.getByLabelText(/Avg heart rate/)).toHaveValue(142)
  })

  it('opens an entry in an unknown sport as a ride rather than failing', async () => {
    mockFetchWorkoutLogs.mockResolvedValue({
      [`${day}#100`]: { actualDurationMinutes: 30, perceivedEffort: 2, notes: '', completedAt: '', sport: 'yoga' },
    })
    setupStore({ rideMetricsHistory: [entered(100)] })
    renderDashboard()
    await userEvent.click(screen.getByRole('button', { name: /Edit the running you entered/ }))
    expect(await screen.findByRole('button', { name: /Cycling/ })).toHaveAttribute('aria-pressed', 'true')
  })

  it('says so when the entry is gone by the time it is opened', async () => {
    const alert = vi.spyOn(window, 'alert').mockImplementation(() => {})
    mockFetchWorkoutLogs.mockResolvedValue({})
    setupStore({ rideMetricsHistory: [entered(100)] })
    renderDashboard()
    await userEvent.click(screen.getByRole('button', { name: /Edit the running you entered/ }))
    await waitFor(() => expect(alert).toHaveBeenCalledWith('This activity could not be found any more.'))
  })

  it('falls back to a generic message when opening fails oddly', async () => {
    const alert = vi.spyOn(window, 'alert').mockImplementation(() => {})
    mockFetchWorkoutLogs.mockRejectedValue('boom')
    setupStore({ rideMetricsHistory: [entered(100)] })
    renderDashboard()
    await userEvent.click(screen.getByRole('button', { name: /Edit the running you entered/ }))
    await waitFor(() => expect(alert).toHaveBeenCalledWith('The activity could not be opened.'))
  })

  it('clears the edited entry on cancel, so the next one opens on its own values', async () => {
    // The form is prefilled from state held here, so a cancel that left the
    // state behind would show the first entry's values over the second's.
    mockFetchWorkoutLogs.mockImplementation(async () => ({
      [`${day}#100`]: { actualDurationMinutes: 45, perceivedEffort: 4, notes: 'hills', completedAt: '', sport: 'running' },
      [`${day}#101`]: { actualDurationMinutes: 20, perceivedEffort: 1, notes: 'spin', completedAt: '', sport: 'cycling' },
    }))
    // Two different sports, so each pencil is addressable by its own label
    // rather than by the order the list happens to render in.
    setupStore({
      rideMetricsHistory: [entered(100), entered(101, { sportType: 'cycling' })],
    })
    renderDashboard()

    await userEvent.click(screen.getByRole('button', { name: /Edit the running you entered/ }))
    expect(await screen.findByLabelText('Duration (minutes)')).toHaveValue(45)

    await userEvent.click(screen.getByRole('button', { name: 'Cancel' }))
    await waitFor(() =>
      expect(screen.queryByRole('heading', { name: 'Edit activity' })).not.toBeInTheDocument()
    )

    await userEvent.click(screen.getByRole('button', { name: /Edit the cycling you entered/ }))
    expect(await screen.findByLabelText('Duration (minutes)')).toHaveValue(20)
  })

  it('does nothing on the pencil without a token', async () => {
    setupStore({ rideMetricsHistory: [entered(100)], authToken: null })
    renderDashboard()

    await userEvent.click(screen.getByRole('button', { name: /Edit the running you entered/ }))

    expect(mockFetchWorkoutLogs).not.toHaveBeenCalled()
    expect(screen.queryByRole('heading', { name: 'Edit activity' })).not.toBeInTheDocument()
  })

  it('keeps the activity when the deletion is not confirmed', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(false)
    setupStore({ rideMetricsHistory: [entered(100)] })
    renderDashboard()
    await userEvent.click(screen.getByRole('button', { name: /Delete the running you entered/ }))
    expect(mockDeleteManualActivity).not.toHaveBeenCalled()
  })

  it('says so when the deletion fails', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    const alert = vi.spyOn(window, 'alert').mockImplementation(() => {})
    mockDeleteManualActivity.mockRejectedValueOnce(new Error('No such entered activity.'))
    setupStore({ rideMetricsHistory: [entered(100)] })
    renderDashboard()
    await userEvent.click(screen.getByRole('button', { name: /Delete the running you entered/ }))
    await waitFor(() => expect(alert).toHaveBeenCalledWith('No such entered activity.'))
  })

  it('says so in its own words when the deletion fails without a message', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    const alert = vi.spyOn(window, 'alert').mockImplementation(() => {})
    mockDeleteManualActivity.mockRejectedValueOnce('nope')
    setupStore({ rideMetricsHistory: [entered(100)] })
    renderDashboard()
    await userEvent.click(screen.getByRole('button', { name: /Delete the running you entered/ }))
    await waitFor(() => expect(alert).toHaveBeenCalledWith('The activity could not be deleted.'))
  })

  it('offers no delete for a recording or a planned session\'s log', () => {
    setupStore({
      rideMetricsHistory: [
        makeRide({ activityDate: day, activityName: 'Morning Ride' }),
        entered(0, { externalActivityId: `${day}#0` }),
      ],
    })
    renderDashboard()
    expect(screen.queryByRole('button', { name: /Delete the/ })).not.toBeInTheDocument()
  })
})

// ---------------------------------------------------------------------------
// Logging from the session card (ai-trainer-ops#52)
// ---------------------------------------------------------------------------

describe('DashboardPage — log from the session card', () => {
  const today = formatLocalDate(new Date())
  const session = {
    date: today,
    workoutType: 'endurance',
    title: 'Endurance Ride',
    description: 'Steady.',
    durationMinutes: 60,
  } as TrainingDay

  beforeEach(() => {
    mockSaveWorkoutLog.mockResolvedValue(undefined)
    mockRateCompletedWorkout.mockResolvedValue({ feedback: '' })
  })

  it('logs today\'s session in one tap plus the form, and marks it done', async () => {
    setupStore({ trainingPlan: [session] })
    renderDashboard()
    await openTodayBar()

    await userEvent.click(screen.getByRole('button', { name: 'Log it' }))
    await userEvent.click(screen.getByRole('button', { name: 'Save session' }))

    await waitFor(() =>
      expect(mockSaveWorkoutLog).toHaveBeenCalledWith(
        'test-token', today, expect.objectContaining({ actualDurationMinutes: 60 }), 0
      )
    )
    expect(getPlan()[0].completed).toBe(true)
    await waitFor(() => expect(mockRateCompletedWorkout).toHaveBeenCalled())
    expect(screen.queryByRole('button', { name: 'Log it' })).not.toBeInTheDocument()
  })

  it('closes the form without logging on cancel', async () => {
    setupStore({ trainingPlan: [session] })
    renderDashboard()
    await openTodayBar()

    await userEvent.click(screen.getByRole('button', { name: 'Log it' }))
    await userEvent.click(screen.getByRole('button', { name: /cancel/i }))

    expect(mockSaveWorkoutLog).not.toHaveBeenCalled()
    expect(screen.getByRole('button', { name: 'Log it' })).toBeInTheDocument()
  })
})

describe('DashboardPage — one column, the chat is the page (ai-trainer-ops#353)', () => {
  it('shows the Today bar and the chat and nothing else on the first screen', async () => {
    const today = formatLocalDate(new Date())
    setupStore({
      trainingPlan: [{ date: today, workoutType: 'endurance', title: 'Easy', description: 'Easy.', durationMinutes: 60 }],
      isExpertMode: true,
    })
    const { container } = renderDashboard()

    const chat = await screen.findByTestId('ai-chat')
    const bar = screen.getByTestId('today-bar')
    expect(bar).toHaveTextContent('Easy')
    expect(bar.compareDocumentPosition(chat) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    // The chat fills what the bar leaves; the page is one centred column of
    // the screen's height.
    expect((chat.dataset.class ?? '').split(' ')).toEqual(expect.arrayContaining(['flex-1', 'min-h-0']))
    const page = chat.parentElement!
    expect(page).toHaveClass('max-w-3xl', 'mx-auto', 'flex-col')
    expect(page.className).not.toMatch(/grid/)
    // The greeting is for a screen reader only; the day's card, the week
    // strip and everything of the season wait behind the bar.
    expect(screen.getByRole('heading', { level: 1 })).toHaveClass('sr-only')
    expect(screen.queryByTestId('session-hero')).not.toBeInTheDocument()
    expect(screen.queryByText('Your week')).not.toBeInTheDocument()
    expect(screen.queryByTestId('progression-chart')).not.toBeInTheDocument()
    expect(container.querySelector('details')).toBeNull()
  })

  it('opens the day and the week from the bar, and the season from there', async () => {
    const today = formatLocalDate(new Date())
    setupStore({
      trainingPlan: [{ date: today, workoutType: 'endurance', title: 'Easy', description: 'Easy.', durationMinutes: 60 }],
    })
    renderDashboard()

    await openTodayBar()
    expect(screen.getByTestId('session-hero')).toBeInTheDocument()
    expect(screen.getByText('Your week')).toBeInTheDocument()
    const overview = await openOverview()
    expect(within(overview).getByTestId('training-calendar')).toBeInTheDocument()
  })

  it('puts the recent-training summary into the coach feed, after the newest ride (ai-trainer-ops#352)', async () => {
    setupStore({
      rideMetricsHistory: [
        makeRide({ activityDate: twoDaysAgo, activityName: 'Older Ride', stravaActivityId: 2 }),
        makeRide({ activityDate: yesterday, activityName: 'Fresh Ride', stravaActivityId: 1 }),
      ],
      riderAssessment: assessmentWithStatus({ trainingStatusLabel: 'On track' }),
    })
    renderDashboard()

    const chat = await screen.findByTestId('ai-chat')
    const summary = await within(chat).findByTestId('summary-message')
    // A coach message, not a card, and only in the feed: beside the coach's
    // mark, in the coach's voice, its label for a screen reader only (owner,
    // 2026-12-03).
    expect(summary).toHaveClass('rounded-tl-sm')
    expect(within(summary.parentElement!).getByText('Your coach:')).toBeInTheDocument()
    expect(within(summary).getByText('A look at your training lately:')).toBeInTheDocument()
    expect(within(summary).getByText('Your recent training summary')).toHaveClass('sr-only')
    expect(screen.getAllByText('Your recent training summary')).toHaveLength(1)
    const fresh = within(chat).getByText('Fresh Ride')
    expect(fresh.compareDocumentPosition(summary) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })

  it('leaves the summary out of the feed when there is nothing to say', async () => {
    setupStore({ riderAssessment: null })
    renderDashboard()
    const chat = await screen.findByTestId('ai-chat')
    expect(within(chat).queryAllByTestId('feed-slot')).toHaveLength(0)
  })
})
