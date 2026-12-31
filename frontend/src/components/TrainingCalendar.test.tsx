import { afterEach, describe, expect, it, vi } from 'vitest'
import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import TrainingCalendar from './TrainingCalendar'
import { useAppStore } from '../store/useAppStore'
import type { TrainingDay } from '../store/useAppStore'
import { setPlan } from '../queries/plan'
import { getProfile } from '../queries/profile'

const {
  mockCreateRaceEvent,
  mockDeleteRaceEventRemote,
  mockUpdateRaceEventRemote,
  mockFetchCurrentUser,
} = vi.hoisted(() => ({
  mockCreateRaceEvent: vi.fn(),
  mockDeleteRaceEventRemote: vi.fn(),
  mockUpdateRaceEventRemote: vi.fn(),
  mockFetchCurrentUser: vi.fn(),
}))

const mockNavigate = vi.fn()
vi.mock('react-router-dom', async (importOriginal) => {
  const actual = await importOriginal<typeof import('react-router-dom')>()
  return { ...actual, useNavigate: () => mockNavigate }
})

vi.mock('../services/user', () => ({
  createRaceEvent: mockCreateRaceEvent,
  deleteRaceEventRemote: mockDeleteRaceEventRemote,
  updateRaceEventRemote: mockUpdateRaceEventRemote,
  fetchCurrentUser: mockFetchCurrentUser,
}))

function makeDay(date: string, workoutType: TrainingDay['workoutType'] = 'endurance'): TrainingDay {
  return {
    date,
    workoutType,
    title: `${workoutType} workout`,
    description: 'Training session',
    durationMinutes: 60,
  }
}

function formatIsoDate(date: Date): string {
  const year = date.getFullYear()
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
}

/** A calendar day from today, at noon: `Date.now()` ± 24 h is not a day on
 *  the 23- or 25-hour day a clock change makes. */
function dayFromToday(days: number): string {
  const now = new Date()
  return formatIsoDate(new Date(now.getFullYear(), now.getMonth(), now.getDate() + days, 12))
}

function asPhone(phone: boolean) {
  vi.stubGlobal(
    'matchMedia',
    vi.fn(() => ({ matches: phone, addEventListener: vi.fn(), removeEventListener: vi.fn() })),
  )
}

function monthDate(monthOffset: number, day: number): string {
  const now = new Date()
  return formatIsoDate(new Date(now.getFullYear(), now.getMonth() + monthOffset, day, 12))
}

beforeEach(() => {
  useAppStore.getState().resetAll()
  setPlan([])
  useAppStore.setState({
    authToken: 'tok-123',
    raceEvents: [],
  })
  mockNavigate.mockClear()
  mockCreateRaceEvent.mockReset()
  mockDeleteRaceEventRemote.mockReset()
  mockUpdateRaceEventRemote.mockReset()
  mockFetchCurrentUser.mockReset().mockResolvedValue({ profile: { name: 'Lena' } })
})

describe('TrainingCalendar', () => {
  it('renders the day-of-week headers', () => {
    render(
      <MemoryRouter>
        <TrainingCalendar />
      </MemoryRouter>
    )
    ;['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'].forEach((d) => {
      expect(screen.getByText(d)).toBeInTheDocument()
    })
  })

  it('renders workout titles from the training plan', () => {
    const workoutDate = monthDate(0, 13)
    setPlan([makeDay(workoutDate, 'intervals')])

    render(
      <MemoryRouter>
        <TrainingCalendar />
      </MemoryRouter>
    )

    expect(screen.getByText('intervals workout')).toBeInTheDocument()
  })

  it('navigates to the workout page when a day cell is clicked', async () => {
    const workoutDate = monthDate(0, 13)
    setPlan([makeDay(workoutDate)])

    render(
      <MemoryRouter>
        <TrainingCalendar />
      </MemoryRouter>
    )

    await userEvent.click(screen.getByText('endurance workout'))
    expect(mockNavigate).toHaveBeenCalledWith(`/workout/${workoutDate}`)
  })

  it('renders empty cells for days not in the plan', () => {
    setPlan([makeDay(monthDate(0, 13))])

    render(
      <MemoryRouter>
        <TrainingCalendar />
      </MemoryRouter>
    )

    // The calendar shows a 6-week month grid; not all cells have workout content.
    const workoutCells = screen.queryAllByText(/workout/)
    expect(workoutCells.length).toBeGreaterThan(0)
  })

  describe('races (ai-trainer-ops#429)', () => {
    const race = { id: 'race-1', date: '', startTime: null, name: 'Hill Six', distanceKm: 120, elevationM: 1800 }
    const calendar = () =>
      render(
        <MemoryRouter>
          <TrainingCalendar showLoggedActivities editableEvents />
        </MemoryRouter>
      )
    const openDay = (date: string) =>
      userEvent.click(screen.getByRole('button', { name: `Calendar day ${date}` }))
    const withRace = (date: string) => useAppStore.setState({ raceEvents: [{ ...race, date }] })
    const nextMonth = () => userEvent.click(screen.getByRole('button', { name: /next month/i }))
    afterEach(() => vi.restoreAllMocks())

    it('adds a race over a fixed time, without a distance, on a free day months ahead', async () => {
      const date = monthDate(1, 10)
      const saved = { ...race, date, distanceKm: null, elevationM: 2400, durationMinutes: 360, fixedTime: true }
      mockCreateRaceEvent.mockResolvedValue(saved)
      mockFetchCurrentUser.mockResolvedValue({ profile: { name: 'Lena', raceDate: date } })
      calendar()
      await nextMonth()
      await openDay(date)

      const dialog = within(screen.getByRole('dialog', { name: 'Add race' }))
      expect(dialog.getByLabelText('Date')).toHaveValue(date)
      await userEvent.type(dialog.getByLabelText('Name'), 'Hill Six')
      await userEvent.click(dialog.getByRole('button', { name: 'a fixed time' }))
      await userEvent.type(dialog.getByLabelText(/^Duration/), '6')
      await userEvent.type(dialog.getByLabelText(/^Climb/), '2400')
      await userEvent.selectOptions(dialog.getByLabelText(/^Discipline/), 'MTB')
      await userEvent.click(dialog.getByRole('button', { name: 'Add race' }))

      await waitFor(() =>
        expect(mockCreateRaceEvent).toHaveBeenCalledWith('tok-123', {
          date,
          startTime: null,
          name: 'Hill Six',
          distanceKm: null,
          elevationM: 2400,
          durationMinutes: 360,
          fixedTime: true,
          discipline: 'mtb',
        })
      )
      expect(useAppStore.getState().raceEvents).toEqual([saved])
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
      expect(screen.getByRole('button', { name: `Calendar day ${date}` })).toHaveTextContent('Hill Six')
      // The countdown's race is the server's, read again.
      await waitFor(() => expect(getProfile()?.raceDate).toBe(date))
    })

    it('opens a race for a change, and shows the month it moved to', async () => {
      const date = monthDate(1, 15)
      const moved = monthDate(2, 20)
      withRace(date)
      mockUpdateRaceEventRemote.mockResolvedValue({ ...race, date: moved })
      calendar()
      await nextMonth()
      await openDay(date)

      await userEvent.clear(screen.getByLabelText('Date'))
      await userEvent.type(screen.getByLabelText('Date'), moved)
      await userEvent.click(screen.getByRole('button', { name: 'Save race' }))

      await waitFor(() =>
        expect(mockUpdateRaceEventRemote).toHaveBeenCalledWith('tok-123', 'race-1', {
          date: moved,
          startTime: null,
          name: 'Hill Six',
          distanceKm: 120,
          elevationM: 1800,
          durationMinutes: null,
          fixedTime: false,
          discipline: null,
        })
      )
      expect(await screen.findByRole('button', { name: `Calendar day ${moved}` })).toHaveTextContent('Hill Six')
    })

    it('deletes a race after asking', async () => {
      const date = monthDate(1, 15)
      withRace(date)
      mockDeleteRaceEventRemote.mockResolvedValue(undefined)
      const confirm = vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValueOnce(true)
      calendar()
      await nextMonth()
      await openDay(date)

      await userEvent.click(screen.getByRole('button', { name: 'Delete race' }))
      expect(mockDeleteRaceEventRemote).not.toHaveBeenCalled()
      await userEvent.click(screen.getByRole('button', { name: 'Delete race' }))

      await waitFor(() => expect(useAppStore.getState().raceEvents).toEqual([]))
      expect(mockDeleteRaceEventRemote).toHaveBeenCalledWith('tok-123', 'race-1')
      expect(confirm).toHaveBeenCalledTimes(2)
      expect(mockFetchCurrentUser).toHaveBeenCalled()
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    })

    it('says so when a save or a deletion fails, and keeps the race', async () => {
      const date = monthDate(1, 15)
      withRace(date)
      vi.spyOn(window, 'confirm').mockReturnValue(true)
      mockUpdateRaceEventRemote.mockRejectedValue(new Error('Save exploded'))
      mockDeleteRaceEventRemote.mockRejectedValue(new Error('Delete exploded'))
      calendar()
      await nextMonth()
      await openDay(date)

      await userEvent.click(screen.getByRole('button', { name: 'Save race' }))
      expect(await screen.findByText('Save exploded')).toBeInTheDocument()
      await userEvent.click(screen.getByRole('button', { name: 'Delete race' }))
      expect(await screen.findByText('Delete exploded')).toBeInTheDocument()
      expect(useAppStore.getState().raceEvents).toHaveLength(1)
    })

    it.each([false, true])('keeps opening a planned day, and takes no new race in the past (phone: %s)', async (phone) => {
      asPhone(phone)
      try {
        const planned = monthDate(1, 12)
        setPlan([makeDay(planned)])
        calendar()
        // Last month on both layouts: every free day there is over.
        await userEvent.click(screen.getByRole('button', { name: /previous month/i }))
        const past = screen.queryByRole('button', { name: `Calendar day ${monthDate(-1, 10)}` })
        if (phone) expect(past).not.toBeInTheDocument()
        else await userEvent.click(past!)
        expect(screen.queryByRole('dialog')).not.toBeInTheDocument()

        await nextMonth()
        await nextMonth()
        await openDay(planned)
        expect(mockNavigate).toHaveBeenCalledWith(`/workout/${planned}`)
        expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
      } finally {
        vi.unstubAllGlobals()
      }
    })

    it('has a way to add a race on a day that holds a session', async () => {
      calendar()
      await userEvent.click(screen.getByRole('button', { name: 'Add race' }))

      expect(screen.getByLabelText('Date')).toHaveValue('')
      await userEvent.click(screen.getByRole('button', { name: 'Close dialog' }))
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    })

    it('shows a race with what is known of it, never "0 km"', () => {
      asPhone(true)
      try {
        useAppStore.setState({
          raceEvents: [
            { ...race, date: dayFromToday(0), distanceKm: null, elevationM: 2400, durationMinutes: 360, fixedTime: true, discipline: 'mtb' },
          ],
        })
        calendar()

        const day = screen.getByRole('button', { name: `Calendar day ${dayFromToday(0)}` })
        expect(day).toHaveTextContent('Hill Six · MTB · 6 h · 2400 m climbing')
      } finally {
        vi.unstubAllGlobals()
      }
    })
  })

  it('overlays logged activities when showLoggedActivities is set', () => {
    const rideDate = monthDate(0, 12)
    useAppStore.setState({
      rideMetricsHistory: [
        {
          stravaActivityId: 1,
          sportType: 'Ride',
          activityDate: rideDate,
          durationSeconds: 3600,
          planMatchStatus: 'unmatched',
        } as never,
      ],
    })

    render(
      <MemoryRouter>
        <TrainingCalendar showLoggedActivities />
      </MemoryRouter>
    )

    expect(screen.getByText('1 h')).toBeInTheDocument()
    expect(screen.getByTitle(/Logged: ride · 1 h \(unplanned\)/)).toBeInTheDocument()
  })

  it('keeps the accent for the ride that waits for an answer, and grey for the rest (#574)', () => {
    const rides = [
      { stravaActivityId: 1, sportType: 'Ride', activityDate: monthDate(0, 12), durationSeconds: 3600, planMatchStatus: 'ambiguous' },
      { stravaActivityId: 2, sportType: 'Ride', activityDate: monthDate(0, 13), durationSeconds: 3600, planMatchStatus: 'auto_matched' },
      { stravaActivityId: 3, sportType: 'Ride', activityDate: monthDate(0, 14), durationSeconds: 3600, planMatchStatus: 'unmatched' },
    ]
    useAppStore.setState({ rideMetricsHistory: rides as never })

    render(
      <MemoryRouter>
        <TrainingCalendar showLoggedActivities />
      </MemoryRouter>
    )

    const dot = (title: RegExp) => screen.getByTitle(title).querySelector('span')
    expect(dot(/\(ambiguous match\)/)).toHaveClass('bg-amber-500')
    expect(dot(/\(matched to plan\)/)).toHaveClass('bg-gray-400')
    expect(dot(/\(unplanned\)/)).toHaveClass('bg-gray-300')
  })

  it('does not overlay logged activities without the prop', () => {
    const rideDate = monthDate(0, 12)
    useAppStore.setState({
      rideMetricsHistory: [
        {
          stravaActivityId: 1,
          sportType: 'Ride',
          activityDate: rideDate,
          durationSeconds: 3600,
        } as never,
      ],
    })

    render(
      <MemoryRouter>
        <TrainingCalendar />
      </MemoryRouter>
    )

    expect(screen.queryByText('1 h')).not.toBeInTheDocument()
  })

  it('marks a logged ride as matched when it is tied to a planned day', () => {
    const date = monthDate(0, 12)
    setPlan([makeDay(date, 'intervals')])
    useAppStore.setState({
      rideMetricsHistory: [
        {
          stravaActivityId: 1,
          sportType: 'Ride',
          activityDate: date,
          durationSeconds: 5400,
          planMatchStatus: 'auto_matched',
        } as never,
      ],
    })

    render(
      <MemoryRouter>
        <TrainingCalendar showLoggedActivities />
      </MemoryRouter>
    )

    expect(screen.getByTitle(/matched to plan/)).toBeInTheDocument()
  })

  it('falls back to the sport label for a logged ride without a duration', () => {
    const rideDate = monthDate(0, 12)
    useAppStore.setState({
      rideMetricsHistory: [
        {
          stravaActivityId: 1,
          sportType: 'Virtual_Ride',
          activityDate: rideDate,
        } as never,
      ],
    })

    render(
      <MemoryRouter>
        <TrainingCalendar showLoggedActivities />
      </MemoryRouter>
    )

    // No duration -> shows the sport label, and the title omits the duration part.
    expect(screen.getByText('virtual ride')).toBeInTheDocument()
    expect(screen.getByTitle('Logged: virtual ride (unplanned)')).toBeInTheDocument()
  })

  it('formats a sub-hour logged ride in minutes', () => {
    const rideDate = monthDate(0, 12)
    useAppStore.setState({
      rideMetricsHistory: [
        {
          stravaActivityId: 1,
          sportType: 'Ride',
          activityDate: rideDate,
          durationSeconds: 1800,
        } as never,
      ],
    })

    render(
      <MemoryRouter>
        <TrainingCalendar showLoggedActivities />
      </MemoryRouter>
    )

    expect(screen.getByText('30 min')).toBeInTheDocument()
  })

  it('labels ambiguous, manually matched, and unmatched-with-plan rides', () => {
    const ambiguousDate = monthDate(0, 10)
    const manualDate = monthDate(0, 11)
    const unmatchedDate = monthDate(0, 12)
    setPlan([makeDay(unmatchedDate, 'endurance')])
    useAppStore.setState({
      rideMetricsHistory: [
        {
          stravaActivityId: 1,
          externalActivityId: 'ext-1',
          sportType: 'Ride',
          activityDate: ambiguousDate,
          durationSeconds: 3600,
          planMatchStatus: 'ambiguous',
        } as never,
        {
          stravaActivityId: 2,
          sportType: 'Ride',
          activityDate: manualDate,
          durationSeconds: 3600,
          planMatchStatus: 'manual_matched',
        } as never,
        {
          stravaActivityId: 3,
          sportType: 'Ride',
          activityDate: unmatchedDate,
          durationSeconds: 3600,
          planMatchStatus: undefined,
        } as never,
      ],
    })

    render(
      <MemoryRouter>
        <TrainingCalendar showLoggedActivities />
      </MemoryRouter>
    )

    expect(screen.getByTitle(/ambiguous match/)).toBeInTheDocument()
    expect(screen.getByTitle(/matched to plan/)).toBeInTheDocument()
    // A ride with no match status but a plan on that day reads as "unmatched".
    expect(screen.getByTitle(/\(unmatched\)/)).toBeInTheDocument()
  })

  it('collapses more than two logged rides on a day into an overflow count', () => {
    const rideDate = monthDate(0, 12)
    useAppStore.setState({
      rideMetricsHistory: [1, 2, 3, 4].map(
        (id) =>
          ({
            stravaActivityId: id,
            sportType: 'Ride',
            activityDate: rideDate,
            durationSeconds: 3600,
          }) as never
      ),
    })

    render(
      <MemoryRouter>
        <TrainingCalendar showLoggedActivities />
      </MemoryRouter>
    )

    expect(screen.getByText('+2 more')).toBeInTheDocument()
  })

  it('flags a planned past day with nothing logged as missed', () => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2026-07-15T12:00:00'))
    try {
      setPlan([makeDay('2026-07-10', 'endurance')])
      useAppStore.setState({
        rideMetricsHistory: [],
      })

      render(
        <MemoryRouter>
          <TrainingCalendar showLoggedActivities />
        </MemoryRouter>
      )

      expect(screen.getByText('missed')).toBeInTheDocument()
    } finally {
      vi.useRealTimers()
    }
  })

  it('navigates to the workout day when a logged-only day is clicked', async () => {
    const rideDate = monthDate(0, 12)
    useAppStore.setState({
      rideMetricsHistory: [
        {
          stravaActivityId: 1,
          sportType: 'Ride',
          activityDate: rideDate,
          durationSeconds: 3600,
        } as never,
      ],
    })

    render(
      <MemoryRouter>
        <TrainingCalendar showLoggedActivities />
      </MemoryRouter>
    )

    await userEvent.click(screen.getByRole('button', { name: `Calendar day ${rideDate}` }))
    expect(mockNavigate).toHaveBeenCalledWith(`/workout/${rideDate}`)
  })

  it('navigates to the previous month', async () => {
    render(
      <MemoryRouter>
        <TrainingCalendar editableEvents />
      </MemoryRouter>
    )
    const user = userEvent.setup()
    // Should not throw and keeps the calendar grid rendered
    await user.click(screen.getByRole('button', { name: /Previous month/i }))
    expect(screen.getByText('Mon')).toBeInTheDocument()
  })

  describe('planned-day weather (#495)', () => {
    function tomorrowIso(): string {
      return dayFromToday(1)
    }

    it('shows the forecast temperature on an upcoming planned day', () => {
      const date = tomorrowIso()
      setPlan([makeDay(date, 'intervals')])
      useAppStore.setState({
        weatherForecast: {
          [date]: {
            date,
            condition: 'clear',
            temperatureMaxC: 38.4,
            temperatureMinC: 23.0,
            loadFlag: 'very_hot',
          },
        },
      })

      render(
        <MemoryRouter>
          <TrainingCalendar />
        </MemoryRouter>
      )

      expect(screen.getByText('38\u00b0C')).toBeInTheDocument()
    })

    it('shows no forecast on a day that has no planned session', () => {
      const date = tomorrowIso()
      setPlan([])
      useAppStore.setState({
        weatherForecast: {
          [date]: { date, condition: 'clear', temperatureMaxC: 38.4 },
        },
      })

      render(
        <MemoryRouter>
          <TrainingCalendar />
        </MemoryRouter>
      )

      expect(screen.queryByText('38\u00b0C')).not.toBeInTheDocument()
    })

    it('shows the completion check instead of the forecast on a done day', () => {
      const date = tomorrowIso()
      setPlan([{ ...makeDay(date), completed: true }])
      useAppStore.setState({
        weatherForecast: {
          [date]: { date, condition: 'clear', temperatureMaxC: 38.4 },
        },
      })

      render(
        <MemoryRouter>
          <TrainingCalendar />
        </MemoryRouter>
      )

      expect(screen.queryByText('38\u00b0C')).not.toBeInTheDocument()
    })

    it('shows no forecast on a planned day already in the past', () => {
      const date = dayFromToday(-2)
      setPlan([makeDay(date)])
      useAppStore.setState({
        weatherForecast: {
          [date]: { date, condition: 'clear', temperatureMaxC: 38.4 },
        },
      })

      render(
        <MemoryRouter>
          <TrainingCalendar />
        </MemoryRouter>
      )

      expect(screen.queryByText('38\u00b0C')).not.toBeInTheDocument()
    })
  })
  // ---------------------------------------------------------------------
  // Two-a-days (#496)
  // ---------------------------------------------------------------------

  describe('multiple sessions per day', () => {
    function twoADay(date: string): TrainingDay[] {
      return [
        {
          ...makeDay(date, 'recovery'),
          slot: 0,
          timeOfDay: 'am',
          title: 'Morning yoga',
          durationMinutes: 30,
        },
        {
          ...makeDay(date, 'intervals'),
          slot: 1,
          timeOfDay: 'pm',
          title: 'Evening intervals',
          durationMinutes: 90,
        },
      ]
    }

    it('stacks both sessions in the day cell instead of showing only the first', () => {
      const date = monthDate(0, 14)
      setPlan(twoADay(date))

      render(
        <MemoryRouter>
          <TrainingCalendar />
        </MemoryRouter>
      )

      expect(screen.getByText('Morning yoga')).toBeInTheDocument()
      expect(screen.getByText('Evening intervals')).toBeInTheDocument()
      expect(screen.getByText('AM')).toBeInTheDocument()
      expect(screen.getByText('PM')).toBeInTheDocument()
    })

    it('draws a training day white, whichever session is the hardest', () => {
      const date = monthDate(0, 14)
      setPlan(twoADay(date))

      render(
        <MemoryRouter>
          <TrainingCalendar />
        </MemoryRouter>
      )

      // One look for every training day since the owner's review of 2026-10-24
      // ("kein Kunterbunt"): the icons and titles say the type.
      const cell = screen.getByLabelText(`Calendar day ${date}`)
      expect(cell.className).toContain('bg-white')
      expect(cell.className).not.toMatch(/bg-(red|blue|orange|purple|green|teal)-50/)
    })

    it('marks the day complete only once every session is done', () => {
      const date = monthDate(0, 14)
      const [am, pm] = twoADay(date)
      setPlan([{ ...am, completed: true }, pm])

      const { rerender } = render(
        <MemoryRouter>
          <TrainingCalendar />
        </MemoryRouter>
      )
      const cell = screen.getByLabelText(`Calendar day ${date}`)
      expect(cell.querySelectorAll('.lucide-check').length).toBe(1)

      setPlan([{ ...am, completed: true }, { ...pm, completed: true }])
      rerender(
        <MemoryRouter>
          <TrainingCalendar />
        </MemoryRouter>
      )
      // Both the per-session tick and the whole-day tick are now shown.
      expect(
        screen.getByLabelText(`Calendar day ${date}`).querySelectorAll('.lucide-check')
          .length
      ).toBe(3)
    })

    it('adds no session label to an ordinary single-workout day', () => {
      const date = monthDate(0, 14)
      setPlan([makeDay(date, 'endurance')])

      render(
        <MemoryRouter>
          <TrainingCalendar />
        </MemoryRouter>
      )

      expect(screen.queryByText('AM')).not.toBeInTheDocument()
      expect(screen.queryByText('1/1')).not.toBeInTheDocument()
    })
  })

  describe('sport (#710)', () => {
    it('does not draw a bicycle on a planned run', () => {
      const date = monthDate(0, 15)
      setPlan([{ ...makeDay(date, 'endurance'), sport: 'running' }])

      render(
        <MemoryRouter>
          <TrainingCalendar />
        </MemoryRouter>
      )

      const cell = screen.getByLabelText(`Calendar day ${date}`)
      // By the icon in the cell, not by a glyph in its text: since
      // ai-trainer-ops#51.7 there is no glyph, and `textContent` would be
      // equally empty of "🚴" on a cell that drew nothing at all. The rule
      // itself is covered in `utils/sessionIcon.test.ts`; this is the wiring.
      expect(cell.querySelector('.lucide-footprints')).not.toBeNull()
      expect(cell.querySelector('.lucide-bike')).toBeNull()
      // Named as well as drawn: an icon is ambiguous at this size.
      expect(screen.getByText('Running')).toBeInTheDocument()
    })

    it('leaves a cycling day exactly as it was', () => {
      const date = monthDate(0, 16)
      setPlan([makeDay(date, 'endurance')])

      render(
        <MemoryRouter>
          <TrainingCalendar />
        </MemoryRouter>
      )

      const cell = screen.getByLabelText(`Calendar day ${date}`)
      expect(cell.querySelector('.lucide-bike')).not.toBeNull()
      expect(screen.queryByText('Cycling')).not.toBeInTheDocument()
    })

    it('draws no bicycle for a sport it has no icon for', () => {
      // A sport outside the three the planner can write still reaches storage —
      // the persist gate keeps an athlete's own edit rather than relabelling it
      // as cycling — and drawing a bike for it is the bug this all fixes.
      const date = monthDate(0, 18)
      setPlan([{ ...makeDay(date, 'endurance'), sport: 'swim' }])

      render(
        <MemoryRouter>
          <TrainingCalendar />
        </MemoryRouter>
      )

      const cell = screen.getByLabelText(`Calendar day ${date}`)
      expect(cell.querySelector('.lucide-bike')).toBeNull()
      // Positively too: "no bicycle" is also true of a cell that drew nothing.
      expect(cell.querySelector('.lucide-timer')).not.toBeNull()
      expect(screen.getByText('Swim')).toBeInTheDocument()
    })

    it('keeps a workout type that means the same in every sport', () => {
      // "intervals" is a purpose, not a sport: a run with intervals is still
      // drawn as intervals, with the same icon the week strip uses.
      const date = monthDate(0, 17)
      setPlan([{ ...makeDay(date, 'intervals'), sport: 'running' }])

      render(
        <MemoryRouter>
          <TrainingCalendar />
        </MemoryRouter>
      )

      const cell = screen.getByLabelText(`Calendar day ${date}`)
      expect(cell.querySelector('.lucide-zap')).not.toBeNull()
      expect(cell.querySelector('.lucide-footprints'), 'the sport overrode a purpose').toBeNull()
    })
  })
})

describe('TrainingCalendar in German (ai-trainer-ops#104)', () => {
  it('names the month and the weekdays in the interface language, not the browser default', () => {
    useAppStore.setState({ uiLanguage: 'de' })
    try {
      render(
        <MemoryRouter>
          <TrainingCalendar />
        </MemoryRouter>
      )

      // jsdom's browser speaks en-US, so the month only reads German from the interface language.
      const month = new Date().toLocaleDateString('de-DE', { month: 'long', year: 'numeric' })
      expect(screen.getByText(month)).toBeInTheDocument()
      expect(screen.getByText('Mo')).toBeInTheDocument()
      expect(screen.getByRole('button', { name: 'Heute' })).toBeInTheDocument()
    } finally {
      useAppStore.setState({ uiLanguage: 'auto' })
    }
  })
})

describe('TrainingCalendar on a phone (ai-trainer-ops#338 A7)', () => {
  it('lists the days with their whole titles instead of a seven-column grid', async () => {
    asPhone(true)
    try {
      const date = monthDate(0, 15)
      setPlan([{ ...makeDay(date), title: 'Lockere Grundlagenausfahrt mit Trittfrequenz' }])
      useAppStore.setState({ uiLanguage: 'en', raceEvents: [] })
      render(
        <MemoryRouter>
          <TrainingCalendar />
        </MemoryRouter>,
      )

      const list = screen.getByRole('list')
      expect(list).toHaveTextContent('Lockere Grundlagenausfahrt mit Trittfrequenz')
      // Only the days with something on them: one row here, named as the grid
      // cell is, so a day is found the same way at every width.
      expect(screen.getAllByRole('listitem')).toHaveLength(1)
      const row = screen.getByRole('button', { name: `Calendar day ${date}` })
      expect(list).toContainElement(row)

      await userEvent.click(row)
      expect(mockNavigate).toHaveBeenCalledWith(`/workout/${date}`)
    } finally {
      vi.unstubAllGlobals()
    }
  })

  it('keeps the month grid on a wider screen', () => {
    asPhone(false)
    try {
      setPlan([makeDay(monthDate(0, 15))])
      render(
        <MemoryRouter>
          <TrainingCalendar />
        </MemoryRouter>,
      )

      expect(screen.queryByRole('list')).not.toBeInTheDocument()
      expect(screen.getAllByRole('button', { name: /^Calendar day/ }).length).toBeGreaterThanOrEqual(28)
    } finally {
      vi.unstubAllGlobals()
    }
  })

  it('lists every free day ahead where races are edited, and a tap adds a race', async () => {
    asPhone(true)
    try {
      setPlan([])
      useAppStore.setState({ raceEvents: [] })
      render(
        <MemoryRouter>
          <TrainingCalendar editableEvents />
        </MemoryRouter>,
      )

      await userEvent.click(screen.getByRole('button', { name: /next month/i }))
      const days = screen.getAllByRole('listitem')
      expect(days.length).toBeGreaterThanOrEqual(28)
      expect(within(days[0]).getByLabelText('Add race')).toBeInTheDocument()

      const date = monthDate(1, 20)
      await userEvent.click(screen.getByRole('button', { name: `Calendar day ${date}` }))
      expect(screen.getByLabelText(/Date/)).toHaveValue(date)
    } finally {
      vi.unstubAllGlobals()
    }
  })

  it('shows what was ridden with its status, and a planned day that was missed', () => {
    asPhone(true)
    try {
      const ridden = monthDate(0, 2)
      const missed = monthDate(0, 3)
      setPlan([makeDay(ridden), makeDay(missed)])
      useAppStore.setState({
        rideMetricsHistory: [
          { stravaActivityId: 1, sportType: 'Ride', activityDate: ridden, durationSeconds: 3600, planMatchStatus: 'auto_matched' } as never,
        ],
      })
      vi.useFakeTimers({ toFake: ['Date'] })
      vi.setSystemTime(new Date(`${monthDate(0, 10)}T12:00:00`))
      render(
        <MemoryRouter>
          <TrainingCalendar showLoggedActivities />
        </MemoryRouter>,
      )

      expect(screen.getByRole('button', { name: `Calendar day ${ridden}` })).toHaveTextContent(/Logged: ride · 1 h/)
      expect(screen.getByRole('button', { name: `Calendar day ${missed}` })).toHaveTextContent('missed')
    } finally {
      vi.useRealTimers()
      vi.unstubAllGlobals()
      useAppStore.setState({ rideMetricsHistory: [] })
    }
  })

  it('follows the screen when it turns', () => {
    let listener: (() => void) | null = null
    const query = { matches: false, addEventListener: vi.fn((_: string, l: () => void) => (listener = l)), removeEventListener: vi.fn() }
    vi.stubGlobal('matchMedia', vi.fn(() => query))
    try {
      setPlan([makeDay(monthDate(0, 15))])
      render(
        <MemoryRouter>
          <TrainingCalendar />
        </MemoryRouter>,
      )
      expect(screen.queryByRole('list')).not.toBeInTheDocument()

      query.matches = true
      act(() => listener?.())
      expect(screen.getByRole('list')).toBeInTheDocument()
    } finally {
      vi.unstubAllGlobals()
    }
  })
})
