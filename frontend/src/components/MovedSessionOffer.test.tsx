import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import MovedSessionOffer from './MovedSessionOffer'
import { useAppStore } from '../store/useAppStore'
import type { RideMetricPoint, TrainingDay } from '../store/useAppStore'
import { getPlan, setPlan } from '../queries/plan'

const mockAnswer = vi.hoisted(() => vi.fn())
const mockFetchRides = vi.hoisted(() => vi.fn())
const mockFetchPlan = vi.hoisted(() => vi.fn())

vi.mock('../services/user', () => ({
  answerMovedSession: mockAnswer,
  fetchRideMetricsHistory: mockFetchRides,
  fetchTrainingPlan: mockFetchPlan,
}))

// Tuesday and Wednesday, 15 and 16 December 2026: the reported case.
const TUESDAY = '2026-12-15'
const WEDNESDAY = '2026-12-16'

function makeRide(overrides: Partial<RideMetricPoint> = {}): RideMetricPoint {
  return {
    stravaActivityId: 8001,
    externalActivityId: '8001',
    activityDate: TUESDAY,
    activityName: 'Evening ride',
    sportType: 'Ride',
    planMatchStatus: 'unmatched',
    movedSessionOffer: {
      fromDate: WEDNESDAY,
      fromSlot: 0,
      title: 'Endurance ride',
      workoutType: 'endurance',
      level: 'As planned',
      score: 100,
      swappedTitle: null,
    },
    ...overrides,
  }
}

const MOVED_PLAN: TrainingDay[] = [
  { date: TUESDAY, workoutType: 'endurance', title: 'Endurance ride', description: '', durationMinutes: 120 },
  { date: WEDNESDAY, workoutType: 'rest', title: 'Rest day', description: '', durationMinutes: 0 },
]

beforeEach(() => {
  vi.clearAllMocks()
  useAppStore.getState().resetAll()
  useAppStore.setState({ authToken: 'test-token', uiLanguage: 'en' })
  setPlan([])
  mockAnswer.mockResolvedValue({ stravaActivityId: 8001, ride: makeRide({ movedSessionOffer: null }) })
  mockFetchRides.mockResolvedValue([makeRide({ movedSessionOffer: null, planMatchStatus: 'manual_matched' })])
  mockFetchPlan.mockResolvedValue(MOVED_PLAN)
})

describe('MovedSessionOffer', () => {
  it('renders nothing for a ride without an offer', () => {
    const { container } = render(<MovedSessionOffer ride={makeRide({ movedSessionOffer: null })} />)
    expect(container).toBeEmptyDOMElement()
  })

  it('renders nothing when signed out', () => {
    useAppStore.setState({ authToken: null })
    const { container } = render(<MovedSessionOffer ride={makeRide()} />)
    expect(container).toBeEmptyDOMElement()
  })

  it('asks about the session by its weekday and says the day turns into rest', () => {
    render(<MovedSessionOffer ride={makeRide()} />)
    expect(screen.getByText('Looks like your session from Wednesday – count it as done?')).toBeInTheDocument()
    expect(screen.getByText(/Endurance ride\. Wednesday becomes a rest day instead\./)).toBeInTheDocument()
    // Nothing was sent: only the tap moves anything.
    expect(mockAnswer).not.toHaveBeenCalled()
  })

  it('names the session that moves to the free day in exchange', () => {
    const ride = makeRide()
    render(
      <MovedSessionOffer
        ride={{ ...ride, movedSessionOffer: { ...ride.movedSessionOffer!, swappedTitle: 'Short tempo' } }}
      />
    )
    expect(screen.getByText(/“Short tempo” moves to Wednesday instead\./)).toBeInTheDocument()
  })

  it('falls back to the kind of session when it has no title', () => {
    const ride = makeRide()
    render(<MovedSessionOffer ride={{ ...ride, movedSessionOffer: { ...ride.movedSessionOffer!, title: null } }} />)
    expect(screen.getByText(/endurance\. Wednesday becomes/i)).toBeInTheDocument()
  })

  it('says only what happens to the day when the session has neither title nor kind', () => {
    const ride = makeRide()
    render(
      <MovedSessionOffer
        ride={{ ...ride, movedSessionOffer: { ...ride.movedSessionOffer!, title: null, workoutType: null } }}
      />
    )
    expect(screen.getByText('Wednesday becomes a rest day instead.')).toBeInTheDocument()
  })

  it('sends one answer however often it is tapped while saving', async () => {
    let finish: (value: unknown) => void = () => {}
    mockAnswer.mockReturnValue(new Promise((resolve) => (finish = resolve)))
    render(<MovedSessionOffer ride={makeRide()} />)
    const yes = screen.getByRole('button', { name: 'Yes, count it' })
    await userEvent.click(yes)
    expect(screen.getByText('Saving…')).toBeInTheDocument()
    expect(yes).toBeDisabled()
    finish({ stravaActivityId: 8001, ride: makeRide({ movedSessionOffer: null }) })
    await screen.findByTestId('moved-session-done')
    expect(mockAnswer).toHaveBeenCalledTimes(1)
  })

  it('accepting moves the session, then reads the rides and the plan again', async () => {
    render(<MovedSessionOffer ride={makeRide()} />)
    await userEvent.click(screen.getByRole('button', { name: 'Yes, count it' }))

    expect(mockAnswer).toHaveBeenCalledWith(
      'test-token',
      expect.objectContaining({ stravaActivityId: 8001, externalActivityId: '8001' }),
      expect.objectContaining({ fromDate: WEDNESDAY, fromSlot: 0 }),
      true
    )
    expect(await screen.findByTestId('moved-session-done')).toHaveTextContent(
      'Counted. Your plan now has this session on Tuesday.'
    )
    await waitFor(() => expect(getPlan()).toEqual(MOVED_PLAN))
    expect(useAppStore.getState().rideMetricsHistory[0].planMatchStatus).toBe('manual_matched')
  })

  it('dismissing sends no and takes the offer off the ride', async () => {
    useAppStore.setState({ rideMetricsHistory: [makeRide()] })
    render(<MovedSessionOffer ride={makeRide()} />)
    await userEvent.click(screen.getByRole('button', { name: 'No, it was something else' }))

    expect(mockAnswer).toHaveBeenCalledWith('test-token', expect.anything(), expect.anything(), false)
    await waitFor(() => expect(useAppStore.getState().rideMetricsHistory[0].movedSessionOffer).toBeNull())
    expect(mockFetchPlan).not.toHaveBeenCalled()
  })

  it('says so when the plan changed in between', async () => {
    mockAnswer.mockRejectedValue(Object.assign(new Error('conflict'), { status: 409 }))
    render(<MovedSessionOffer ride={makeRide()} />)
    await userEvent.click(screen.getByRole('button', { name: 'Yes, count it' }))
    expect(await screen.findByText('Your plan has changed since, so nothing was moved.')).toBeInTheDocument()
  })

  it('says so when saving failed', async () => {
    mockAnswer.mockRejectedValue(new Error('boom'))
    render(<MovedSessionOffer ride={makeRide()} />)
    await userEvent.click(screen.getByRole('button', { name: 'Yes, count it' }))
    expect(await screen.findByText('Could not save that. Try again in a moment.')).toBeInTheDocument()
  })
})
