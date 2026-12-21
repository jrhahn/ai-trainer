import { beforeEach, describe, expect, it, vi } from 'vitest'

const mockApiFetch = vi.hoisted(() => vi.fn())
vi.mock('./api', () => ({
  API_BASE: '/api/v1',
  apiFetch: mockApiFetch,
  LONG_REQUEST_TIMEOUT_MS: 300_000,
  authHeaders: (token: string) => ({ Authorization: `Bearer ${token}` }),
}))

import {
  fetchCoachReviewConsent,
  fetchCoachTimeline,
  updateCoachReviewConsent,
  fetchCurrentUser,
  fetchHomeLocation,
  fetchWeatherForecast,
  saveHomeLocation,
  updateCurrentUser,
  fetchTrainingPlan,
  fetchTrainingPlanWithTranslations,
  fetchWorkoutLogs,
  saveTrainingPlan,
  saveWorkoutLog,
  fetchRaceEvents,
  createRaceEvent,
  updateRaceEventRemote,
  deleteRaceEventRemote,
  removeGoalRemote,
  clearProfileRaceRemote,
  fetchChatHistory,
  clearChatHistoryRemote,
  fetchCoachMemory,
  fetchAthleteMemoryFacts,
  updateAthleteMemoryFact,
  confirmAthleteMemoryFact,
  deleteAthleteMemoryFact,
  fetchAthleteInquiries,
  answerAthleteInquiry,
  dismissAthleteInquiry,
  fetchAthleteOpenQuestions,
  updateAthleteOpenQuestion,
  answerAthleteOpenQuestion,
  dismissAthleteOpenQuestion,
  deleteAthleteOpenQuestion,
  fetchValidationExperiments,
  updateValidationExperiment,
  completeValidationExperiment,
  dismissValidationExperiment,
  deleteValidationExperiment,
  deleteCurrentUser,
  addManualActivity,
  deleteManualActivity,
  updateManualActivity,
  exportAccountData,
  recalculateMetrics,
  estimateFTP,
  uploadFitFiles,
  fetchMemoryPrivacySettings,
  updateMemoryPrivacySettings,
  clearAllMemory,
  exportMemory,
  fetchAIKeyStatus,
  saveAIKey,
  deleteAIKey,
  testAIKey,
  fetchMetricsHistory,
  fetchRideMetricsHistory,
  fetchPlanHistory,
  fetchPlanHistoryStats,
  fetchAthleteModel,
  saveAthleteModel,
} from './user'
import type { TrainingDay } from '../types/domain'

function makeDay(date: string): TrainingDay {
  return {
    date,
    workoutType: 'endurance',
    title: 'Easy Ride',
    description: 'Z2 ride',
    durationMinutes: 90,
  }
}

beforeEach(() => {
  vi.clearAllMocks()
  vi.stubGlobal('fetch', vi.fn())
})

describe('fetchCurrentUser', () => {
  it('offers no direct Strava connection in milestone 1, whatever the server says (ai-trainer-ops#391 U6)', async () => {
    const base = { id: 'user-1', email: 'a@example.com', name: 'A', isOnboarded: true, riderAssessment: null, stravaConnection: null }
    mockApiFetch.mockResolvedValueOnce({ ...base, stravaAvailable: false })
    expect((await fetchCurrentUser('tok')).stravaAvailable).toBe(false)

    mockApiFetch.mockResolvedValueOnce({ ...base, stravaAvailable: true })
    expect((await fetchCurrentUser('tok')).stravaAvailable).toBe(false)

    mockApiFetch.mockResolvedValueOnce(base)
    expect((await fetchCurrentUser('tok')).stravaAvailable).toBe(false)
  })

  it('defaults a missing provider to Gemini, the one the deployment runs (ai-trainer-ops#42)', async () => {
    mockApiFetch.mockResolvedValue({
      id: 'user-1',
      email: 'alice@example.com',
      name: 'Alice',
      isOnboarded: false,
      riderAssessment: null,
      stravaConnection: null,
    })

    const result = await fetchCurrentUser('tok-123')

    expect(result.aiProvider).toBe('gemini')
  })

  it('reads an unknown heart rate or FTP, which the backend sends as null, as not set (ai-trainer-ops#276)', async () => {
    mockApiFetch.mockResolvedValue({
      id: 'user-1',
      email: 'alice@example.com',
      isOnboarded: true,
      stravaAnalysisComplete: false,
      maxHeartRate: null,
      restingHeartRate: null,
      currentFTP: null,
    })

    const { profile } = await fetchCurrentUser('tok-123')

    expect(profile.maxHeartRate).toBeUndefined()
    expect(profile.restingHeartRate).toBeUndefined()
    expect(profile.currentFTP).toBeUndefined()
  })

  it('maps backend response fields to the frontend profile shape', async () => {
    mockApiFetch.mockResolvedValue({
      id: 'user-1',
      email: 'alice@example.com',
      name: 'Alice',
      isOnboarded: true,
      stravaAnalysisComplete: false,
      lastStravaActivityId: null,
      stravaAutoSyncEnabled: false,
      intervalsAutoSyncEnabled: false,
      bikeType: 'road',
      trainingGoal: 'general_fitness',
      weeklyHours: 10,
      followsTrainingPlan: true,
      fitnessLevel: 'intermediate',
      consumedTokens: 12345,
      aiProvider: 'openai',
      riderAssessment: null,
      stravaConnection: null,
    })

    const result = await fetchCurrentUser('tok-123')

    expect(result.profile.name).toBe('Alice')
    expect(result.profile.email).toBe('alice@example.com')
    expect(result.profile.bikeType).toBe('road')
    expect(result.profile.consumedTokens).toBe(12345)
    expect(result.isOnboarded).toBe(true)
    expect(result.aiProvider).toBe('openai')
    expect(result.riderAssessment).toBeNull()
    expect(result.stravaConnection).toBeNull()
    expect(result.stravaAutoSyncEnabled).toBe(false)
    expect(result.intervalsAutoSyncEnabled).toBe(false)
    expect(mockApiFetch).toHaveBeenCalledWith('/users/me', { token: 'tok-123' })
  })

  it('applies default values for optional fields', async () => {
    mockApiFetch.mockResolvedValue({
      id: 'user-2',
      email: 'bob@example.com',
      isOnboarded: false,
      stravaAnalysisComplete: false,
      followsTrainingPlan: false,
      consumedTokens: 0,
      aiProvider: 'gemini',
    })

    const result = await fetchCurrentUser('tok-456')

    expect(result.profile.name).toBe('')
    expect(result.profile.bikeType).toBe('road')
    expect(result.profile.trainingGoal).toBe('general_fitness')
    // Not 8: weeklyHours is a ceiling for the planner now (ai-trainer-ops#43), so an unstated value stays unstated.
    expect(result.profile.weeklyHours).toBeUndefined()
    expect(result.profile.consumedTokens).toBe(0)
    // Not 'intermediate': a level nobody picked was shown and told to the coach (ai-trainer-ops#214).
    expect(result.profile.fitnessLevel).toBeNull()
    expect(result.lastStravaActivityId).toBeNull()
    expect(result.stravaAutoSyncEnabled).toBe(true)
    expect(result.intervalsAutoSyncEnabled).toBe(true)
  })

  it('normalizes retired training goals to general fitness', async () => {
    const retiredGoal = 'ftp' + '_improvement'
    mockApiFetch.mockResolvedValue({
      id: 'user-3',
      email: 'legacy@example.com',
      isOnboarded: true,
      stravaAnalysisComplete: false,
      followsTrainingPlan: false,
      trainingGoal: retiredGoal,
      aiProvider: 'openai',
    })

    const result = await fetchCurrentUser('tok-legacy')

    expect(result.profile.trainingGoal).toBe('general_fitness')
  })

  it('keeps the health goal (ai-trainer-ops#182)', async () => {
    mockApiFetch.mockResolvedValue({ id: 'user-4', email: 'werner@example.com', trainingGoal: 'health' })

    const result = await fetchCurrentUser('tok-health')

    expect(result.profile.trainingGoal).toBe('health')
  })
})

describe('updateCurrentUser', () => {
  it('sends the Strava auto-sync preference to the backend', async () => {
    mockApiFetch
      .mockResolvedValueOnce({})
      .mockResolvedValueOnce({
        id: 'user-1',
        email: 'alice@example.com',
        isOnboarded: true,
        stravaAnalysisComplete: true,
        stravaAutoSyncEnabled: false,
        intervalsAutoSyncEnabled: false,
        followsTrainingPlan: true,
        consumedTokens: 0,
        aiProvider: 'openai',
      })

    await updateCurrentUser('tok-123', { stravaAutoSyncEnabled: false, intervalsAutoSyncEnabled: false })

    expect(mockApiFetch).toHaveBeenNthCalledWith(1, '/users/me', {
      token: 'tok-123',
      method: 'PUT',
      body: expect.objectContaining({
        stravaAutoSyncEnabled: false,
        intervalsAutoSyncEnabled: false,
      }),
    })
  })

  it('sends a removed body weight as null, and none when it is not edited (ai-trainer-ops#188)', async () => {
    mockApiFetch.mockResolvedValue({ id: 'user-1', email: 'alice@example.com', weightKg: 62 })
    const sentWeight = () => (mockApiFetch.mock.calls[0][1] as { body: Record<string, unknown> }).body.weightKg

    await updateCurrentUser('tok-123', { weightKg: null })
    expect(sentWeight()).toBeNull()

    mockApiFetch.mockClear()
    const loaded = await updateCurrentUser('tok-123', { weeklyHours: 6 })
    expect(sentWeight()).toBeUndefined()
    expect(loaded.profile.weightKg).toBe(62)
  })

  it('sends a removed birth year as null, and none when it is not edited (ai-trainer-ops#182)', async () => {
    mockApiFetch.mockResolvedValue({ id: 'user-1', email: 'alice@example.com', birthYear: 1958 })
    const sent = () => (mockApiFetch.mock.calls[0][1] as { body: Record<string, unknown> }).body.birthYear

    await updateCurrentUser('tok-123', { birthYear: null })
    expect(sent()).toBeNull()

    mockApiFetch.mockClear()
    const loaded = await updateCurrentUser('tok-123', { weeklyHours: 6 })
    expect(sent()).toBeUndefined()
    expect(loaded.profile.birthYear).toBe(1958)
  })

  it('gives finishing onboarding the long timeout, and other updates the default (ai-trainer-ops#338)', async () => {
    mockApiFetch.mockResolvedValue({ id: 'user-1', email: 'alice@example.com' })
    const options = () => mockApiFetch.mock.calls[0][1] as { timeoutMs?: number }

    await updateCurrentUser('tok-123', { isOnboarded: true })
    expect(options().timeoutMs).toBe(300_000)

    mockApiFetch.mockClear()
    await updateCurrentUser('tok-123', { weeklyHours: 6 })
    expect(options().timeoutMs).toBeUndefined()
  })
})

describe('fetchTrainingPlan', () => {
  it('returns the plan array from the backend', async () => {
    const day = makeDay('2024-05-01')
    mockApiFetch.mockResolvedValue({ plan: [day] })

    const result = await fetchTrainingPlan('tok-123')

    expect(result).toHaveLength(1)
    expect(result[0].date).toBe('2024-05-01')
  })
})

describe('fetchTrainingPlanWithTranslations', () => {
  it('returns the plan with the texts already translated (ai-trainer-ops#271)', async () => {
    const day = makeDay('2024-05-01')
    mockApiFetch.mockResolvedValue({ plan: [day], translations: { 'Rest day': 'Ruhetag' } })

    const result = await fetchTrainingPlanWithTranslations('tok-123')

    expect(mockApiFetch).toHaveBeenCalledWith('/users/me/plan', { token: 'tok-123' })
    expect(result).toEqual({ plan: [day], translations: { 'Rest day': 'Ruhetag' } })
  })

  it('reads a server without translations as none', async () => {
    mockApiFetch.mockResolvedValue({ plan: [] })

    expect(await fetchTrainingPlanWithTranslations('tok-123')).toEqual({ plan: [], translations: {} })
  })
})

describe('saveTrainingPlan', () => {
  it('posts the plan and returns the saved plan', async () => {
    const day = makeDay('2024-05-01')
    mockApiFetch.mockResolvedValue({ plan: [day] })

    const result = await saveTrainingPlan('tok-123', [day])

    expect(result).toHaveLength(1)
    expect(mockApiFetch).toHaveBeenCalledWith('/users/me/plan', {
      token: 'tok-123',
      method: 'PUT',
      body: { plan: [day] },
    })
  })
})

describe('athlete model (#384)', () => {
  it('fetches the long-term athlete model', async () => {
    const model = {
      ftpWatts: 260,
      vo2max: 58,
      pacingQuality: 'even',
      recoveryAbility: '',
      thresholdDurability: 'holds 30 min',
      heatTolerance: '',
      preferredTrainingStyle: 'intervals',
      strengths: ['threshold'],
      summary: 'Durable rider.',
      confidence: 0.7,
      updatedAt: '2026-07-10T00:00:00Z',
    }
    mockApiFetch.mockResolvedValue(model)

    const result = await fetchAthleteModel('tok-123')

    expect(result.ftpWatts).toBe(260)
    expect(mockApiFetch).toHaveBeenCalledWith('/users/me/athlete-model', {
      token: 'tok-123',
    })
  })

  it('PUTs athlete edits without coach-owned fields', async () => {
    const edit = {
      ftpWatts: 265,
      vo2max: null,
      pacingQuality: 'even',
      recoveryAbility: '',
      thresholdDurability: '',
      heatTolerance: '',
      preferredTrainingStyle: '',
      strengths: ['climbing'],
      summary: 'edited',
    }
    mockApiFetch.mockResolvedValue({ ...edit, confidence: 0.5, updatedAt: null })

    await saveAthleteModel('tok-123', edit)

    expect(mockApiFetch).toHaveBeenCalledWith('/users/me/athlete-model', {
      token: 'tok-123',
      method: 'PUT',
      body: edit,
    })
  })
})

describe('fetchPlanHistory', () => {
  it('returns the entries array', async () => {
    mockApiFetch.mockResolvedValue({
      entries: [{ id: 'h1', date: '2026-05-01', source: 'coach_chat', applied: true }],
      total: 1,
    })

    const result = await fetchPlanHistory('tok-123')

    expect(result).toHaveLength(1)
    expect(result[0].source).toBe('coach_chat')
    expect(mockApiFetch).toHaveBeenCalledWith('/users/me/plan-history', { token: 'tok-123' })
  })

  it('appends an encoded date query when provided', async () => {
    mockApiFetch.mockResolvedValue({ entries: [], total: 0 })

    await fetchPlanHistory('tok-123', '2026-05-01')

    expect(mockApiFetch).toHaveBeenCalledWith('/users/me/plan-history?date=2026-05-01', {
      token: 'tok-123',
    })
  })
})

describe('fetchPlanHistoryStats', () => {
  it('returns the stats object', async () => {
    mockApiFetch.mockResolvedValue({
      bySource: { coach_chat: 2 },
      appliedCount: 2,
      blockedCount: 1,
      mostChangedDates: [{ date: '2026-05-01', count: 2 }],
      total: 3,
    })

    const result = await fetchPlanHistoryStats('tok-123')

    expect(result.total).toBe(3)
    expect(mockApiFetch).toHaveBeenCalledWith('/users/me/plan-history/stats', { token: 'tok-123' })
  })
})

describe('fetchWorkoutLogs', () => {
  it('returns workout logs keyed by date', async () => {
    const logs = {
      '2024-05-01': {
        actualDurationMinutes: 60,
        perceivedEffort: 3 as const,
        notes: '',
        completedAt: '2024-05-01T10:00:00Z',
      },
    }
    mockApiFetch.mockResolvedValue(logs)

    const result = await fetchWorkoutLogs('tok-123')

    expect(result['2024-05-01'].actualDurationMinutes).toBe(60)
  })
})

describe('saveWorkoutLog', () => {
  it('posts the workout feedback for the given date', async () => {
    mockApiFetch.mockResolvedValue(undefined)

    await saveWorkoutLog('tok-123', '2024-05-01', {
      actualDurationMinutes: 90,
      perceivedEffort: 4,
      notes: 'Good session',
      completedAt: '2024-05-01T10:00:00Z',
    })

    expect(mockApiFetch).toHaveBeenCalledWith('/users/me/workouts/2024-05-01', {
      token: 'tok-123',
      method: 'POST',
      body: expect.objectContaining({ feedback: expect.anything() }),
    })
  })
})

describe('race events', () => {
  it('fetches race events from the backend envelope', async () => {
    mockApiFetch.mockResolvedValue({
      events: [{ id: 'race-1', date: '2026-06-01', distanceKm: 120, elevationM: 1800 }],
    })

    const result = await fetchRaceEvents('tok-123')

    expect(result).toHaveLength(1)
    expect(result[0].distanceKm).toBe(120)
    expect(mockApiFetch).toHaveBeenCalledWith('/users/me/race-events', { token: 'tok-123' })
  })

  it('creates a race event', async () => {
    const event = { id: 'race-1', date: '2026-06-01', startTime: null, distanceKm: 120, elevationM: 1800 }
    mockApiFetch.mockResolvedValue(event)

    const result = await createRaceEvent('tok-123', {
      date: '2026-06-01',
      startTime: null,
      distanceKm: 120,
      elevationM: 1800,
    })

    expect(result).toEqual(event)
    expect(mockApiFetch).toHaveBeenCalledWith('/users/me/race-events', {
      token: 'tok-123',
      method: 'POST',
      body: {
        date: '2026-06-01',
        startTime: null,
        distanceKm: 120,
        elevationM: 1800,
      },
    })
  })

  it('updates and deletes a race event', async () => {
    mockApiFetch.mockResolvedValueOnce({
      id: 'race-1',
      date: '2026-06-02',
      startTime: '09:00',
      distanceKm: 130,
      elevationM: 2000,
    })
    mockApiFetch.mockResolvedValueOnce(undefined)

    await updateRaceEventRemote('tok-123', 'race-1', {
      date: '2026-06-02',
      startTime: '09:00',
      distanceKm: 130,
      elevationM: 2000,
    })
    await deleteRaceEventRemote('tok-123', 'race-1')

    expect(mockApiFetch).toHaveBeenNthCalledWith(1, '/users/me/race-events/race-1', {
      token: 'tok-123',
      method: 'PUT',
      body: {
        date: '2026-06-02',
        startTime: '09:00',
        distanceKm: 130,
        elevationM: 2000,
      },
    })
    expect(mockApiFetch).toHaveBeenNthCalledWith(2, '/users/me/race-events/race-1', {
      token: 'tok-123',
      method: 'DELETE',
    })
  })
})

describe('fetchChatHistory', () => {
  it('returns the list of chat messages', async () => {
    mockApiFetch.mockResolvedValue({
      messages: [{ role: 'user', content: 'Hello', timestamp: '2024-05-01T09:00:00Z' }],
    })

    const result = await fetchChatHistory('tok-123')

    expect(result).toHaveLength(1)
    expect(result[0].content).toBe('Hello')
  })
})

describe('clearChatHistoryRemote', () => {
  it('calls DELETE on the chat endpoint', async () => {
    mockApiFetch.mockResolvedValue(undefined)

    await clearChatHistoryRemote('tok-123')

    expect(mockApiFetch).toHaveBeenCalledWith('/users/me/chat', {
      token: 'tok-123',
      method: 'DELETE',
    })
  })
})

describe('fetchCoachMemory', () => {
  it('returns the memory string from the backend', async () => {
    mockApiFetch.mockResolvedValue({ memory: 'Athlete prefers morning rides.' })

    const result = await fetchCoachMemory('tok-123')

    expect(result).toBe('Athlete prefers morning rides.')
  })
})

describe('athlete memory facts', () => {
  it('fetches the list and returns the facts array', async () => {
    const fact = { id: 'f1', fact: 'Likes hills', category: 'preference' }
    mockApiFetch.mockResolvedValue({ facts: [fact] })

    const result = await fetchAthleteMemoryFacts('tok-123')

    expect(result).toEqual([fact])
    expect(mockApiFetch).toHaveBeenCalledWith('/users/me/athlete-memory-facts', {
      token: 'tok-123',
    })
  })

  it('patches a correction', async () => {
    mockApiFetch.mockResolvedValue({ id: 'f1', fact: 'Likes long climbs' })

    await updateAthleteMemoryFact('tok-123', 'f1', { fact: 'Likes long climbs' })

    expect(mockApiFetch).toHaveBeenCalledWith('/users/me/athlete-memory-facts/f1', {
      token: 'tok-123',
      method: 'PATCH',
      body: { fact: 'Likes long climbs' },
    })
  })

  it('confirms a fact by setting user_confirmed status', async () => {
    mockApiFetch.mockResolvedValue({ id: 'f1', status: 'user_confirmed' })

    await confirmAthleteMemoryFact('tok-123', 'f1')

    expect(mockApiFetch).toHaveBeenCalledWith('/users/me/athlete-memory-facts/f1', {
      token: 'tok-123',
      method: 'PATCH',
      body: { status: 'user_confirmed' },
    })
  })

  it('deletes a fact', async () => {
    mockApiFetch.mockResolvedValue(undefined)

    await deleteAthleteMemoryFact('tok-123', 'f1')

    expect(mockApiFetch).toHaveBeenCalledWith('/users/me/athlete-memory-facts/f1', {
      token: 'tok-123',
      method: 'DELETE',
    })
  })
})

describe('validation experiments', () => {
  it('fetches the list and returns the experiments array', async () => {
    const experiment = {
      id: 'exp-1',
      protocol: 'Perform a 30-minute threshold test.',
    }
    mockApiFetch.mockResolvedValue({ experiments: [experiment] })

    const result = await fetchValidationExperiments('tok-123')

    expect(result).toEqual([experiment])
    expect(mockApiFetch).toHaveBeenCalledWith('/users/me/validation-experiments', {
      token: 'tok-123',
    })
  })

  it('patches an edit', async () => {
    mockApiFetch.mockResolvedValue({ id: 'exp-1', protocol: 'Shorter recoveries' })

    await updateValidationExperiment('tok-123', 'exp-1', {
      protocol: 'Shorter recoveries',
    })

    expect(mockApiFetch).toHaveBeenCalledWith(
      '/users/me/validation-experiments/exp-1',
      {
        token: 'tok-123',
        method: 'PATCH',
        body: { protocol: 'Shorter recoveries' },
      },
    )
  })

  it('completes an experiment by setting completed status', async () => {
    mockApiFetch.mockResolvedValue({ id: 'exp-1', status: 'completed' })

    await completeValidationExperiment('tok-123', 'exp-1')

    expect(mockApiFetch).toHaveBeenCalledWith(
      '/users/me/validation-experiments/exp-1',
      {
        token: 'tok-123',
        method: 'PATCH',
        body: { status: 'completed' },
      },
    )
  })

  it('dismisses an experiment by setting dismissed status', async () => {
    mockApiFetch.mockResolvedValue({ id: 'exp-1', status: 'dismissed' })

    await dismissValidationExperiment('tok-123', 'exp-1')

    expect(mockApiFetch).toHaveBeenCalledWith(
      '/users/me/validation-experiments/exp-1',
      {
        token: 'tok-123',
        method: 'PATCH',
        body: { status: 'dismissed' },
      },
    )
  })

  it('deletes an experiment', async () => {
    mockApiFetch.mockResolvedValue(undefined)

    await deleteValidationExperiment('tok-123', 'exp-1')

    expect(mockApiFetch).toHaveBeenCalledWith(
      '/users/me/validation-experiments/exp-1',
      {
        token: 'tok-123',
        method: 'DELETE',
      },
    )
  })
})

describe('open questions (#385)', () => {
  it('fetches the list and returns the openQuestions array', async () => {
    const question = { id: 'oq-1', question: 'Is FTP underestimated?' }
    mockApiFetch.mockResolvedValue({ openQuestions: [question] })

    const result = await fetchAthleteOpenQuestions('tok-123')

    expect(result).toEqual([question])
    expect(mockApiFetch).toHaveBeenCalledWith('/users/me/open-questions', {
      token: 'tok-123',
    })
  })

  it('patches an edit', async () => {
    mockApiFetch.mockResolvedValue({ id: 'oq-1', needs: 'Threshold test' })

    await updateAthleteOpenQuestion('tok-123', 'oq-1', { needs: 'Threshold test' })

    expect(mockApiFetch).toHaveBeenCalledWith('/users/me/open-questions/oq-1', {
      token: 'tok-123',
      method: 'PATCH',
      body: { needs: 'Threshold test' },
    })
  })

  it('answers a question by setting answered status', async () => {
    mockApiFetch.mockResolvedValue({ id: 'oq-1', status: 'answered' })

    await answerAthleteOpenQuestion('tok-123', 'oq-1')

    expect(mockApiFetch).toHaveBeenCalledWith('/users/me/open-questions/oq-1', {
      token: 'tok-123',
      method: 'PATCH',
      body: { status: 'answered' },
    })
  })

  it('dismisses a question by setting dismissed status', async () => {
    mockApiFetch.mockResolvedValue({ id: 'oq-1', status: 'dismissed' })

    await dismissAthleteOpenQuestion('tok-123', 'oq-1')

    expect(mockApiFetch).toHaveBeenCalledWith('/users/me/open-questions/oq-1', {
      token: 'tok-123',
      method: 'PATCH',
      body: { status: 'dismissed' },
    })
  })

  it('deletes a question', async () => {
    mockApiFetch.mockResolvedValue(undefined)

    await deleteAthleteOpenQuestion('tok-123', 'oq-1')

    expect(mockApiFetch).toHaveBeenCalledWith('/users/me/open-questions/oq-1', {
      token: 'tok-123',
      method: 'DELETE',
    })
  })
})

describe('deleteCurrentUser', () => {
  it('calls DELETE on the user endpoint', async () => {
    mockApiFetch.mockResolvedValue(undefined)

    await deleteCurrentUser('tok-123', 'Str0ng!Pass')

    expect(mockApiFetch).toHaveBeenCalledWith('/users/me', {
      token: 'tok-123',
      method: 'DELETE',
      body: { password: 'Str0ng!Pass' },
    })
  })
})

describe('exportAccountData', () => {
  it('GETs the whole-account export', async () => {
    mockApiFetch.mockResolvedValue({ format: 'ai-trainer-account-export' })

    const result = await exportAccountData('tok-123')

    expect(result).toEqual({ format: 'ai-trainer-account-export' })
    expect(mockApiFetch).toHaveBeenCalledWith('/users/me/export', { token: 'tok-123' })
  })
})

describe('recalculateMetrics', () => {
  it('posts to /users/me/recalculate-metrics without an FTP override', async () => {
    mockApiFetch.mockResolvedValue({ updated: 15, ftpUsed: 250 })

    const result = await recalculateMetrics('tok-123')

    expect(result).toEqual({ updated: 15, ftpUsed: 250 })
    expect(mockApiFetch).toHaveBeenCalledWith('/users/me/recalculate-metrics', {
      token: 'tok-123',
      method: 'POST',
      body: { ftpOverride: null },
    })
  })

  it('includes the FTP override when provided', async () => {
    mockApiFetch.mockResolvedValue({ updated: 20, ftpUsed: 270 })

    const result = await recalculateMetrics('tok-123', 270)

    expect(result).toEqual({ updated: 20, ftpUsed: 270 })
    expect(mockApiFetch).toHaveBeenCalledWith('/users/me/recalculate-metrics', {
      token: 'tok-123',
      method: 'POST',
      body: { ftpOverride: 270 },
    })
  })
})

describe('estimateFTP', () => {
  it('posts maxHeartRate and returns the estimate', async () => {
    mockApiFetch.mockResolvedValue({ estimatedFTP: 248, source: 'ftp_estimation' })

    const result = await estimateFTP('tok-123', { maxHeartRate: 185 })

    expect(result).toEqual({ estimatedFTP: 248, source: 'ftp_estimation' })
    expect(mockApiFetch).toHaveBeenCalledWith('/users/me/estimate-ftp', {
      token: 'tok-123',
      method: 'POST',
      body: { maxHeartRate: 185, restingHeartRate: null },
    })
  })

  it('sends null for omitted maxHeartRate', async () => {
    mockApiFetch.mockResolvedValue({ estimatedFTP: null, source: 'none' })

    const result = await estimateFTP('tok-123', {})

    expect(result.estimatedFTP).toBeNull()
    expect(result.source).toBe('none')
    expect(mockApiFetch).toHaveBeenCalledWith('/users/me/estimate-ftp', {
      token: 'tok-123',
      method: 'POST',
      body: { maxHeartRate: null, restingHeartRate: null },
    })
  })
})

describe('fit uploads', () => {
  it('posts multiple files to the bulk upload endpoint, through apiFetch (ai-trainer-ops#276)', async () => {
    mockApiFetch.mockResolvedValue({
      status: 'partial',
      total: 2,
      imported: 1,
      skipped: 1,
      failed: 0,
      files: [
        { filename: 'one.fit', status: 'imported', message: 'Imported FIT activity' },
        { filename: 'two.fit', status: 'skipped', message: 'Already imported' },
      ],
    })

    const result = await uploadFitFiles('tok-fit', [
      new File(['one'], 'one.fit'),
      new File(['two'], 'two.fit'),
    ])

    expect(result.imported).toBe(1)
    expect(result.skipped).toBe(1)
    expect(mockApiFetch).toHaveBeenCalledWith('/users/me/upload-fit/bulk', {
      token: 'tok-fit',
      method: 'POST',
      body: expect.any(FormData),
    })
    const { body } = mockApiFetch.mock.calls[0][1] as { body: FormData }
    expect(body.getAll('files')).toHaveLength(2)
  })

  it('tells the server not to learn from a part that is not the last (ai-trainer-ops#301)', async () => {
    mockApiFetch.mockResolvedValue({ status: 'ok', total: 1, imported: 1, skipped: 0, failed: 0, files: [] })

    await uploadFitFiles('tok-fit', [new File(['one'], 'one.fit')], false)

    expect(mockApiFetch).toHaveBeenCalledWith('/users/me/upload-fit/bulk?learn=false', {
      token: 'tok-fit',
      method: 'POST',
      body: expect.any(FormData),
    })
  })
})

describe('setRideLegs', () => {
  it('patches the ride-feedback endpoint with the legs rating', async () => {
    mockApiFetch.mockResolvedValue({
      stravaActivityId: 9001,
      ride: { stravaActivityId: 9001, feelLegs: 'heavy' },
    })

    const { setRideLegs } = await import('./user')
    const result = await setRideLegs('tok-abc', 9001, 'heavy')

    expect(result.stravaActivityId).toBe(9001)
    expect(result.ride?.feelLegs).toBe('heavy')
    expect(mockApiFetch).toHaveBeenCalledWith('/users/me/ride-feedback/9001', {
      token: 'tok-abc',
      method: 'PATCH',
      body: { legs: 'heavy', externalActivityId: null },
    })
  })

  it('sends null to clear the legs rating', async () => {
    mockApiFetch.mockResolvedValue({
      stravaActivityId: 9002,
      ride: { stravaActivityId: 9002, feelLegs: null },
    })

    const { setRideLegs } = await import('./user')
    await setRideLegs('tok-abc', 9002, null)

    expect(mockApiFetch).toHaveBeenCalledWith('/users/me/ride-feedback/9002', {
      token: 'tok-abc',
      method: 'PATCH',
      body: { legs: null, externalActivityId: null },
    })
  })

  it('sends the precision-safe external id for intervals rides (#441)', async () => {
    mockApiFetch.mockResolvedValue({
      stravaActivityId: 9003,
      ride: { stravaActivityId: 9003, feelLegs: 'fresh' },
    })

    const { setRideLegs } = await import('./user')
    await setRideLegs('tok-abc', 9003, 'fresh', 'i84213307')

    expect(mockApiFetch).toHaveBeenCalledWith('/users/me/ride-feedback/9003', {
      token: 'tok-abc',
      method: 'PATCH',
      body: { legs: 'fresh', externalActivityId: 'i84213307' },
    })
  })
})

describe('answerRidePurpose', () => {
  it("patches the ride with the athlete's answer", async () => {
    mockApiFetch.mockResolvedValue({
      stravaActivityId: 9101,
      ride: { stravaActivityId: 9101, ridePurpose: 'interval_threshold' },
    })

    const { answerRidePurpose } = await import('./user')
    const result = await answerRidePurpose('tok-abc', 9101, 'interval_threshold')

    expect(result.ride?.ridePurpose).toBe('interval_threshold')
    expect(mockApiFetch).toHaveBeenCalledWith('/users/me/ride-purpose/9101', {
      token: 'tok-abc',
      method: 'PATCH',
      body: { purpose: 'interval_threshold', externalActivityId: null },
    })
  })

  it('sends null as the skip, so nothing is claimed about the session', async () => {
    mockApiFetch.mockResolvedValue({ stravaActivityId: 9102, ride: null })

    const { answerRidePurpose } = await import('./user')
    await answerRidePurpose('tok-abc', 9102, null)

    expect(mockApiFetch).toHaveBeenCalledWith('/users/me/ride-purpose/9102', {
      token: 'tok-abc',
      method: 'PATCH',
      body: { purpose: null, externalActivityId: null },
    })
  })

  it('sends the precision-safe external id for intervals rides (#441)', async () => {
    mockApiFetch.mockResolvedValue({ stravaActivityId: 9103, ride: null })

    const { answerRidePurpose } = await import('./user')
    await answerRidePurpose('tok-abc', 9103, 'endurance', 'i84213307')

    expect(mockApiFetch).toHaveBeenCalledWith('/users/me/ride-purpose/9103', {
      token: 'tok-abc',
      method: 'PATCH',
      body: { purpose: 'endurance', externalActivityId: 'i84213307' },
    })
  })
})

describe('answerMovedSession', () => {
  it('posts the answer with the session the card offered (ai-trainer-ops#391 C6)', async () => {
    mockApiFetch.mockResolvedValue({ stravaActivityId: 9201, ride: { stravaActivityId: 9201 } })

    const { answerMovedSession } = await import('./user')
    await answerMovedSession(
      'tok-abc',
      { stravaActivityId: 9201, externalActivityId: 'i9201' },
      { fromDate: '2026-12-16', fromSlot: 1 },
      true
    )

    expect(mockApiFetch).toHaveBeenCalledWith('/users/me/moved-session/9201', {
      token: 'tok-abc',
      method: 'POST',
      body: { fromDate: '2026-12-16', fromSlot: 1, accept: true, externalActivityId: 'i9201' },
    })
  })

  it('sends slot 0 and no external id when the ride and the offer have none', async () => {
    mockApiFetch.mockResolvedValue({ stravaActivityId: 9202, ride: { stravaActivityId: 9202 } })

    const { answerMovedSession } = await import('./user')
    await answerMovedSession('tok-abc', { stravaActivityId: 9202 }, { fromDate: '2026-12-16' }, false)

    expect(mockApiFetch).toHaveBeenCalledWith('/users/me/moved-session/9202', {
      token: 'tok-abc',
      method: 'POST',
      body: { fromDate: '2026-12-16', fromSlot: 0, accept: false, externalActivityId: null },
    })
  })
})

describe('memory privacy settings', () => {
  it('fetches the settings', async () => {
    mockApiFetch.mockResolvedValue({ memoryUpdatesEnabled: true })
    const result = await fetchMemoryPrivacySettings('tok')
    expect(result).toEqual({ memoryUpdatesEnabled: true })
    expect(mockApiFetch).toHaveBeenCalledWith('/users/me/memory-privacy', { token: 'tok' })
  })

  it('updates the settings via PUT', async () => {
    mockApiFetch.mockResolvedValue({ memoryUpdatesEnabled: false })
    const result = await updateMemoryPrivacySettings('tok', { memoryUpdatesEnabled: false })
    expect(result.memoryUpdatesEnabled).toBe(false)
    expect(mockApiFetch).toHaveBeenCalledWith('/users/me/memory-privacy', {
      token: 'tok',
      method: 'PUT',
      body: { memoryUpdatesEnabled: false },
    })
  })
})

describe('clearAllMemory / exportMemory', () => {
  it('DELETEs all memory', async () => {
    mockApiFetch.mockResolvedValue(undefined)
    await clearAllMemory('tok')
    expect(mockApiFetch).toHaveBeenCalledWith('/users/me/memory', { token: 'tok', method: 'DELETE' })
  })

  it('exports memory', async () => {
    mockApiFetch.mockResolvedValue({ facts: [] })
    const result = await exportMemory('tok')
    expect(result).toEqual({ facts: [] })
    expect(mockApiFetch).toHaveBeenCalledWith('/users/me/memory-export', { token: 'tok' })
  })
})

describe('AI key management', () => {
  it('fetches the key status', async () => {
    mockApiFetch.mockResolvedValue({ provider: 'openai', hasOpenaiKey: true, hasGeminiKey: false })
    const result = await fetchAIKeyStatus('tok')
    expect(result.hasOpenaiKey).toBe(true)
    expect(mockApiFetch).toHaveBeenCalledWith('/users/me/ai-key/status', { token: 'tok' })
  })

  it('saves a key via PUT', async () => {
    mockApiFetch.mockResolvedValue({ provider: 'openai', hasOpenaiKey: true, hasGeminiKey: false })
    await saveAIKey('tok', 'openai', 'sk-123')
    expect(mockApiFetch).toHaveBeenCalledWith('/users/me/ai-key', {
      token: 'tok',
      method: 'PUT',
      body: { provider: 'openai', apiKey: 'sk-123' },
    })
  })

  it('deletes a key with the provider query param', async () => {
    mockApiFetch.mockResolvedValue(undefined)
    await deleteAIKey('tok', 'gemini')
    expect(mockApiFetch).toHaveBeenCalledWith('/users/me/ai-key?provider=gemini', {
      token: 'tok',
      method: 'DELETE',
    })
  })

  it('tests a key via POST', async () => {
    mockApiFetch.mockResolvedValue({ ok: true })
    const result = await testAIKey('tok', 'openai', 'sk-123')
    expect(result.ok).toBe(true)
    expect(mockApiFetch).toHaveBeenCalledWith('/users/me/ai-key/test', {
      token: 'tok',
      method: 'POST',
      body: { provider: 'openai', apiKey: 'sk-123' },
    })
  })
})

describe('metrics history', () => {
  it('unwraps the snapshots array', async () => {
    mockApiFetch.mockResolvedValue({ snapshots: [{ recordedAt: '2024-05-01', source: 's' }] })
    const result = await fetchMetricsHistory('tok')
    expect(result).toHaveLength(1)
    expect(mockApiFetch).toHaveBeenCalledWith('/users/me/metrics-history', { token: 'tok' })
  })

  it('unwraps the rides array', async () => {
    mockApiFetch.mockResolvedValue({ rides: [{ stravaActivityId: 1, activityDate: '2024-05-01', sportType: 'cycling' }] })
    const result = await fetchRideMetricsHistory('tok')
    expect(result).toHaveLength(1)
    expect(mockApiFetch).toHaveBeenCalledWith('/users/me/ride-metrics-history', { token: 'tok' })
  })
})

describe('weather forecast and training location (#495)', () => {
  const location = {
    latitude: 47.99,
    longitude: 7.85,
    label: 'Freiburg',
    source: 'user_set',
    confidence: 1,
    rideCount: 0,
  }

  it('unwraps the location and days from the forecast response', async () => {
    mockApiFetch.mockResolvedValue({
      location,
      days: [{ date: '2026-08-01', condition: 'rain', temperatureMaxC: 17 }],
    })

    const result = await fetchWeatherForecast('tok')

    expect(result.location).toEqual(location)
    expect(result.days).toHaveLength(1)
    expect(mockApiFetch).toHaveBeenCalledWith('/users/me/weather-forecast', {
      token: 'tok',
    })
  })

  it('defaults a location-less forecast response to no location and no days', async () => {
    mockApiFetch.mockResolvedValue({})

    const result = await fetchWeatherForecast('tok')

    expect(result).toEqual({ location: null, days: [] })
  })

  it('reads the stored training location', async () => {
    mockApiFetch.mockResolvedValue({ location })

    expect(await fetchHomeLocation('tok')).toEqual(location)
    expect(mockApiFetch).toHaveBeenCalledWith('/users/me/home-location', {
      token: 'tok',
    })
  })

  it('returns null when no training location is stored', async () => {
    mockApiFetch.mockResolvedValue({ location: null })
    expect(await fetchHomeLocation('tok')).toBeNull()

    mockApiFetch.mockResolvedValue({})
    expect(await fetchHomeLocation('tok')).toBeNull()
  })

  it('PUTs an override with the label the athlete typed', async () => {
    mockApiFetch.mockResolvedValue({ location })

    const result = await saveHomeLocation('tok', {
      latitude: 47.99,
      longitude: 7.85,
      label: 'Freiburg',
    })

    expect(result).toEqual(location)
    expect(mockApiFetch).toHaveBeenCalledWith('/users/me/home-location', {
      token: 'tok',
      method: 'PUT',
      body: { latitude: 47.99, longitude: 7.85, label: 'Freiburg' },
    })
  })

  it('sends an empty label rather than undefined when none was given', async () => {
    mockApiFetch.mockResolvedValue({ location })

    await saveHomeLocation('tok', { latitude: 52.52, longitude: 13.4 })

    expect(mockApiFetch).toHaveBeenCalledWith('/users/me/home-location', {
      token: 'tok',
      method: 'PUT',
      body: { latitude: 52.52, longitude: 13.4, label: '' },
    })
  })

  it('sends a place name alone, without coordinates, for the server to look up (ai-trainer-ops#338 A11)', async () => {
    mockApiFetch.mockResolvedValue({ location })

    await saveHomeLocation('tok', { label: 'Freiburg' })

    expect(mockApiFetch).toHaveBeenCalledWith('/users/me/home-location', {
      token: 'tok',
      method: 'PUT',
      body: { label: 'Freiburg' },
    })
  })

  it('returns null when the save response carries no location', async () => {
    mockApiFetch.mockResolvedValue({})
    expect(
      await saveHomeLocation('tok', { latitude: 1, longitude: 2 }),
    ).toBeNull()
  })
})

describe('athlete inquiries (#506)', () => {
  const inquiry = {
    id: 'inq-1',
    question: 'You skipped Tuesday three weeks running — what is getting in the way?',
    category: 'recurring_issues',
    whyAsking: 'Your rides show the absence but never the reason.',
    settingsHint: 'Settings > Athlete > Availability',
    status: 'pending' as const,
    answer: null,
    askCount: 1,
    followUpNote: null,
    askedAt: '2026-06-15T09:00:00.000Z',
    answeredAt: null,
    updatedAt: '2026-06-15T09:00:00.000Z',
  }

  it('unwraps the pending inquiry list', async () => {
    mockApiFetch.mockResolvedValue({ inquiries: [inquiry] })

    const result = await fetchAthleteInquiries('tok-123')

    expect(result).toEqual([inquiry])
    expect(mockApiFetch).toHaveBeenCalledWith('/users/me/inquiries', {
      token: 'tok-123',
    })
  })

  it('posts an answer and returns the coach verdict', async () => {
    mockApiFetch.mockResolvedValue({
      inquiry: { ...inquiry, status: 'answered', answer: 'Work trips.' },
      accepted: true,
      coachReply: 'Thanks — I will move that session to Wednesday.',
    })

    const result = await answerAthleteInquiry('tok-123', 'inq-1', 'Work trips.')

    expect(result.accepted).toBe(true)
    expect(result.coachReply).toBe('Thanks — I will move that session to Wednesday.')
    expect(result.inquiry.status).toBe('answered')
    expect(mockApiFetch).toHaveBeenCalledWith('/users/me/inquiries/inq-1/answer', {
      token: 'tok-123',
      method: 'POST',
      body: { answer: 'Work trips.' },
    })
  })

  it('dismisses an inquiry the athlete skipped', async () => {
    mockApiFetch.mockResolvedValue({ ...inquiry, status: 'dismissed' })

    const result = await dismissAthleteInquiry('tok-123', 'inq-1')

    expect(result.status).toBe('dismissed')
    expect(mockApiFetch).toHaveBeenCalledWith('/users/me/inquiries/inq-1/dismiss', {
      token: 'tok-123',
      method: 'POST',
    })
  })
})

describe('manual activities (ai-trainer-ops#47)', () => {
  it('POSTs an entered activity', async () => {
    mockApiFetch.mockResolvedValue({ date: '2026-10-08', slot: 100, sport: 'running' })
    const entry = { date: '2026-10-08', sport: 'running' as const, durationMinutes: 45, perceivedEffort: 3 as const, notes: '' }

    const result = await addManualActivity('tok', entry)

    expect(result.slot).toBe(100)
    expect(mockApiFetch).toHaveBeenCalledWith('/users/me/activities', { token: 'tok', method: 'POST', body: entry })
  })

  it('DELETEs one entered activity by date and slot', async () => {
    mockApiFetch.mockResolvedValue(undefined)
    await deleteManualActivity('tok', '2026-10-08', 101)
    expect(mockApiFetch).toHaveBeenCalledWith('/users/me/activities/2026-10-08/101', { token: 'tok', method: 'DELETE' })
  })
})

describe('updateManualActivity (ai-trainer-ops#47)', () => {
  it('PUTs the correction to the entry\'s own date and slot', async () => {
    mockApiFetch.mockResolvedValue({ date: '2026-10-08', slot: 100, sport: 'running' })
    const fields = { sport: 'running' as const, durationMinutes: 50, perceivedEffort: 4 as const, notes: '' }
    await updateManualActivity('tok', '2026-10-08', 100, fields)
    expect(mockApiFetch).toHaveBeenCalledWith('/users/me/activities/2026-10-08/100', { token: 'tok', method: 'PUT', body: fields })
  })
})



describe('chat confirmations (ai-trainer-ops#65, #71)', () => {
  beforeEach(() => mockApiFetch.mockReset().mockResolvedValue({}))

  it('removes a goal and clears the profile race on the right routes', async () => {
    await removeGoalRemote('tok-123', 'goal-1')
    await clearProfileRaceRemote('tok-123')

    expect(mockApiFetch).toHaveBeenNthCalledWith(1, '/users/me/goals/goal-1', { token: 'tok-123', method: 'DELETE' })
    expect(mockApiFetch).toHaveBeenNthCalledWith(2, '/users/me/race/clear', { token: 'tok-123', method: 'POST' })
  })
})

describe('coach review consent (ai-trainer-ops#136)', () => {
  beforeEach(() => mockApiFetch.mockReset())

  it('reads the consent and gives or withdraws it on the same route', async () => {
    const state = { available: true, consented: true, consentedAt: '2026-10-20T08:00:00Z', version: '2026-10-20' }
    mockApiFetch.mockResolvedValue(state)

    await expect(fetchCoachReviewConsent('tok')).resolves.toEqual(state)
    await expect(updateCoachReviewConsent('tok', false)).resolves.toEqual(state)

    expect(mockApiFetch).toHaveBeenNthCalledWith(1, '/users/me/coach-review-consent', { token: 'tok' })
    expect(mockApiFetch).toHaveBeenNthCalledWith(2, '/users/me/coach-review-consent', {
      token: 'tok',
      method: 'PUT',
      body: { consented: false },
    })
  })
})

describe('fetchCoachTimeline (ai-trainer-ops#277)', () => {
  beforeEach(() => mockApiFetch.mockReset())

  it('asks once and hands back the five lists under the names the chat reads', async () => {
    const entry = { id: 'h1' }
    const question = { id: 'q1' }
    const hypothesis = { id: 'y1' }
    const experiment = { id: 'e1' }
    const inquiry = { id: 'i1' }
    mockApiFetch.mockResolvedValueOnce({
      planHistory: [entry],
      openQuestions: [question],
      hypotheses: [hypothesis],
      experiments: [experiment],
      inquiries: [inquiry],
    })

    await expect(fetchCoachTimeline('tok')).resolves.toEqual({
      history: [entry],
      questions: [question],
      hypotheses: [hypothesis],
      experiments: [experiment],
      inquiries: [inquiry],
    })
    expect(mockApiFetch).toHaveBeenCalledTimes(1)
    expect(mockApiFetch).toHaveBeenCalledWith('/users/me/coach-timeline', { token: 'tok' })
  })
})
