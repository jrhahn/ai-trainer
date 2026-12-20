import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Routes, Route } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import WorkoutPage from './WorkoutPage'
import { useAppStore } from '../store/useAppStore'
import type { TrainingDay } from '../store/useAppStore'
import { setPlan } from '../queries/plan'
import { setProfile } from '../queries/profile'

const { mockRateCompletedWorkout, mockFetchTrainingPlan, mockSaveTrainingPlan, mockSaveWorkoutLog, mockFetchPlanHistory, mockAnswerRidePurpose, mockFetchRideMetricsHistory } = vi.hoisted(() => ({
  mockRateCompletedWorkout: vi.fn(),
  mockFetchTrainingPlan: vi.fn(),
  mockSaveTrainingPlan: vi.fn(),
  mockSaveWorkoutLog: vi.fn(),
  mockFetchPlanHistory: vi.fn(),
  mockAnswerRidePurpose: vi.fn(),
  mockFetchRideMetricsHistory: vi.fn(),
}))

vi.mock('../services/ai', () => ({ rateCompletedWorkout: mockRateCompletedWorkout }))
vi.mock('../services/user', () => ({
  fetchTrainingPlan: mockFetchTrainingPlan,
  saveTrainingPlan: mockSaveTrainingPlan,
  saveWorkoutLog: mockSaveWorkoutLog,
  fetchPlanHistory: mockFetchPlanHistory,
  // Reached through the embedded SessionPurposeQuestion (#580).
  answerRidePurpose: mockAnswerRidePurpose,
  fetchRideMetricsHistory: mockFetchRideMetricsHistory,
  // The day's entered activities show what was entered (ai-trainer-ops#207).
  fetchWorkoutLogs: vi.fn().mockResolvedValue({}),
}))

// AIChat is heavy - stub it out
vi.mock('../components/AIChat', () => ({
  default: () => <div data-testid="ai-chat-stub" />,
}))

const TODAY = '2025-01-15'
const mockDay: TrainingDay = {
  date: TODAY,
  workoutType: 'intervals',
  title: 'VO2max Intervals',
  description: '5x4min at 120% FTP',
  durationMinutes: 60,
  targetPower: { low: 300, high: 340 },
}

function renderWorkoutPage(date: string) {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { mutations: { retry: false } } })}>
      <MemoryRouter initialEntries={[`/workout/${date}`]}>
        <Routes>
          <Route path="/workout/:date" element={<WorkoutPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  )
}

beforeEach(() => {
  useAppStore.getState().resetAll()
  vi.clearAllMocks()
  mockRateCompletedWorkout.mockResolvedValue('Great session!')
  mockFetchTrainingPlan.mockResolvedValue([mockDay])
  mockSaveTrainingPlan.mockResolvedValue([])
  mockSaveWorkoutLog.mockResolvedValue(undefined)
  mockFetchPlanHistory.mockResolvedValue([])
})

describe('WorkoutPage', () => {
  it('shows what was done on a day the plan does not cover (ai-trainer-ops#47)', () => {
    const unplanned = '2099-01-02'
    mockFetchPlanHistory.mockResolvedValue([])
    setPlan([mockDay])
    useAppStore.setState({
      authToken: 'tok',
      rideMetricsHistory: [
        {
          stravaActivityId: 9,
          activityDate: unplanned,
          sportType: 'running',
          activitySource: 'logged',
          externalActivityId: `${unplanned}#100`,
          durationSeconds: 2400,
        },
      ],
    })

    renderWorkoutPage(unplanned)

    expect(screen.getByText('What you did this day')).toBeInTheDocument()
    expect(screen.getByText('Entered by you')).toBeInTheDocument()
  })

  it('shows what was done alongside a planned session', () => {
    setPlan([mockDay])
    useAppStore.setState({
      authToken: 'tok',
      rideMetricsHistory: [
        { stravaActivityId: 10, activityDate: TODAY, sportType: 'Ride', activityName: 'Lunch Ride', durationSeconds: 3600 },
      ],
    })

    renderWorkoutPage(TODAY)

    expect(screen.getByText('Lunch Ride')).toBeInTheDocument()
  })

  it('shows the change history for a date outside the current plan window', async () => {
    // A completed/past day gets pruned from the rolling plan window, but its
    // history still exists — the page must surface it, not dead-end (#357).
    const prunedDate = '2099-01-01'
    setPlan([mockDay])
    useAppStore.setState({ authToken: 'tok' })
    mockFetchPlanHistory.mockResolvedValue([
      {
        id: 'h1',
        date: prunedDate,
        source: 'coach_chat',
        applied: true,
        recordedAt: '2099-01-01T10:00:00Z',
        oldDay: null,
        newDay: { workoutType: 'endurance', title: 'Zone 2 Ride' },
      },
    ])

    renderWorkoutPage(prunedDate)

    // The dead-end message is gone; the fallback explains the day left the plan.
    expect(screen.queryByText('Workout not found.')).not.toBeInTheDocument()
    expect(
      await screen.findByText(/no longer part of your current plan/i),
    ).toBeInTheDocument()

    // History auto-loads for an out-of-window day (no manual expand needed).
    expect(
      await screen.findByText('From our chat: Added endurance — Zone 2 Ride'),
    ).toBeInTheDocument()
    expect(mockFetchPlanHistory).toHaveBeenCalledWith('tok', prunedDate)
  })

  it('does not call a day the plan never held "no longer part" of it (ai-trainer-ops#207)', async () => {
    // A day before the plan began, where a new athlete enters past sessions by
    // hand: it has no history, because the plan never covered it.
    const beforeStart = '2024-03-04'
    setPlan([mockDay])
    useAppStore.setState({ authToken: 'tok' })
    mockFetchPlanHistory.mockResolvedValue([])

    renderWorkoutPage(beforeStart)

    expect(await screen.findByText('Your plan does not cover this day.')).toBeInTheDocument()
    expect(screen.queryByText(/no longer part of your current plan/i)).not.toBeInTheDocument()
  })

  it('names a changed day by its title in the interface language (ai-trainer-ops#258)', async () => {
    const prunedDate = '2099-01-01'
    setPlan([mockDay])
    useAppStore.setState({ authToken: 'tok', uiLanguage: 'de', planTranslations: { 'Zone 2 Ride': 'Fahrt in Zone 2' } })
    try {
      mockFetchPlanHistory.mockResolvedValue([
        {
          id: 'h1',
          date: prunedDate,
          source: 'coach_chat',
          applied: true,
          recordedAt: '2099-01-01T10:00:00Z',
          oldDay: null,
          newDay: { workoutType: 'endurance', title: 'Zone 2 Ride' },
        },
      ])

      renderWorkoutPage(prunedDate)

      expect(await screen.findByText(/— Fahrt in Zone 2/)).toBeInTheDocument()
    } finally {
      useAppStore.setState({ uiLanguage: 'auto' })
    }
  })

  it('says nothing about the plan while the history is still loading', () => {
    setPlan([mockDay])
    useAppStore.setState({ authToken: 'tok' })
    mockFetchPlanHistory.mockReturnValue(new Promise(() => {}))

    renderWorkoutPage('2024-03-04')

    expect(screen.queryByText('Your plan does not cover this day.')).not.toBeInTheDocument()
    expect(screen.queryByText(/no longer part of your current plan/i)).not.toBeInTheDocument()
  })

  it('renders workout details when the day exists in the plan', () => {
    setPlan([mockDay])
    useAppStore.setState({ authToken: 'tok' })
    renderWorkoutPage(TODAY)

    expect(screen.getByText('VO2max Intervals')).toBeInTheDocument()
    expect(screen.getByText('5x4min at 120% FTP')).toBeInTheDocument()
    expect(screen.getByText(/1 h/)).toBeInTheDocument()
    expect(screen.getByText(/300–340 W/)).toBeInTheDocument()
  })

  it('names the date once and shows the session in the dashboard card (ai-trainer-ops#92)', () => {
    setPlan([mockDay])
    useAppStore.setState({ authToken: 'tok' })
    renderWorkoutPage(TODAY)

    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('January 15, 2025')
    expect(screen.getByRole('heading', { level: 2, name: 'VO2max Intervals' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Something is off' })).toBeInTheDocument()
  })

  it('marks a ridden session done, but not one of two from a single ride', () => {
    const ride = { stravaActivityId: 1, activityDate: TODAY, sportType: 'Ride' }
    setPlan([mockDay])
    useAppStore.setState({ authToken: 'tok', rideMetricsHistory: [ride] as never })
    const { unmount } = renderWorkoutPage(TODAY)
    expect(screen.getByText('Done')).toBeInTheDocument()
    // Ridden but not logged: how it felt can still be added, and the button says so.
    expect(screen.getByRole('button', { name: 'Log how it went' })).toBeInTheDocument()
    unmount()

    setPlan([mockDay, { ...mockDay, slot: 1, title: 'Second ride' }])
    renderWorkoutPage(TODAY)
    expect(screen.queryByText('Done')).not.toBeInTheDocument()
  })

  it('shows the Log Completed Workout button for an incomplete non-rest workout', () => {
    setPlan([mockDay])
    useAppStore.setState({ authToken: 'tok' })
    renderWorkoutPage(TODAY)

    expect(screen.getByRole('button', { name: /log completed workout/i })).toBeInTheDocument()
  })

  it('does not show the Log button for a rest day', () => {
    const restDay: TrainingDay = { ...mockDay, workoutType: 'rest', title: 'Rest Day' }
    setPlan([restDay])
    useAppStore.setState({ authToken: 'tok' })
    renderWorkoutPage(TODAY)

    expect(screen.queryByRole('button', { name: /log completed workout/i })).not.toBeInTheDocument()
  })

  it('shows the workout feedback form after clicking Log Completed Workout', async () => {
    setPlan([mockDay])
    useAppStore.setState({ authToken: 'tok' })
    renderWorkoutPage(TODAY)

    await userEvent.click(screen.getByRole('button', { name: /log completed workout/i }))

    expect(screen.getByRole('heading', { name: 'Log an activity' })).toBeInTheDocument()
    expect(screen.getByText(/Duration \(minutes\)/i)).toBeInTheDocument()
  })

  it('logs the workout and requests coach feedback after submitting the feedback form', async () => {
    setPlan([mockDay])
    setProfile({
        name: 'Alice',
        email: 'alice@example.com',
        bikeType: 'road',
        trainingGoal: 'general_fitness',
        followsTrainingPlan: true,
        fitnessLevel: 'intermediate',
      })
    useAppStore.setState({
      authToken: 'tok-123',
    })
    renderWorkoutPage(TODAY)

    await userEvent.click(screen.getByRole('button', { name: /log completed workout/i }))
    await userEvent.click(screen.getByRole('button', { name: 'Save session' }))

    await waitFor(() => {
      // Slot 0 — the day's only session (#496).
      expect(mockSaveWorkoutLog).toHaveBeenCalledWith('tok-123', TODAY, expect.anything(), 0)
      expect(mockRateCompletedWorkout).toHaveBeenCalled()
    })
  })

  it('leaves the effort out of the log when nobody reported one (ai-trainer-ops#311)', () => {
    setPlan([
      {
        ...mockDay,
        completed: true,
        feedback: {
          actualDurationMinutes: 30,
          perceivedEffort: 0,
          notes: 'Imported from .gpx file: morning.gpx',
          completedAt: '2025-01-15T07:00:00Z',
        },
      },
    ])
    useAppStore.setState({ authToken: 'tok' })
    renderWorkoutPage(TODAY)

    expect(screen.getByText('Your Workout Log')).toBeInTheDocument()
    expect(screen.queryByText(/Effort:/)).not.toBeInTheDocument()
  })

  it('shows existing workout feedback summary when the day is already completed', () => {
    const completedDay: TrainingDay = {
      ...mockDay,
      completed: true,
      feedback: {
        actualDurationMinutes: 55,
        perceivedEffort: 4,
        notes: 'Really tough session',
        completedAt: '2025-01-15T10:00:00Z',
      },
      coachFeedback: 'Excellent effort — threshold power looks strong.',
    }
    setPlan([completedDay])
    useAppStore.setState({ authToken: 'tok' })
    renderWorkoutPage(TODAY)

    expect(screen.getByText('Your Workout Log')).toBeInTheDocument()
    expect(screen.getByText(/55 min/)).toBeInTheDocument()
    expect(screen.getByText('Really tough session')).toBeInTheDocument()
    expect(screen.getByText(/Excellent effort/)).toBeInTheDocument()
  })

  it('shows every measured figure of a log, and no log button once logged', () => {
    const completedDay: TrainingDay = {
      ...mockDay,
      completed: true,
      feedback: {
        actualDurationMinutes: 62,
        averagePower: 231,
        averageHeartRate: 148,
        peakPower: 612,
        perceivedEffort: 3,
        notes: '',
        completedAt: '2025-01-15T10:00:00Z',
      },
    }
    setPlan([completedDay])
    useAppStore.setState({ authToken: 'tok' })
    renderWorkoutPage(TODAY)

    expect(screen.getByText('Avg Power: 231W')).toBeInTheDocument()
    expect(screen.getByText('Avg HR: 148 bpm')).toBeInTheDocument()
    expect(screen.getByText('Peak Power: 612W')).toBeInTheDocument()
    expect(screen.queryByText(/Coach's Feedback/)).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /log/i })).not.toBeInTheDocument()
  })

  it('renders workoutPurpose section when the field is present', () => {
    const dayWithPurpose: TrainingDay = {
      ...mockDay,
      workoutPurpose: 'Raises VO2max by stressing the cardiovascular system.',
    }
    setPlan([dayWithPurpose])
    useAppStore.setState({ authToken: 'tok' })
    renderWorkoutPage(TODAY)

    expect(screen.getByText('Goal of this workout')).toBeInTheDocument()
    expect(screen.getByText('Raises VO2max by stressing the cardiovascular system.')).toBeInTheDocument()
  })

  it('does not render workoutPurpose section when the field is absent', () => {
    setPlan([mockDay])
    useAppStore.setState({ authToken: 'tok' })
    renderWorkoutPage(TODAY)

    expect(screen.queryByText('Goal of this workout')).not.toBeInTheDocument()
  })

  it('renders keyFocusPoints section when the field is present', () => {
    const dayWithFocus: TrainingDay = {
      ...mockDay,
      keyFocusPoints: ['Keep cadence above 90 rpm', 'HR must stay below 158 bpm', 'Breathe rhythmically'],
    }
    setPlan([dayWithFocus])
    useAppStore.setState({ authToken: 'tok' })
    renderWorkoutPage(TODAY)

    expect(screen.getByText('Key Focus Points')).toBeInTheDocument()
    expect(screen.getByText('Keep cadence above 90 rpm')).toBeInTheDocument()
    expect(screen.getByText('HR must stay below 158 bpm')).toBeInTheDocument()
    expect(screen.getByText('Breathe rhythmically')).toBeInTheDocument()
  })

  it('does not render keyFocusPoints section when the field is absent', () => {
    setPlan([mockDay])
    useAppStore.setState({ authToken: 'tok' })
    renderWorkoutPage(TODAY)

    expect(screen.queryByText('Key Focus Points')).not.toBeInTheDocument()
  })

  it('saves coachFeedback against the latest backend plan, not the local store snapshot', async () => {
    const otherDay: TrainingDay = {
      date: '2025-01-16',
      workoutType: 'endurance',
      title: 'Endurance Ride',
      description: 'Easy zone 2 ride',
      durationMinutes: 90,
    }
    // Local store has a stale title for TODAY's workout
    const staleLocalPlan: TrainingDay[] = [{ ...mockDay, title: 'Stale Local Title' }, otherDay]
    // Backend has the current plan with an updated title
    const freshBackendPlan: TrainingDay[] = [{ ...mockDay, title: 'Fresh Backend Title' }, otherDay]

    setPlan(staleLocalPlan)
    setProfile({
        name: 'Alice',
        email: 'alice@example.com',
        bikeType: 'road',
        trainingGoal: 'general_fitness',
        followsTrainingPlan: true,
        fitnessLevel: 'intermediate',
      })
    useAppStore.setState({
      authToken: 'tok-123',
    })
    mockRateCompletedWorkout.mockResolvedValue({
      feedback: 'Great effort today!',
      needsAthleteFeedback: false,
      followUpQuestion: null,
      suggestedFeedbackTags: [],
    })
    mockFetchTrainingPlan.mockResolvedValue(freshBackendPlan)

    renderWorkoutPage(TODAY)
    await userEvent.click(screen.getByRole('button', { name: /log completed workout/i }))
    await userEvent.click(screen.getByRole('button', { name: 'Save session' }))

    await waitFor(() => {
      expect(mockFetchTrainingPlan).toHaveBeenCalledWith('tok-123')
      // Must save with fresh backend plan, not the stale local snapshot
      // The fresh plan's own fields, plus the note — and since #52 the log
      // this client just saved, which the server's plan does not carry (the
      // server drops `completed`/`feedback` from a PUT, so sending them is
      // only about the local copy).
      expect(mockSaveTrainingPlan).toHaveBeenCalledWith('tok-123', [
        expect.objectContaining({ ...freshBackendPlan[0], coachFeedback: 'Great effort today!' }),
        otherDay,
      ])
    })
  })

  it("shows the coach's follow-up question and suggested tags after logging", async () => {
    setPlan([mockDay])
    setProfile({
        name: 'Alice',
        email: 'alice@example.com',
        bikeType: 'road',
        trainingGoal: 'general_fitness',
        followsTrainingPlan: true,
        fitnessLevel: 'intermediate',
      })
    useAppStore.setState({
      authToken: 'tok-123',
    })
    mockRateCompletedWorkout.mockResolvedValue({
      feedback: 'Good ride.',
      needsAthleteFeedback: true,
      followUpQuestion: 'Did the last interval feel harder than the first?',
      suggestedFeedbackTags: ['legs_heavy', 'felt_strong'],
    })
    mockFetchTrainingPlan.mockResolvedValue([mockDay])

    renderWorkoutPage(TODAY)
    await userEvent.click(screen.getByRole('button', { name: /log completed workout/i }))
    await userEvent.click(screen.getByRole('button', { name: 'Save session' }))

    expect(await screen.findByText('Did the last interval feel harder than the first?')).toBeInTheDocument()
    expect(screen.getByText('legs heavy')).toBeInTheDocument()
    expect(screen.getByText('felt strong')).toBeInTheDocument()
  })

  it('loads the change history for the day when expanded, marking blocked attempts', async () => {
    setPlan([mockDay])
    useAppStore.setState({ authToken: 'tok' })
    mockFetchPlanHistory.mockResolvedValue([
      {
        id: 'h1',
        date: TODAY,
        source: 'coach_chat',
        applied: true,
        recordedAt: '2025-01-15T10:00:00Z',
        oldDay: null,
        newDay: { workoutType: 'intervals', title: 'VO2max Intervals' },
      },
      {
        id: 'h2',
        date: TODAY,
        source: 'auto_adapt',
        applied: false,
        recordedAt: '2025-01-15T12:00:00Z',
        oldDay: { workoutType: 'intervals' },
        newDay: { workoutType: 'recovery' },
      },
    ])

    renderWorkoutPage(TODAY)
    // History is lazy — only fetched once the section is opened.
    expect(mockFetchPlanHistory).not.toHaveBeenCalled()
    await userEvent.click(screen.getByRole('button', { name: /change history/i }))

    expect(await screen.findByText('From our chat: Added intervals — VO2max Intervals')).toBeInTheDocument()
    expect(
      screen.getByText('Automatic adjustment: suggested recovery instead of intervals, your version stayed'),
    ).toBeInTheDocument()
    expect(mockFetchPlanHistory).toHaveBeenCalledWith('tok', TODAY)
  })

  it('shows an empty-state message when the day has no recorded changes', async () => {
    setPlan([mockDay])
    useAppStore.setState({ authToken: 'tok' })
    mockFetchPlanHistory.mockResolvedValue([])

    renderWorkoutPage(TODAY)
    await userEvent.click(screen.getByRole('button', { name: /change history/i }))

    expect(
      await screen.findByText('No recorded changes for this day yet.'),
    ).toBeInTheDocument()
  })
  // ---------------------------------------------------------------------
  // Two-a-days (#496)
  // ---------------------------------------------------------------------

  describe('multiple sessions per day', () => {
    const amYoga: TrainingDay = {
      date: TODAY,
      slot: 0,
      timeOfDay: 'am',
      workoutType: 'recovery',
      title: 'Morning yoga',
      description: 'Mobility work',
      durationMinutes: 30,
    }
    const pmIntervals: TrainingDay = {
      ...mockDay,
      slot: 1,
      timeOfDay: 'pm',
      title: 'Evening intervals',
    }

    function renderAtSlot(slot?: number) {
      const path = slot === undefined ? `/workout/${TODAY}` : `/workout/${TODAY}?slot=${slot}`
      return render(
        <QueryClientProvider client={new QueryClient({ defaultOptions: { mutations: { retry: false } } })}>
          <MemoryRouter initialEntries={[path]}>
            <Routes>
              <Route path="/workout/:date" element={<WorkoutPage />} />
            </Routes>
          </MemoryRouter>
        </QueryClientProvider>
      )
    }

    it('lists every session of the day as a tab', () => {
      setPlan([pmIntervals, amYoga])
      useAppStore.setState({ authToken: 'tok' })
      renderAtSlot()

      const tabs = screen.getAllByRole('tab')
      expect(tabs).toHaveLength(2)
      expect(tabs[0]).toHaveTextContent('Morning yoga')
      expect(tabs[1]).toHaveTextContent('Evening intervals')
    })

    it('opens the day\'s first session when no slot is given', () => {
      setPlan([pmIntervals, amYoga])
      useAppStore.setState({ authToken: 'tok' })
      renderAtSlot()

      expect(screen.getByRole('heading', { level: 2, name: 'Morning yoga' })).toBeInTheDocument()
    })

    it('names the open session after the date', () => {
      setPlan([pmIntervals, amYoga])
      useAppStore.setState({ authToken: 'tok' })
      renderAtSlot(1)

      expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent(/January 15, 2025 · PM$/)
    })

    it('opens the session named by the slot query param', () => {
      setPlan([pmIntervals, amYoga])
      useAppStore.setState({ authToken: 'tok' })
      renderAtSlot(1)

      expect(screen.getByRole('heading', { level: 2, name: 'Evening intervals' })).toBeInTheDocument()
      expect(screen.getAllByRole('tab')[1]).toHaveAttribute('aria-selected', 'true')
    })

    it('switches sessions when another tab is picked', async () => {
      setPlan([pmIntervals, amYoga])
      useAppStore.setState({ authToken: 'tok' })
      renderAtSlot()

      await userEvent.click(screen.getByRole('tab', { name: /Evening intervals/ }))

      expect(screen.getByRole('heading', { level: 2, name: 'Evening intervals' })).toBeInTheDocument()
    })

    it('logs feedback against the open session, not the date', async () => {
      setPlan([pmIntervals, amYoga])
      setProfile({
          name: 'Alice',
          email: 'alice@example.com',
          bikeType: 'road',
          trainingGoal: 'general_fitness',
          followsTrainingPlan: true,
          fitnessLevel: 'intermediate',
        })
      useAppStore.setState({
        authToken: 'tok-123',
      })
      renderAtSlot(1)

      await userEvent.click(screen.getByRole('button', { name: /log completed workout/i }))
      await userEvent.click(screen.getByRole('button', { name: 'Save session' }))

      await waitFor(() => {
        expect(mockSaveWorkoutLog).toHaveBeenCalledWith(
          'tok-123',
          TODAY,
          expect.anything(),
          1
        )
      })
    })

    it('renders no tab strip for an ordinary single-session day', () => {
      setPlan([mockDay])
      useAppStore.setState({ authToken: 'tok' })
      renderAtSlot()

      expect(screen.queryAllByRole('tab')).toHaveLength(0)
    })
  })
})

describe('questions the coach has about a ride on this day', () => {
  const unclassified = {
    stravaActivityId: 8801,
    activityDate: TODAY,
    activityName: 'Evening ride',
    sportType: 'Ride',
    ridePurpose: 'unknown',
    classificationConfidence: 'low',
    purposeQuestionOpen: true,
  }

  it('asks what an unclassified session was, where the session is', async () => {
    // The calendar leads here, so a question the athlete is meant to answer has
    // to be answerable on this page too — not only on the dashboard (#580).
    setPlan([mockDay])
    useAppStore.setState({
      authToken: 'tok',
      rideMetricsHistory: [unclassified],
    })
    renderWorkoutPage(TODAY)

    expect(
      await screen.findByText('A ride your coach has a question about on this day')
    ).toBeInTheDocument()
    expect(screen.getByTestId('session-purpose-question')).toBeInTheDocument()
  })

  it('records the answer for that ride', async () => {
    const user = userEvent.setup()
    mockAnswerRidePurpose.mockResolvedValue({
      stravaActivityId: 8801,
      ride: { ...unclassified, ridePurpose: 'tempo', purposeQuestionOpen: false },
    })
    setPlan([mockDay])
    useAppStore.setState({
      authToken: 'tok',
      rideMetricsHistory: [unclassified],
    })
    renderWorkoutPage(TODAY)

    await user.click(await screen.findByText('Tempo'))

    await waitFor(() =>
      expect(mockAnswerRidePurpose).toHaveBeenCalledWith('tok', 8801, 'tempo', undefined)
    )
  })

  it('says nothing about a day whose rides all classified cleanly', async () => {
    setPlan([mockDay])
    useAppStore.setState({
      authToken: 'tok',
      rideMetricsHistory: [
        { ...unclassified, ridePurpose: 'endurance', purposeQuestionOpen: false },
      ],
    })
    renderWorkoutPage(TODAY)

    await screen.findByText('VO2max Intervals')
    expect(screen.queryByText(/has a question about/)).not.toBeInTheDocument()
  })
})
