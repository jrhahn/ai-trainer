import { beforeEach, describe, expect, it, vi } from 'vitest'
import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import OnboardingPage from './OnboardingPage'
import { useAppStore, type UserProfile } from '../store/useAppStore'
import { ONBOARDING_STORAGE_KEY } from '../lib/onboardingStorage'
import { getProfile, setProfile } from '../queries/profile'

const {
  mockGenerateTrainingPlan,
  mockAnalyseStravaActivities,
  mockUpdateCurrentUser,
  mockSaveTrainingPlan,
  mockGetStravaActivities,
  mockGetStravaAuthUrl,
  mockDisconnectStrava,
  mockGetIntervalsActivities,
  mockFetchAIKeyStatus,
  mockSaveAIKey,
  mockTestAIKey,
  mockFetchCurrentUser,
  mockFetchChatHistory,
} = vi.hoisted(() => ({
  mockGenerateTrainingPlan: vi.fn(),
  mockAnalyseStravaActivities: vi.fn(),
  mockUpdateCurrentUser: vi.fn(),
  mockSaveTrainingPlan: vi.fn(),
  mockGetStravaActivities: vi.fn(),
  mockGetStravaAuthUrl: vi.fn(),
  mockDisconnectStrava: vi.fn(),
  mockGetIntervalsActivities: vi.fn(),
  mockFetchAIKeyStatus: vi.fn(),
  mockSaveAIKey: vi.fn(),
  mockTestAIKey: vi.fn(),
  mockFetchCurrentUser: vi.fn(),
  mockFetchChatHistory: vi.fn(),
}))

vi.mock('../services/ai', () => ({
  generateTrainingPlan: mockGenerateTrainingPlan,
  analyseStravaActivities: mockAnalyseStravaActivities,
}))

vi.mock('../services/user', () => ({
  fetchCurrentUser: mockFetchCurrentUser,
  fetchChatHistory: mockFetchChatHistory,
  updateCurrentUser: mockUpdateCurrentUser,
  saveTrainingPlan: mockSaveTrainingPlan,
  fetchAIKeyStatus: mockFetchAIKeyStatus,
  saveAIKey: mockSaveAIKey,
  testAIKey: mockTestAIKey,
}))

vi.mock('../services/intervals', () => ({
  getIntervalsActivities: mockGetIntervalsActivities,
  saveIntervalsConnection: vi.fn(),
  disconnectIntervals: vi.fn(),
  // The connect card asks whether an import is under way (ai-trainer-ops#306).
  getIntervalsImportProgress: vi.fn().mockResolvedValue({
    status: 'idle',
    total: 0,
    processed: 0,
    imported: 0,
    skipped: 0,
    failedActivities: [],
    error: '',
  }),
  startIntervalsConnectImport: vi.fn(),
}))

vi.mock('../services/strava', () => ({
  getStravaActivities: mockGetStravaActivities,
  getStravaAuthUrl: mockGetStravaAuthUrl,
  disconnectStrava: mockDisconnectStrava,
}))

const baseProfile: UserProfile = {
  name: 'Alex',
  email: 'alex@example.com',
  bikeType: 'road',
  trainingGoal: 'general_fitness',
  weeklyHours: 8,
  followsTrainingPlan: false,
  fitnessLevel: 'intermediate',
}

// The profile is react-query's now (ai-trainer-ops#273); the helper still takes it.
function setupStore({
  userProfile = baseProfile,
  ...overrides
}: Partial<ReturnType<typeof useAppStore.getState>> & { userProfile?: UserProfile | null } = {}) {
  setProfile(userProfile)
  useAppStore.setState({
    authToken: 'token-123',
    ...overrides,
  })
}

beforeEach(() => {
  useAppStore.getState().resetAll()
  // Not part of resetAll: it is a choice for this browser, not for the account.
  useAppStore.setState({ uiLanguage: 'auto' })
  sessionStorage.clear()
  vi.clearAllMocks()
  mockUpdateCurrentUser.mockResolvedValue(undefined)
  // Not onboarded yet, as onboarding expects (ai-trainer-ops#118).
  mockFetchCurrentUser.mockResolvedValue({ profile: { name: 'Alex', email: 'alex@example.com' }, isOnboarded: false })
  mockSaveTrainingPlan.mockResolvedValue([])
  mockGenerateTrainingPlan.mockResolvedValue([])
  mockFetchChatHistory.mockResolvedValue([])
  mockGetStravaActivities.mockResolvedValue([])
  mockGetStravaAuthUrl.mockResolvedValue('https://strava.test/auth')
  mockDisconnectStrava.mockResolvedValue(undefined)
  mockGetIntervalsActivities.mockResolvedValue([])
  // A hosted deployment by default, so the tests written before the key step
  // keep the five-step flow they were written against (ai-trainer-ops#41).
  mockFetchAIKeyStatus.mockResolvedValue({
    provider: 'gemini',
    hasOpenaiKey: false,
    hasGeminiKey: false,
    keyRequired: false,
  })
})

describe('OnboardingPage', () => {
  it('links the legal notice and the privacy policy in a new tab (ai-trainer-ops#1)', () => {
    setupStore()
    render(<OnboardingPage />)
    const legal = screen.getByRole('navigation', { name: 'Legal' })
    const notice = within(legal).getByRole('link', { name: 'Legal notice' })
    expect(notice).toHaveAttribute('href', '/impressum')
    // A new tab, so the answers typed so far stay where they are.
    expect(notice).toHaveAttribute('target', '_blank')
    expect(within(legal).getByRole('link', { name: 'Privacy policy' })).toHaveAttribute('href', '/privacy')
  })

  it('completes manual onboarding flow without Strava connection', async () => {
    const planDays = [
      {
        date: '2026-05-01',
        workoutType: 'endurance',
        title: 'Z2 Ride',
        description: 'Easy aerobic ride',
        durationMinutes: 90,
      },
    ]
    mockGenerateTrainingPlan.mockResolvedValue(planDays)
    mockSaveTrainingPlan.mockResolvedValue(planDays)

    setupStore({ stravaConnection: null })
    render(<OnboardingPage />)
    const user = userEvent.setup()

    // Step 1 → 2 → 3 → 4 → 5
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByText('Without for now'))
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByRole('button', { name: /Generate My 14-Day Training Plan/i }))

    await waitFor(() => {
      // Strava analysis must NOT run when there is no Strava connection
      expect(mockAnalyseStravaActivities).not.toHaveBeenCalled()
      // Two updates now, not one: the profile, then `isOnboarded` once a plan
      // exists (ai-trainer-ops#41).
      expect(mockUpdateCurrentUser).toHaveBeenCalledTimes(2)
      expect(mockGenerateTrainingPlan).toHaveBeenCalledTimes(1)
      expect(mockSaveTrainingPlan).toHaveBeenCalledTimes(1)
    })

    // The profile goes first and must not claim onboarding yet.
    expect(mockUpdateCurrentUser.mock.calls[0][1]).toMatchObject({
      stravaAnalysisComplete: false,
    })
    expect(mockUpdateCurrentUser.mock.calls[0][1].isOnboarded).toBeUndefined()
    expect(mockUpdateCurrentUser.mock.calls[1][1]).toEqual({ isOnboarded: true })

    // saveTrainingPlan must receive the plan returned by generateTrainingPlan
    expect(mockSaveTrainingPlan.mock.calls[0][1]).toEqual(planDays)
  })

  it("shows the coach's first message without a reload (ai-trainer-ops#153)", async () => {
    mockGenerateTrainingPlan.mockResolvedValue([])
    mockSaveTrainingPlan.mockResolvedValue([])
    const opening = { role: 'assistant', content: 'Hallo! Dein erster Plan steht.', timestamp: '2026-10-19T08:00:00Z' }
    mockFetchChatHistory.mockResolvedValue([opening])

    setupStore({ stravaConnection: null })
    render(<OnboardingPage />)
    const user = userEvent.setup()
    for (let i = 0; i < 4; i++) {
      if (i === 3) await user.click(screen.getByText('Without for now'))
      await user.click(screen.getByRole('button', { name: 'Continue' }))
    }
    await user.click(screen.getByRole('button', { name: /Generate My 14-Day Training Plan/i }))

    await waitFor(() => expect(useAppStore.getState().isOnboarded).toBe(true))
    // Read after the write that creates it, not before.
    expect(mockUpdateCurrentUser.mock.invocationCallOrder[1]).toBeLessThan(
      mockFetchChatHistory.mock.invocationCallOrder[0],
    )
    expect(useAppStore.getState().chatHistory).toEqual([opening])
  })

  it('still finishes onboarding when the chat cannot be read', async () => {
    mockGenerateTrainingPlan.mockResolvedValue([])
    mockSaveTrainingPlan.mockResolvedValue([])
    mockFetchChatHistory.mockRejectedValue(new Error('offline'))
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {})

    setupStore({ stravaConnection: null })
    render(<OnboardingPage />)
    const user = userEvent.setup()
    for (let i = 0; i < 4; i++) {
      if (i === 3) await user.click(screen.getByText('Without for now'))
      await user.click(screen.getByRole('button', { name: 'Continue' }))
    }
    await user.click(screen.getByRole('button', { name: /Generate My 14-Day Training Plan/i }))

    await waitFor(() => expect(useAppStore.getState().isOnboarded).toBe(true))
    expect(warn).toHaveBeenCalledWith('[Onboarding] Could not load the coach message', expect.any(Error))
    warn.mockRestore()
  })

  it('writes nothing for an account the server says is onboarded (ai-trainer-ops#118)', async () => {
    // A failed profile load used to land an onboarded athlete here, and this
    // saved the defaults over their race and generated a plan over theirs.
    mockFetchCurrentUser.mockResolvedValue({ profile: { name: 'Alex', email: 'alex@example.com' }, isOnboarded: true })
    setupStore({ stravaConnection: null })
    render(<OnboardingPage />)
    const user = userEvent.setup()

    for (let step = 0; step < 4; step += 1) {
      if (step === 3) await user.click(screen.getByText('Without for now'))
      await user.click(screen.getByRole('button', { name: 'Continue' }))
    }
    await user.click(screen.getByRole('button', { name: /Generate My 14-Day Training Plan/i }))

    await waitFor(() => expect(mockFetchCurrentUser).toHaveBeenCalled())
    expect(mockUpdateCurrentUser).not.toHaveBeenCalled()
    expect(mockGenerateTrainingPlan).not.toHaveBeenCalled()
    expect(mockSaveTrainingPlan).not.toHaveBeenCalled()
  })

  it('writes nothing when it cannot tell whether the account is onboarded', async () => {
    mockFetchCurrentUser.mockRejectedValue(new Error('Bad gateway'))
    setupStore({ stravaConnection: null })
    render(<OnboardingPage />)
    const user = userEvent.setup()

    for (let step = 0; step < 4; step += 1) {
      if (step === 3) await user.click(screen.getByText('Without for now'))
      await user.click(screen.getByRole('button', { name: 'Continue' }))
    }
    await user.click(screen.getByRole('button', { name: /Generate My 14-Day Training Plan/i }))

    expect(await screen.findByText('Bad gateway')).toBeInTheDocument()
    expect(mockUpdateCurrentUser).not.toHaveBeenCalled()
    expect(mockGenerateTrainingPlan).not.toHaveBeenCalled()
  })

  it('persists FTP and max heart rate entered during manual onboarding', async () => {
    setupStore({ stravaConnection: null })
    render(<OnboardingPage />)
    const user = userEvent.setup()

    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByRole('button', { name: 'Continue' }))

    await user.type(screen.getByPlaceholderText('e.g. 250'), '275')
    await user.type(screen.getByPlaceholderText('e.g. 185'), '189')

    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByText('Without for now'))
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByRole('button', { name: /Generate My 14-Day Training Plan/i }))

    await waitFor(() => {
      expect(mockUpdateCurrentUser).toHaveBeenCalledTimes(2)
    })

    expect(mockUpdateCurrentUser.mock.calls[0][1]).toMatchObject({
      currentFTP: 275,
      maxHeartRate: 189,
    })
    expect(mockUpdateCurrentUser.mock.calls[1][1]).toEqual({ isOnboarded: true })
    expect(getProfile()?.currentFTP).toBe(275)
    expect(getProfile()?.maxHeartRate).toBe(189)
  })

  it('shows error message when plan generation fails', async () => {
    mockGenerateTrainingPlan.mockRejectedValue(new Error('AI service unavailable'))

    setupStore({ stravaConnection: null })
    render(<OnboardingPage />)
    const user = userEvent.setup()

    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByText('Without for now'))
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByRole('button', { name: /Generate My 14-Day Training Plan/i }))

    await waitFor(() => {
      expect(screen.getByText('AI service unavailable')).toBeInTheDocument()
    })
  })

  it('does not mark the account onboarded when the plan cannot be generated', async () => {
    // The dead end from ai-trainer-ops#41. `isOnboarded: true` used to be sent
    // with the profile, before the plan was generated, so a 402 for a missing AI
    // key — the ordinary case in BYOK-only mode — left the account onboarded
    // with no plan. The error showed here and the local flag stayed false, so it
    // looked recoverable; a reload read `isOnboarded` from the server and landed
    // on the dashboard saying "No session planned for today", with nothing
    // anywhere naming the cause.
    mockGenerateTrainingPlan.mockRejectedValue(
      new Error('No gemini API key configured. Please add your key in Settings → AI Provider.'),
    )

    setupStore({ stravaConnection: null })
    render(<OnboardingPage />)
    const user = userEvent.setup()

    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByText('Without for now'))
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByRole('button', { name: /Generate My 14-Day Training Plan/i }))

    // The athlete is now taken to the key step rather than left on the summary
    // with a message naming a Settings page they cannot reach — the other half
    // of ai-trainer-ops#41. The backend's own wording is replaced on the way,
    // because "add your key in Settings → AI Provider" read above the very form
    // asking for that key is worse than saying nothing.
    await waitFor(() => {
      expect(screen.getByRole('heading', { name: /add your gemini key/i })).toBeInTheDocument()
    })
    expect(screen.getByText(/needs a model to write a plan/i)).toBeInTheDocument()
    expect(screen.queryByText(/add your key in Settings/)).not.toBeInTheDocument()

    // The profile was written, and that is fine — it is the athlete's own data.
    expect(mockUpdateCurrentUser).toHaveBeenCalledTimes(1)
    // What must not have happened is the onboarding flag.
    for (const call of mockUpdateCurrentUser.mock.calls) {
      expect(call[1].isOnboarded).toBeUndefined()
    }
    // No plan was saved either, so server and client agree: not onboarded.
    expect(mockSaveTrainingPlan).not.toHaveBeenCalled()
    expect(useAppStore.getState().isOnboarded).toBe(false)
  })

  it('does not mark the account onboarded when saving the plan fails', async () => {
    // The same ordering question one step later: the plan generated but did not
    // persist, so the server still has no plan and must not say onboarded.
    mockSaveTrainingPlan.mockRejectedValue(new Error('Could not save the plan.'))

    setupStore({ stravaConnection: null })
    render(<OnboardingPage />)
    const user = userEvent.setup()

    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByText('Without for now'))
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByRole('button', { name: /Generate My 14-Day Training Plan/i }))

    await waitFor(() => {
      expect(screen.getByText('Could not save the plan.')).toBeInTheDocument()
    })

    for (const call of mockUpdateCurrentUser.mock.calls) {
      expect(call[1].isOnboarded).toBeUndefined()
    }
    expect(useAppStore.getState().isOnboarded).toBe(false)
  })

  it('shows fitness inputs on the Training Inputs step', async () => {
    setupStore({ stravaConnection: null })
    render(<OnboardingPage />)
    const user = userEvent.setup()

    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByRole('button', { name: 'Continue' }))

    expect(screen.getByText(/Current FTP \(watts\)/i)).toBeInTheDocument()
    expect(screen.getByText(/Max Heart Rate \(bpm\)/i)).toBeInTheDocument()
    // Named by their labels (ai-trainer-ops#391 U9).
    expect(screen.getByLabelText(/Current FTP \(watts\)/)).toHaveAttribute('type', 'number')
    expect(screen.getByLabelText(/Max Heart Rate \(bpm\)/)).toHaveAttribute('type', 'number')
    // The day buttons are 40 px high on a phone (ai-trainer-ops#391 U9).
    for (const day of within(screen.getByRole('group', { name: 'Days you can train' })).getAllByRole('button')) {
      expect(day).toHaveClass('min-h-10')
    }
  })

  it('names the race fields and makes the sport chips 40 px targets (ai-trainer-ops#391 U9)', async () => {
    setupStore({ stravaConnection: null })
    render(<OnboardingPage />)
    const user = userEvent.setup()

    for (const sport of within(screen.getByRole('group', { name: /sports/i })).getAllByRole('button')) {
      expect(sport).toHaveClass('min-h-10')
    }
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByRole('button', { name: /Race Prep/i }))

    expect(screen.getByLabelText('Race Date')).toHaveAttribute('type', 'date')
    expect(screen.getByLabelText('Race Description')).toHaveAttribute('type', 'text')
  })

  it('only offers race prep and general fitness goals', async () => {
    setupStore({ stravaConnection: null })
    render(<OnboardingPage />)
    const user = userEvent.setup()

    await user.click(screen.getByRole('button', { name: 'Continue' }))

    expect(screen.getByRole('button', { name: /Race Prep/i })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /General Fitness/i })).toBeInTheDocument()
    expect(screen.queryByText(/FTP Improvement/i)).not.toBeInTheDocument()
    expect(screen.queryByText(/Weight Loss/i)).not.toBeInTheDocument()
  })

  it("goes back one question on the phone's back gesture (ai-trainer-ops#338 A12)", async () => {
    setupStore({ stravaConnection: null })
    render(<OnboardingPage />)
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    expect(screen.getByText(/Current FTP \(watts\)/i)).toBeInTheDocument()

    window.history.back()

    expect(await screen.findByRole('button', { name: /Race Prep/i })).toBeInTheDocument()
    expect(screen.queryByText(/Current FTP \(watts\)/i)).not.toBeInTheDocument()
  })

  it('clears race fields when general fitness is selected', async () => {
    setupStore({
      stravaConnection: null,
      userProfile: {
        ...baseProfile,
        trainingGoal: 'race',
        raceDate: '2026-09-15',
        raceDescription: 'Local gran fondo',
      },
    })
    render(<OnboardingPage />)
    const user = userEvent.setup()

    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByRole('button', { name: /General Fitness/i }))
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByText('Without for now'))
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByRole('button', { name: /Generate My 14-Day Training Plan/i }))

    await waitFor(() => {
      expect(mockUpdateCurrentUser).toHaveBeenCalledTimes(2)
    })

    expect(mockUpdateCurrentUser.mock.calls[0][1]).toMatchObject({
      trainingGoal: 'general_fitness',
      raceDate: undefined,
      raceDescription: undefined,
    })
  })

  it('analyses only the last 7 Strava activities before generating the plan', async () => {
    const activities = Array.from({ length: 10 }, (_, idx) => ({
      id: idx + 1,
      name: `Ride ${idx + 1}`,
      type: 'Ride',
      distance: 40000,
      moving_time: 3600,
      elapsed_time: 3700,
      total_elevation_gain: 400,
      start_date: `2026-04-${String(10 - idx).padStart(2, '0')}T08:00:00Z`,
      average_watts: 220,
      average_heartrate: 155,
    }))
    mockGetStravaActivities.mockResolvedValue(activities)
    mockAnalyseStravaActivities.mockResolvedValue({
      assessment: {
        estimatedFTP: 280,
        riderType: 'allrounder',
        notes: 'Good sustained efforts.',
        lastRideFeedback: 'Solid endurance ride. Keep it up!',
      },
      planUpdates: [],
    })

    setupStore({
      stravaConnection: { athleteId: 42, athleteName: 'Alex Rider' },
      userProfile: {
        ...baseProfile,
        currentFTP: undefined,
        maxHeartRate: undefined,
      },
    })
    render(<OnboardingPage />)
    const user = userEvent.setup()

    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByRole('button', { name: 'Analyse & Generate Plan' }))

    await waitFor(() => {
      expect(mockAnalyseStravaActivities).toHaveBeenCalledTimes(1)
      expect(mockGenerateTrainingPlan).toHaveBeenCalledTimes(1)
      expect(mockUpdateCurrentUser).toHaveBeenCalledTimes(2)
    })

    expect(mockAnalyseStravaActivities.mock.calls[0][0]).toHaveLength(7)
    expect(mockUpdateCurrentUser.mock.calls[0][1]).toMatchObject({
      stravaAnalysisComplete: true,
    })
    expect(mockUpdateCurrentUser.mock.calls[1][1]).toEqual({ isOnboarded: true })
  })

  it('offers no Strava to a new athlete and points to intervals.icu instead', async () => {
    // ai-trainer-ops#39 Q6: Strava is reached through intervals.icu. Since
    // 2026-10-21 the hint says the device has to be connected there too: a
    // ride that came only through Strava is withheld from intervals.icu's API.
    setupStore({ stravaConnection: null })
    render(<OnboardingPage />)
    const user = userEvent.setup()

    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByRole('button', { name: 'Continue' }))

    expect(screen.queryByText(/Connect with Strava/i)).not.toBeInTheDocument()
    expect(screen.getByText(/rides that come only through Strava do not reach us/i)).toBeInTheDocument()
    expect(screen.getByText(/Without for now/i)).toBeInTheDocument()
  })

  it('still offers Strava to an athlete coming back from its OAuth redirect', () => {
    // Progress saved before the redirect says 'strava'; the connection is not
    // in the store yet. The option must not vanish under them.
    sessionStorage.setItem(
      'ai_trainer_onboarding_progress',
      JSON.stringify({
        step: 4,
        trainingGoal: 'general_fitness',
        raceDate: '',
        raceDescription: '',
        assessmentMethod: 'strava',
        followsTrainingPlan: false,
        fitnessLevel: 'intermediate',
      }),
    )
    // Where a direct connection is offered; milestone 1 offers none (ai-trainer-ops#391 U6).
    setupStore({ stravaConnection: null, stravaAvailable: true })
    render(<OnboardingPage />)

    expect(screen.getByText(/Connect with Strava/i)).toBeInTheDocument()
    expect(screen.getAllByRole('button', { name: /connect strava/i }).length).toBeGreaterThan(0)
  })

  it('points an athlete back from the Strava redirect to intervals.icu in milestone 1 (ai-trainer-ops#391 U6)', () => {
    sessionStorage.setItem(
      'ai_trainer_onboarding_progress',
      JSON.stringify({
        step: 4,
        trainingGoal: 'general_fitness',
        raceDate: '',
        raceDescription: '',
        assessmentMethod: 'strava',
        followsTrainingPlan: false,
        fitnessLevel: 'intermediate',
      }),
    )
    setupStore({ stravaConnection: null })
    render(<OnboardingPage />)

    expect(screen.queryByRole('button', { name: /connect strava/i })).not.toBeInTheDocument()
    expect(screen.getByText(/Connect your device to intervals.icu, then intervals.icu to this app/)).toBeInTheDocument()
  })

  it('enables Continue on step 4 once Strava is connected', async () => {
    // User already has Strava connected when they reach step 4
    setupStore({ stravaConnection: { athleteId: 42, athleteName: 'Alex Rider' } })
    render(<OnboardingPage />)
    const user = userEvent.setup()

    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByRole('button', { name: 'Continue' }))

    // With stravaConnection present, the default assessment method becomes 'strava'
    // and the button should be enabled (showing 'Analyse & Generate Plan')
    const actionButton = screen.getByRole('button', { name: 'Analyse & Generate Plan' })
    expect(actionButton).not.toBeDisabled()
  })

  it('does not send restingHeartRate during onboarding', async () => {
    mockGenerateTrainingPlan.mockResolvedValue([])
    mockSaveTrainingPlan.mockResolvedValue([])

    setupStore({ stravaConnection: null })
    render(<OnboardingPage />)
    const user = userEvent.setup()

    // Navigate to step 5 without setting any HR values
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByText('Without for now'))
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByRole('button', { name: /Generate My 14-Day Training Plan/i }))

    await waitFor(() => {
      const profileArg = mockUpdateCurrentUser.mock.calls[0][1]
      expect(profileArg.restingHeartRate).toBeUndefined()
    })
  })

  // ---------------------------------------------------------------------------
  // intervals.icu first (ai-trainer-ops#20)
  // ---------------------------------------------------------------------------

  const intervalsRides = Array.from({ length: 9 }, (_, idx) => ({
    id: 900 + idx,
    name: `Ride ${idx + 1}`,
    type: 'Ride',
    distance: 40000,
    moving_time: 3600,
    elapsed_time: 3700,
    total_elevation_gain: 400,
    start_date: `2026-04-${String(10 - idx).padStart(2, '0')}T08:00:00Z`,
  }))

  const goToAssessment = async (user: ReturnType<typeof userEvent.setup>) => {
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByRole('button', { name: 'Continue' }))
  }

  it('offers intervals.icu before Strava on step 4 to an athlete already on Strava', async () => {
    setupStore({ stravaConnection: { athleteId: 42, athleteName: 'Alex Rider' } })
    render(<OnboardingPage />)
    await goToAssessment(userEvent.setup())

    const intervals = screen.getByText('Connect intervals.icu')
    const strava = screen.getByText('Connect with Strava')
    expect(
      intervals.compareDocumentPosition(strava) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy()
  })

  it('shows the intervals.icu connection and waits for it before continuing', async () => {
    setupStore({ stravaConnection: null, intervalsConnection: null })
    render(<OnboardingPage />)
    const user = userEvent.setup()
    await goToAssessment(user)

    await user.click(screen.getByRole('button', { name: /Imports your rides of the last six months/ }))

    expect(screen.getByText(/Connect intervals.icu to continue, or choose/i)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Continue' })).toBeDisabled()
  })

  it('offers step 4 as two equal choices for a new account, neither preselected (ai-trainer-ops#391 U7)', async () => {
    setupStore({ stravaConnection: null, intervalsConnection: null })
    render(<OnboardingPage />)
    const user = userEvent.setup()
    await goToAssessment(user)

    const intervals = screen.getByRole('button', { name: /Imports your rides of the last six months/ })
    const without = screen.getByRole('button', { name: /Without for now/ })
    expect(intervals).toHaveAttribute('aria-pressed', 'false')
    expect(without).toHaveAttribute('aria-pressed', 'false')
    // The same card, so the same weight: nothing marks one as the better way.
    expect(without.className).toBe(intervals.className)
    expect(screen.queryByText(/Recommended/i)).not.toBeInTheDocument()
    // The way back to intervals.icu is named on the card that skips it.
    expect(without).toHaveTextContent('You can connect intervals.icu later in Settings.')
    // Continue waits for a choice, and says so (no key form yet).
    expect(screen.queryByLabelText('API Key')).not.toBeInTheDocument()
    expect(screen.getByText('Choose a way to continue.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Continue' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Continue' })).toHaveAccessibleDescription('Choose a way to continue.')

    // Neither costs more than a tap: intervals.icu opens its key form…
    await user.click(intervals)
    expect(intervals).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByLabelText('API Key')).toBeInTheDocument()
    expect(screen.queryByText('Choose a way to continue.')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Continue' })).toBeDisabled()

    // …and "Without for now" lets the athlete straight on.
    await user.click(without)
    expect(without).toHaveAttribute('aria-pressed', 'true')
    expect(intervals.className).toBe(without.className.replace('border-amber-500 bg-amber-50', 'border-gray-200 hover:border-amber-300'))
    expect(screen.getByRole('button', { name: 'Continue' })).toBeEnabled()
    expect(screen.getByRole('button', { name: 'Continue' })).not.toHaveAttribute('aria-describedby')
  })

  it('reads step 4 in German with "Erst mal ohne" (ai-trainer-ops#391 U7)', async () => {
    useAppStore.setState({ uiLanguage: 'de' })
    setupStore({ stravaConnection: null, intervalsConnection: null })
    render(<OnboardingPage />)
    const user = userEvent.setup()
    for (let i = 0; i < 3; i++) await user.click(screen.getByRole('button', { name: 'Weiter' }))

    expect(screen.getByText('Wähl eins von beiden. Beide führen zu deinem Plan.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Erst mal ohne/ })).toHaveTextContent(
      'intervals.icu kannst du später in den Einstellungen verbinden.',
    )
    expect(screen.queryByText(/Empfohlen/)).not.toBeInTheDocument()
    expect(screen.getByText('Wähl einen Weg, um weiterzumachen.')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /Importiert deine Fahrten der letzten sechs Monate/ }))
    expect(screen.getByText('Verbinde intervals.icu, um weiterzumachen, oder wähl „Erst mal ohne“.')).toBeInTheDocument()
  })

  it.each([
    ['an FTP', { currentFTP: 250 }],
    ['a max heart rate', { maxHeartRate: 185 }],
  ])('keeps manual as the default for an athlete whose profile already has %s', async (_what, metrics) => {
    setupStore({ stravaConnection: null, intervalsConnection: null, userProfile: { ...baseProfile, ...metrics } })
    render(<OnboardingPage />)
    await goToAssessment(userEvent.setup())

    expect(screen.getByRole('button', { name: /Without for now/ })).toHaveAttribute('aria-pressed', 'true')
  })

  it('links the guide with screenshots under the key form (ai-trainer-ops#219)', async () => {
    setupStore({ stravaConnection: null, intervalsConnection: null })
    render(<OnboardingPage />)
    const user = userEvent.setup()
    await goToAssessment(user)

    // Step 4 preselects nothing for a new account (ai-trainer-ops#391 U7).
    expect(screen.queryByRole('link', { name: 'Step-by-step guide with screenshots' })).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /Imports your rides of the last six months/ }))
    expect(screen.getByRole('link', { name: 'Step-by-step guide with screenshots' })).toHaveAttribute(
      'href',
      '/guide',
    )

    await user.click(screen.getByText('Without for now'))

    expect(screen.queryByRole('link', { name: 'Step-by-step guide with screenshots' })).not.toBeInTheDocument()
  })

  it('preselects intervals.icu for an athlete who already connected it', async () => {
    setupStore({
      intervalsConnection: { athleteId: '0', athleteName: 'Alex' },
      userProfile: { ...baseProfile, currentFTP: undefined, maxHeartRate: undefined },
    })
    render(<OnboardingPage />)
    await goToAssessment(userEvent.setup())

    expect(screen.getByRole('button', { name: 'Analyse & Generate Plan' })).toBeEnabled()
  })

  it('analyses the last 7 intervals.icu rides without touching Strava', async () => {
    mockGetIntervalsActivities.mockResolvedValue(intervalsRides)
    mockAnalyseStravaActivities.mockResolvedValue({
      assessment: { estimatedFTP: 270, riderType: 'allrounder', notes: '' },
      planUpdates: [],
    })
    setupStore({
      stravaConnection: null,
      intervalsConnection: { athleteId: '0', athleteName: 'Alex' },
      userProfile: { ...baseProfile, currentFTP: undefined, maxHeartRate: undefined },
    })
    render(<OnboardingPage />)
    const user = userEvent.setup()
    await goToAssessment(user)

    await user.click(screen.getByRole('button', { name: 'Analyse & Generate Plan' }))

    await waitFor(() => {
      expect(mockGenerateTrainingPlan).toHaveBeenCalledTimes(1)
    })
    expect(mockGetStravaActivities).not.toHaveBeenCalled()
    expect(mockAnalyseStravaActivities.mock.calls[0][0]).toHaveLength(7)
    expect(mockAnalyseStravaActivities.mock.calls[0][4]).toBe('intervals')
    expect(mockUpdateCurrentUser.mock.calls[0][1]).toMatchObject({
      intervalsAnalysisComplete: true,
      stravaAnalysisComplete: false,
    })
    expect(mockUpdateCurrentUser.mock.calls[1][1]).toEqual({ isOnboarded: true })
    expect(useAppStore.getState().intervalsAnalysisComplete).toBe(true)
  })

  it('drops the intervals.icu error once the athlete picks another way (ai-trainer-ops#212)', async () => {
    // A key stored before saving checked it, refused when the analysis runs.
    mockGetIntervalsActivities.mockRejectedValue(
      Object.assign(new Error('Intervals.icu rejected the API key'), { status: 403 })
    )
    setupStore({
      stravaConnection: null,
      intervalsConnection: { athleteId: '0', athleteName: 'Alex' },
      userProfile: { ...baseProfile, currentFTP: undefined, maxHeartRate: undefined },
    })
    render(<OnboardingPage />)
    const user = userEvent.setup()
    await goToAssessment(user)

    await user.click(screen.getByRole('button', { name: 'Analyse & Generate Plan' }))
    expect(await screen.findByText(/rejected the API key/i)).toBeInTheDocument()

    await user.click(screen.getByText('Without for now'))
    expect(screen.queryByText(/rejected the API key/i)).not.toBeInTheDocument()
  })

  it('drops the intervals.icu error once the athlete disconnects the key', async () => {
    mockGetIntervalsActivities.mockRejectedValue(
      Object.assign(new Error('Intervals.icu rejected the API key'), { status: 403 })
    )
    setupStore({
      stravaConnection: null,
      intervalsConnection: { athleteId: '0', athleteName: 'Alex' },
      userProfile: { ...baseProfile, currentFTP: undefined, maxHeartRate: undefined },
    })
    render(<OnboardingPage />)
    const user = userEvent.setup()
    await goToAssessment(user)

    await user.click(screen.getByRole('button', { name: 'Analyse & Generate Plan' }))
    expect(await screen.findByText(/rejected the API key/i)).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /Disconnect/i }))
    await waitFor(() => expect(screen.queryByText(/rejected the API key/i)).not.toBeInTheDocument())
  })

  it('does not claim an analysis when intervals.icu has no rides yet', async () => {
    mockGetIntervalsActivities.mockResolvedValue([])
    setupStore({
      stravaConnection: null,
      intervalsConnection: { athleteId: '0', athleteName: 'Alex' },
      userProfile: { ...baseProfile, currentFTP: undefined, maxHeartRate: undefined },
    })
    render(<OnboardingPage />)
    const user = userEvent.setup()
    await goToAssessment(user)

    await user.click(screen.getByRole('button', { name: 'Analyse & Generate Plan' }))

    await waitFor(() => {
      expect(mockGenerateTrainingPlan).toHaveBeenCalledTimes(1)
    })
    expect(mockAnalyseStravaActivities).not.toHaveBeenCalled()
    expect(mockUpdateCurrentUser.mock.calls[0][1]).toMatchObject({
      intervalsAnalysisComplete: false,
    })
  })

  it('offers the analysis as soon as the intervals.icu connection arrives', async () => {
    setupStore({
      stravaConnection: null,
      intervalsConnection: null,
    })
    render(<OnboardingPage />)
    const user = userEvent.setup()
    await goToAssessment(user)
    await user.click(screen.getByRole('button', { name: /Imports your rides of the last six months/ }))
    // IntervalsConnect saves the key in-page and writes the connection to the
    // store; no redirect, so no saved progress to restore.
    useAppStore.setState({ intervalsConnection: { athleteId: '0', athleteName: 'Alex' } })
    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Analyse & Generate Plan' })).toBeEnabled()
    })
  })

  it('keeps the metrics the athlete entered ahead of a connected intervals.icu', async () => {
    // The same rule the Strava default always had: typed-in FTP or max HR is a
    // stated choice, a connection is only an offer.
    setupStore({
      intervalsConnection: { athleteId: '0', athleteName: 'Alex' },
      userProfile: { ...baseProfile, currentFTP: 250 },
    })
    render(<OnboardingPage />)
    await goToAssessment(userEvent.setup())

    expect(screen.getByRole('button', { name: 'Continue' })).toBeEnabled()
    expect(screen.queryByRole('button', { name: 'Analyse & Generate Plan' })).not.toBeInTheDocument()
  })

  it.each([
    ['intervals', 'intervals.icu (last 6 months)'],
    ['strava', 'Strava (last 7 rides)'],
    ['manual', 'Manual'],
  ])('names the %s assessment in the summary after a reload', (method, label) => {
    sessionStorage.setItem(
      'ai_trainer_onboarding_progress',
      JSON.stringify({
        step: 5,
        trainingGoal: 'general_fitness',
        raceDate: '',
        raceDescription: '',
        assessmentMethod: method,
        followsTrainingPlan: false,
        fitnessLevel: 'intermediate',
      }),
    )
    setupStore({ stravaConnection: null })
    render(<OnboardingPage />)

    expect(screen.getByText(label)).toBeInTheDocument()
  })

  // ---------------------------------------------------------------------------
  // The name given at registration survives onboarding (ai-trainer-ops#40)
  // ---------------------------------------------------------------------------

  it('never sends a name or email, even when the profile arrives after mount', async () => {
    // The original race: the form copied name and email at mount, before the
    // profile had loaded, and wrote the empty copy back on generate.
    setupStore({ stravaConnection: null, userProfile: null })
    render(<OnboardingPage />)
    setProfile({ ...baseProfile, name: 'Anna Test' })
    const user = userEvent.setup()
    await goToAssessment(user)
    await user.click(screen.getByText('Without for now'))
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByRole('button', { name: /Generate My 14-Day Training Plan/i }))

    await waitFor(() => expect(mockUpdateCurrentUser).toHaveBeenCalledTimes(2))
    const payload = mockUpdateCurrentUser.mock.calls[0][1]
    expect(payload.name).toBeUndefined()
    expect(payload.email).toBeUndefined()
    expect(getProfile()?.name).toBe('Anna Test')
  })

  it('shows the answers in the summary, not the name and email it cannot change', async () => {
    setupStore({ stravaConnection: null, userProfile: { ...baseProfile, name: 'Anna Test' } })
    render(<OnboardingPage />)
    const user = userEvent.setup()
    await goToAssessment(user)
    await user.click(screen.getByText('Without for now'))
    await user.click(screen.getByRole('button', { name: 'Continue' }))

    expect(screen.queryByText('alex@example.com')).not.toBeInTheDocument()
    expect(screen.getByText('cycling')).toBeInTheDocument()
    // As typed: `capitalize` turned "intervals.icu (last 6 months)" into
    // "intervals.icu (last 6 Months)" (ai-trainer-ops#223).
    expect(screen.getByText('cycling')).not.toHaveClass('capitalize')
    expect(screen.getByText('Tue Thu Sat Sun')).toBeInTheDocument()
    // No hours: the coach learns them from the training (ai-trainer-ops#116).
    expect(screen.queryByText(/h\/week/)).not.toBeInTheDocument()
  })

  it('walks through in German when the interface is German (ai-trainer-ops#104)', async () => {
    useAppStore.setState({ uiLanguage: 'de' })
    setupStore({ stravaConnection: null, userProfile: { ...baseProfile, name: 'Anna Test' } })
    render(<OnboardingPage />)
    const user = userEvent.setup()

    expect(screen.getByRole('heading', { name: 'Willkommen, Anna Test!' })).toBeInTheDocument()
    expect(screen.getByText('Frage 1 von 4')).toBeInTheDocument()
    for (let step = 1; step < 5; step++) {
      if (step === 4) await user.click(screen.getByText('Erst mal ohne'))
      await user.click(screen.getByRole('button', { name: 'Weiter' }))
    }

    expect(screen.getByRole('heading', { name: 'Startklar!' })).toBeInTheDocument()
    expect(screen.getByText('Radfahren')).toBeInTheDocument()
    expect(screen.getByText('Di Do Sa So')).toBeInTheDocument()
    expect(screen.getByText('Manuell')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Meinen 14-Tage-Trainingsplan erstellen/ })).toBeInTheDocument()
  })

  it('needs a sport and a day before it moves on (ai-trainer-ops#43)', async () => {
    setupStore({ stravaConnection: null })
    render(<OnboardingPage />)
    const user = userEvent.setup()

    await user.click(screen.getByRole('button', { name: 'Cycling' }))
    expect(screen.getByRole('button', { name: 'Continue' })).toBeDisabled()
    await user.click(screen.getByRole('button', { name: 'Running' }))
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByRole('button', { name: 'Continue' }))

    for (const day of ['Tue', 'Thu', 'Sat', 'Sun']) await user.click(screen.getByRole('button', { name: day }))
    expect(screen.getByText('Pick at least one day.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Continue' })).toBeDisabled()
  })

  it('asks for the days only, not for weekly hours (ai-trainer-ops#116)', async () => {
    setupStore({ stravaConnection: null })
    render(<OnboardingPage />)
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByRole('button', { name: 'Continue' }))

    expect(screen.getByRole('heading', { name: 'When can you train?' })).toBeInTheDocument()
    expect(screen.getByText(/learns from your training how much time you have/)).toBeInTheDocument()
    expect(screen.queryByLabelText(/Hours per week/)).not.toBeInTheDocument()
    expect(screen.queryByRole('slider')).not.toBeInTheDocument()
  })

  it('says the days are a starting point and a preferred day can be told (ai-trainer-ops#204)', async () => {
    setupStore({ stravaConnection: null })
    render(<OnboardingPage />)
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByRole('button', { name: 'Continue' }))

    expect(screen.getByText(/^A starting point, not a fixed rule/)).toBeInTheDocument()
    expect(screen.getByText(/for example Monday rather than Tuesday/)).toBeInTheDocument()
  })

  it('says it in German too', async () => {
    useAppStore.setState({ uiLanguage: 'de' })
    setupStore({ stravaConnection: null })
    render(<OnboardingPage />)
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'Weiter' }))
    await user.click(screen.getByRole('button', { name: 'Weiter' }))

    expect(screen.getByText(/^Ein Startpunkt, keine feste Regel/)).toBeInTheDocument()
    expect(screen.getByText(/zum Beispiel Montag statt Dienstag/)).toBeInTheDocument()
    useAppStore.setState({ uiLanguage: 'en' })
  })

  it('sends the sports and days with the profile the plan is built from, and no hours', async () => {
    setupStore({ stravaConnection: null })
    render(<OnboardingPage />)
    const user = userEvent.setup()

    await user.click(screen.getByRole('button', { name: 'Strength' }))
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByRole('button', { name: 'Mon' }))
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByText('Without for now'))
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByRole('button', { name: /Generate My 14-Day Training Plan/i }))

    await waitFor(() => expect(mockGenerateTrainingPlan).toHaveBeenCalled())
    expect(mockUpdateCurrentUser.mock.calls[0][1]).toMatchObject({
      sports: ['cycling', 'strength'],
      // In week order, not tap order (ai-trainer-ops#233).
      trainingDays: ['monday', 'tuesday', 'thursday', 'saturday', 'sunday'],
    })
    // A limit the athlete confirmed in the chat is left as it is.
    expect(mockUpdateCurrentUser.mock.calls[0][1]).not.toHaveProperty('weeklyHours')
  })

  it('offers walking as a sport and sends it (ai-trainer-ops#182)', async () => {
    setupStore({ stravaConnection: null })
    render(<OnboardingPage />)
    const user = userEvent.setup()

    await user.click(screen.getByRole('button', { name: 'Walking' }))
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByText('Without for now'))
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByRole('button', { name: /Generate My 14-Day Training Plan/i }))

    await waitFor(() => expect(mockGenerateTrainingPlan).toHaveBeenCalled())
    expect(mockUpdateCurrentUser.mock.calls[0][1]).toMatchObject({
      sports: ['cycling', 'walking'],
    })
  })

  it('offers staying healthy as a goal and sends it without a race (ai-trainer-ops#182)', async () => {
    setupStore({ stravaConnection: null })
    render(<OnboardingPage />)
    const user = userEvent.setup()

    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByRole('button', { name: /Stay Healthy/ }))
    expect(screen.getByRole('button', { name: /Stay Healthy/ })).toHaveAttribute('aria-pressed', 'true')
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByText('Without for now'))
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    expect(screen.getByText('Stay Healthy')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /Generate My 14-Day Training Plan/i }))

    await waitFor(() => expect(mockGenerateTrainingPlan).toHaveBeenCalled())
    expect(mockUpdateCurrentUser.mock.calls[0][1]).toMatchObject({ trainingGoal: 'health' })
    expect(mockUpdateCurrentUser.mock.calls[0][1].raceDate).toBeUndefined()
  })

  it('keeps the name in the store when the profile arrives between render and click', async () => {
    setupStore({ stravaConnection: null, userProfile: { ...baseProfile, name: '' } })
    render(<OnboardingPage />)
    const user = userEvent.setup()
    await goToAssessment(user)
    await user.click(screen.getByText('Without for now'))
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    // The profile lands after the last render, just before the click.
    setProfile({ ...baseProfile, name: 'Anna Test' })
    await user.click(screen.getByRole('button', { name: /Generate My 14-Day Training Plan/i }))

    await waitFor(() => expect(mockGenerateTrainingPlan).toHaveBeenCalled())
    expect(getProfile()?.name).toBe('Anna Test')
  })

  it("welcomes with the owner's text, the sports question under it, and no ticked box (ai-trainer-ops#203)", () => {
    setupStore({ stravaConnection: null })
    render(<OnboardingPage />)

    expect(
      screen.getByText(
        'We have 4 short questions to get you started. No worries if you are unsure: talk to your coach later to adapt it, or change it in your settings.',
      ),
    ).toBeInTheDocument()
    expect(screen.getByRole('group', { name: 'Which sports should your plan include?' })).toBeInTheDocument()
    expect(screen.queryByText(/14-day training plan/i, { selector: 'p, span' })).not.toBeInTheDocument()
    expect(screen.queryByText('Four short questions, one tap each')).not.toBeInTheDocument()
    expect(screen.queryByText('Takes about a minute')).not.toBeInTheDocument()
    expect(screen.queryByText('You can change everything later, in chat or Settings')).not.toBeInTheDocument()
    // Four questions, as the welcome text says (ai-trainer-ops#223).
    expect(screen.getByText('Question 1 of 4')).toBeInTheDocument()
  })

  it('welcomes in German with the same text', () => {
    useAppStore.setState({ uiLanguage: 'de' })
    setupStore({ stravaConnection: null })
    render(<OnboardingPage />)

    expect(screen.getByText(/^Wir haben 4 kurze Fragen für den Start\. Keine Sorge, wenn du unsicher bist/)).toBeInTheDocument()
    expect(screen.getByRole('group', { name: 'Welche Sportarten soll dein Plan enthalten?' })).toBeInTheDocument()
    useAppStore.setState({ uiLanguage: 'en' })
  })

  it('welcomes an athlete whose profile has not loaded yet', () => {
    setupStore({ stravaConnection: null, userProfile: null })
    render(<OnboardingPage />)
    expect(screen.getByText(/Welcome, athlete!/)).toBeInTheDocument()
  })

  it('stores no level the athlete never picked, and the summary names none (ai-trainer-ops#214)', async () => {
    setupStore({ stravaConnection: null, userProfile: { ...baseProfile, fitnessLevel: null } })
    render(<OnboardingPage />)
    const user = userEvent.setup()
    await walkTheQuestions(user)

    expect(screen.getByText('Ready to Go!')).toBeInTheDocument()
    expect(screen.queryByText('Fitness Level')).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /Generate My 14-Day Training Plan/i }))
    await waitFor(() => expect(mockUpdateCurrentUser).toHaveBeenCalledTimes(2))
    expect(mockUpdateCurrentUser.mock.calls[0][1].fitnessLevel).toBeNull()
  })

  it('keeps a level the athlete picked in the summary', async () => {
    setupStore({ stravaConnection: null, userProfile: { ...baseProfile, fitnessLevel: 'beginner' } })
    render(<OnboardingPage />)
    await walkTheQuestions(userEvent.setup())

    expect(screen.getByText('Fitness Level')).toBeInTheDocument()
    expect(screen.getByText('beginner')).toBeInTheDocument()
  })

  it('still finishes onboarding without a loaded profile, sending no name', async () => {
    setupStore({ stravaConnection: null, userProfile: null })
    render(<OnboardingPage />)
    const user = userEvent.setup()
    await goToAssessment(user)
    await user.click(screen.getByText('Without for now'))
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByRole('button', { name: /Generate My 14-Day Training Plan/i }))

    await waitFor(() => expect(mockUpdateCurrentUser).toHaveBeenCalledTimes(2))
    expect(mockUpdateCurrentUser.mock.calls[0][1].name).toBeUndefined()
  })
})

// ---------------------------------------------------------------------------
// The conditional key step (ai-trainer-ops#41)
// ---------------------------------------------------------------------------

/** Until the key probe answers, `keyRequired` is false in both modes. The header
 *  no longer shows the order (ai-trainer-ops#223), so wait for the probe itself. */
async function keyProbeAnswered() {
  await waitFor(() => expect(mockFetchAIKeyStatus).toHaveBeenCalled())
  await act(async () => {})
}

/** No "Question n of 4" on screen: the key step and the summary carry no number. */
function noQuestionNumber() {
  expect(screen.queryByText(/^Question \d of 4$/)).not.toBeInTheDocument()
}

/** Walk the four question steps, which is where the order diverges. */
async function walkTheQuestions(user: ReturnType<typeof userEvent.setup>) {
  for (let i = 0; i < 4; i++) {
    // Step 4 preselects nothing for a new account (ai-trainer-ops#391 U7).
    if (i === 3) await user.click(screen.getByText('Without for now'))
    await user.click(screen.getByRole('button', { name: 'Continue' }))
  }
}

describe('the step order follows the deployment', () => {
  it('counts the four questions when the server provides the model', async () => {
    setupStore({ stravaConnection: null })
    render(<OnboardingPage />)
    await keyProbeAnswered()

    expect(screen.getByText('Question 1 of 4')).toBeInTheDocument()
  })

  it('counts the same four when the athlete has to bring a key', async () => {
    // The key step is no question, so it does not change the count
    // (ai-trainer-ops#223).
    mockFetchAIKeyStatus.mockResolvedValue({ keyRequired: true })
    setupStore({ stravaConnection: null })
    render(<OnboardingPage />)
    await keyProbeAnswered()

    expect(screen.getByText('Question 1 of 4')).toBeInTheDocument()
  })

  it('never asks a hosted athlete for a key', async () => {
    setupStore({ stravaConnection: null })
    render(<OnboardingPage />)
    const user = userEvent.setup()
    await keyProbeAnswered()

    await walkTheQuestions(user)

    expect(screen.getByText('Ready to Go!')).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: /add your gemini key/i })).not.toBeInTheDocument()
    noQuestionNumber()
  })

  it('puts the key step between the questions and the summary', async () => {
    // Before the summary, so "Generate" is never a button that cannot work;
    // after the questions, so nothing is asked for before the athlete knows
    // what they are getting.
    mockFetchAIKeyStatus.mockResolvedValue({ keyRequired: true })
    setupStore({ stravaConnection: null })
    render(<OnboardingPage />)
    const user = userEvent.setup()
    await keyProbeAnswered()

    await walkTheQuestions(user)

    expect(screen.getByRole('heading', { name: /add your gemini key/i })).toBeInTheDocument()
    expect(screen.queryByText('Ready to Go!')).not.toBeInTheDocument()
    noQuestionNumber()
  })

  it('treats a backend that does not know the field as hosted', async () => {
    // An older backend. Asking for a key nobody needs is a worse failure than
    // the one this fixes.
    mockFetchAIKeyStatus.mockResolvedValue({
      provider: 'gemini',
      hasOpenaiKey: false,
      hasGeminiKey: false,
    })
    setupStore({ stravaConnection: null })
    render(<OnboardingPage />)
    const user = userEvent.setup()
    await keyProbeAnswered()

    await walkTheQuestions(user)

    expect(screen.getByText('Ready to Go!')).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: /add your gemini key/i })).not.toBeInTheDocument()
  })

  it('carries on quietly when the status request fails outright', async () => {
    mockFetchAIKeyStatus.mockRejectedValue(new Error('network unreachable'))
    setupStore({ stravaConnection: null })
    render(<OnboardingPage />)
    const user = userEvent.setup()
    await keyProbeAnswered()

    await walkTheQuestions(user)

    // No banner on the welcome screen of a flow that still works, and the
    // generate path recovers on its own.
    expect(screen.getByText('Ready to Go!')).toBeInTheDocument()
    expect(screen.queryByText(/network unreachable/i)).not.toBeInTheDocument()
  })
})

describe('the key step', () => {
  async function reachKeyStep() {
    mockFetchAIKeyStatus.mockResolvedValue({ keyRequired: true })
    setupStore({ stravaConnection: null })
    render(<OnboardingPage />)
    const user = userEvent.setup()
    await keyProbeAnswered()
    await walkTheQuestions(user)
    await screen.findByRole('heading', { name: /add your gemini key/i })
    return user
  }

  it('links to the guide and offers both buttons', async () => {
    await reachKeyStep()

    const link = screen.getByRole('link', { name: /get a key/i })
    expect(link).toHaveAttribute('href', 'https://aistudio.google.com/apikey')
    // A new tab without handing over the opener.
    expect(link).toHaveAttribute('rel', expect.stringContaining('noreferrer'))
    expect(screen.getByRole('button', { name: /test key/i })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /save and continue/i })).toBeInTheDocument()
  })

  it('keeps both buttons out of reach until something is typed', async () => {
    await reachKeyStep()

    expect(screen.getByRole('button', { name: /test key/i })).toBeDisabled()
    expect(screen.getByRole('button', { name: /save and continue/i })).toBeDisabled()
  })

  it('does not show the key in plain text', async () => {
    const user = await reachKeyStep()
    const field = screen.getByLabelText(/gemini api key/i)

    await user.type(field, 'AIzaSecret')

    expect(field).toHaveAttribute('type', 'password')
    expect(field).toHaveAttribute('autocomplete', 'off')
  })

  it('says so when the key works, without storing it', async () => {
    const user = await reachKeyStep()
    mockTestAIKey.mockResolvedValue({ ok: true })

    await user.type(screen.getByLabelText(/gemini api key/i), 'AIzaGood')
    await user.click(screen.getByRole('button', { name: /test key/i }))

    expect(await screen.findByText('The key works.')).toBeInTheDocument()
    expect(mockTestAIKey).toHaveBeenCalledWith('token-123', 'gemini', 'AIzaGood')
    expect(mockSaveAIKey).not.toHaveBeenCalled()
    // Still here: a test is not a commitment.
    expect(screen.getByRole('heading', { name: /add your gemini key/i })).toBeInTheDocument()
  })

  it("shows the provider's own complaint about a bad key", async () => {
    const user = await reachKeyStep()
    mockTestAIKey.mockRejectedValue(new Error('Key validation failed.'))

    await user.type(screen.getByLabelText(/gemini api key/i), 'AIzaBad')
    await user.click(screen.getByRole('button', { name: /test key/i }))

    expect(await screen.findByText('Key validation failed.')).toBeInTheDocument()
    expect(screen.queryByText('The key works.')).not.toBeInTheDocument()
  })

  it('forgets that a key was tested once it is edited', async () => {
    // Otherwise "The key works." stays on screen above a different key.
    const user = await reachKeyStep()
    mockTestAIKey.mockResolvedValue({ ok: true })

    await user.type(screen.getByLabelText(/gemini api key/i), 'AIzaGood')
    await user.click(screen.getByRole('button', { name: /test key/i }))
    await screen.findByText('The key works.')

    await user.type(screen.getByLabelText(/gemini api key/i), 'X')

    expect(screen.queryByText('The key works.')).not.toBeInTheDocument()
  })

  it('saves the key and moves to the summary', async () => {
    const user = await reachKeyStep()
    mockSaveAIKey.mockResolvedValue({ keyRequired: false })

    await user.type(screen.getByLabelText(/gemini api key/i), 'AIzaGood')
    await user.click(screen.getByRole('button', { name: /save and continue/i }))

    expect(await screen.findByText('Ready to Go!')).toBeInTheDocument()
    expect(mockSaveAIKey).toHaveBeenCalledWith('token-123', 'gemini', 'AIzaGood')
    // And the key step leaves the order, because nothing is required any
    // more: Back goes to the last question.
    await user.click(screen.getByRole('button', { name: '← Back' }))
    expect(screen.getByText('Question 4 of 4')).toBeInTheDocument()
  })

  it('stays put when the backend stores the key and still cannot use it', async () => {
    // A 200 is not the answer. The endpoint recomputes `keyRequired`, and
    // advancing on the status code alone would put the athlete back on
    // "Generate" with the same 402 — the loop ai-trainer-ops#41 describes.
    const user = await reachKeyStep()
    mockSaveAIKey.mockResolvedValue({ keyRequired: true })

    await user.type(screen.getByLabelText(/gemini api key/i), 'AIzaWrongProvider')
    await user.click(screen.getByRole('button', { name: /save and continue/i }))

    expect(await screen.findByText(/still cannot reach a model with it/i)).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: /add your gemini key/i })).toBeInTheDocument()
    expect(screen.queryByText('Ready to Go!')).not.toBeInTheDocument()
  })

  it('does not let Continue walk past it', async () => {
    // The step advances through Save, which is what writes the key. A Continue
    // that moved on without saving would hand over the same 402 one screen on.
    await reachKeyStep()

    for (const button of screen.queryAllByRole('button', { name: 'Continue' })) {
      expect(button).toBeDisabled()
    }
  })

  it('does not offer "Analyse & Generate Plan" while a key is still missing', async () => {
    // A connected athlete generates straight from the assessment step. That
    // shortcut has to stop at the key step too, or it skips the one screen that
    // can fix the 402.
    mockFetchAIKeyStatus.mockResolvedValue({ keyRequired: true })
    setupStore({
      stravaConnection: { athleteId: 1, athleteName: 'Alex' },
    } as never)
    render(<OnboardingPage />)
    const user = userEvent.setup()
    await keyProbeAnswered()

    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByRole('button', { name: 'Continue' }))

    expect(
      screen.queryByRole('button', { name: /analyse & generate plan/i })
    ).not.toBeInTheDocument()
    expect(mockGenerateTrainingPlan).not.toHaveBeenCalled()
  })
})

describe('when generation fails for want of a key', () => {
  it('leaves an unrelated failure on the summary, where the retry is', async () => {
    // Only a missing key is answered by the key step. Redirecting on every
    // error would send someone whose model timed out to a page asking for a
    // credential they already have.
    mockGenerateTrainingPlan.mockRejectedValue(new Error('The model timed out.'))
    setupStore({ stravaConnection: null })
    render(<OnboardingPage />)
    const user = userEvent.setup()
    await keyProbeAnswered()
    await walkTheQuestions(user)

    await user.click(screen.getByRole('button', { name: /Generate My 14-Day Training Plan/i }))

    expect(await screen.findByText('The model timed out.')).toBeInTheDocument()
    expect(screen.getByText('Ready to Go!')).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: /add your gemini key/i })).not.toBeInTheDocument()
  })
})

describe('resuming on the key step', () => {
  // `step` is restored from `sessionStorage` so the Strava OAuth redirect does
  // not lose a half-finished onboarding. That means the key step's id can come
  // back on a load where nothing yet knows whether a key is needed — the path
  // the review found, and which my `position` clamp had only half covered.

  /** Exactly what `saveOnboardingProgress` writes, with the athlete on step 6.
   *
   * The key and the field list are copied from the component on purpose: a
   * fixture that is merely *plausible* restores nothing, the page starts at step
   * 1, and every test below passes while measuring the wrong thing. The first
   * version of this helper used a made-up key and did exactly that.
   */
  function resumeAtKeyStep() {
    sessionStorage.setItem(
      'ai_trainer_onboarding_progress',
      JSON.stringify({
        step: 6,
        trainingGoal: 'general_fitness',
        raceDate: '',
        raceDescription: '',
        assessmentMethod: 'manual',
        followsTrainingPlan: false,
        fitnessLevel: 'intermediate',
      })
    )
  }

  it('restores the step at all', () => {
    // The guard under the fixture above. If the key or the shape is wrong the
    // page simply starts at step 1, and "not on the key step" is then true for
    // a reason that has nothing to do with what is being tested.
    resumeAtKeyStep()
    mockFetchAIKeyStatus.mockReturnValue(new Promise(() => {}))
    setupStore({ stravaConnection: null })
    render(<OnboardingPage />)

    expect(screen.getByRole('heading', { name: /add your gemini key/i })).toBeInTheDocument()
    expect(screen.queryByText(/question 1 of/i)).not.toBeInTheDocument()
  })

  it('leaves the key step when the deployment turns out not to need one', async () => {
    // A hosted athlete with a stale step 6 — from a 402 reroute on a deployment
    // that has since been given a global key, or a key added in another tab.
    // Before this they were shown a form for a credential they did not need,
    // with Continue disabled and Back leading nowhere: Save was the only way
    // out.
    resumeAtKeyStep()
    mockFetchAIKeyStatus.mockResolvedValue({ keyRequired: false })
    setupStore({ stravaConnection: null })
    render(<OnboardingPage />)

    expect(await screen.findByText('Ready to Go!')).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: /add your gemini key/i })).not.toBeInTheDocument()
    noQuestionNumber()
  })

  it('stays on the key step when one really is needed', async () => {
    // The other half. A redirect that fired on `keyRequired`'s initial `false`
    // would throw a BYOK athlete straight back at the summary.
    resumeAtKeyStep()
    mockFetchAIKeyStatus.mockResolvedValue({ keyRequired: true })
    setupStore({ stravaConnection: null })
    render(<OnboardingPage />)

    expect(
      await screen.findByRole('heading', { name: /add your gemini key/i })
    ).toBeInTheDocument()
    noQuestionNumber()
  })

  it('counts the resumed step correctly, and offers a way back', async () => {
    // Without the key step in the order the header read "Step 1 of 5" over the
    // key form, and Back had nothing to go back to. Now the key step carries no
    // number at all (ai-trainer-ops#223).
    resumeAtKeyStep()
    mockFetchAIKeyStatus.mockResolvedValue({ keyRequired: true })
    setupStore({ stravaConnection: null })
    render(<OnboardingPage />)
    await screen.findByRole('heading', { name: /add your gemini key/i })

    noQuestionNumber()
    const back = screen.getByRole('button', { name: 'Back' })
    expect(back).toBeEnabled()

    await userEvent.setup().click(back)

    // The assessment step, which is what precedes it.
    expect(screen.getByText('Question 4 of 4')).toBeInTheDocument()
  })

  it('does not park a resumed session there when the probe fails', async () => {
    // A failed probe counts as "known", so the athlete is sent on rather than
    // left on a screen with no way off it. If a key really is needed the 402
    // from Generate brings them straight back.
    resumeAtKeyStep()
    mockFetchAIKeyStatus.mockRejectedValue(new Error('network'))
    setupStore({ stravaConnection: null })
    render(<OnboardingPage />)

    expect(await screen.findByText('Ready to Go!')).toBeInTheDocument()
  })

  it('withholds the generate shortcut until the key question is answered', async () => {
    // The race the review called minor. Until the probe answers, `keyRequired`
    // is false, so a quick Strava-connected athlete could take the shortcut and
    // collect a 402.
    let settle: (value: unknown) => void = () => {}
    mockFetchAIKeyStatus.mockReturnValue(
      new Promise((resolve) => {
        settle = resolve
      })
    )
    setupStore({ stravaConnection: { athleteId: 1, athleteName: 'Alex' } } as never)
    render(<OnboardingPage />)
    const user = userEvent.setup()

    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(screen.getByRole('button', { name: 'Continue' }))

    // On the assessment step, connected, and the shortcut is not offered yet.
    expect(
      screen.queryByRole('button', { name: /analyse & generate plan/i })
    ).not.toBeInTheDocument()

    settle({ keyRequired: false })

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /analyse & generate plan/i })).toBeInTheDocument()
    })
  })
})

describe('the probe and the 402, in both orders', () => {
  // The re-review's finding, and its own request: cover both orderings. A 402
  // is proof that a key is needed; the probe is a forecast. If the forecast
  // lands second it must not overrule the proof.

  it('keeps the athlete on the key step when the probe answers after the 402', async () => {
    let settle: (value: unknown) => void = () => {}
    mockFetchAIKeyStatus.mockReturnValue(
      new Promise((resolve) => {
        settle = resolve
      })
    )
    mockGenerateTrainingPlan.mockRejectedValue(
      new Error('No gemini API key configured. Please add your key in Settings → AI Provider.')
    )
    setupStore({ stravaConnection: null })
    render(<OnboardingPage />)
    const user = userEvent.setup()

    // Walk to the summary while the probe is still in flight, and fail there.
    for (let i = 0; i < 4; i++) {
      if (i === 3) await user.click(screen.getByText('Without for now'))
      await user.click(screen.getByRole('button', { name: 'Continue' }))
    }
    await user.click(screen.getByRole('button', { name: /Generate My 14-Day Training Plan/i }))
    await waitFor(() => {
      expect(screen.getByRole('heading', { name: /add your gemini key/i })).toBeInTheDocument()
    })

    // Now the forecast arrives, and disagrees.
    //
    // Inside `act`, which is the whole difference between this test working and
    // not: the first version called `settle` and asserted immediately, which
    // passes before React has processed the resolution at all. Both mutations
    // survived it. `act` flushes the promise and the state updates it causes,
    // so what follows is read after the race has been run.
    await act(async () => {
      settle({ keyRequired: false })
    })

    // It loses. Without the ref the redirect effect carried the athlete off to
    // a summary whose Generate button was about to 402 again.
    expect(screen.getByRole('heading', { name: /add your gemini key/i })).toBeInTheDocument()
    expect(screen.queryByText('Ready to Go!')).not.toBeInTheDocument()
  })

  // ai-trainer-ops#95: the allowance message names Settings, which onboarding cannot reach.
  it('sends the athlete to the key step when the free allowance is spent', async () => {
    mockFetchAIKeyStatus.mockResolvedValue({ keyRequired: false })
    mockGenerateTrainingPlan.mockRejectedValue(
      Object.assign(new Error('The free coaching on this server has reached its limit for today.'), { status: 402 })
    )
    setupStore({ stravaConnection: null })
    render(<OnboardingPage />)
    const user = userEvent.setup()
    await screen.findByText(/Question 1 of/)

    for (let i = 0; i < 4; i++) {
      if (i === 3) await user.click(screen.getByText('Without for now'))
      await user.click(screen.getByRole('button', { name: 'Continue' }))
    }
    await user.click(screen.getByRole('button', { name: /Generate My 14-Day Training Plan/i }))

    expect(await screen.findByText(/free coaching on this server is used up for now/)).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: /add your gemini key/i })).toBeInTheDocument()
  })

  it('says what happened when the model fails while writing the first plan', async () => {
    mockFetchAIKeyStatus.mockResolvedValue({ keyRequired: false })
    mockGenerateTrainingPlan.mockRejectedValue(
      Object.assign(new Error('The AI model did not answer just now. Nothing was changed. Try again in a minute.'), {
        status: 502,
      })
    )
    setupStore({ stravaConnection: null })
    render(<OnboardingPage />)
    const user = userEvent.setup()
    await screen.findByText(/Question 1 of/)

    for (let i = 0; i < 4; i++) {
      if (i === 3) await user.click(screen.getByText('Without for now'))
      await user.click(screen.getByRole('button', { name: 'Continue' }))
    }
    await user.click(screen.getByRole('button', { name: /Generate My 14-Day Training Plan/i }))

    expect(await screen.findByText(/The AI model did not answer just now/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Generate My 14-Day Training Plan/i })).toBeEnabled()
  })

  it('still lets the probe decide when it answers first', async () => {
    // The other order: no proof yet, so the forecast is all there is.
    mockFetchAIKeyStatus.mockResolvedValue({ keyRequired: true })
    setupStore({ stravaConnection: null })
    render(<OnboardingPage />)
    const user = userEvent.setup()
    await keyProbeAnswered()

    for (let i = 0; i < 4; i++) {
      if (i === 3) await user.click(screen.getByText('Without for now'))
      await user.click(screen.getByRole('button', { name: 'Continue' }))
    }

    expect(screen.getByRole('heading', { name: /add your gemini key/i })).toBeInTheDocument()
  })

  it('ignores a probe that lands after a key was saved', async () => {
    // The re-review's second minor point, and the reason the ref is now *set*
    // on a successful save rather than cleared. `PUT /users/me/ai-key`
    // recomputes `keyRequired` server-side, so its answer is the same kind of
    // thing as the 402 — proof, pointing the other way. A probe resolving with
    // a stale `true` afterwards put the key step back into the order, behind a
    // step the athlete had already finished: the header read "Step 6 of 6".
    let settle: (value: unknown) => void = () => {}
    mockFetchAIKeyStatus.mockReturnValue(
      new Promise((resolve) => {
        settle = resolve
      })
    )
    mockGenerateTrainingPlan.mockRejectedValueOnce(
      new Error('No gemini API key configured. Please add your key in Settings → AI Provider.')
    )
    mockSaveAIKey.mockResolvedValue({ keyRequired: false })
    setupStore({ stravaConnection: null })
    render(<OnboardingPage />)
    const user = userEvent.setup()

    for (let i = 0; i < 4; i++) {
      if (i === 3) await user.click(screen.getByText('Without for now'))
      await user.click(screen.getByRole('button', { name: 'Continue' }))
    }
    await user.click(screen.getByRole('button', { name: /Generate My 14-Day Training Plan/i }))
    await waitFor(() => {
      expect(screen.getByRole('heading', { name: /add your gemini key/i })).toBeInTheDocument()
    })

    await user.type(screen.getByLabelText(/gemini api key/i), 'AIzaGood')
    await user.click(screen.getByRole('button', { name: /save and continue/i }))
    expect(await screen.findByText('Ready to Go!')).toBeInTheDocument()

    // Only now does the probe answer, with what it saw before any of this.
    await act(async () => {
      settle({ keyRequired: true })
    })

    expect(screen.getByText('Ready to Go!')).toBeInTheDocument()
    // Back goes to the last question, not to the finished key step.
    await user.click(screen.getByRole('button', { name: '← Back' }))
    expect(screen.getByText('Question 4 of 4')).toBeInTheDocument()
  })

  it('reaches the summary after a 402 once a key is actually saved', async () => {
    // The full loop the issue describes, closed: fail, get asked, supply, carry
    // on. Also the only observable consequence of the proof being spent on a
    // successful save — the redirect effect must not fight `setStep` here.
    //
    // It does *not* cover the ref being cleared. The probe runs once, on mount,
    // so after a save there is no later probe left to be corrected by; clearing
    // it is insurance against a second probe that does not exist yet, and
    // mutating the line away changes nothing observable. Said plainly rather
    // than left as a test that looks like it covers it.
    mockFetchAIKeyStatus.mockResolvedValue({ keyRequired: false })
    mockGenerateTrainingPlan.mockRejectedValueOnce(
      new Error('No gemini API key configured. Please add your key in Settings → AI Provider.')
    )
    mockSaveAIKey.mockResolvedValue({ keyRequired: false })
    setupStore({ stravaConnection: null })
    render(<OnboardingPage />)
    const user = userEvent.setup()
    await keyProbeAnswered()
    for (let i = 0; i < 4; i++) {
      if (i === 3) await user.click(screen.getByText('Without for now'))
      await user.click(screen.getByRole('button', { name: 'Continue' }))
    }

    await user.click(screen.getByRole('button', { name: /Generate My 14-Day Training Plan/i }))
    await waitFor(() => {
      expect(screen.getByRole('heading', { name: /add your gemini key/i })).toBeInTheDocument()
    })

    await user.type(screen.getByLabelText(/gemini api key/i), 'AIzaGood')
    await user.click(screen.getByRole('button', { name: /save and continue/i }))

    expect(await screen.findByText('Ready to Go!')).toBeInTheDocument()
  })
})

describe('back from the Strava OAuth redirect (ai-trainer-ops#274)', () => {
  function returnFromStrava() {
    sessionStorage.setItem(
      ONBOARDING_STORAGE_KEY,
      JSON.stringify({
        step: 4,
        trainingGoal: 'general_fitness',
        raceDate: '',
        raceDescription: '',
        assessmentMethod: 'strava',
        fitnessLevel: 'beginner',
        sports: ['cycling', 'running'],
        trainingDays: ['monday', 'wednesday'],
      }),
    )
    setupStore()
    render(<OnboardingPage />)
  }

  it('generates once Strava is connected, with the answers given before the redirect', async () => {
    returnFromStrava()
    expect(mockGenerateTrainingPlan).not.toHaveBeenCalled()

    act(() => useAppStore.setState({ stravaConnection: { athleteId: 7, athleteName: 'Alex' } }))

    await waitFor(() => expect(mockGenerateTrainingPlan).toHaveBeenCalledTimes(1))
    expect(mockUpdateCurrentUser).toHaveBeenCalledWith(
      'token-123',
      expect.objectContaining({ sports: ['cycling', 'running'], trainingDays: ['monday', 'wednesday'], fitnessLevel: 'beginner' }),
    )
  })

  it('generates only the once, whatever changes after', async () => {
    returnFromStrava()
    act(() => useAppStore.setState({ stravaConnection: { athleteId: 7, athleteName: 'Alex' } }))
    await waitFor(() => expect(mockGenerateTrainingPlan).toHaveBeenCalledTimes(1))

    act(() => useAppStore.setState({ stravaConnection: { athleteId: 8, athleteName: 'Alex again' } }))

    await act(async () => {
      await Promise.resolve()
    })
    expect(mockGenerateTrainingPlan).toHaveBeenCalledTimes(1)
  })
})
