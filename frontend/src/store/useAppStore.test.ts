import { beforeEach, describe, expect, it, vi } from 'vitest'

const {
  mockFetchCurrentUser,
  mockFetchTrainingPlan,
  mockFetchWorkoutLogs,
  mockFetchChatHistory,
  mockFetchCoachMemory,
  mockFetchRaceEvents,
  mockFetchMetricsHistory,
  mockFetchRideMetricsHistory,
  mockFetchWeatherForecast,
  mockPlanTranslations,
} = vi.hoisted(() => ({
  mockFetchCurrentUser: vi.fn(),
  mockFetchTrainingPlan: vi.fn(),
  mockFetchWorkoutLogs: vi.fn(),
  mockFetchChatHistory: vi.fn(),
  mockFetchCoachMemory: vi.fn(),
  mockFetchRaceEvents: vi.fn(),
  mockFetchMetricsHistory: vi.fn(),
  mockFetchRideMetricsHistory: vi.fn(),
  mockFetchWeatherForecast: vi.fn(),
  mockPlanTranslations: vi.fn((): Record<string, string> => ({})),
}))

vi.mock('../services/user', () => ({
  fetchCurrentUser: mockFetchCurrentUser,
  fetchTrainingPlan: mockFetchTrainingPlan,
  // The store reads the plan with its translations (ai-trainer-ops#271); the
  // tests hand it the plan through mockFetchTrainingPlan as before.
  fetchTrainingPlanWithTranslations: async (token: string) => ({
    plan: await mockFetchTrainingPlan(token),
    translations: mockPlanTranslations(),
  }),
  fetchWorkoutLogs: mockFetchWorkoutLogs,
  fetchChatHistory: mockFetchChatHistory,
  fetchCoachMemory: mockFetchCoachMemory,
  fetchRaceEvents: mockFetchRaceEvents,
  fetchMetricsHistory: mockFetchMetricsHistory,
  fetchRideMetricsHistory: mockFetchRideMetricsHistory,
  fetchWeatherForecast: mockFetchWeatherForecast,
}))

import { USER_DATA_LOADS, useAppStore } from './useAppStore'
import type { ChatMessage, RideMetricPoint, WorkoutFeedback, TrainingDay } from './useAppStore'
import { getPlan, getWorkoutLogs, setPlan } from '../queries/plan'
import { getProfile } from '../queries/profile'
import { PLAN_QUERY_KEY } from '../queries/keys'
import { queryClient } from '../lib/queryClient'

const mockFeedback: WorkoutFeedback = {
  actualDurationMinutes: 60,
  perceivedEffort: 3,
  notes: 'Felt good',
  completedAt: '2024-01-15T10:00:00Z',
}

const mockDay: TrainingDay = {
  date: '2024-01-15',
  workoutType: 'endurance',
  title: 'Easy Ride',
  description: '2h easy ride at Z2',
  durationMinutes: 120,
}

beforeEach(() => {
  useAppStore.getState().resetAll()
  vi.clearAllMocks()
  // Weather is additive dashboard context (#495): default it to "nothing known"
  // so every hydration test stays about the data it is actually asserting.
  mockFetchWeatherForecast.mockResolvedValue({ location: null, days: [] })
})

describe('chatHistory actions', () => {
  it('starts with an empty chat history', () => {
    expect(useAppStore.getState().chatHistory).toEqual([])
  })

  it('addChatMessage appends a message to the history', () => {
    const msg: ChatMessage = { role: 'user', content: 'Hello coach!', timestamp: '2024-01-15T09:00:00Z' }
    useAppStore.getState().addChatMessage(msg)
    expect(useAppStore.getState().chatHistory).toHaveLength(1)
    expect(useAppStore.getState().chatHistory[0]).toEqual(msg)
  })

  it('clearChatHistory resets history to empty array', () => {
    const msg: ChatMessage = { role: 'user', content: 'Hi', timestamp: '2024-01-15T09:00:00Z' }
    useAppStore.getState().addChatMessage(msg)
    useAppStore.getState().clearChatHistory()
    expect(useAppStore.getState().chatHistory).toEqual([])
  })
})

describe('ride metric actions', () => {
  it('replaces a ride metric with the updated server copy', () => {
    const ride: RideMetricPoint = {
      stravaActivityId: 42,
      activityDate: '2026-06-18',
      sportType: 'Ride',
      labelOverride: 'Needs work',
    }
    useAppStore.getState().setRideMetricsHistory([ride])

    useAppStore.getState().updateRideMetric({
      ...ride,
      userNote: 'RPE 8/10 | plan match: matched plan',
      labelOverride: 'Solid',
    })

    expect(useAppStore.getState().rideMetricsHistory[0]).toEqual(
      expect.objectContaining({
        stravaActivityId: 42,
        userNote: 'RPE 8/10 | plan match: matched plan',
        labelOverride: 'Solid',
      }),
    )
  })

  it('sets and clears feelLegs without touching other fields', () => {
    const ride: RideMetricPoint = {
      stravaActivityId: 77,
      activityDate: '2026-06-20',
      sportType: 'Ride',
      userNote: 'Chatted with coach',
    }
    useAppStore.getState().setRideMetricsHistory([ride])

    useAppStore.getState().updateRideMetricLegs(77, 'heavy')
    expect(useAppStore.getState().rideMetricsHistory[0]).toEqual(
      expect.objectContaining({
        stravaActivityId: 77,
        feelLegs: 'heavy',
        userNote: 'Chatted with coach',
      }),
    )

    useAppStore.getState().updateRideMetricLegs(77, null)
    expect(useAppStore.getState().rideMetricsHistory[0].feelLegs).toBeNull()
    expect(useAppStore.getState().rideMetricsHistory[0].userNote).toBe('Chatted with coach')
  })
})

describe('coachMemory actions', () => {
  it('starts with empty coach memory', () => {
    expect(useAppStore.getState().coachMemory).toBe('')
  })

  it('setCoachMemory stores the memory string', () => {
    const notes = 'Athlete prefers morning rides.'
    useAppStore.getState().setCoachMemory(notes)
    expect(useAppStore.getState().coachMemory).toBe(notes)
  })
})

describe('resetAll', () => {
  it('resets auth and app state to initial values', () => {
    useAppStore.getState().setAuthToken('token-123')
    useAppStore.getState().setOnboarded(true)
    useAppStore.getState().setCoachMemory('some notes')
    setPlan([mockDay])
    useAppStore.getState().resetAll()

    const state = useAppStore.getState()
    expect(state.authToken).toBeNull()
    expect(state.isOnboarded).toBe(false)
    expect(getPlan()).toEqual([])
    expect(state.coachMemory).toBe('')
    expect(state.raceEvents).toEqual([])
  })
})

describe('loadUserData', () => {
  it('counts as many loads as the progress bar expects (ai-trainer-ops#275)', async () => {
    mockFetchCurrentUser.mockResolvedValue({
      profile: { name: 'Alice', email: 'alice@example.com', bikeType: 'road', trainingGoal: 'general_fitness', followsTrainingPlan: true, fitnessLevel: 'intermediate' },
      isOnboarded: true,
      stravaAnalysisComplete: false,
      stravaAutoSyncEnabled: true,
      intervalsAutoSyncEnabled: true,
      aiProvider: 'openai',
    })
    mockFetchTrainingPlan.mockResolvedValue([])
    mockFetchWorkoutLogs.mockResolvedValue({})
    mockFetchChatHistory.mockResolvedValue([])
    mockFetchCoachMemory.mockResolvedValue('')
    mockFetchRaceEvents.mockResolvedValue([])
    mockFetchMetricsHistory.mockResolvedValue([])
    mockFetchRideMetricsHistory.mockResolvedValue([])
    mockFetchWeatherForecast.mockResolvedValue({ days: [], location: null })
    let most = 0
    const stop = useAppStore.subscribe((state) => {
      most = Math.max(most, state.loadingStep)
    })

    await useAppStore.getState().loadUserData('token-steps')
    stop()

    expect(most).toBe(USER_DATA_LOADS)
  })

  it('puts the plan texts already in the interface language in with the plan (ai-trainer-ops#271)', async () => {
    mockFetchCurrentUser.mockResolvedValue({
      profile: { name: 'Alice', email: 'alice@example.com', bikeType: 'road', trainingGoal: 'general_fitness', followsTrainingPlan: true, fitnessLevel: 'intermediate' },
      isOnboarded: true,
      stravaAnalysisComplete: false,
      stravaAutoSyncEnabled: true,
      intervalsAutoSyncEnabled: true,
      aiProvider: 'openai',
    })
    mockFetchTrainingPlan.mockResolvedValue([mockDay])
    mockPlanTranslations.mockReturnValueOnce({ 'Easy Ride': 'Lockere Ausfahrt' })
    mockFetchWorkoutLogs.mockResolvedValue({})
    mockFetchChatHistory.mockResolvedValue([])
    mockFetchCoachMemory.mockResolvedValue('')
    mockFetchRaceEvents.mockResolvedValue([])
    mockFetchMetricsHistory.mockResolvedValue([])
    mockFetchRideMetricsHistory.mockResolvedValue([])
    // What the store held when the plan arrived: the plan's first render reads it.
    let heldWhenThePlanCame: Record<string, string> | undefined
    const stop = queryClient.getQueryCache().subscribe((event) => {
      if (event.type === 'updated' && event.query.queryKey[0] === PLAN_QUERY_KEY && heldWhenThePlanCame === undefined) {
        heldWhenThePlanCame = { ...useAppStore.getState().planTranslations }
      }
    })

    await useAppStore.getState().loadUserData('token-de')
    stop()

    expect(getPlan()).toEqual([mockDay])
    expect(heldWhenThePlanCame).toEqual({ 'Easy Ride': 'Lockere Ausfahrt' })
  })

  it('loads available data and sets dataLoadWarning when non-critical requests fail', async () => {
    mockFetchCurrentUser.mockResolvedValue({
      profile: { name: 'Alice', email: 'alice@example.com', bikeType: 'road', trainingGoal: 'general_fitness', followsTrainingPlan: true, fitnessLevel: 'intermediate' },
      isOnboarded: true,
      stravaAnalysisComplete: false,
      stravaAutoSyncEnabled: true,
      intervalsAutoSyncEnabled: true,
      aiProvider: 'openai',
    })
    mockFetchTrainingPlan.mockResolvedValue([mockDay])
    mockFetchWorkoutLogs.mockResolvedValue({})
    mockFetchChatHistory.mockRejectedValue(new Error('Network error'))
    mockFetchCoachMemory.mockRejectedValue(new Error('Network error'))
    mockFetchRaceEvents.mockResolvedValue([])
    mockFetchMetricsHistory.mockResolvedValue([])
    mockFetchRideMetricsHistory.mockResolvedValue([])

    await useAppStore.getState().loadUserData('token-123')

    const state = useAppStore.getState()
    // Core profile still loaded
    expect(getProfile()?.email).toBe('alice@example.com')
    expect(getPlan()).toHaveLength(1)
    // Failed slices fall back to empty defaults
    expect(state.chatHistory).toEqual([])
    expect(state.coachMemory).toBe('')
    // Warning is surfaced
    expect(state.dataLoadWarning).toMatch(/chat history/)
    expect(state.dataLoadWarning).toMatch(/coach memory/)
    expect(state.isLoadingUserData).toBe(false)
  })

  it('hydrates store state from backend services and merges workout logs into the plan', async () => {
    mockFetchCurrentUser.mockResolvedValue({
      profile: {
        name: 'Alice',
        email: 'alice@example.com',
        bikeType: 'road',
        trainingGoal: 'general_fitness',
        weeklyHours: 10,
        followsTrainingPlan: true,
        fitnessLevel: 'intermediate',
      },
      isOnboarded: true,
      stravaAnalysisComplete: true,
      stravaAutoSyncEnabled: false,
      intervalsAutoSyncEnabled: false,
      aiProvider: 'openai',
      riderAssessment: { riderType: 'allrounder', notes: 'Strong aerobic base' },
      stravaConnection: { athleteId: 7, athleteName: 'Alice Rider' },
    })
    mockFetchTrainingPlan.mockResolvedValue([mockDay])
    mockFetchWorkoutLogs.mockResolvedValue({ '2024-01-15': mockFeedback })
    mockFetchChatHistory.mockResolvedValue([{ role: 'assistant', content: 'Hi', timestamp: '2024-01-15T09:00:00Z' }])
    mockFetchCoachMemory.mockResolvedValue('Prefers morning rides.')
    mockFetchRaceEvents.mockResolvedValue([
      { id: 'race-1', date: '2024-06-01', startTime: '09:00', distanceKm: 120, elevationM: 1800 },
    ])
    mockFetchMetricsHistory.mockResolvedValue([
      { recordedAt: '2024-01-10T10:00:00Z', ftp: 260, source: 'strava_analysis' },
    ])
    mockFetchRideMetricsHistory.mockResolvedValue([
      { activityDate: '2024-01-10', sportType: 'cycling', tss: 80, ctlAfter: 45.2, atlAfter: 60.1, tsbAfter: -14.9 },
    ])
    mockFetchWeatherForecast.mockResolvedValue({
      location: {
        latitude: 47.99,
        longitude: 7.85,
        label: 'Freiburg',
        source: 'user_set',
        confidence: 1,
        rideCount: 0,
      },
      days: [
        { date: '2024-01-15', condition: 'rain', temperatureMaxC: 9.4, loadFlag: 'rain' },
        { date: '2024-01-16', condition: 'clear', temperatureMaxC: 12.1 },
      ],
    })

    await useAppStore.getState().loadUserData('token-123')

    const state = useAppStore.getState()
    expect(state.authToken).toBe('token-123')
    expect(getProfile()?.email).toBe('alice@example.com')
    expect(getPlan()[0].completed).toBe(true)
    expect(getPlan()[0].feedback).toEqual(mockFeedback)
    expect(state.chatHistory).toHaveLength(1)
    expect(state.coachMemory).toBe('Prefers morning rides.')
    expect(state.raceEvents).toHaveLength(1)
    expect(state.raceEvents[0].distanceKm).toBe(120)
    expect(state.stravaConnection?.athleteName).toBe('Alice Rider')
    expect(state.metricsHistory).toHaveLength(1)
    // Forecast arrives keyed by ISO date so planned days can look themselves up (#495).
    expect(Object.keys(state.weatherForecast)).toEqual(['2024-01-15', '2024-01-16'])
    expect(state.weatherForecast['2024-01-15'].loadFlag).toBe('rain')
    expect(state.homeLocation?.label).toBe('Freiburg')
    expect(state.metricsHistory[0].ftp).toBe(260)
    expect(state.rideMetricsHistory).toHaveLength(1)
    expect(state.rideMetricsHistory[0].ctlAfter).toBe(45.2)
    expect(state.stravaAutoSyncEnabled).toBe(false)
    expect(state.intervalsAutoSyncEnabled).toBe(false)
  })
})

describe('simple setters', () => {
  it('setAuthToken updates the token', () => {
    useAppStore.getState().setAuthToken('tok-xyz')
    expect(useAppStore.getState().authToken).toBe('tok-xyz')
  })

  it('setCoachMemory, setAiProvider and setOnboarded update state', () => {
    useAppStore.getState().setCoachMemory('remember this')
    useAppStore.getState().setAiProvider('gemini')
    useAppStore.getState().setOnboarded(true)
    const s = useAppStore.getState()
    expect(s.coachMemory).toBe('remember this')
    expect(s.aiProvider).toBe('gemini')
    expect(s.isOnboarded).toBe(true)
  })

  it('updates the strava/intervals sync and analysis flags', () => {
    const a = useAppStore.getState()
    a.setStravaAnalysisComplete(true)
    a.setLastStravaActivityId(999)
    a.setStravaAutoSyncEnabled(false)
    a.setIntervalsAnalysisComplete(true)
    a.setLastIntervalsActivityId(42)
    a.setIntervalsAutoSyncEnabled(false)
    const s = useAppStore.getState()
    expect(s.stravaAnalysisComplete).toBe(true)
    expect(s.lastStravaActivityId).toBe(999)
    expect(s.stravaAutoSyncEnabled).toBe(false)
    expect(s.intervalsAnalysisComplete).toBe(true)
    expect(s.lastIntervalsActivityId).toBe(42)
    expect(s.intervalsAutoSyncEnabled).toBe(false)
  })

  it('showWarning leaves a failed load beside it, and clearDataLoadWarning clears both (review of #1068)', () => {
    useAppStore.setState({
      dataLoadWarning: 'Some data failed to load (ride history).',
      dataLoadFailures: ['ride history'],
    })

    useAppStore.getState().showWarning('The conversation could not be cleared. Try again.')

    expect(useAppStore.getState()).toMatchObject({
      dataLoadFailures: ['ride history'],
      notice: 'The conversation could not be cleared. Try again.',
    })
    useAppStore.getState().clearDataLoadWarning()
    expect(useAppStore.getState()).toMatchObject({ dataLoadWarning: null, dataLoadFailures: [], notice: null })
  })

  it('clearDataLoadWarning resets the warning', () => {
    useAppStore.setState({ dataLoadWarning: 'oops' })
    useAppStore.getState().clearDataLoadWarning()
    expect(useAppStore.getState().dataLoadWarning).toBeNull()
  })

  it('setPendingCoachMessage stores and clears the message', () => {
    useAppStore.getState().setPendingCoachMessage('coach says hi')
    expect(useAppStore.getState().pendingCoachMessage).toBe('coach says hi')
    useAppStore.getState().setPendingCoachMessage(null)
    expect(useAppStore.getState().pendingCoachMessage).toBeNull()
  })
})

describe('race event actions', () => {
  const event = (id: string) => ({ id, date: '2026-06-01', distanceKm: 100, elevationM: 1200 }) as never

  it('sets, adds, updates and removes race events', () => {
    const a = useAppStore.getState()
    a.setRaceEvents([event('r1')])
    expect(useAppStore.getState().raceEvents).toHaveLength(1)

    a.addRaceEvent(event('r2'))
    expect(useAppStore.getState().raceEvents.map((e) => e.id)).toEqual(['r1', 'r2'])

    a.updateRaceEvent({ id: 'r1', date: '2026-07-01', distanceKm: 200, elevationM: 2400 } as never)
    expect(useAppStore.getState().raceEvents.find((e) => e.id === 'r1')?.distanceKm).toBe(200)

    a.removeRaceEvent('r1')
    expect(useAppStore.getState().raceEvents.map((e) => e.id)).toEqual(['r2'])
  })
})

describe('updateRideMetricLabel', () => {
  it('sets a label override on the matching ride only', () => {
    const rides: RideMetricPoint[] = [
      { stravaActivityId: 1, activityDate: '2024-05-01', sportType: 'cycling' },
      { stravaActivityId: 2, activityDate: '2024-05-02', sportType: 'cycling' },
    ]
    useAppStore.getState().setRideMetricsHistory(rides)
    useAppStore.getState().updateRideMetricLabel(2, 'Race')

    const history = useAppStore.getState().rideMetricsHistory
    expect(history.find((r) => r.stravaActivityId === 2)?.labelOverride).toBe('Race')
    expect(history.find((r) => r.stravaActivityId === 1)?.labelOverride).toBeUndefined()
  })
})

describe('toggleSidebar (ai-trainer-ops#348)', () => {
  it('flips the rail and remembers it for this browser', () => {
    const initial = useAppStore.getState().sidebarCollapsed
    useAppStore.getState().toggleSidebar()
    expect(useAppStore.getState().sidebarCollapsed).toBe(!initial)
    expect(localStorage.getItem('ai_trainer_sidebar_collapsed')).toBe(String(!initial))
    useAppStore.getState().toggleSidebar()
    expect(localStorage.getItem('ai_trainer_sidebar_collapsed')).toBe(String(initial))
  })

  it.each([
    ['true', false, true],
    ['false', true, false],
    [null, true, true],
    [null, false, false],
  ])('starts from the stored %s, else as a rail on a mid-sized screen (%s)', async (stored, midSized, expected) => {
    vi.resetModules()
    if (stored === null) localStorage.removeItem('ai_trainer_sidebar_collapsed')
    else localStorage.setItem('ai_trainer_sidebar_collapsed', stored)
    vi.stubGlobal('matchMedia', (query: string) => ({ matches: midSized && query.includes('1279px') }))
    const { useAppStore: fresh } = await import('./useAppStore')
    expect(fresh.getState().sidebarCollapsed).toBe(expected)
    vi.unstubAllGlobals()
    localStorage.removeItem('ai_trainer_sidebar_collapsed')
  })

  it('starts full when the screen cannot be asked', async () => {
    vi.resetModules()
    localStorage.removeItem('ai_trainer_sidebar_collapsed')
    vi.stubGlobal('matchMedia', () => {
      throw new Error('no matchMedia')
    })
    const { useAppStore: fresh } = await import('./useAppStore')
    expect(fresh.getState().sidebarCollapsed).toBe(false)
    vi.unstubAllGlobals()
  })
})

describe('toggleExpertMode', () => {
  it('flips the expert-mode flag', () => {
    const initial = useAppStore.getState().isExpertMode
    useAppStore.getState().toggleExpertMode()
    expect(useAppStore.getState().isExpertMode).toBe(!initial)
    useAppStore.getState().toggleExpertMode()
    expect(useAppStore.getState().isExpertMode).toBe(initial)
  })
})

describe('logout', () => {
  it('clears the session back to initial state', () => {
    useAppStore.setState({ authToken: 'tok', isOnboarded: true })
    useAppStore.getState().logout()
    expect(useAppStore.getState().authToken).toBeNull()
    expect(useAppStore.getState().isOnboarded).toBe(false)
  })
})

describe('loadUserData dedupe (ai-trainer-ops#58)', () => {
  it('makes a deduped call wait for the load it joined', async () => {
    let resolveUser!: (value: unknown) => void
    mockFetchCurrentUser.mockReturnValue(new Promise((resolve) => { resolveUser = resolve }))
    mockFetchTrainingPlan.mockResolvedValue([])
    mockFetchWorkoutLogs.mockResolvedValue({})
    mockFetchChatHistory.mockResolvedValue([])
    mockFetchCoachMemory.mockResolvedValue('')
    mockFetchRaceEvents.mockResolvedValue([])
    mockFetchMetricsHistory.mockResolvedValue([])
    mockFetchRideMetricsHistory.mockResolvedValue([])

    // What a sign-in page and App's effect do at the same moment.
    const first = useAppStore.getState().loadUserData('tok-shared')
    let secondSettled = false
    const second = useAppStore.getState().loadUserData('tok-shared').then(() => { secondSettled = true })

    // Still one load, and the joiner is still waiting on it.
    for (let i = 0; i < 5; i++) await Promise.resolve()
    expect(mockFetchCurrentUser).toHaveBeenCalledTimes(1)
    expect(secondSettled).toBe(false)

    resolveUser({
      profile: { name: 'Alice', email: 'alice@example.com', bikeType: 'road', trainingGoal: 'general_fitness', followsTrainingPlan: true, fitnessLevel: 'intermediate' },
      isOnboarded: true,
      stravaAnalysisComplete: false,
      stravaAutoSyncEnabled: true,
      intervalsAutoSyncEnabled: true,
      aiProvider: 'openai',
    })
    await second

    // By the time the joiner continues, the store is filled.
    expect(getProfile()?.email).toBe('alice@example.com')
    expect(useAppStore.getState().isOnboarded).toBe(true)
    await first
  })

  it('does nothing without a token', async () => {
    await useAppStore.getState().loadUserData()

    expect(mockFetchCurrentUser).not.toHaveBeenCalled()
    expect(useAppStore.getState().isLoadingUserData).toBe(false)
  })

  it('does not write a load back over a logout, and keeps the next load deduped', async () => {
    let resolveOld!: (value: unknown) => void
    mockFetchCurrentUser.mockReturnValueOnce(new Promise((resolve) => { resolveOld = resolve }))
    mockFetchCurrentUser.mockReturnValue(new Promise(() => {}))
    mockFetchTrainingPlan.mockResolvedValue([])
    mockFetchWorkoutLogs.mockResolvedValue({})
    mockFetchChatHistory.mockResolvedValue([])
    mockFetchCoachMemory.mockResolvedValue('')
    mockFetchRaceEvents.mockResolvedValue([])
    mockFetchMetricsHistory.mockResolvedValue([])
    mockFetchRideMetricsHistory.mockResolvedValue([])

    const old = useAppStore.getState().loadUserData('tok-old')
    useAppStore.getState().logout()
    void useAppStore.getState().loadUserData('tok-new')

    resolveOld({ profile: { name: 'Stale', email: 'stale@example.com' }, isOnboarded: true })
    await old

    // The old session's profile is not resurrected (#454)...
    expect(useAppStore.getState().authToken).toBe('tok-new')
    expect(getProfile()).toBeNull()
    // ...and its settling did not drop the new load: a joiner still waits.
    let joinerSettled = false
    void useAppStore.getState().loadUserData('tok-new').then(() => { joinerSettled = true })
    for (let i = 0; i < 5; i++) await Promise.resolve()
    expect(joinerSettled).toBe(false)
    expect(mockFetchCurrentUser).toHaveBeenCalledTimes(2)
  })

  it('names every secondary request that failed and falls back to empty data', async () => {
    mockFetchCurrentUser.mockResolvedValue({
      profile: { name: 'Alice', email: 'alice@example.com', bikeType: 'road', trainingGoal: 'general_fitness', followsTrainingPlan: true, fitnessLevel: 'intermediate' },
      isOnboarded: true,
      stravaAnalysisComplete: false,
      stravaAutoSyncEnabled: true,
      intervalsAutoSyncEnabled: true,
      aiProvider: 'openai',
    })
    for (const mock of [
      mockFetchTrainingPlan,
      mockFetchWorkoutLogs,
      mockFetchChatHistory,
      mockFetchCoachMemory,
      mockFetchRaceEvents,
      mockFetchMetricsHistory,
      mockFetchRideMetricsHistory,
    ]) {
      mock.mockRejectedValue(new Error('Network error'))
    }

    await useAppStore.getState().loadUserData('token-123')

    const state = useAppStore.getState()
    expect(state.dataLoadWarning).toBe(
      'Some data failed to load (training plan, workout logs, chat history, coach memory, race events, fitness metrics, ride history).'
    )
    expect(getPlan()).toEqual([])
    expect(getWorkoutLogs()).toEqual({})
    expect(state.raceEvents).toEqual([])
    expect(state.metricsHistory).toEqual([])
    expect(state.rideMetricsHistory).toEqual([])
  })
})

describe('loadUserData auth handling', () => {
  it.each([
    'Token expired',
    // After "sign out everywhere" (#704); the English-words check missed it (ai-trainer-ops#276).
    'Session has been signed out. Please sign in again.',
  ])('clears the session on a 401 from the user endpoint: %s', async (detail) => {
    mockFetchCurrentUser.mockRejectedValue(Object.assign(new Error(detail), { status: 401 }))
    mockFetchTrainingPlan.mockResolvedValue([])
    mockFetchWorkoutLogs.mockResolvedValue({})
    mockFetchChatHistory.mockResolvedValue([])
    mockFetchCoachMemory.mockResolvedValue('')
    mockFetchRaceEvents.mockResolvedValue([])
    mockFetchMetricsHistory.mockResolvedValue([])
    mockFetchRideMetricsHistory.mockResolvedValue([])

    await useAppStore.getState().loadUserData('tok-expired')

    expect(useAppStore.getState().authToken).toBeNull()
    expect(useAppStore.getState().isLoadingUserData).toBe(false)
  })

  it('marks the profile unknown on a non-auth error, keeps the token, and a reload clears it', async () => {
    mockFetchCurrentUser.mockRejectedValueOnce(new Error('Server exploded'))
    mockFetchTrainingPlan.mockResolvedValue([])
    mockFetchWorkoutLogs.mockResolvedValue({})
    mockFetchChatHistory.mockResolvedValue([])
    mockFetchCoachMemory.mockResolvedValue('')
    mockFetchRaceEvents.mockResolvedValue([])
    mockFetchMetricsHistory.mockResolvedValue([])
    mockFetchRideMetricsHistory.mockResolvedValue([])

    await useAppStore.getState().loadUserData('tok-1')

    // Unknown, not "not onboarded" (ai-trainer-ops#118).
    expect(useAppStore.getState().profileLoadFailed).toBe(true)
    expect(useAppStore.getState().authToken).toBe('tok-1')

    mockFetchCurrentUser.mockResolvedValue({ profile: { name: 'Rider', email: 'r@example.com' }, isOnboarded: true })
    await useAppStore.getState().loadUserData('tok-1')

    expect(useAppStore.getState().profileLoadFailed).toBe(false)
    expect(useAppStore.getState().isOnboarded).toBe(true)
  })
})

describe('weather forecast state (#495)', () => {
  const rainDay = {
    date: '2026-08-02',
    condition: 'rain',
    temperatureMaxC: 16.4,
    loadFlag: 'rain',
  }

  it('starts with no forecast and no training location', () => {
    expect(useAppStore.getState().weatherForecast).toEqual({})
    expect(useAppStore.getState().homeLocation).toBeNull()
  })

  it('setWeatherForecast keys the days by ISO date', () => {
    useAppStore.getState().setWeatherForecast([
      { date: '2026-08-01', condition: 'clear', temperatureMaxC: 38.6 },
      rainDay,
    ])

    const forecast = useAppStore.getState().weatherForecast
    expect(Object.keys(forecast)).toEqual(['2026-08-01', '2026-08-02'])
    expect(forecast['2026-08-02']).toEqual(rainDay)
  })

  it('setWeatherForecast replaces the previous outlook rather than merging', () => {
    useAppStore.getState().setWeatherForecast([rainDay])
    useAppStore.getState().setWeatherForecast([
      { date: '2026-08-03', condition: 'snow', temperatureMaxC: -1 },
    ])

    expect(Object.keys(useAppStore.getState().weatherForecast)).toEqual(['2026-08-03'])
  })

  it('setWeatherForecast with no days clears the outlook', () => {
    useAppStore.getState().setWeatherForecast([rainDay])
    useAppStore.getState().setWeatherForecast([])

    expect(useAppStore.getState().weatherForecast).toEqual({})
  })

  it('setHomeLocation stores and clears the training location', () => {
    const location = {
      latitude: 52.52,
      longitude: 13.4,
      label: 'Berlin',
      source: 'user_set',
      confidence: 1,
      rideCount: 0,
    }

    useAppStore.getState().setHomeLocation(location)
    expect(useAppStore.getState().homeLocation).toEqual(location)

    useAppStore.getState().setHomeLocation(null)
    expect(useAppStore.getState().homeLocation).toBeNull()
  })

  it('a failed forecast lookup leaves the dashboard usable and warns about nothing', async () => {
    // Weather is decoration on top of the plan, not data the dashboard needs, so
    // a forecast outage must stay silent instead of nagging (#495).
    mockFetchCurrentUser.mockResolvedValue({
      profile: {
        name: 'Alice',
        email: 'alice@example.com',
        bikeType: 'road',
        trainingGoal: 'general_fitness',
        weeklyHours: 10,
        followsTrainingPlan: true,
        fitnessLevel: 'intermediate',
      },
      isOnboarded: true,
      stravaAnalysisComplete: true,
      stravaAutoSyncEnabled: true,
      intervalsAutoSyncEnabled: true,
      aiProvider: 'openai',
      riderAssessment: null,
      stravaConnection: null,
    })
    mockFetchTrainingPlan.mockResolvedValue([mockDay])
    mockFetchWorkoutLogs.mockResolvedValue({})
    mockFetchChatHistory.mockResolvedValue([])
    mockFetchCoachMemory.mockResolvedValue('')
    mockFetchRaceEvents.mockResolvedValue([])
    mockFetchMetricsHistory.mockResolvedValue([])
    mockFetchRideMetricsHistory.mockResolvedValue([])
    mockFetchWeatherForecast.mockRejectedValue(new Error('Open-Meteo down'))

    await useAppStore.getState().loadUserData('token-123')

    const state = useAppStore.getState()
    expect(state.weatherForecast).toEqual({})
    expect(state.homeLocation).toBeNull()
    expect(getPlan()).toHaveLength(1)
    expect(state.dataLoadWarning).toBeNull()
  })
})
