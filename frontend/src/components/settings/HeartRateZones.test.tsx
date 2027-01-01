import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import HeartRateZones from './HeartRateZones'
import WorkoutDetails from '../WorkoutDetails'
import { setProfile } from '../../queries/profile'
import { useAppStore, type TrainingDay, type UserProfile } from '../../store/useAppStore'

const mocks = vi.hoisted(() => ({ remove: vi.fn(), fetchUser: vi.fn() }))
vi.mock('../../services/user', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../services/user')>()),
  removeStateRemote: mocks.remove,
  fetchCurrentUser: mocks.fetchUser,
}))

type Zones = NonNullable<UserProfile['heartRateZones']>

const PROFILE: UserProfile = {
  name: 'Ada',
  email: 'ada@example.com',
  bikeType: 'road',
  trainingGoal: 'general_fitness',
  followsTrainingPlan: true,
  fitnessLevel: null,
}

const fromEdges = (...edges: number[]) => edges.slice(1).map((high, i) => ({ low: edges[i], high }))

const MEASURED: Zones = {
  source: 'rides',
  reason: null,
  rides: 8,
  ridesNeeded: 6,
  ownStated: false,
  zones: fromEdges(0, 141, 152, 160, 168, 184),
}
const ROUGH: Zones = { ...MEASURED, source: 'max_hr', reason: 'few_rides', rides: 2, zones: fromEdges(0, 110, 129, 147, 166, 184) }

const show = (zones?: Zones) => {
  setProfile({ ...PROFILE, heartRateZones: zones })
  return render(<HeartRateZones />)
}

beforeEach(() => {
  useAppStore.getState().resetAll()
  useAppStore.setState({ uiLanguage: 'en', authToken: 'tok' })
  mocks.remove.mockReset().mockResolvedValue(undefined)
  mocks.fetchUser.mockReset()
})

describe('HeartRateZones (ai-trainer-ops#449)', () => {
  it('shows nothing without zones', () => {
    expect(show().container).toBeEmptyDOMElement()
  })

  it('lists the zones from the athlete’s rides and says the upper ones are worked out', () => {
    show(MEASURED)
    expect(screen.getByText('below 141 bpm')).toBeInTheDocument()
    expect(screen.getByText('141–152 bpm')).toBeInTheDocument()
    expect(screen.getAllByRole('listitem')).toHaveLength(5)
    expect(screen.getByText(/From 8 of your own rides.*worked out towards your maximum/)).toBeInTheDocument()
    expect(screen.queryByText(/Rough/)).not.toBeInTheDocument()
  })

  it('asks for the maximum when only the lower zones are known', () => {
    show({ ...MEASURED, zones: MEASURED.zones.slice(0, 2) })
    expect(screen.getByText(/With your maximum heart rate/)).toBeInTheDocument()
  })

  it.each([
    ['few_rides', /needs 6 steady road rides.*It has 2\./],
    ['scatter', /do not agree/],
    ['above_max', /above the maximum you entered/],
    ['implausible', /does not fit your FTP/],
  ] as const)('calls fixed shares rough and says why: %s', (reason, why) => {
    show({ ...ROUGH, reason })
    expect(screen.getByText(/^Rough: fixed shares/)).toHaveTextContent(why)
  })

  it('says that the athlete’s own figures come first', () => {
    show({ ...MEASURED, ownStated: true })
    expect(screen.getByText(/They come first/)).toBeInTheDocument()
  })

  const AGAIN = { name: 'Let the app set heart-rate targets again' }

  it('offers no undo without figures of the athlete’s own', () => {
    show(MEASURED)
    expect(screen.queryByRole('button', AGAIN)).not.toBeInTheDocument()
  })

  it('undoes them, and shows the profile the server has then', async () => {
    mocks.fetchUser.mockResolvedValue({ profile: { ...PROFILE, heartRateZones: MEASURED } })
    show({ ...MEASURED, ownStated: true })
    await userEvent.click(screen.getByRole('button', AGAIN))
    expect(mocks.remove).toHaveBeenCalledWith('tok', 'own-heart-rate')
    expect(await screen.findByText('141–152 bpm')).toBeInTheDocument()
    expect(screen.queryByText(/They come first/)).not.toBeInTheDocument()
    expect(screen.queryByRole('button', AGAIN)).not.toBeInTheDocument()
  })

  it('says so when the undo fails, and can be tried again', async () => {
    useAppStore.setState({ uiLanguage: 'de' })
    mocks.remove.mockRejectedValue(new Error('offline'))
    show({ ...MEASURED, ownStated: true })
    const again = screen.getByRole('button', { name: 'App soll wieder Herzfrequenz-Ziele setzen' })
    await userEvent.click(again)
    expect(await screen.findByRole('alert')).toHaveTextContent('Das hat nicht geklappt.')
    expect(screen.getByText(/gehen vor.*wieder Herzfrequenz-Ziele/)).toBeInTheDocument()
    expect(again).toBeEnabled()
  })

  it('reads in German', () => {
    useAppStore.setState({ uiLanguage: 'de' })
    show(ROUGH)
    expect(screen.getByText('unter 110 Schläge/min')).toBeInTheDocument()
    expect(screen.getByText(/^Grob: feste Anteile.*Bisher sind es 2\.$/)).toBeInTheDocument()
  })
})

describe('a session’s heart rate', () => {
  const day = (over: Partial<TrainingDay> = {}) =>
    ({
      date: '2027-01-03',
      workoutType: 'endurance',
      title: 'Endurance',
      description: 'Ride.',
      durationMinutes: 90,
      targetHeartRate: { low: 110, high: 129 },
      ...over,
    }) as TrainingDay
  const details = (zones: Zones | undefined, over?: Partial<TrainingDay>) => {
    setProfile({ ...PROFILE, heartRateZones: zones })
    render(
      <MemoryRouter>
        <WorkoutDetails day={day(over)} />
      </MemoryRouter>,
    )
  }

  it('is called rough when it comes from fixed shares', () => {
    details(ROUGH)
    expect(screen.getByText(/110–129 bpm \(rough\)/)).toBeInTheDocument()
  })

  it.each([
    ['zones from rides', MEASURED, {}],
    ['figures of the athlete’s own', { ...ROUGH, ownStated: true }, {}],
    ['a run', ROUGH, { sport: 'running' as const }],
    ['no zones', undefined, {}],
  ])('is given plainly with %s', (_case, zones, over) => {
    details(zones, over)
    expect(screen.getByText(/110–129 bpm(?! \(rough)/)).toBeInTheDocument()
  })
})
