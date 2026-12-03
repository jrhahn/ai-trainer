import { StrictMode, type ReactElement } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, render as renderUi, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import userEvent from '@testing-library/user-event'
import { formatLocalDate } from '../utils/workout'
import AIChat from './AIChat'
import { useAppStore } from '../store/useAppStore'
import type { RideMetricPoint, TrainingDay, UserProfile } from '../store/useAppStore'
import { getPlan, setPlan } from '../queries/plan'
import { getProfile, setProfile } from '../queries/profile'

const {
  mockAskTrainer,
  mockFetchCoachMemory,
  mockFetchCurrentUser,
  mockClearChatHistoryRemote,
  mockFetchPlanHistory,
  mockFetchAthleteOpenQuestions,
  mockFetchAthleteHypotheses,
  mockFetchValidationExperiments,
  mockFetchAthleteInquiries,
  mockAnswerAthleteInquiry,
  mockDismissAthleteInquiry,
  mockRefreshLoginSummary,
  mockFetchCoachTimeline,
} = vi.hoisted(() => ({
  mockAskTrainer: vi.fn(),
  mockFetchCoachMemory: vi.fn(),
  mockFetchCurrentUser: vi.fn(),
  mockClearChatHistoryRemote: vi.fn(),
  mockFetchPlanHistory: vi.fn(),
  mockFetchAthleteOpenQuestions: vi.fn(),
  mockFetchAthleteHypotheses: vi.fn(),
  mockFetchValidationExperiments: vi.fn(),
  mockFetchAthleteInquiries: vi.fn(),
  mockAnswerAthleteInquiry: vi.fn(),
  mockDismissAthleteInquiry: vi.fn(),
  mockRefreshLoginSummary: vi.fn(),
  mockFetchCoachTimeline: vi.fn(),
}))

vi.mock('../services/ai', async (importOriginal) => {
  const original = await importOriginal<typeof import('../services/ai')>()
  return {
    ...original,
    askTrainer: mockAskTrainer,
    refreshLoginSummary: mockRefreshLoginSummary,
  }
})

vi.mock('../services/user', () => ({
  fetchCoachMemory: mockFetchCoachMemory,
  fetchCurrentUser: mockFetchCurrentUser,
  clearChatHistoryRemote: mockClearChatHistoryRemote,
  fetchPlanHistory: mockFetchPlanHistory,
  fetchAthleteOpenQuestions: mockFetchAthleteOpenQuestions,
  fetchAthleteHypotheses: mockFetchAthleteHypotheses,
  fetchValidationExperiments: mockFetchValidationExperiments,
  fetchAthleteInquiries: mockFetchAthleteInquiries,
  fetchCoachTimeline: mockFetchCoachTimeline,
  answerAthleteInquiry: mockAnswerAthleteInquiry,
  dismissAthleteInquiry: mockDismissAthleteInquiry,
}))

const baseProfile: UserProfile = {
  name: 'Alice',
  email: 'alice@example.com',
  bikeType: 'road',
  trainingGoal: 'general_fitness',
  weeklyHours: 10,
  followsTrainingPlan: true,
  fitnessLevel: 'intermediate',
}

// The timeline comes through react-query (ai-trainer-ops#277): each test gets a
// fresh cache, as the app has one per page load.
function render(ui: ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return renderUi(<QueryClientProvider client={client}>{ui}</QueryClientProvider>)
}

// The plan is react-query's now (ai-trainer-ops#273); the helper still takes it.
function setupStore({
  trainingPlan = [],
  ...overrides
}: Partial<ReturnType<typeof useAppStore.getState>> & { trainingPlan?: TrainingDay[] } = {}) {
  setPlan(trainingPlan)
  setProfile(baseProfile)
  useAppStore.setState({
    authToken: 'token-123',
    aiProvider: 'openai',
    chatHistory: [],
    coachMemory: '',
    ...overrides,
  })
}

beforeEach(() => {
  useAppStore.getState().resetAll()
  // Not part of resetAll either, and one test turns it on (ai-trainer-ops#338).
  useAppStore.setState({ isExpertMode: false })
  // Not part of resetAll: the interface language belongs to the browser.
  useAppStore.setState({ uiLanguage: 'auto' })
  vi.clearAllMocks()
  mockFetchCoachMemory.mockResolvedValue('')
  mockFetchCurrentUser.mockResolvedValue({ profile: baseProfile })
  mockClearChatHistoryRemote.mockResolvedValue(undefined)
  mockFetchPlanHistory.mockResolvedValue([])
  mockFetchAthleteOpenQuestions.mockResolvedValue([])
  mockFetchAthleteHypotheses.mockResolvedValue([])
  mockFetchValidationExperiments.mockResolvedValue([])
  mockFetchAthleteInquiries.mockResolvedValue([])
  mockDismissAthleteInquiry.mockResolvedValue(undefined)
  mockRefreshLoginSummary.mockResolvedValue('')
  // The timeline is one request (ai-trainer-ops#277); the five list mocks still
  // hold what it returns.
  mockFetchCoachTimeline.mockImplementation(async (token: string) => {
    const [history, questions, hypotheses, experiments, inquiries] = await Promise.all([
      mockFetchPlanHistory(token),
      mockFetchAthleteOpenQuestions(token),
      mockFetchAthleteHypotheses(token),
      mockFetchValidationExperiments(token),
      mockFetchAthleteInquiries(token),
    ])
    return { history, questions, hypotheses, experiments, inquiries }
  })
})

// A coarse-pointer stub must not outlive its test, not even a failing one (review of #1065).
afterEach(() => {
  vi.unstubAllGlobals()
})

describe('AIChat', () => {
  it('lets the feed scroll on its own only past three quarters of a phone screen (ai-trainer-ops#338)', () => {
    setupStore()
    render(<AIChat />)

    // With a fixed card height and a pinned question, the newest reply had a
    // 100 px window on a phone; the page scrolls now, the feed only when long.
    const classes = screen.getByLabelText('Coach chat messages').className.split(' ')
    expect(classes).toContain('max-h-[75vh]')
    expect(classes).toContain('md:max-h-none')
  })

  it('adds an activity or a race from the "+" beside the input (ai-trainer-ops#353)', async () => {
    setupStore()
    const onAddActivity = vi.fn()
    const onAddRace = vi.fn()
    const { unmount } = render(<AIChat onAddActivity={onAddActivity} onAddRace={onAddRace} />)

    const plus = screen.getByRole('button', { name: 'Add an activity or a race' })
    expect(plus).toHaveAttribute('aria-expanded', 'false')
    await userEvent.click(plus)
    expect(plus).toHaveAttribute('aria-expanded', 'true')
    await userEvent.click(screen.getByRole('button', { name: 'Add race' }))
    expect(onAddRace).toHaveBeenCalledOnce()
    // A choice closes the menu.
    expect(screen.queryByRole('button', { name: 'Add activity' })).not.toBeInTheDocument()

    await userEvent.click(plus)
    await userEvent.keyboard('{Escape}')
    expect(screen.queryByRole('button', { name: 'Add activity' })).not.toBeInTheDocument()
    await userEvent.click(plus)
    await userEvent.click(screen.getByRole('button', { name: 'Add activity' }))
    expect(onAddActivity).toHaveBeenCalledOnce()
    unmount()

    // The day view passes neither: no "+" there.
    render(<AIChat />)
    expect(screen.queryByRole('button', { name: 'Add an activity or a race' })).not.toBeInTheDocument()
  })

  it('shows a welcome message when there is no chat history', () => {
    setupStore()
    render(<AIChat />)
    expect(screen.getByText(/Hey, good to see you/i)).toBeInTheDocument()
    expect(screen.getByText(/How are you feeling about training today/i)).toBeInTheDocument()
  })

  it('shows a workout-specific welcome message when contextWorkout is provided', () => {
    setupStore()
    render(
      <AIChat
        contextWorkout={{
          date: '2024-01-15',
          workoutType: 'intervals',
          title: 'VO2max Intervals',
          description: '5x4min at 120% FTP',
          durationMinutes: 60,
        }}
      />
    )
    expect(screen.getByText(/VO2max Intervals/)).toBeInTheDocument()
    expect(screen.getByText(/How are you feeling about it/i)).toBeInTheDocument()
  })

  it('reads like a chat: oldest at the top, newest right above the input (ai-trainer-ops#345)', () => {
    setupStore({
      chatHistory: [
        { role: 'user', content: 'Older question', timestamp: '2026-06-15T10:00:00.000Z' },
        { role: 'assistant', content: 'Older answer', timestamp: '2026-06-15T10:00:01.000Z' },
        { role: 'user', content: 'Newest question', timestamp: '2026-06-15T10:01:00.000Z' },
        { role: 'assistant', content: 'Newest answer', timestamp: '2026-06-15T10:01:01.000Z' },
      ],
    })
    render(<AIChat />)

    const newestQuestion = screen.getByText('Newest question')
    const newestAnswer = screen.getByText('Newest answer')
    const olderQuestion = screen.getByText('Older question')

    expect(olderQuestion.compareDocumentPosition(newestQuestion) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(newestQuestion.compareDocumentPosition(newestAnswer) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    // The input comes after the feed, not above it.
    const input = screen.getByPlaceholderText('Ask your coach...')
    expect(newestAnswer.compareDocumentPosition(input) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })

  it('starts with four exchanges and adds earlier history when scrolled near the top', () => {
    setupStore({
      chatHistory: Array.from({ length: 6 }).flatMap((_, index) => [
        {
          role: 'user' as const,
          content: `Question ${index + 1}`,
          timestamp: `2026-06-15T10:0${index}:00.000Z`,
        },
        {
          role: 'assistant' as const,
          content: `Answer ${index + 1}`,
          timestamp: `2026-06-15T10:0${index}:01.000Z`,
        },
      ]),
    })
    render(<AIChat />)

    expect(screen.getByText('Question 6')).toBeInTheDocument()
    expect(screen.getByText('Answer 6')).toBeInTheDocument()
    expect(screen.getByText('Question 3')).toBeInTheDocument()
    expect(screen.queryByText('Question 2')).not.toBeInTheDocument()
    expect(screen.queryByText('Question 1')).not.toBeInTheDocument()
    expect(screen.getByTestId('older-history-fade')).toBeInTheDocument()

    const messages = screen.getByLabelText('Coach chat messages')
    Object.defineProperties(messages, {
      clientHeight: { configurable: true, value: 400 },
      scrollHeight: { configurable: true, value: 800 },
      scrollTop: { configurable: true, value: 40, writable: true },
    })
    fireEvent.scroll(messages)

    expect(screen.getByText('Question 6')).toBeInTheDocument()
    expect(screen.getByText('Answer 6')).toBeInTheDocument()
    expect(screen.getByText('Question 3')).toBeInTheDocument()
    expect(screen.getByText('Question 2')).toBeInTheDocument()
    expect(screen.getByText('Answer 1')).toBeInTheDocument()
    expect(screen.queryByTestId('older-history-fade')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Show earlier messages/i })).not.toBeInTheDocument()
  })

  describe('scrolling (ai-trainer-ops#345)', () => {
    const exchanges = (n: number) =>
      Array.from({ length: n }).flatMap((_, index) => [
        { role: 'user' as const, content: `Q${index + 1}`, timestamp: `2026-06-15T10:0${index}:00.000Z` },
        { role: 'assistant' as const, content: `A${index + 1}`, timestamp: `2026-06-15T10:0${index}:01.000Z` },
      ])
    // The feed's height grows with what it shows: 100 px per item, plus `extra`
    // for a test that grows it by hand.
    let extra = 0
    beforeEach(() => {
      extra = 0
      vi.spyOn(HTMLElement.prototype, 'scrollHeight', 'get').mockImplementation(function (this: HTMLElement) {
        // The feed scrolls; its one child holds the items.
        return (this.firstElementChild?.children.length ?? 0) * 100 + extra
      })
      vi.spyOn(HTMLElement.prototype, 'clientHeight', 'get').mockImplementation(() => 400)
    })
    afterEach(() => vi.restoreAllMocks())

    it('opens at the newest message', () => {
      setupStore({ chatHistory: exchanges(3) })
      render(<AIChat />)
      // Three exchanges, nothing older: 300 px.
      expect(screen.getByLabelText('Coach chat messages').scrollTop).toBe(300)
      expect(screen.queryByRole('button', { name: 'Newest' })).not.toBeInTheDocument()
    })

    it('leaves an athlete reading older messages where they are, with a way back down', () => {
      setupStore({ chatHistory: exchanges(3) })
      render(<AIChat />)
      const feed = screen.getByLabelText('Coach chat messages')
      extra = 600
      feed.scrollTop = 200
      fireEvent.scroll(feed)

      act(() =>
        useAppStore.getState().addChatMessage({ role: 'assistant', content: 'A late note', timestamp: '2026-06-15T10:09:00.000Z' }),
      )
      expect(feed.scrollTop).toBe(200)

      fireEvent.click(screen.getByRole('button', { name: 'Newest' }))
      expect(feed.scrollTop).toBe(feed.scrollHeight)
      expect(screen.queryByRole('button', { name: 'Newest' })).not.toBeInTheDocument()
    })

    it("follows the athlete's own message even when scrolled up", () => {
      setupStore({ chatHistory: exchanges(3) })
      render(<AIChat />)
      const feed = screen.getByLabelText('Coach chat messages')
      extra = 600
      feed.scrollTop = 200
      fireEvent.scroll(feed)

      act(() =>
        useAppStore.getState().addChatMessage({ role: 'user', content: 'Mine', timestamp: '2026-06-15T10:09:00.000Z' }),
      )
      expect(feed.scrollTop).toBe(feed.scrollHeight)
    })

    it('does not pull down again for an own message that is already there (review of #1354)', async () => {
      // A failed send leaves the athlete's message last. A plan update arriving
      // later must not pull back down someone who scrolled up since.
      setupStore({
        chatHistory: [...exchanges(3), { role: 'user' as const, content: 'Unanswered', timestamp: '2026-06-15T10:09:00.000Z' }],
      })
      let release: (value: unknown) => void = () => {}
      mockFetchPlanHistory.mockImplementation(() => new Promise((resolve) => { release = resolve }))
      render(<AIChat />)
      const feed = screen.getByLabelText('Coach chat messages')
      extra = 600
      feed.scrollTop = 200
      fireEvent.scroll(feed)

      release([planEntry({ recordedAt: '2026-06-15T10:10:00.000Z' })])
      await screen.findByText('Coach chat')
      expect(feed.scrollTop).toBe(200)
    })

    it('stays at the bottom when the feed changes size, and not when scrolled up (ai-trainer-ops#347)', () => {
      const callbacks: (() => void)[] = []
      vi.stubGlobal(
        'ResizeObserver',
        class {
          constructor(callback: () => void) {
            callbacks.push(callback)
          }
          observe() {}
          disconnect() {}
        },
      )
      setupStore({ chatHistory: exchanges(3) })
      render(<AIChat />)
      const feed = screen.getByLabelText('Coach chat messages')

      // The keyboard opens: the same content, a smaller box, the view moved up.
      feed.scrollTop = 100
      act(() => callbacks.forEach((callback) => callback()))
      expect(feed.scrollTop).toBe(300)

      // Scrolled up on purpose: a resize leaves them there.
      extra = 600
      feed.scrollTop = 200
      fireEvent.scroll(feed)
      act(() => callbacks.forEach((callback) => callback()))
      expect(feed.scrollTop).toBe(200)
      vi.unstubAllGlobals()
    })

    it('keeps the same message in view when older ones are added above it', () => {
      setupStore({ chatHistory: exchanges(6) })
      render(<AIChat />)
      const feed = screen.getByLabelText('Coach chat messages')
      // Four exchanges and the older-history mark: 500 px.
      expect(feed.scrollHeight).toBe(500)
      feed.scrollTop = 50
      fireEvent.scroll(feed)
      expect(screen.getByText('Q1')).toBeInTheDocument()
      // Six exchanges, no mark: 600 px. The 100 px added above move the view down
      // by as much, so the message read before stays where it was.
      expect(feed.scrollHeight).toBe(600)
      expect(feed.scrollTop).toBe(150)
    })
  })

  it('keeps earlier history hidden until the athlete wheels up toward older messages', () => {
    setupStore({
      chatHistory: Array.from({ length: 6 }).flatMap((_, index) => [
        {
          role: 'user' as const,
          content: `Short question ${index + 1}`,
          timestamp: `2026-06-15T10:0${index}:00.000Z`,
        },
        {
          role: 'assistant' as const,
          content: `Short answer ${index + 1}`,
          timestamp: `2026-06-15T10:0${index}:01.000Z`,
        },
      ]),
    })
    render(<AIChat />)

    expect(screen.getByText('Short question 6')).toBeInTheDocument()
    expect(screen.getByText('Short question 3')).toBeInTheDocument()
    expect(screen.queryByText('Short question 2')).not.toBeInTheDocument()
    expect(screen.queryByText('Short question 1')).not.toBeInTheDocument()
    expect(screen.getByTestId('older-history-fade')).toBeInTheDocument()

    // Down is toward the newest: nothing older comes.
    fireEvent.wheel(screen.getByLabelText('Coach chat messages'), { deltaY: 120 })
    expect(screen.queryByText('Short question 2')).not.toBeInTheDocument()

    fireEvent.wheel(screen.getByLabelText('Coach chat messages'), { deltaY: -120 })

    expect(screen.getByText('Short question 6')).toBeInTheDocument()
    expect(screen.getByText('Short question 2')).toBeInTheDocument()
    expect(screen.getByText('Short question 1')).toBeInTheDocument()
    expect(screen.queryByTestId('older-history-fade')).not.toBeInTheDocument()
  })

  it('shows only the first few items again after a new message (review of #1106)', () => {
    setupStore({
      chatHistory: Array.from({ length: 6 }).flatMap((_, index) => [
        { role: 'user' as const, content: `Short question ${index + 1}`, timestamp: `2026-06-15T10:0${index}:00.000Z` },
        { role: 'assistant' as const, content: `Short answer ${index + 1}`, timestamp: `2026-06-15T10:0${index}:01.000Z` },
      ]),
    })
    render(<AIChat />)
    fireEvent.wheel(screen.getByLabelText('Coach chat messages'), { deltaY: -120 })
    expect(screen.getByText('Short question 1')).toBeInTheDocument()

    act(() => useAppStore.getState().addChatMessage({ role: 'user', content: 'A new question', timestamp: '2026-06-15T10:09:00.000Z' }))

    expect(screen.getByText('A new question')).toBeInTheDocument()
    expect(screen.queryByText('Short question 1')).not.toBeInTheDocument()
    expect(screen.getByTestId('older-history-fade')).toBeInTheDocument()
  })

  it('sends a message and displays the AI response', async () => {
    mockAskTrainer.mockResolvedValue({ response: 'Cadence of 90 rpm is ideal.' })
    setupStore()
    render(<AIChat />)

    const input = screen.getByPlaceholderText('Ask your coach...')
    await userEvent.type(input, 'What cadence should I target?')
    await userEvent.click(screen.getByRole('button', { name: /Send message/i }))

    await waitFor(() => {
      expect(screen.getByText('What cadence should I target?')).toBeInTheDocument()
      expect(screen.getByText('Cadence of 90 rpm is ideal.')).toBeInTheDocument()
    })
  })

  it('shows a "Why this answer?" disclosure with both rationale layers', async () => {
    mockAskTrainer.mockResolvedValue({
      response: 'On the numbers a ride is fine, but knowing you I would rest.',
      physiologyRationale: 'fresh enough for an easy ride',
      contextRationale: 'history of overreaching favours rest',
    })
    setupStore()
    render(<AIChat />)

    const input = screen.getByPlaceholderText('Ask your coach...')
    await userEvent.type(input, 'Can I ride today?')
    await userEvent.click(screen.getByRole('button', { name: /Send message/i }))

    await waitFor(() => {
      expect(screen.getByText('Why this answer?')).toBeInTheDocument()
    })
    expect(screen.getByText('fresh enough for an easy ride')).toBeInTheDocument()
    expect(screen.getByText('history of overreaching favours rest')).toBeInTheDocument()
    // Layers are labelled with the shared knowledge-source vocabulary (#377):
    // the physiology read is a coach inference, the context read a personal
    // observation — the same labels the readiness card uses.
    expect(screen.getByText('Coach inference')).toBeInTheDocument()
    expect(screen.getByText('Personal observation')).toBeInTheDocument()
  })

  it('keeps the stored reply\'s id with a fresh reply, for answering its offers (ai-trainer-ops#338 T1)', async () => {
    mockAskTrainer.mockResolvedValue({
      response: 'I can add that race if you want.',
      messageId: 'reply-1',
      raceOffer: { date: '2026-11-11' },
    })
    setupStore()
    render(<AIChat />)

    await userEvent.type(screen.getByPlaceholderText('Ask your coach...'), 'Race in 3 weeks')
    await userEvent.click(screen.getByRole('button', { name: /Send message/i }))

    await waitFor(() => {
      const last = useAppStore.getState().chatHistory.at(-1)
      expect(last).toMatchObject({ id: 'reply-1', role: 'assistant', raceOffer: { date: '2026-11-11' } })
    })
  })

  it('shows the app\'s notes under the reply, apart from the coach\'s words (ai-trainer-ops#262)', async () => {
    mockAskTrainer.mockResolvedValueOnce({
      response: 'Take it easy tomorrow.',
      notes: [{ kind: 'unresolved_dates', text: 'I could not update 2026-04-10.' }],
    })
    setupStore()
    render(<AIChat />)

    await userEvent.type(screen.getByPlaceholderText('Ask your coach...'), 'Can I rest instead?')
    await userEvent.click(screen.getByRole('button', { name: /Send message/i }))

    await waitFor(() => expect(screen.getByText('I could not update 2026-04-10.')).toBeInTheDocument())
    // In a box of its own, headed as the app's, not run on from the reply (#338 A10).
    const aside = screen.getByTestId('reply-aside')
    expect(aside).toHaveTextContent('From the app')
    expect(aside).toContainElement(screen.getByText('I could not update 2026-04-10.'))
    expect(aside).not.toContainElement(screen.getByText('Take it easy tomorrow.'))
  })

  it("shows the coach's sentence per changed day under the reply, never in it (ai-trainer-ops#266)", async () => {
    mockAskTrainer.mockResolvedValueOnce({
      response: 'Tomorrow is easy now.',
      planUpdates: [{ date: '2026-10-29', title: 'Easy Spin' }],
      daySummaries: [{ date: '2026-10-29', summary: 'An easy hour instead of the intervals.' }],
    })
    setupStore()
    render(<AIChat />)

    await userEvent.type(screen.getByPlaceholderText('Ask your coach...'), 'Can tomorrow be easy?')
    await userEvent.click(screen.getByRole('button', { name: /Send message/i }))

    const summary = await screen.findByText(/An easy hour instead of the intervals\./)
    expect(summary.closest('li')).toHaveTextContent('Thu, Oct 29: An easy hour instead of the intervals.')
    // The coach's words stay its own.
    expect(screen.getByText('Tomorrow is easy now.')).not.toHaveTextContent('An easy hour')
  })

  it('shows what the coach saw under the reply, and nothing when it saw nothing', async () => {
    mockAskTrainer.mockResolvedValueOnce({
      response: 'Keep the week as it is.',
      coachSaw: [
        {
          key: 'priors',
          title: 'Planning priors',
          text: 'The 7 days plan 7.0 h; the athlete said they can give 3 h a week.',
          source: { path: 'backend/services/plan_priors.py', line: 412, symbol: 'find_prior_departures', ref: 'abc' },
        },
      ],
    })
    mockAskTrainer.mockResolvedValueOnce({ response: 'Nothing to add.', coachSaw: [] })
    setupStore()
    // Expert mode only since ai-trainer-ops#338.
    useAppStore.setState({ isExpertMode: true })
    render(<AIChat />)

    const input = screen.getByPlaceholderText('Ask your coach...')
    await userEvent.type(input, 'How does the week look?')
    await userEvent.click(screen.getByRole('button', { name: /Send message/i }))
    await waitFor(() => expect(screen.getByText('What the coach saw')).toBeInTheDocument())
    expect(screen.getByRole('link', { name: 'find_prior_departures' })).toBeInTheDocument()

    await userEvent.type(input, 'Anything else?')
    await userEvent.click(screen.getByRole('button', { name: /Send message/i }))
    await waitFor(() => expect(screen.getByText('Nothing to add.')).toBeInTheDocument())
    expect(screen.getAllByText('What the coach saw')).toHaveLength(1)
  })

  it('shows what the advice buys the athlete in their own objective', async () => {
    mockAskTrainer.mockResolvedValue({
      response: 'Threshold work on Thursday.',
      physiologyRationale: 'threshold is the current limiter',
      objectiveRationale: 'you can still enjoy the last descent after four hours',
    })
    setupStore()
    render(<AIChat />)

    const input = screen.getByPlaceholderText('Ask your coach...')
    await userEvent.type(input, 'What should I do Thursday?')
    await userEvent.click(screen.getByRole('button', { name: /Send message/i }))

    await waitFor(() => {
      expect(screen.getByText('Why this answer?')).toBeInTheDocument()
    })
    expect(
      screen.getByText('you can still enjoy the last descent after four hours'),
    ).toBeInTheDocument()
    // Deliberately not a fourth knowledge-source badge (#377): the other labels
    // say where a claim came from, this one says what it is for (#565).
    expect(screen.getByText('What this buys you')).toBeInTheDocument()
  })

  it('opens the disclosure for an objective link even with no other rationale', async () => {
    mockAskTrainer.mockResolvedValue({
      response: 'Ride the trails Saturday.',
      objectiveRationale: 'more time on the singletrack you came for',
    })
    setupStore()
    render(<AIChat />)

    const input = screen.getByPlaceholderText('Ask your coach...')
    await userEvent.type(input, 'Saturday?')
    await userEvent.click(screen.getByRole('button', { name: /Send message/i }))

    await waitFor(() => {
      expect(screen.getByText('Why this answer?')).toBeInTheDocument()
    })
    expect(
      screen.getByText('more time on the singletrack you came for'),
    ).toBeInTheDocument()
  })

  it('omits the rationale disclosure when no rationale is returned', async () => {
    mockAskTrainer.mockResolvedValue({ response: 'Easy spin today.' })
    setupStore()
    render(<AIChat />)

    const input = screen.getByPlaceholderText('Ask your coach...')
    await userEvent.type(input, 'What should I do?')
    await userEvent.click(screen.getByRole('button', { name: /Send message/i }))

    await waitFor(() => {
      expect(screen.getByText('Easy spin today.')).toBeInTheDocument()
    })
    expect(screen.queryByText('Why this answer?')).toBeNull()
  })

  it('only auto-sends a pending coach message once in StrictMode', async () => {
    mockAskTrainer.mockResolvedValue({ response: 'Let me unpack that.' })
    setupStore({ pendingCoachMessage: 'Why was my ride so hard?' })

    render(
      <StrictMode>
        <AIChat />
      </StrictMode>
    )

    await waitFor(() => {
      expect(mockAskTrainer).toHaveBeenCalledTimes(1)
    })
    expect(mockAskTrainer).toHaveBeenCalledWith('Why was my ride so hard?', 'token-123', expect.any(Object))
  })

  it('clears the input field after sending', async () => {
    mockAskTrainer.mockResolvedValue({ response: 'Answer.' })
    setupStore()
    render(<AIChat />)

    const input = screen.getByPlaceholderText('Ask your coach...')
    await userEvent.type(input, 'Test question')
    await userEvent.click(screen.getByRole('button', { name: /Send message/i }))

    await waitFor(() => {
      expect(input).toHaveValue('')
    })
  })

  it('still apologises when the failure carries no message', async () => {
    mockAskTrainer.mockRejectedValue('not an Error')
    setupStore()
    render(<AIChat />)

    await userEvent.type(screen.getByPlaceholderText('Ask your coach...'), 'Question')
    await userEvent.click(screen.getByRole('button', { name: /Send message/i }))

    expect(await screen.findByText('Sorry, I could not answer.')).toBeInTheDocument()
  })

  it('offers "This is wrong" on a coach reply but not on a failure notice (ai-trainer-ops#94)', async () => {
    setupStore({
      chatHistory: [
        { role: 'user', content: 'Q1', timestamp: '2026-06-15T10:00:00.000Z' },
        { role: 'assistant', content: 'Ride four hours tomorrow.', timestamp: '2026-06-15T10:00:01.000Z' },
        { role: 'user', content: 'Q2', timestamp: '2026-06-15T10:05:00.000Z' },
        {
          role: 'assistant',
          content: 'Sorry, I could not answer.',
          timestamp: '2026-06-15T10:05:01.000Z',
          failedUserMessage: 'Q2',
        },
      ],
    })
    render(<AIChat />)

    await screen.findByText('Ride four hours tomorrow.')
    expect(screen.getAllByRole('button', { name: 'This is wrong' })).toHaveLength(1)
  })

  it('offers no "This is wrong" on the welcome, which is the app talking (ai-trainer-ops#131)', async () => {
    // The welcome has no timestamp to refer to, and the server refused the
    // empty reference with "String should have at least 1 character".
    setupStore({ chatHistory: [] })
    render(<AIChat />)

    expect(await screen.findByText(/Hey, good to see you/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'This is wrong' })).not.toBeInTheDocument()
  })

  it('passes on what to do when the free allowance is spent (ai-trainer-ops#79)', async () => {
    mockAskTrainer.mockRejectedValue(
      Object.assign(new Error('You have used the free coaching allowance: 5,000,000 of 5,000,000 tokens.'), {
        status: 402,
      }),
    )
    setupStore()
    render(<AIChat />)

    await userEvent.type(screen.getByPlaceholderText('Ask your coach...'), 'Question')
    await userEvent.click(screen.getByRole('button', { name: /Send message/i }))

    expect(await screen.findByText(/free coaching allowance/)).toBeInTheDocument()
    expect(screen.getByText(/Your AI Provider Key/)).toBeInTheDocument()
    expect(screen.queryByText(/could not answer/i)).not.toBeInTheDocument()
  })

  it('apologises and names the key card in the interface language (ai-trainer-ops#121)', async () => {
    useAppStore.setState({ uiLanguage: 'de' })
    try {
      mockAskTrainer
        .mockRejectedValueOnce(Object.assign(new Error('Network error'), { status: 502 }))
        .mockRejectedValueOnce(
          Object.assign(new Error('You have used the free coaching allowance: 5,000,000 of 5,000,000 tokens.'), { status: 402 }),
        )
      setupStore()
      render(<AIChat />)

      const input = screen.getByPlaceholderText('Frag deinen Coach …')
      await userEvent.type(input, 'Frage')
      await userEvent.click(screen.getByRole('button', { name: 'Nachricht senden' }))
      expect(await screen.findByText(/^Entschuldige, ich konnte nicht antworten\./)).toBeInTheDocument()

      await userEvent.type(input, 'Noch eine')
      await userEvent.click(screen.getByRole('button', { name: 'Nachricht senden' }))
      expect(await screen.findByText(/Coach & KI → Dein KI-Schlüssel\./)).toBeInTheDocument()
      expect(screen.queryByText(/Settings → Your AI Provider Key/)).not.toBeInTheDocument()
    } finally {
      useAppStore.setState({ uiLanguage: 'auto' })
    }
  })

  it('says why the coach could not answer (ai-trainer-ops#95)', async () => {
    mockAskTrainer.mockRejectedValue(
      Object.assign(new Error('The AI model did not answer just now. Nothing was changed. Try again in a minute.'), {
        status: 502,
      }),
    )
    setupStore()
    render(<AIChat />)

    const input = screen.getByPlaceholderText('Ask your coach...')
    await userEvent.type(input, 'Question')
    await userEvent.click(screen.getByRole('button', { name: /Send message/i }))

    await waitFor(() => {
      expect(
        screen.getByText(/Sorry, I could not answer\. The AI model did not answer just now\. Nothing was changed\./)
      ).toBeInTheDocument()
    })
    expect(screen.getByRole('button', { name: /Retry coach response/i })).toBeEnabled()
  })

  it('retries the failed coach response from the failed message bubble', async () => {
    mockAskTrainer
      .mockRejectedValueOnce(new Error('Network error'))
      .mockResolvedValueOnce({ response: 'Recovered response.' })
    setupStore()
    render(<AIChat />)

    expect(screen.queryByRole('button', { name: /Retry coach response/i })).not.toBeInTheDocument()

    const input = screen.getByPlaceholderText('Ask your coach...')
    await userEvent.type(input, 'Question')
    await userEvent.click(screen.getByRole('button', { name: /Send message/i }))

    await waitFor(() => {
      expect(screen.getByText('Sorry, I could not answer. Network error')).toBeInTheDocument()
    })

    await userEvent.click(screen.getByRole('button', { name: /Retry coach response/i }))

    await waitFor(() => {
      expect(mockAskTrainer).toHaveBeenNthCalledWith(1, 'Question', 'token-123', expect.any(Object))
      expect(mockAskTrainer).toHaveBeenNthCalledWith(2, 'Question', 'token-123', expect.any(Object))
      expect(screen.getByText('Recovered response.')).toBeInTheDocument()
    })

    expect(screen.getAllByText('Question')).toHaveLength(1)
    expect(screen.queryByRole('button', { name: /Retry coach response/i })).not.toBeInTheDocument()
  })

  it('clears chat history once the athlete confirms', async () => {
    const confirmSpy = vi.spyOn(window, 'confirm').mockReturnValue(true)
    setupStore({
      chatHistory: [{ role: 'user', content: 'Hi', timestamp: '' }],
    })
    render(<AIChat />)

    fireEvent.click(screen.getByTitle('Clear chat history'))

    await waitFor(() => {
      expect(useAppStore.getState().chatHistory).toEqual([])
    })
    expect(confirmSpy).toHaveBeenCalledWith("Clear the whole conversation? Your coach's messages will be gone.")
    expect(mockClearChatHistoryRemote).toHaveBeenCalledWith('token-123')
    confirmSpy.mockRestore()
  })

  it('keeps the chat when the athlete cancels the clear (ai-trainer-ops#224)', () => {
    const confirmSpy = vi.spyOn(window, 'confirm').mockReturnValue(false)
    const history = [{ role: 'assistant' as const, content: 'Hallo! Dein erster Plan steht.', timestamp: '2026-10-24T08:00:00Z' }]
    setupStore({ chatHistory: history })
    render(<AIChat />)

    fireEvent.click(screen.getByTitle('Clear chat history'))

    expect(useAppStore.getState().chatHistory).toEqual(history)
    expect(mockClearChatHistoryRemote).not.toHaveBeenCalled()
    confirmSpy.mockRestore()
  })

  it('says in the empty chat what to write, and before the first ride why the week is easy', () => {
    setupStore({ rideMetricsHistory: [] })
    const { unmount } = render(<AIChat />)

    expect(screen.getByText(/Just write to me here, for example/)).toBeInTheDocument()
    expect(screen.getByText(/I have no time on Saturday/)).toBeInTheDocument()
    expect(screen.getByText(/the first week starts easy/)).toBeInTheDocument()
    unmount()

    setupStore({
      rideMetricsHistory: [{ stravaActivityId: 1, activityDate: '2026-10-20' } as RideMetricPoint],
    })
    render(<AIChat />)
    expect(screen.getByText(/Just write to me here, for example/)).toBeInTheDocument()
    expect(screen.queryByText(/the first week starts easy/)).not.toBeInTheDocument()
  })

  it('toggles the memory panel when the Memory button is clicked', async () => {
    setupStore({ coachMemory: 'Athlete has knee issues.' })
    render(<AIChat />)

    expect(screen.queryByText(/Coach's notes about you/)).not.toBeInTheDocument()

    fireEvent.click(screen.getByTitle('Coach memory'))
    expect(screen.getByText(/Coach's notes about you/)).toBeInTheDocument()
    expect(screen.getByText('Athlete has knee issues.')).toBeInTheDocument()

    fireEvent.click(screen.getByTitle('Coach memory'))
    expect(screen.queryByText(/Coach's notes about you/)).not.toBeInTheDocument()
  })

  it('shows the headings of the coach’s notes in the interface language (ai-trainer-ops#258)', () => {
    useAppStore.setState({ uiLanguage: 'de' })
    try {
      setupStore({ coachMemory: 'Schedule constraints:\n- Dienstags nur eine Stunde.' })
      render(<AIChat />)

      fireEvent.click(screen.getByTitle('Gedächtnis des Coaches'))

      // getByText reads the lines as one, with a space between them.
      expect(screen.getByText('Zeitliche Rahmenbedingungen: - Dienstags nur eine Stunde.')).toBeInTheDocument()
      expect(screen.queryByText(/Schedule constraints/)).not.toBeInTheDocument()
    } finally {
      useAppStore.setState({ uiLanguage: 'auto' })
    }
  })

  it('re-fetches coach memory after a successful exchange', async () => {
    mockAskTrainer.mockResolvedValue({ response: 'Great question!' })
    mockFetchCoachMemory.mockResolvedValue('Updated memory')
    setupStore()
    render(<AIChat />)

    const input = screen.getByPlaceholderText('Ask your coach...')
    await userEvent.type(input, 'How do I improve?')
    await userEvent.click(screen.getByRole('button', { name: /Send message/i }))

    await waitFor(() => {
      expect(mockFetchCoachMemory).toHaveBeenCalledWith('token-123')
    })
    await waitFor(() => {
      expect(useAppStore.getState().coachMemory).toBe('Updated memory')
    })
  })

  it('shows no change for updates the server did not store (ai-trainer-ops#275)', async () => {
    const tomorrow = new Date(Date.now() + 86400000).toISOString().split('T')[0]
    mockAskTrainer.mockResolvedValue({
      response: 'I would swap tomorrow to a recovery ride.',
      planUpdates: [
        { date: tomorrow, workoutType: 'recovery', title: 'Recovery Ride', description: 'Easy spin', durationMinutes: 45 },
      ],
    })
    setupStore({
      trainingPlan: [
        { date: tomorrow, workoutType: 'intervals', title: 'Hard Intervals', description: '5x5min', durationMinutes: 60 },
      ],
    })
    render(<AIChat />)

    await userEvent.type(screen.getByPlaceholderText('Ask your coach...'), 'Can you swap tomorrow to an easy ride?')
    await userEvent.click(screen.getByRole('button', { name: /Send message/i }))

    await waitFor(() => expect(screen.getByText('I would swap tomorrow to a recovery ride.')).toBeInTheDocument())
    expect(screen.queryByText(/Training plan updated/i)).not.toBeInTheDocument()
    expect(getPlan().find((d) => d.date === tomorrow)?.workoutType).toBe('intervals')
  })

  it('shows a plan-updated badge when the AI returns planUpdates', async () => {
    const tomorrow = new Date(Date.now() + 86400000).toISOString().split('T')[0]
    const recovery = { date: tomorrow, workoutType: 'recovery', title: 'Recovery Ride', description: 'Easy spin', durationMinutes: 45 } as const
    // The shape the backend sends: the updates it applied, and the plan it stored.
    mockAskTrainer.mockResolvedValue({
      response: 'I have swapped tomorrow to a recovery ride.',
      planUpdates: [recovery],
      updatedPlan: [recovery],
    })
    setupStore({
      trainingPlan: [
        { date: tomorrow, workoutType: 'intervals', title: 'Hard Intervals', description: '5x5min', durationMinutes: 60 },
      ],
    })
    render(<AIChat />)

    const input = screen.getByPlaceholderText('Ask your coach...')
    await userEvent.type(input, 'Can you swap tomorrow to an easy ride?')
    await userEvent.click(screen.getByRole('button', { name: /Send message/i }))

    await waitFor(() => {
      expect(screen.getByText(/Training plan updated: 1 day modified/i)).toBeInTheDocument()
    })

    const updatedDay = getPlan().find((d) => d.date === tomorrow)
    expect(updatedDay?.workoutType).toBe('recovery')
  })

  it('replaces local training plan with updatedPlan returned by the backend', async () => {
    const tomorrow = new Date(Date.now() + 86400000).toISOString().split('T')[0]
    const dayAfter = new Date(Date.now() + 2 * 86400000).toISOString().split('T')[0]
    mockAskTrainer.mockResolvedValue({
      response: 'I persisted the recovery adjustment.',
      planUpdates: [
        { date: tomorrow, workoutType: 'recovery', title: 'Recovery Ride', description: 'Easy spin', durationMinutes: 45 },
      ],
      updatedPlan: [
        { date: tomorrow, workoutType: 'recovery', title: 'Recovery Ride', description: 'Easy spin', durationMinutes: 45 },
        { date: dayAfter, workoutType: 'endurance', title: 'Server Persisted Endurance', description: 'Z2 ride', durationMinutes: 75 },
      ],
    })
    setupStore({
      trainingPlan: [
        { date: tomorrow, workoutType: 'intervals', title: 'Hard Intervals', description: '5x5min', durationMinutes: 60 },
      ],
    })
    render(<AIChat />)

    const input = screen.getByPlaceholderText('Ask your coach...')
    await userEvent.type(input, 'Can you make tomorrow easier?')
    await userEvent.click(screen.getByRole('button', { name: /Send message/i }))

    await waitFor(() => {
      expect(screen.getByText(/Training plan updated: 1 day modified/i)).toBeInTheDocument()
    })

    const plan = getPlan()
    expect(plan).toHaveLength(2)
    expect(plan[0].workoutType).toBe('recovery')
    expect(plan[1].title).toBe('Server Persisted Endurance')
  })

  it('asks for a new training summary once the coach has changed the plan', async () => {
    // The backend drops the summary on every plan change, but the dashboard card
    // kept the old plan ("tomorrow: rest") until the page was loaded again.
    const tomorrow = new Date(Date.now() + 86400000).toISOString().split('T')[0]
    const ride = { date: tomorrow, workoutType: 'endurance' as const, title: 'Endurance Ride', description: 'Z2', durationMinutes: 75 }
    mockAskTrainer.mockResolvedValue({ response: 'Tomorrow is a ride now.', planUpdates: [ride], updatedPlan: [ride] })
    mockRefreshLoginSummary.mockResolvedValue('Fresh legs.\n- Next: a 75 min ride tomorrow')
    setupStore({
      trainingPlan: [{ date: tomorrow, workoutType: 'rest', title: 'Rest Day', description: '', durationMinutes: 0 }],
      riderAssessment: { riderType: 'allrounder', notes: '', loginSummary: 'Fresh legs.\n- Next: rest tomorrow' },
    })
    render(<AIChat />)

    await userEvent.type(screen.getByPlaceholderText('Ask your coach...'), 'I would like to ride tomorrow')
    await userEvent.click(screen.getByRole('button', { name: /Send message/i }))

    await waitFor(() => {
      expect(useAppStore.getState().riderAssessment?.loginSummary).toBe('Fresh legs.\n- Next: a 75 min ride tomorrow')
    })
    expect(mockRefreshLoginSummary).toHaveBeenCalledWith('token-123')
  })

  it('keeps the reply and the old summary when the new summary cannot be had', async () => {
    const tomorrow = new Date(Date.now() + 86400000).toISOString().split('T')[0]
    const ride = { date: tomorrow, workoutType: 'endurance' as const, title: 'Endurance Ride', description: 'Z2', durationMinutes: 75 }
    mockAskTrainer.mockResolvedValue({ response: 'Tomorrow is a ride now.', planUpdates: [ride], updatedPlan: [ride] })
    mockRefreshLoginSummary.mockRejectedValue(new Error('provider down'))
    setupStore({ riderAssessment: { riderType: 'allrounder', notes: '', loginSummary: 'Fresh legs.\n- Next: rest tomorrow' } })
    render(<AIChat />)

    await userEvent.type(screen.getByPlaceholderText('Ask your coach...'), 'I would like to ride tomorrow')
    await userEvent.click(screen.getByRole('button', { name: /Send message/i }))

    await waitFor(() => {
      expect(screen.getByText('Tomorrow is a ride now.')).toBeInTheDocument()
    })
    await waitFor(() => expect(mockRefreshLoginSummary).toHaveBeenCalled())
    expect(useAppStore.getState().riderAssessment?.loginSummary).toBe('Fresh legs.\n- Next: rest tomorrow')
    expect(screen.queryByRole('button', { name: /Retry coach response/i })).not.toBeInTheDocument()
    // And says so, instead of nothing (ai-trainer-ops#272).
    await waitFor(() =>
      expect(useAppStore.getState().notice).toBe(
        'The training summary could not be updated after this change. It updates the next time the dashboard loads.',
      ),
    )
  })

  it('asks for no training summary before there is anything to summarise', async () => {
    // A new account has no assessment until a ride is analysed. The server
    // answered each plan-changing reply's request with a 404 that still spent
    // the AI allowance; six of them in the persona run (ai-trainer-ops#183).
    const tomorrow = new Date(Date.now() + 86400000).toISOString().split('T')[0]
    const ride = { date: tomorrow, workoutType: 'endurance' as const, title: 'Endurance Ride', description: 'Z2', durationMinutes: 75 }
    mockAskTrainer.mockResolvedValue({ response: 'Tomorrow is a ride now.', planUpdates: [ride], updatedPlan: [ride] })
    setupStore({ trainingPlan: [{ date: tomorrow, workoutType: 'rest', title: 'Rest Day', description: '', durationMinutes: 0 }] })
    render(<AIChat />)

    await userEvent.type(screen.getByPlaceholderText('Ask your coach...'), 'I would like to ride tomorrow')
    await userEvent.click(screen.getByRole('button', { name: /Send message/i }))

    await waitFor(() => {
      expect(screen.getByText('Tomorrow is a ride now.')).toBeInTheDocument()
    })
    expect(getPlan()[0].title).toBe('Endurance Ride')
    expect(mockRefreshLoginSummary).not.toHaveBeenCalled()
  })

  it('leaves the training summary alone when the plan did not change', async () => {
    // A new summary is a model call, so a plain reply must not ask for one.
    mockAskTrainer.mockResolvedValue({ response: 'Enjoy the sun.' })
    setupStore({ riderAssessment: { riderType: 'allrounder', notes: '', loginSummary: 'Fresh legs.\n- Next: rest tomorrow' } })
    render(<AIChat />)

    await userEvent.type(screen.getByPlaceholderText('Ask your coach...'), 'The weather was great')
    await userEvent.click(screen.getByRole('button', { name: /Send message/i }))

    await waitFor(() => {
      expect(screen.getByText('Enjoy the sun.')).toBeInTheDocument()
    })
    expect(mockRefreshLoginSummary).not.toHaveBeenCalled()
  })

  it('passes contextWorkout to askTrainer when provided', async () => {
    mockAskTrainer.mockResolvedValue({ response: 'Good luck with the intervals!' })
    setupStore()
    const contextWorkout = {
      date: '2024-01-15',
      workoutType: 'intervals' as const,
      title: 'VO2max Intervals',
      description: '5x4min at 120% FTP',
      durationMinutes: 60,
    }
    render(<AIChat contextWorkout={contextWorkout} />)

    const input = screen.getByPlaceholderText('Ask your coach...')
    await userEvent.type(input, 'Can you make this easier?')
    await userEvent.click(screen.getByRole('button', { name: /Send message/i }))

    await waitFor(() => {
      expect(mockAskTrainer).toHaveBeenCalledWith(
        'Can you make this easier?',
        'token-123',
        expect.objectContaining({ contextWorkout })
      )
    })
  })

  it('shows science sources when the AI returns them', async () => {
    mockAskTrainer.mockResolvedValue({
      response: 'Zone 2 training builds your aerobic base.',
      sources: [
        { title: 'Polarized Training Study', doi: '10.1/test', sourceType: 'paper' },
        { title: 'Power Zones', sourceType: 'seed' },
      ],
    })
    setupStore()
    render(<AIChat />)

    const input = screen.getByPlaceholderText('Ask your coach...')
    await userEvent.type(input, 'What zone should I train in?')
    await userEvent.click(screen.getByRole('button', { name: /Send message/i }))

    await waitFor(() => {
      expect(screen.getByText('Zone 2 training builds your aerobic base.')).toBeInTheDocument()
      expect(screen.getByText('Sources')).toBeInTheDocument()
      expect(screen.getByText('Polarized Training Study')).toBeInTheDocument()
      expect(screen.getByText('Power Zones')).toBeInTheDocument()
    })
  })

  it('does not show sources section when no sources are returned', async () => {
    mockAskTrainer.mockResolvedValue({
      response: 'Rest up tomorrow.',
    })
    setupStore()
    render(<AIChat />)

    const input = screen.getByPlaceholderText('Ask your coach...')
    await userEvent.type(input, 'Should I rest?')
    await userEvent.click(screen.getByRole('button', { name: /Send message/i }))

    await waitFor(() => {
      expect(screen.getByText('Rest up tomorrow.')).toBeInTheDocument()
    })
    expect(screen.queryByText('Sources')).not.toBeInTheDocument()
  })

  it('inserts a new line on Shift+Enter without sending the message', async () => {
    setupStore()
    render(<AIChat />)

    const input = screen.getByPlaceholderText('Ask your coach...')
    await userEvent.type(input, 'First line')
    await userEvent.keyboard('{Shift>}{Enter}{/Shift}')
    await userEvent.type(input, 'Second line')

    expect(input).toHaveValue('First line\nSecond line')
    expect(mockAskTrainer).not.toHaveBeenCalled()
  })

  it('inserts a new line on Enter with a phone keyboard, and the button sends (ai-trainer-ops#270)', async () => {
    vi.stubGlobal('matchMedia', (query: string) => ({ matches: query === '(pointer: coarse)', media: query }))
    mockAskTrainer.mockResolvedValue({ response: 'Noted.' })
    setupStore()
    render(<AIChat />)

    const input = screen.getByPlaceholderText('Ask your coach...')
    await userEvent.type(input, 'First line{Enter}Second line')

    expect(input).toHaveValue('First line\nSecond line')
    expect(mockAskTrainer).not.toHaveBeenCalled()
    await userEvent.click(screen.getByRole('button', { name: 'Send message' }))
    await waitFor(() => expect(mockAskTrainer).toHaveBeenCalled())
    expect(JSON.stringify(mockAskTrainer.mock.calls[0])).toContain('First line\\nSecond line')
  })

  it('says the coach is still thinking after 20 s, and stops waiting on request (ai-trainer-ops#267)', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    try {
      let signal: AbortSignal | undefined
      mockAskTrainer.mockImplementation(
        (_question: string, _token: string, options?: { signal?: AbortSignal }) =>
          new Promise((_resolve, reject) => {
            signal = options?.signal
            signal?.addEventListener('abort', () => reject(new DOMException('The operation was aborted.', 'AbortError')))
          }),
      )
      setupStore()
      render(<AIChat />)

      fireEvent.change(screen.getByPlaceholderText('Ask your coach...'), { target: { value: 'Anything for tomorrow?' } })
      fireEvent.click(screen.getByRole('button', { name: 'Send message' }))
      await act(async () => {
        await vi.advanceTimersByTimeAsync(19_000)
      })
      expect(screen.queryByText('Your coach is still thinking…')).not.toBeInTheDocument()
      await act(async () => {
        await vi.advanceTimersByTimeAsync(1_000)
      })
      expect(screen.getByText('Your coach is still thinking…')).toBeInTheDocument()

      fireEvent.click(screen.getByRole('button', { name: 'Stop waiting' }))

      expect(signal?.aborted).toBe(true)
      expect(await screen.findByText(/^Stopped waiting\./)).toBeInTheDocument()
      expect(screen.queryByText('Your coach is still thinking…')).not.toBeInTheDocument()
      expect(screen.queryByRole('button', { name: 'Retry' })).not.toBeInTheDocument()
    } finally {
      vi.useRealTimers()
    }
  })

  it('puts the conversation back, and says so, when the server cannot clear it (ai-trainer-ops#272)', async () => {
    const confirmSpy = vi.spyOn(window, 'confirm').mockReturnValue(true)
    mockClearChatHistoryRemote.mockRejectedValue(new Error('down'))
    setupStore()
    const history = [
      { role: 'assistant' as const, content: 'Hi, your plan is ready.', timestamp: '2026-10-24T08:00:00Z' },
      { role: 'user' as const, content: 'Thanks!', timestamp: '2026-10-24T08:01:00Z' },
    ]
    useAppStore.setState({ chatHistory: history })
    render(<AIChat />)

    fireEvent.click(screen.getByRole('button', { name: 'Clear chat history' }))

    await waitFor(() =>
      expect(useAppStore.getState().notice).toBe('The conversation could not be cleared. Try again.'),
    )
    expect(useAppStore.getState().chatHistory).toEqual(history)
    confirmSpy.mockRestore()
  })

  it('keeps a message that arrived while the clear was on its way (review of #1068)', async () => {
    const confirmSpy = vi.spyOn(window, 'confirm').mockReturnValue(true)
    let fail: (error: Error) => void = () => {}
    mockClearChatHistoryRemote.mockReturnValue(new Promise((_, reject) => (fail = reject)))
    setupStore()
    const history = [{ role: 'assistant' as const, content: 'Hi, your plan is ready.', timestamp: '2026-10-24T08:00:00Z' }]
    const late = { role: 'assistant' as const, content: 'Your summary is updated.', timestamp: '2026-10-24T08:05:00Z' }
    useAppStore.setState({ chatHistory: history })
    render(<AIChat />)

    fireEvent.click(screen.getByRole('button', { name: 'Clear chat history' }))
    act(() => useAppStore.setState({ chatHistory: [late] }))
    await act(async () => fail(new Error('down')))

    expect(useAppStore.getState().chatHistory).toEqual([...history, late])
    confirmSpy.mockRestore()
  })

  it('renders bold and italic markdown in assistant messages', async () => {
    mockAskTrainer.mockResolvedValue({ response: 'Try **harder** or *easier* next time.' })
    setupStore()
    render(<AIChat />)

    const input = screen.getByPlaceholderText('Ask your coach...')
    await userEvent.type(input, 'How hard?')
    await userEvent.click(screen.getByRole('button', { name: /Send message/i }))

    await waitFor(() => {
      expect(screen.getByText('harder')).toBeInTheDocument()
      expect(screen.getByText('easier')).toBeInTheDocument()
    })
    // Bold text should be wrapped in <strong>, italic in <em>
    expect(document.querySelector('strong')?.textContent).toBe('harder')
    expect(document.querySelector('em')?.textContent).toBe('easier')
  })

  it('shows a stale-refresh warning when post-chat refresh fails after one retry', async () => {
    mockAskTrainer.mockResolvedValue({ response: 'Good question!' })
    // Both fetches fail on every attempt (two retries each = four total calls each)
    mockFetchCoachMemory.mockRejectedValue(new Error('network error'))
    mockFetchCurrentUser.mockRejectedValue(new Error('network error'))
    setupStore()
    render(<AIChat />)

    const input = screen.getByPlaceholderText('Ask your coach...')
    await userEvent.type(input, 'How do I train?')
    await userEvent.click(screen.getByRole('button', { name: /Send message/i }))

    await waitFor(() => {
      expect(screen.getByText(/Couldn't refresh coach state/i)).toBeInTheDocument()
    })
  })

  it('clears the stale-refresh warning after a subsequent successful exchange', async () => {
    mockAskTrainer.mockResolvedValue({ response: 'Good question!' })
    mockFetchCoachMemory
      .mockRejectedValueOnce(new Error('fail'))
      .mockRejectedValueOnce(new Error('fail'))
      .mockResolvedValue('fresh memory')
    mockFetchCurrentUser.mockResolvedValue({ profile: { name: 'Alice', email: 'alice@example.com', bikeType: 'road', trainingGoal: 'general_fitness', followsTrainingPlan: true, fitnessLevel: 'intermediate' } })
    setupStore()
    render(<AIChat />)

    // First message → warning appears
    const input = screen.getByPlaceholderText('Ask your coach...')
    await userEvent.type(input, 'First question')
    await userEvent.click(screen.getByRole('button', { name: /Send message/i }))
    await waitFor(() => expect(screen.getByText(/Couldn't refresh coach state/i)).toBeInTheDocument())

    // Second message → refresh succeeds → warning gone
    await userEvent.type(input, 'Second question')
    await userEvent.click(screen.getByRole('button', { name: /Send message/i }))
    await waitFor(() => expect(screen.queryByText(/Couldn't refresh coach state/i)).not.toBeInTheDocument())
  })

})

// ---------------------------------------------------------------------------
// Coach Timeline — interleaved system events (#418)
// ---------------------------------------------------------------------------

function planEntry(overrides: Record<string, unknown> = {}) {
  return {
    id: 'p1',
    date: '2026-06-15',
    source: 'coach_chat',
    applied: true,
    recordedAt: '2026-06-15T10:02:00.000Z',
    batchId: 'b1',
    oldDay: null,
    newDay: { workoutType: 'recovery', title: 'Recovery Ride' },
    ...overrides,
  }
}

function openQuestion(overrides: Record<string, unknown> = {}) {
  return {
    id: 'q1',
    question: 'Do you recover faster with an extra rest day?',
    category: 'recovery',
    evidence: '',
    needs: '',
    evidenceCount: 1,
    status: 'open',
    resolution: null,
    firstAskedAt: '2026-06-15T09:00:00.000Z',
    updatedAt: '2026-06-15T09:00:00.000Z',
    ...overrides,
  }
}

function hypothesis(overrides: Record<string, unknown> = {}) {
  return {
    id: 'h1',
    statement: 'Your threshold holds well in the heat.',
    category: 'physiology',
    rationale: 'Consistent hot-ride power.',
    confidence: 0.6,
    evidenceCount: 3,
    status: 'proposed',
    firstProposedAt: '2026-06-15T08:00:00.000Z',
    updatedAt: '2026-06-15T08:00:00.000Z',
    ...overrides,
  }
}

function experiment(overrides: Record<string, unknown> = {}) {
  return {
    id: 'e1',
    hypothesisId: null,
    question: 'Does a 20-minute warmup improve your VO2 efforts?',
    protocol: 'Add a long warmup before intervals for two weeks.',
    rationale: 'Testing readiness.',
    category: 'training',
    status: 'suggested',
    createdAt: '2026-06-15T07:00:00.000Z',
    updatedAt: '2026-06-15T07:00:00.000Z',
    ...overrides,
  }
}

describe('AIChat — activities in the feed (ai-trainer-ops#351)', () => {
  it('places an activity by its time between messages, and one awaiting an answer after the feed', async () => {
    setupStore({
      chatHistory: [
        { role: 'user', content: 'Morning question', timestamp: '2026-06-15T08:00:00.000Z' },
        { role: 'assistant', content: 'Morning answer', timestamp: '2026-06-15T08:00:05.000Z' },
        { role: 'user', content: 'Evening question', timestamp: '2026-06-15T20:00:00.000Z' },
        { role: 'assistant', content: 'Evening answer', timestamp: '2026-06-15T20:00:05.000Z' },
      ],
    })
    render(
      <AIChat
        activities={[{ id: 'ride-1', timestamp: '2026-06-15T12:00:00.000Z', node: <p>Midday ride</p> }]}
        activitiesAwaitingAnswer={[{ id: 'ride-2', timestamp: '2026-06-15T06:00:00.000Z', node: <p>Unclear ride</p> }]}
      />,
    )

    const order = ['Morning answer', 'Midday ride', 'Evening question', 'Unclear ride'].map((text) => screen.getByText(text))
    for (let i = 1; i < order.length; i++) {
      expect(order[i - 1].compareDocumentPosition(order[i]) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    }
  })
})

describe('AIChat — what stands before the first message (ai-trainer-ops#353)', () => {
  it('shows it above the oldest item, and not while older items are still to load', async () => {
    setupStore()
    const { unmount } = render(<AIChat feedStart={<p>Plan rests on answers</p>} />)
    const start = screen.getByText('Plan rests on answers')
    expect(start.compareDocumentPosition(screen.getByText(/Hey, good to see you/)) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    unmount()

    setupStore({
      chatHistory: Array.from({ length: 6 }).flatMap((_, index) => [
        { role: 'user' as const, content: `Question ${index}`, timestamp: `2026-06-1${index}T08:00:00.000Z` },
        { role: 'assistant' as const, content: `Answer ${index}`, timestamp: `2026-06-1${index}T08:00:05.000Z` },
      ]),
    })
    render(<AIChat feedStart={<p>Plan rests on answers</p>} />)
    expect(screen.queryByText('Plan rests on answers')).not.toBeInTheDocument()
  })
})

describe('AIChat — who is speaking, and the chat without its card (owner, 2026-12-03)', () => {
  it("marks the coach's words with the coach's mark and gives the athlete's an amber bubble", () => {
    setupStore({
      chatHistory: [
        { role: 'user', content: 'Can I ride long on Sunday?', timestamp: '2026-06-15T08:00:00.000Z' },
        { role: 'assistant', content: 'Yes, keep it easy.', timestamp: '2026-06-15T08:00:05.000Z' },
      ],
    })
    render(<AIChat />)
    const reply = screen.getByText('Yes, keep it easy.').closest('div.rounded-2xl')!
    expect(within(reply.parentElement as HTMLElement).getByText('Your coach:')).toHaveClass('sr-only')
    const own = screen.getByText('Can I ride long on Sunday?').closest('div.rounded-2xl')!
    expect(own).toHaveClass('bg-amber-100')
    expect(within(own.parentElement as HTMLElement).queryByText('Your coach:')).not.toBeInTheDocument()
  })

  it('bare, shows no card and no title, and the input is a bar of its own', () => {
    setupStore()
    const { container, unmount } = render(<AIChat bare />)
    expect(screen.queryByText('Coach Timeline')).not.toBeInTheDocument()
    expect(container.firstElementChild).not.toHaveClass('rounded-2xl')
    const box = screen.getByLabelText('Message to coach')
    expect(box.parentElement).toHaveClass('rounded-2xl', 'bg-white')
    expect(box).toHaveClass('border-0')
    unmount()

    // The day view keeps its card and its title.
    render(<AIChat />)
    expect(screen.getByText('Coach Timeline')).toBeInTheDocument()
  })
})

describe('AIChat — Coach Timeline events', () => {
  it('shows an applied plan change as a run-labelled timeline entry', async () => {
    setupStore()
    mockFetchPlanHistory.mockResolvedValue([planEntry()])
    render(<AIChat />)

    expect(await screen.findByText('Coach chat')).toBeInTheDocument()
    expect(screen.getByText(/Added recovery — Recovery Ride/)).toBeInTheDocument()
  })

  it('names a changed day by its title in the interface language (ai-trainer-ops#258)', async () => {
    setupStore({ planTranslations: { 'Recovery Ride': 'Erholungsfahrt' } })
    useAppStore.setState({ uiLanguage: 'de' })
    mockFetchPlanHistory.mockResolvedValue([planEntry()])
    render(<AIChat />)

    expect(await screen.findByText(/Hinzugefügt: Erholung — Erholungsfahrt/)).toBeInTheDocument()
  })

  it('re-labels the timeline when the interface language changes, without fetching again (ai-trainer-ops#104)', async () => {
    setupStore()
    mockFetchPlanHistory.mockResolvedValue([planEntry()])
    mockFetchAthleteOpenQuestions.mockResolvedValue([openQuestion()])
    render(<AIChat />)
    expect(await screen.findByText('Coach chat')).toBeInTheDocument()
    expect(await screen.findByText('Open question')).toBeInTheDocument()
    const fetches = mockFetchPlanHistory.mock.calls.length

    act(() => useAppStore.getState().setUiLanguage('de'))

    expect(await screen.findByText('Coach-Chat')).toBeInTheDocument()
    expect(screen.getByText('Offene Frage')).toBeInTheDocument()
    expect(screen.getByText(/Hinzugefügt: Erholung — Recovery Ride/)).toBeInTheDocument()
    expect(mockFetchPlanHistory).toHaveBeenCalledTimes(fetches)
  })

  // ai-trainer-ops#91: "PLAN GENERATION · 14 days updated" weighed as much as the coach.
  it('folds a plan run into one muted line, with the days on request', async () => {
    setupStore()
    mockFetchPlanHistory.mockResolvedValue([
      planEntry({ id: 'a', date: '2026-06-16', source: 'generate', batchId: 'gen' }),
      planEntry({ id: 'b', date: '2026-06-17', source: 'generate', batchId: 'gen', newDay: { workoutType: 'tempo', title: 'Tempo' } }),
    ])
    render(<AIChat />)

    const title = await screen.findByText('Plan generation')
    const event = title.closest('[data-testid="timeline-event"]')!
    expect(event.tagName).toBe('DETAILS')
    expect(event).toHaveClass('text-xs', 'text-gray-500')
    expect(event).not.toHaveAttribute('open')
    expect(within(event as HTMLElement).getByText('2 days updated (2 added)')).toBeInTheDocument()

    await userEvent.click(title)
    expect(event).toHaveAttribute('open')
    expect(within(event as HTMLElement).getByText(/: Added tempo — Tempo$/)).toBeVisible()
  })

  it('leaves the coach\'s own entries as cards', async () => {
    setupStore()
    mockFetchAthleteOpenQuestions.mockResolvedValue([openQuestion()])
    render(<AIChat />)

    const event = (await screen.findByText('Open question')).closest('[data-testid="timeline-event"]')!
    expect(event.tagName).toBe('DIV')
    expect(event).not.toHaveClass('text-gray-400')
  })

  it('surfaces open questions, proposed hypotheses and suggested experiments', async () => {
    setupStore()
    mockFetchAthleteOpenQuestions.mockResolvedValue([openQuestion()])
    mockFetchAthleteHypotheses.mockResolvedValue([hypothesis()])
    mockFetchValidationExperiments.mockResolvedValue([experiment()])
    render(<AIChat />)

    expect(await screen.findByText('Open question')).toBeInTheDocument()
    expect(screen.getByText('Do you recover faster with an extra rest day?')).toBeInTheDocument()
    expect(screen.getByText('Coach hypothesis')).toBeInTheDocument()
    expect(screen.getByText('Your threshold holds well in the heat.')).toBeInTheDocument()
    expect(screen.getByText('Suggested experiment')).toBeInTheDocument()
    expect(screen.getByText('Does a 20-minute warmup improve your VO2 efforts?')).toBeInTheDocument()
  })

  it("says a coach text's German follows while it is written, card by card (ai-trainer-ops#258)", async () => {
    setupStore({
      uiLanguage: 'de',
      planTranslationsPending: true,
      planTranslations: {
        'Do you recover faster with an extra rest day?': 'Erholst du dich mit einem zusätzlichen Ruhetag schneller?',
      },
    })
    mockFetchAthleteOpenQuestions.mockResolvedValue([openQuestion()])
    mockFetchAthleteHypotheses.mockResolvedValue([hypothesis()])
    render(<AIChat />)

    const pending = await screen.findByText('Your threshold holds well in the heat.')
    expect(pending).toHaveClass('opacity-60')
    const card = pending.closest('[data-testid="timeline-event"]') as HTMLElement
    expect(within(card).getByText('Übersetzung folgt …')).toBeInTheDocument()
    const translated = screen.getByText('Erholst du dich mit einem zusätzlichen Ruhetag schneller?')
    expect(translated).not.toHaveClass('opacity-60')
    expect(screen.getAllByText('Übersetzung folgt …')).toHaveLength(1)
  })

  it('omits recommendations and plan changes that are no longer actionable', async () => {
    setupStore()
    mockFetchPlanHistory.mockResolvedValue([planEntry({ applied: false })])
    mockFetchAthleteOpenQuestions.mockResolvedValue([openQuestion({ status: 'answered' })])
    mockFetchAthleteHypotheses.mockResolvedValue([hypothesis({ status: 'refuted' })])
    mockFetchValidationExperiments.mockResolvedValue([experiment({ status: 'completed' })])
    render(<AIChat />)

    // Give the fetch effect a chance to resolve before asserting nothing rendered.
    await waitFor(() => expect(mockFetchPlanHistory).toHaveBeenCalled())
    await waitFor(() => {
      expect(screen.queryByTestId('timeline-event')).not.toBeInTheDocument()
    })
    expect(screen.queryByText('Coach chat')).not.toBeInTheDocument()
    expect(screen.queryByText('Open question')).not.toBeInTheDocument()
  })

  it('interleaves a plan update between conversation exchanges by time', async () => {
    setupStore({
      chatHistory: [
        { role: 'user', content: 'Older question', timestamp: '2026-06-15T10:00:00.000Z' },
        { role: 'assistant', content: 'Older answer', timestamp: '2026-06-15T10:00:01.000Z' },
        { role: 'user', content: 'Newer question', timestamp: '2026-06-15T10:05:00.000Z' },
        { role: 'assistant', content: 'Newer answer', timestamp: '2026-06-15T10:05:01.000Z' },
      ],
    })
    // recordedAt sits between the two exchanges.
    mockFetchPlanHistory.mockResolvedValue([planEntry({ recordedAt: '2026-06-15T10:02:00.000Z' })])
    render(<AIChat />)

    const planUpdate = await screen.findByText('Coach chat')
    const newerAnswer = screen.getByText('Newer answer')
    const olderQuestion = screen.getByText('Older question')

    // In time order: older exchange → plan update → newer exchange.
    expect(olderQuestion.compareDocumentPosition(planUpdate) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(planUpdate.compareDocumentPosition(newerAnswer) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })
})

/**
 * Type into the pinned inquiry's answer box and wait for the state to land.
 *
 * `fireEvent.change` only queues the React state update. Submitting before it
 * flushes makes every submit path a no-op rather than merely late: `submit`
 * bails on an empty box, and the Send button carries `disabled={!answer.trim()}`.
 * The failure then reads as "the handler was never called", which looks like a
 * component bug instead of a test race — and waiting on the call count does not
 * help, because the call never happens (#534).
 */
async function typeAnswer(value: string) {
  // Re-fires the change until it sticks. CoachQuestion clears its answer state
  // in an effect keyed on the question, so a change applied before that effect
  // runs is wiped and a single fireEvent silently loses the text.
  await waitFor(() => {
    const current = screen.getByLabelText(/^Answer:/)
    fireEvent.change(current, { target: { value } })
    expect(current).toHaveValue(value)
  })
  return screen.getByLabelText(/^Answer:/)
}

describe('AIChat pinned inquiries (#506)', () => {
  const inquiry = (overrides = {}) => ({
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
    ...overrides,
  })

  it("puts the coach's question at the end of the feed, tinted, above the input (ai-trainer-ops#346)", async () => {
    setupStore({
      chatHistory: [
        { role: 'user', content: 'How was my week?', timestamp: '2026-06-15T10:00:00.000Z' },
        { role: 'assistant', content: 'A solid week.', timestamp: '2026-06-15T10:00:01.000Z' },
      ],
    })
    mockFetchAthleteInquiries.mockResolvedValue([inquiry()])
    render(<AIChat />)

    const question = await screen.findByTestId('coach-question')
    expect(question).toHaveTextContent('Question for you')
    expect(question).toHaveTextContent('what is getting in the way?')
    expect(question).toHaveTextContent('Your rides show the absence but never the reason.')
    expect(question).toHaveTextContent('Settings > Athlete > Availability')
    expect(question).toHaveClass('bg-amber-50')
    // In the feed, after the newest message, before the input.
    const feed = screen.getByLabelText('Coach chat messages')
    expect(feed.contains(question)).toBe(true)
    expect(screen.getByText('A solid week.').compareDocumentPosition(question) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    const input = screen.getByPlaceholderText('Ask your coach...')
    expect(question.compareDocumentPosition(input) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    // The chat's input stays the chat: a new athlete's first words reach the coach.
    expect(input).toBe(screen.getByLabelText('Message to coach'))
  })

  it("marks the coach's reply that ends in a question until the athlete answers (ai-trainer-ops#346)", async () => {
    setupStore({
      chatHistory: [
        { role: 'user', content: 'My throat is sore.', timestamp: '2026-06-15T10:00:00.000Z' },
        { role: 'assistant', content: 'Rest today. Shall I make Wednesday easy too?', timestamp: '2026-06-15T10:00:01.000Z' },
      ],
    })
    render(<AIChat />)
    const bubble = screen.getByText(/Shall I make Wednesday easy too\?/).closest('[data-awaits-answer]')
    expect(bubble).toHaveClass('border-l-amber-400')

    act(() =>
      useAppStore.getState().addChatMessage({ role: 'user', content: 'Yes please.', timestamp: '2026-06-15T10:01:00.000Z' }),
    )
    expect(screen.getByText(/Shall I make Wednesday easy too\?/).closest('[data-awaits-answer]')).toBeNull()
  })

  it('leaves a reply that ends in a statement unmarked, and one under an open card question', async () => {
    setupStore({
      chatHistory: [
        { role: 'user', content: 'My throat is sore.', timestamp: '2026-06-15T10:00:00.000Z' },
        { role: 'assistant', content: 'Was it bad? Then rest today.', timestamp: '2026-06-15T10:00:01.000Z' },
      ],
    })
    const { unmount } = render(<AIChat />)
    expect(document.querySelector('[data-awaits-answer]')).toBeNull()
    unmount()

    // The card question has the turn: one amber mark at a time.
    setupStore({
      chatHistory: [{ role: 'assistant', content: 'Shall I make Wednesday easy too?', timestamp: '2026-06-15T10:00:01.000Z' }],
    })
    mockFetchAthleteInquiries.mockResolvedValue([inquiry()])
    render(<AIChat />)
    await screen.findByTestId('coach-question')
    expect(document.querySelector('[data-awaits-answer]')).toBeNull()
  })

  it('pins only the longest-waiting question, not every open one', async () => {
    setupStore()
    mockFetchAthleteInquiries.mockResolvedValue([
      inquiry(),
      inquiry({ id: 'inq-2', question: 'How is sleep at the moment?' }),
    ])
    render(<AIChat />)

    await screen.findByTestId('coach-question')
    expect(screen.getAllByTestId('coach-question')).toHaveLength(1)
    expect(screen.queryByText('How is sleep at the moment?')).not.toBeInTheDocument()
  })

  it('clears the pin on an accepted answer and shows the exchange in the chat', async () => {
    setupStore()
    mockFetchAthleteInquiries.mockResolvedValue([inquiry()])
    mockAnswerAthleteInquiry.mockResolvedValue({
      inquiry: inquiry({ status: 'answered', answer: 'Work trips.' }),
      accepted: true,
      coachReply: 'Thanks — I will move that session to Wednesday.',
    })
    render(<AIChat />)

    const pin = await screen.findByTestId('coach-question')
    await typeAnswer('Work trips.')
    fireEvent.click(screen.getByRole('button', { name: 'Send' }))

    await waitFor(() => expect(screen.queryByTestId('coach-question')).not.toBeInTheDocument())
    expect(mockAnswerAthleteInquiry).toHaveBeenCalledWith('token-123', 'inq-1', 'Work trips.')
    expect(await screen.findByText('Thanks — I will move that session to Wednesday.')).toBeInTheDocument()
    expect(screen.getByText('Work trips.')).toBeInTheDocument()
    expect(pin).not.toBeInTheDocument()
  })

  it('answers with one tap when the coach offers answers (ai-trainer-ops#155)', async () => {
    setupStore()
    mockFetchAthleteInquiries.mockResolvedValue([
      inquiry({ question: 'Wie viele Stunden pro Woche bist du zuletzt gefahren?', options: ['unter 3 h', '3–6 h', 'mehr als 6 h'] }),
    ])
    mockAnswerAthleteInquiry.mockResolvedValue({
      inquiry: inquiry({ status: 'answered', answer: '3–6 h' }),
      accepted: true,
      coachReply: '',
    })
    render(<AIChat />)

    await screen.findByTestId('coach-question')
    const chips = within(screen.getByRole('group', { name: 'Answers to tap' })).getAllByRole('button')
    expect(chips.map((chip) => chip.textContent)).toEqual(['unter 3 h', '3–6 h', 'mehr als 6 h'])
    // Typing stays possible beside the chips.
    expect(screen.getByLabelText(/^Answer:/)).toBeInTheDocument()

    fireEvent.click(chips[1])

    await waitFor(() => expect(screen.queryByTestId('coach-question')).not.toBeInTheDocument())
    expect(mockAnswerAthleteInquiry).toHaveBeenCalledWith('token-123', 'inq-1', '3–6 h', 1)
    expect(screen.getByText('3–6 h')).toBeInTheDocument()
  })

  it('reloads the profile after a tap, so the plan follows new weekly hours (ai-trainer-ops#236)', async () => {
    setupStore()
    mockFetchAthleteInquiries.mockResolvedValue([inquiry({ options: ['unter 3 h', '3–6 h', 'mehr als 6 h'] })])
    mockAnswerAthleteInquiry.mockResolvedValue({
      inquiry: inquiry({ status: 'answered', answer: 'unter 3 h' }),
      accepted: true,
      coachReply: '',
    })
    render(<AIChat />)
    await screen.findByTestId('coach-question')
    mockFetchCurrentUser.mockClear()
    mockFetchCurrentUser.mockResolvedValue({ profile: { ...baseProfile, weeklyHours: 3 } })

    fireEvent.click(screen.getByRole('button', { name: 'unter 3 h' }))

    await waitFor(() => expect(getProfile()?.weeklyHours).toBe(3))
    expect(mockFetchCurrentUser).toHaveBeenCalledWith('token-123')
  })

  it('keeps the chips when a tap cannot be sent', async () => {
    setupStore()
    mockFetchAthleteInquiries.mockResolvedValue([inquiry({ options: ['Ja', 'Nein'] })])
    mockAnswerAthleteInquiry.mockRejectedValue(new Error('offline'))
    render(<AIChat />)

    await screen.findByTestId('coach-question')
    fireEvent.click(screen.getByRole('button', { name: 'Nein' }))

    expect(await screen.findByText("Couldn't send that answer — try again.")).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Nein' })).toBeEnabled()
  })

  it('shows no chips for a question without answers to tap', async () => {
    setupStore()
    mockFetchAthleteInquiries.mockResolvedValue([inquiry({ options: null })])
    render(<AIChat />)

    await screen.findByTestId('coach-question')
    expect(screen.queryByRole('group', { name: 'Answers to tap' })).not.toBeInTheDocument()
  })

  it('sends a card answer that asks for something on to the coach', async () => {
    // The card's judge cannot change the plan, so "I'd like to ride tomorrow"
    // typed into it went nowhere (ai-trainer-ops#103 Q28).
    setupStore()
    mockFetchAthleteInquiries.mockResolvedValue([inquiry()])
    mockAnswerAthleteInquiry.mockResolvedValue({
      inquiry: inquiry({ status: 'answered', answer: 'Sunny. Ride again tomorrow?' }),
      accepted: true,
      coachReply: 'Good legs and good weather, fair enough.',
      forwardToCoach: true,
    })
    mockAskTrainer.mockResolvedValue({ response: 'Tomorrow is a ride now.' })
    render(<AIChat />)

    await screen.findByTestId('coach-question')
    await typeAnswer('Sunny. Ride again tomorrow?')
    fireEvent.click(screen.getByRole('button', { name: 'Send' }))

    expect(await screen.findByText('Tomorrow is a ride now.')).toBeInTheDocument()
    expect(mockAskTrainer).toHaveBeenCalledWith(
      'Sunny. Ride again tomorrow?',
      'token-123',
      expect.objectContaining({ alreadyInChat: true }),
    )
    // Shown once, from the card, not a second time by the coach's turn.
    expect(screen.getAllByText('Sunny. Ride again tomorrow?')).toHaveLength(1)
  })

  it('sends the card answer on once the chat request in flight has finished', async () => {
    setupStore()
    mockFetchAthleteInquiries.mockResolvedValue([inquiry()])
    let finishFirst: (value: { response: string }) => void = () => {}
    mockAskTrainer
      .mockImplementationOnce(() => new Promise((resolve) => { finishFirst = resolve }))
      .mockResolvedValueOnce({ response: 'Tomorrow is a ride now.' })
    mockAnswerAthleteInquiry.mockResolvedValue({
      inquiry: inquiry({ status: 'answered', answer: 'Sunny. Ride again tomorrow?' }),
      accepted: true,
      coachReply: 'Good legs and good weather, fair enough.',
      forwardToCoach: true,
    })
    render(<AIChat />)
    await screen.findByTestId('coach-question')

    await userEvent.type(screen.getByPlaceholderText('Ask your coach...'), 'How was my week?')
    await userEvent.click(screen.getByRole('button', { name: /Send message/i }))
    await typeAnswer('Sunny. Ride again tomorrow?')
    fireEvent.click(screen.getByRole('button', { name: 'Send' }))
    expect(await screen.findByText('Good legs and good weather, fair enough.')).toBeInTheDocument()
    expect(mockAskTrainer).toHaveBeenCalledTimes(1)

    finishFirst({ response: 'A solid week.' })

    expect(await screen.findByText('Tomorrow is a ride now.')).toBeInTheDocument()
    expect(mockAskTrainer).toHaveBeenLastCalledWith(
      'Sunny. Ride again tomorrow?',
      'token-123',
      expect.objectContaining({ alreadyInChat: true }),
    )
  })

  it('sends a card answer that missed the question on to the coach too', async () => {
    // The wish matters whether or not the answer answered what was asked.
    setupStore()
    mockFetchAthleteInquiries.mockResolvedValue([inquiry()])
    mockAnswerAthleteInquiry.mockResolvedValue({
      inquiry: inquiry({ status: 'pending', askCount: 2, question: 'Is it a fixed commitment?' }),
      accepted: false,
      coachReply: 'Let me put it another way.',
      forwardToCoach: true,
    })
    mockAskTrainer.mockResolvedValue({ response: 'Tomorrow is a ride now.' })
    render(<AIChat />)

    await screen.findByTestId('coach-question')
    await typeAnswer('Can I ride tomorrow instead?')
    fireEvent.click(screen.getByRole('button', { name: 'Send' }))

    expect(await screen.findByText('Tomorrow is a ride now.')).toBeInTheDocument()
  })

  it('does not call the coach for a card answer that only answers', async () => {
    setupStore()
    mockFetchAthleteInquiries.mockResolvedValue([inquiry()])
    mockAnswerAthleteInquiry.mockResolvedValue({
      inquiry: inquiry({ status: 'answered', answer: 'Work trips.' }),
      accepted: true,
      coachReply: 'Thanks, noted.',
    })
    render(<AIChat />)

    await screen.findByTestId('coach-question')
    await typeAnswer('Work trips.')
    fireEvent.click(screen.getByRole('button', { name: 'Send' }))

    expect(await screen.findByText('Thanks, noted.')).toBeInTheDocument()
    expect(mockAskTrainer).not.toHaveBeenCalled()
  })

  it('keeps the pin with the rephrased question when the answer missed', async () => {
    setupStore()
    mockFetchAthleteInquiries.mockResolvedValue([inquiry()])
    const rephrased = inquiry({
      status: 'pending',
      askCount: 2,
      question: 'Is it a fixed commitment on Tuesdays, or just how it fell?',
    })
    mockAnswerAthleteInquiry.mockImplementation(async () => {
      // The answer re-pins a rephrased question server-side, so a list fetched
      // after this point sees the new wording too.
      mockFetchAthleteInquiries.mockResolvedValue([rephrased])
      return {
        inquiry: rephrased,
        accepted: false,
        coachReply: 'Fair enough — let me put it another way.',
      }
    })
    render(<AIChat />)

    await screen.findByTestId('coach-question')
    await typeAnswer('dunno')
    fireEvent.click(screen.getByRole('button', { name: 'Send' }))

    const pin = await screen.findByTestId('coach-question')
    await waitFor(() =>
      expect(pin).toHaveTextContent('Is it a fixed commitment on Tuesdays, or just how it fell?'),
    )
    expect(pin).toHaveTextContent('Still needs an answer')
    // The answer that missed must not be left in the box for the new question.
    expect(screen.getByLabelText(/^Answer:/)).toHaveValue('')
  })

  it('drops the pin once the coach hands off to settings', async () => {
    setupStore()
    mockFetchAthleteInquiries.mockResolvedValue([inquiry({ askCount: 2 })])
    mockAnswerAthleteInquiry.mockResolvedValue({
      inquiry: inquiry({ askCount: 2, status: 'needs_settings' }),
      accepted: false,
      coachReply: 'No problem — you can set this any time under Settings > Athlete > Availability.',
    })
    render(<AIChat />)

    await screen.findByTestId('coach-question')
    await typeAnswer('still dunno')
    fireEvent.click(screen.getByRole('button', { name: 'Send' }))

    await waitFor(() => expect(screen.queryByTestId('coach-question')).not.toBeInTheDocument())
    expect(
      await screen.findByText(/you can set this any time under Settings/),
    ).toBeInTheDocument()
  })

  it('skipping removes the pin without answering', async () => {
    setupStore()
    mockFetchAthleteInquiries.mockResolvedValue([inquiry()])
    render(<AIChat />)

    await screen.findByTestId('coach-question')
    fireEvent.click(screen.getByRole('button', { name: 'Skip for now' }))

    await waitFor(() => expect(screen.queryByTestId('coach-question')).not.toBeInTheDocument())
    expect(mockDismissAthleteInquiry).toHaveBeenCalledWith('token-123', 'inq-1')
    expect(mockAnswerAthleteInquiry).not.toHaveBeenCalled()
    // A list fetch that is still a moment behind must not re-pin it.
    await waitFor(() => expect(mockFetchAthleteInquiries).toHaveBeenCalled())
    expect(screen.queryByTestId('coach-question')).not.toBeInTheDocument()
  })

  it('keeps the pin and reports the failure when sending the answer fails', async () => {
    setupStore()
    mockFetchAthleteInquiries.mockResolvedValue([inquiry()])
    mockAnswerAthleteInquiry.mockRejectedValue(new Error('network'))
    render(<AIChat />)

    await screen.findByTestId('coach-question')
    await typeAnswer('Work trips.')
    fireEvent.click(screen.getByRole('button', { name: 'Send' }))

    expect(await screen.findByText(/Couldn't send that answer/)).toBeInTheDocument()
    expect(screen.getByTestId('coach-question')).toBeInTheDocument()
    expect(screen.getByLabelText(/^Answer:/)).toHaveValue('Work trips.')
  })

  it('shows no pin when nothing is waiting', async () => {
    setupStore()
    render(<AIChat />)

    await waitFor(() => expect(mockFetchAthleteInquiries).toHaveBeenCalled())
    expect(screen.queryByTestId('coach-question')).not.toBeInTheDocument()
  })
})

describe('AIChat pinned inquiry edge cases (#506)', () => {
  const inquiry = (overrides = {}) => ({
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
    ...overrides,
  })

  const answered = (coachReply: string) => ({
    inquiry: inquiry({ status: 'answered' as const, answer: 'Work trips.' }),
    accepted: true,
    coachReply,
  })

  it('sends the answer on Enter without needing the button', async () => {
    setupStore()
    mockFetchAthleteInquiries.mockResolvedValue([inquiry()])
    mockAnswerAthleteInquiry.mockResolvedValue(answered('Noted, thanks.'))
    render(<AIChat />)

    await screen.findByTestId('coach-question')
    const box = await typeAnswer('Work trips.')
    fireEvent.keyDown(box, { key: 'Enter' })

    await waitFor(() =>
      expect(mockAnswerAthleteInquiry).toHaveBeenCalledWith('token-123', 'inq-1', 'Work trips.'),
    )
  })

  it('does not send a pinned answer on Enter with a phone keyboard (ai-trainer-ops#270)', async () => {
    vi.stubGlobal('matchMedia', (query: string) => ({ matches: query === '(pointer: coarse)', media: query }))
    setupStore()
    mockFetchAthleteInquiries.mockResolvedValue([inquiry()])
    render(<AIChat />)

    await screen.findByTestId('coach-question')
    const box = await typeAnswer('Work trips,')
    fireEvent.keyDown(box, { key: 'Enter' })

    expect(mockAnswerAthleteInquiry).not.toHaveBeenCalled()
  })

  it('leaves the answer alone on shift+Enter so it can be a new line', async () => {
    setupStore()
    mockFetchAthleteInquiries.mockResolvedValue([inquiry()])
    render(<AIChat />)

    await screen.findByTestId('coach-question')
    const box = await typeAnswer('Work trips,')
    fireEvent.keyDown(box, { key: 'Enter', shiftKey: true })

    expect(mockAnswerAthleteInquiry).not.toHaveBeenCalled()
    expect(box).toHaveValue('Work trips,')
  })

  it('ignores Enter on an empty answer box', async () => {
    setupStore()
    mockFetchAthleteInquiries.mockResolvedValue([inquiry()])
    render(<AIChat />)

    await screen.findByTestId('coach-question')
    fireEvent.keyDown(screen.getByLabelText(/^Answer:/), { key: 'Enter' })
    fireEvent.keyDown(screen.getByLabelText(/^Answer:/), { key: 'Enter' })

    expect(mockAnswerAthleteInquiry).not.toHaveBeenCalled()
    expect(screen.getByTestId('coach-question')).toBeInTheDocument()
  })

  it('sends only once while an answer is already in flight', async () => {
    setupStore()
    mockFetchAthleteInquiries.mockResolvedValue([inquiry()])
    let release: (value: unknown) => void = () => {}
    mockAnswerAthleteInquiry.mockImplementation(
      () => new Promise((resolve) => { release = resolve }),
    )
    render(<AIChat />)

    await screen.findByTestId('coach-question')
    const box = await typeAnswer('Work trips.')
    fireEvent.keyDown(box, { key: 'Enter' })
    fireEvent.keyDown(box, { key: 'Enter' })
    fireEvent.click(screen.getByRole('button', { name: 'Send' }))

    // waitFor still catches a genuine double send: at two calls this can never
    // settle on one, so the test times out rather than passing.
    await waitFor(() => expect(mockAnswerAthleteInquiry).toHaveBeenCalledTimes(1))
    release(answered('Noted.'))
    await waitFor(() => expect(screen.queryByTestId('coach-question')).not.toBeInTheDocument())
  })

  it('adds no coach message when the reply comes back empty', async () => {
    setupStore()
    mockFetchAthleteInquiries.mockResolvedValue([inquiry()])
    mockAnswerAthleteInquiry.mockResolvedValue(answered(''))
    render(<AIChat />)

    await screen.findByTestId('coach-question')
    await typeAnswer('Work trips.')
    fireEvent.click(screen.getByRole('button', { name: 'Send' }))

    await waitFor(() => expect(screen.queryByTestId('coach-question')).not.toBeInTheDocument())
    // Question and answer are still recorded; there is simply no third message.
    const chat = useAppStore.getState().chatHistory
    expect(chat.map((m) => m.content)).toEqual([
      'You skipped Tuesday three weeks running — what is getting in the way?',
      'Work trips.',
    ])
  })

  it('keeps the pin and reports the failure when skipping fails', async () => {
    setupStore()
    mockFetchAthleteInquiries.mockResolvedValue([inquiry()])
    mockDismissAthleteInquiry.mockRejectedValue(new Error('network'))
    render(<AIChat />)

    await screen.findByTestId('coach-question')
    fireEvent.click(screen.getByRole('button', { name: 'Skip for now' }))

    expect(await screen.findByText(/Couldn't skip that/)).toBeInTheDocument()
    expect(screen.getByTestId('coach-question')).toBeInTheDocument()
  })

  it('drops the pinned question with the session, and sends nothing', async () => {
    setupStore()
    mockFetchAthleteInquiries.mockResolvedValue([inquiry()])
    render(<AIChat />)

    await screen.findByTestId('coach-question')
    // Session ends (expiry or sign-out) while the question is still pinned. The
    // lists are cached per token (ai-trainer-ops#277), so the question goes with
    // the session instead of staying up with nothing to send it with.
    act(() => useAppStore.setState({ authToken: null }))

    await waitFor(() => expect(screen.queryByTestId('coach-question')).not.toBeInTheDocument())
    expect(mockAnswerAthleteInquiry).not.toHaveBeenCalled()
    expect(mockDismissAthleteInquiry).not.toHaveBeenCalled()
  })
})

describe('AIChat pinned inquiry resilience (#506)', () => {
  const inquiry = (overrides = {}) => ({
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
    ...overrides,
  })

  it('degrades to no pin when the inquiry fetch fails', async () => {
    setupStore()
    mockFetchAthleteInquiries.mockRejectedValue(new Error('offline'))
    render(<AIChat />)

    // The rest of the timeline still renders; a failed fetch must not break the chat.
    await waitFor(() => expect(mockFetchAthleteInquiries).toHaveBeenCalled())
    expect(screen.queryByTestId('coach-question')).not.toBeInTheDocument()
    expect(screen.getByLabelText('Coach chat messages')).toBeInTheDocument()
  })

  it('locks both controls while a skip is in flight so it cannot fire twice', async () => {
    setupStore()
    mockFetchAthleteInquiries.mockResolvedValue([inquiry()])
    let release: (value: unknown) => void = () => {}
    mockDismissAthleteInquiry.mockImplementation(
      () => new Promise((resolve) => { release = resolve }),
    )
    render(<AIChat />)

    await screen.findByTestId('coach-question')
    const skip = screen.getByRole('button', { name: 'Skip for now' })
    fireEvent.click(skip)

    // The disabled attributes are the single guard against a double submit.
    await waitFor(() => expect(skip).toBeDisabled())
    expect(screen.getByRole('button', { name: 'Send' })).toBeDisabled()
    expect(screen.getByLabelText(/^Answer:/)).toBeDisabled()
    fireEvent.click(skip)
    expect(mockDismissAthleteInquiry).toHaveBeenCalledTimes(1)

    release(undefined)
    await waitFor(() => expect(screen.queryByTestId('coach-question')).not.toBeInTheDocument())
  })

  it('keeps the rephrased wording when a stale list fetch lands after the answer', async () => {
    // Answering appends chat messages, which re-runs the list effect. Hold that
    // refetch open so it resolves *after* the rephrase is applied, carrying the
    // pre-rephrase wording — the ordering that made this flaky in CI.
    setupStore()
    let release: (value: unknown) => void = () => {}
    mockFetchAthleteInquiries
      .mockResolvedValueOnce([inquiry()])
      .mockImplementation(() => new Promise((resolve) => { release = resolve }))
    mockAnswerAthleteInquiry.mockResolvedValue({
      inquiry: inquiry({ askCount: 2, question: 'Is it a fixed commitment on Tuesdays?' }),
      accepted: false,
      coachReply: 'Let me put it another way.',
    })
    render(<AIChat />)

    await screen.findByTestId('coach-question')
    await typeAnswer('dunno')
    fireEvent.click(screen.getByRole('button', { name: 'Send' }))

    await waitFor(() =>
      expect(screen.getByTestId('coach-question')).toHaveTextContent(
        'Is it a fixed commitment on Tuesdays?',
      ),
    )

    // The stale list (askCount 1) must not roll the pin back to the old wording.
    release([inquiry()])
    await waitFor(() => expect(mockFetchAthleteInquiries).toHaveBeenCalledTimes(2))
    expect(screen.getByTestId('coach-question')).toHaveTextContent(
      'Is it a fixed commitment on Tuesdays?',
    )
  })

  it('leaves the other pending question untouched when one is rephrased', async () => {
    setupStore()
    const second = inquiry({ id: 'inq-2', question: 'How is sleep at the moment?' })
    mockFetchAthleteInquiries.mockResolvedValue([inquiry(), second])
    mockAnswerAthleteInquiry.mockResolvedValue({
      inquiry: inquiry({ askCount: 2, question: 'Is it a fixed commitment on Tuesdays?' }),
      accepted: false,
      coachReply: 'Let me put it another way.',
    })
    render(<AIChat />)

    await screen.findByTestId('coach-question')
    await typeAnswer('dunno')
    fireEvent.click(screen.getByRole('button', { name: 'Send' }))

    await waitFor(() =>
      expect(screen.getByTestId('coach-question')).toHaveTextContent(
        'Is it a fixed commitment on Tuesdays?',
      ),
    )
    // The rephrase must not disturb the queue behind it.
    mockFetchAthleteInquiries.mockResolvedValue([second])
    fireEvent.click(screen.getByRole('button', { name: 'Skip for now' }))
    await waitFor(() =>
      expect(screen.getByTestId('coach-question')).toHaveTextContent('How is sleep at the moment?'),
    )
  })

  it('does not re-pin an answered question when a slower fetch lands after it', async () => {
    setupStore()
    let release: (value: unknown) => void = () => {}
    mockFetchAthleteInquiries
      .mockResolvedValueOnce([inquiry()])
      // The refetch triggered by the answer starts before the answer resolves and
      // still carries the pre-answer list.
      .mockImplementation(() => new Promise((resolve) => { release = resolve }))
    mockAnswerAthleteInquiry.mockResolvedValue({
      inquiry: inquiry({ status: 'answered' as const, answer: 'Work trips.' }),
      accepted: true,
      coachReply: 'Noted.',
    })
    render(<AIChat />)

    await screen.findByTestId('coach-question')
    await typeAnswer('Work trips.')
    fireEvent.click(screen.getByRole('button', { name: 'Send' }))
    await waitFor(() => expect(screen.queryByTestId('coach-question')).not.toBeInTheDocument())

    release([inquiry()])
    await waitFor(() => expect(mockFetchAthleteInquiries).toHaveBeenCalledTimes(2))
    expect(screen.queryByTestId('coach-question')).not.toBeInTheDocument()
  })
})

describe('AIChat pinned inquiry vs. background refresh (#506)', () => {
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

  it('discards a list fetch that was already in flight when the athlete skipped', async () => {
    setupStore()
    let releaseFetch: (value: unknown) => void = () => {}
    mockFetchAthleteInquiries
      .mockResolvedValueOnce([inquiry])
      .mockImplementation(() => new Promise((resolve) => { releaseFetch = resolve }))
    mockAskTrainer.mockResolvedValue({ response: 'Sure thing.' })
    mockAnswerAthleteInquiry.mockResolvedValue({
      inquiry: { ...inquiry, status: 'answered' as const, answer: 'Work trips.' },
      accepted: true,
      coachReply: 'Noted.',
    })
    render(<AIChat />)

    await screen.findByTestId('coach-question')

    // An ordinary chat message kicks off a refresh that is still in flight...
    fireEvent.change(screen.getByLabelText('Message to coach'), {
      target: { value: 'How is my week looking?' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Send message' }))
    await waitFor(() => expect(mockFetchAthleteInquiries).toHaveBeenCalledTimes(2))

    // ...while the athlete skips the pinned question. A skip writes no chat
    // message, so the effect is never re-run and that fetch is never cancelled —
    // the handled-id filter is the only thing standing between it and a re-pin.
    fireEvent.click(screen.getByRole('button', { name: 'Skip for now' }))
    await waitFor(() => expect(screen.queryByTestId('coach-question')).not.toBeInTheDocument())

    // The stale list resolves last and must not resurrect the skipped question.
    releaseFetch([inquiry])
    await Promise.resolve()
    await waitFor(() => expect(screen.queryByTestId('coach-question')).not.toBeInTheDocument())
  })
})

describe('AIChat: a reported session is offered for entry (ai-trainer-ops#166)', () => {
  const said = 'so today starting with a base spin? i did that. 30km on a road bike, 1h 200w np'

  // The clock is pinned to midday. The device ride below is dated "today" when
  // the test starts and compared with "today" when the reply comes; a run that
  // crossed midnight (CI runs in UTC) read two days and failed on 2026-10-26
  // (ai-trainer-ops#291). Only Date is faked, so userEvent and findBy still run.
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(new Date('2026-10-21T12:00:00'))
  })
  afterEach(() => vi.useRealTimers())

  async function send(text: string) {
    mockAskTrainer.mockResolvedValue({ response: 'That is a great start to the block.' })
    render(<AIChat />)
    await userEvent.type(screen.getByPlaceholderText('Ask your coach...'), text)
    await userEvent.click(screen.getByRole('button', { name: /Send message/i }))
    await screen.findByText('That is a great start to the block.')
  }

  it('offers to enter it under the reply, with what was said', async () => {
    setupStore()
    await send(said)
    expect(screen.getByText('Shall I enter this as a session?')).toBeInTheDocument()
    expect(screen.getByText('Ride · 60 min · 30 km · 200 W NP')).toBeInTheDocument()
  })

  it('does not offer it when a device already brought the ride in', async () => {
    setupStore({
      rideMetricsHistory: [
        { stravaActivityId: 7, activityDate: formatLocalDate(new Date()), sportType: 'Ride' },
      ],
    })
    await send(said)
    expect(screen.queryByText('Shall I enter this as a session?')).not.toBeInTheDocument()
  })

  it('does not offer anything for a question', async () => {
    setupStore()
    await send('should I ride 90 min today?')
    expect(screen.queryByText('Shall I enter this as a session?')).not.toBeInTheDocument()
  })
})

describe('AIChat: a race said in chat is offered for the calendar (ai-trainer-ops#175)', () => {
  it('shows the offer with the date the server read', async () => {
    setupStore()
    mockAskTrainer.mockResolvedValue({ response: 'Three weeks is enough for a short build.', raceOffer: { date: '2026-11-11' } })
    render(<AIChat />)
    await userEvent.type(screen.getByPlaceholderText('Ask your coach...'), 'i have a race in 3 weeks')
    await userEvent.click(screen.getByRole('button', { name: /Send message/i }))

    await screen.findByText('Three weeks is enough for a short build.')
    expect(screen.getByText(/Add a race on .*2026 to your calendar\?/)).toBeInTheDocument()
  })

  it('offers nothing when the server read no race', async () => {
    setupStore()
    mockAskTrainer.mockResolvedValue({ response: 'Sounds good.' })
    render(<AIChat />)
    await userEvent.type(screen.getByPlaceholderText('Ask your coach...'), 'nice ride today')
    await userEvent.click(screen.getByRole('button', { name: /Send message/i }))

    await screen.findByText('Sounds good.')
    expect(screen.queryByText(/Add a race on/)).not.toBeInTheDocument()
  })
})

describe('AIChat — requests per message (ai-trainer-ops#277)', () => {
  it('asks for three things besides the reply: the timeline once, the memory and the profile', async () => {
    setupStore()
    mockAskTrainer.mockResolvedValue({ response: 'Reply.' })
    render(<AIChat />)
    await waitFor(() => expect(mockFetchCoachTimeline).toHaveBeenCalledTimes(1))
    const requests = [mockFetchCoachTimeline, mockFetchCoachMemory, mockFetchCurrentUser]
    requests.forEach((request) => request.mockClear())

    await userEvent.type(screen.getByLabelText('Message to coach'), 'Hi{Enter}')
    await screen.findByText('Reply.')

    // Twelve before: the five lists twice, following the chat's length, then
    // seven with them once, now one request for all five.
    for (const request of requests) await waitFor(() => expect(request).toHaveBeenCalledTimes(1))
    await new Promise((resolve) => setTimeout(resolve, 50))
    for (const request of requests) expect(request).toHaveBeenCalledTimes(1)
  })
})
