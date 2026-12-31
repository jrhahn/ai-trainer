import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import ReplyConfirmations from './ReplyConfirmations'
import { useAppStore } from '../store/useAppStore'
import type { ChatMessage } from '../store/useAppStore'
import { getProfile } from '../queries/profile'

const mocks = vi.hoisted(() => ({
  removeGoalRemote: vi.fn(),
  removeStateRemote: vi.fn(),
  removeConstraintRemote: vi.fn(),
  clearProfileRaceRemote: vi.fn(),
  deleteRaceEventRemote: vi.fn(),
  fetchRaceEvents: vi.fn(),
  fetchCurrentUser: vi.fn(),
  updateCurrentUser: vi.fn(),
  removeDayPreferenceRemote: vi.fn(),
}))
vi.mock('../services/user', () => mocks)
const mockRefreshPlan = vi.hoisted(() => vi.fn())
vi.mock('../hooks/usePlanRefreshOnReturn', () => ({ refreshPlanFromServer: mockRefreshPlan }))
const mockRemember = vi.hoisted(() => vi.fn())
vi.mock('../services/chatOffers', () => ({ rememberOfferAnswer: mockRemember }))

function reply(overrides: Partial<ChatMessage> = {}): ChatMessage {
  return { role: 'assistant', content: 'Noted.', timestamp: '2026-10-11T10:00:00Z', ...overrides }
}

beforeEach(() => {
  vi.clearAllMocks()
  useAppStore.getState().resetAll()
  useAppStore.setState({ authToken: 'test-token' })
  mocks.removeGoalRemote.mockResolvedValue(undefined)
  mocks.removeStateRemote.mockResolvedValue(undefined)
  mocks.removeConstraintRemote.mockResolvedValue(undefined)
  mocks.removeDayPreferenceRemote.mockResolvedValue(undefined)
  mocks.clearProfileRaceRemote.mockResolvedValue(undefined)
  mocks.deleteRaceEventRemote.mockResolvedValue(undefined)
  mocks.fetchRaceEvents.mockResolvedValue([])
  mocks.fetchCurrentUser.mockResolvedValue({ profile: { name: 'Rider' } })
  mocks.updateCurrentUser.mockResolvedValue({ profile: { name: 'Rider', weeklyHours: 4 } })
})

describe('ReplyConfirmations', () => {
  it('renders nothing for an ordinary reply', () => {
    const { container } = render(<ReplyConfirmations msg={reply()} />)
    expect(container).toBeEmptyDOMElement()
  })

  it('shows a captured goal and takes it back on Remove', async () => {
    render(
      <ReplyConfirmations msg={reply({ capturedGoals: [{ id: 'g1', label: '4,000 m of climbing in one ride' }] })} />,
    )
    expect(screen.getByText('4,000 m of climbing in one ride')).toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: /remove/i }))

    expect(mocks.removeGoalRemote).toHaveBeenCalledWith('test-token', 'g1')
    expect(await screen.findByText('Removed.')).toBeInTheDocument()
  })

  it('shows a captured illness and deletes it on Remove', async () => {
    render(
      <ReplyConfirmations
        msg={reply({ capturedStates: [{ id: 's1', label: 'Ill since 2026-10-12', removable: true }] })}
      />,
    )
    expect(screen.getByText('Ill since 2026-10-12')).toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: /remove/i }))

    expect(mocks.removeStateRemote).toHaveBeenCalledWith('test-token', 's1')
    expect(await screen.findByText('Removed.')).toBeInTheDocument()
    // The sessions the illness took are back in the stored plan (ai-trainer-ops#454).
    expect(mockRefreshPlan).toHaveBeenCalledWith('test-token')
  })

  it('keeps a captured state without calling the server, and says when Remove fails', async () => {
    mocks.removeStateRemote.mockRejectedValue(new Error('offline'))
    render(
      <ReplyConfirmations
        msg={reply({
          capturedStates: [
            { id: 's1', label: 'Ill since 2026-10-12', removable: true },
            { id: 's2', label: 'Less to give on 2026-10-13', removable: true },
          ],
        })}
      />,
    )

    await userEvent.click(screen.getAllByRole('button', { name: /keep/i })[0])
    await userEvent.click(screen.getByRole('button', { name: /remove/i }))

    expect(screen.getByText('Kept.')).toBeInTheDocument()
    expect(mocks.removeStateRemote).toHaveBeenCalledWith('test-token', 's2')
    expect(await screen.findByText('Could not remove it. Try again later.')).toBeInTheDocument()
    expect(mockRefreshPlan).not.toHaveBeenCalled()
  })

  it('shows a pinned day off and lifts it on Remove (ai-trainer-ops#110)', async () => {
    render(
      <ReplyConfirmations
        msg={reply({
          capturedConstraints: [{ id: 'c1', label: 'No training on Saturday 2026-10-24', removable: true }],
        })}
      />,
    )
    expect(screen.getByText('No training on Saturday 2026-10-24')).toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: /remove/i }))

    expect(mocks.removeConstraintRemote).toHaveBeenCalledWith('test-token', 'c1')
    expect(await screen.findByText('Removed.')).toBeInTheDocument()
  })

  it('keeps a pinned long ride without calling the server, and says when Remove fails', async () => {
    mocks.removeConstraintRemote.mockRejectedValue(new Error('offline'))
    render(
      <ReplyConfirmations
        msg={reply({
          capturedConstraints: [
            { id: 'c1', label: 'Long ride on Sunday 2026-10-25, at least 120 min', removable: true },
            { id: 'c2', label: 'No training on Saturday 2026-10-24', removable: true },
          ],
        })}
      />,
    )

    await userEvent.click(screen.getAllByRole('button', { name: /keep/i })[0])
    await userEvent.click(screen.getByRole('button', { name: /remove/i }))

    expect(screen.getByText('Kept.')).toBeInTheDocument()
    expect(mocks.removeConstraintRemote).toHaveBeenCalledWith('test-token', 'c2')
    expect(await screen.findByText('Could not remove it. Try again later.')).toBeInTheDocument()
  })

  it('offers no Remove for "well again", which ends an illness', () => {
    render(
      <ReplyConfirmations
        msg={reply({
          capturedStates: [{ id: 's1', label: 'Well again: easy days until 2026-10-15', removable: false }],
        })}
      />,
    )
    expect(screen.getByText('Well again: easy days until 2026-10-15')).toBeInTheDocument()
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
  })

  it('proposes a profile change from chat and applies it only on Update', async () => {
    render(
      <ReplyConfirmations
        msg={reply({ profileProposal: { weeklyHours: 4, trainingDays: ['tuesday', 'saturday'], sports: null } })}
      />,
    )
    expect(screen.getByText('4 h a week; train on Tuesday, Saturday')).toBeInTheDocument()
    expect(mocks.updateCurrentUser).not.toHaveBeenCalled()

    await userEvent.click(screen.getByRole('button', { name: /update profile/i }))

    expect(mocks.updateCurrentUser).toHaveBeenCalledWith('test-token', {
      weeklyHours: 4,
      trainingDays: ['tuesday', 'saturday'],
      sports: undefined,
    })
    expect(await screen.findByText(/Updated\./)).toBeInTheDocument()
    expect(getProfile()?.weeklyHours).toBe(4)
  })

  it('offers a stated level and max heart rate and sets them only on Update (ai-trainer-ops#202)', async () => {
    render(<ReplyConfirmations msg={reply({ profileProposal: { fitnessLevel: 'beginner', maxHeartRate: 191 } })} />)
    expect(screen.getByText('level: Beginner; max heart rate 191')).toBeInTheDocument()
    expect(mocks.updateCurrentUser).not.toHaveBeenCalled()

    await userEvent.click(screen.getByRole('button', { name: /update profile/i }))

    expect(mocks.updateCurrentUser).toHaveBeenCalledWith(
      'test-token',
      expect.objectContaining({ fitnessLevel: 'beginner', maxHeartRate: 191 }),
    )
    expect(await screen.findByText(/Updated\./)).toBeInTheDocument()
  })

  it('offers a year of birth from an age said in chat and sets it on Update (ai-trainer-ops#182)', async () => {
    render(<ReplyConfirmations msg={reply({ profileProposal: { birthYear: 1959 } })} />)
    expect(screen.getByText('year of birth 1959')).toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: /update profile/i }))

    expect(mocks.updateCurrentUser).toHaveBeenCalledWith('test-token', expect.objectContaining({ birthYear: 1959 }))
  })

  it('words the level offer in German', () => {
    useAppStore.setState({ uiLanguage: 'de' })
    render(<ReplyConfirmations msg={reply({ profileProposal: { fitnessLevel: 'advanced', maxHeartRate: 185 } })} />)
    expect(screen.getByText('Niveau: Erfahren; Maximalpuls 185')).toBeInTheDocument()
    useAppStore.setState({ uiLanguage: 'en' })
  })

  it('shows a kept day preference, and takes it back on Remove (ai-trainer-ops#204)', async () => {
    mocks.fetchCurrentUser.mockResolvedValue({ profile: { name: 'Rider', dayPreferences: [] } })
    render(<ReplyConfirmations msg={reply({ capturedDayPreferences: [{ prefer: 'monday', over: 'tuesday' }] })} />)
    expect(screen.getByText('Monday rather than Tuesday')).toBeInTheDocument()
    expect(screen.getByText('Preferred day, for every plan:')).toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: /remove/i }))

    expect(mocks.removeDayPreferenceRemote).toHaveBeenCalledWith('test-token', 'monday', 'tuesday')
    expect(await screen.findByText('Removed.')).toBeInTheDocument()
    await waitFor(() => expect(getProfile()?.dayPreferences).toEqual([]))
  })

  it('keeps a day preference on Keep, and says when removing fails', async () => {
    const { unmount } = render(
      <ReplyConfirmations msg={reply({ capturedDayPreferences: [{ prefer: 'monday', over: 'tuesday' }] })} />,
    )
    await userEvent.click(screen.getByRole('button', { name: /keep/i }))
    expect(screen.getByText('Kept.')).toBeInTheDocument()
    unmount()

    mocks.removeDayPreferenceRemote.mockRejectedValueOnce(new Error('offline'))
    render(<ReplyConfirmations msg={reply({ capturedDayPreferences: [{ prefer: 'monday', over: 'tuesday' }] })} />)
    await userEvent.click(screen.getByRole('button', { name: /remove/i }))
    expect(await screen.findByText('Could not remove it. Try again later.')).toBeInTheDocument()
  })

  it('says that a swap for a generally preferred day holds from now on', () => {
    render(
      <ReplyConfirmations
        msg={reply({
          profileProposal: { trainingDays: ['monday', 'thursday', 'saturday', 'sunday'], standingDaySwap: true },
        })}
      />,
    )
    expect(screen.getByText('train on Monday, Thursday, Saturday, Sunday from now on')).toBeInTheDocument()
  })

  it('words the day preference and the lasting swap in German', () => {
    useAppStore.setState({ uiLanguage: 'de' })
    render(
      <ReplyConfirmations
        msg={reply({
          capturedDayPreferences: [{ prefer: 'saturday', over: 'sunday' }],
          profileProposal: { trainingDays: ['monday', 'thursday'], standingDaySwap: true },
        })}
      />,
    )
    expect(screen.getByText('Samstag statt Sonntag')).toBeInTheDocument()
    expect(screen.getByText('ab jetzt Training am Montag, Donnerstag')).toBeInTheDocument()
    useAppStore.setState({ uiLanguage: 'en' })
  })

  it('offers a stated FTP and sets it only on Update (ai-trainer-ops#129)', async () => {
    render(<ReplyConfirmations msg={reply({ profileProposal: { ftp: 285 } })} />)
    expect(screen.getByText('FTP 285 W')).toBeInTheDocument()
    expect(mocks.updateCurrentUser).not.toHaveBeenCalled()

    await userEvent.click(screen.getByRole('button', { name: /update profile/i }))

    expect(mocks.updateCurrentUser).toHaveBeenCalledWith('test-token', expect.objectContaining({ currentFTP: 285 }))
    expect(await screen.findByText(/Updated\./)).toBeInTheDocument()
  })

  it('leaves the profile alone, and says when the update fails', async () => {
    mocks.updateCurrentUser.mockRejectedValueOnce(new Error('offline'))
    const { unmount } = render(<ReplyConfirmations msg={reply({ profileProposal: { sports: ['cycling', 'running'] } })} />)
    expect(screen.getByText('sports: Cycling, Running')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: /leave it/i }))
    expect(mocks.updateCurrentUser).not.toHaveBeenCalled()
    expect(screen.getByText('Left as it was.')).toBeInTheDocument()
    unmount()

    render(<ReplyConfirmations msg={reply({ profileProposal: { sports: ['cycling', 'running'] } })} />)
    await userEvent.click(screen.getByRole('button', { name: /update profile/i }))
    expect(await screen.findByText('Could not update it. Try again later.')).toBeInTheDocument()
  })

  it('keeps a goal without calling the server', async () => {
    render(<ReplyConfirmations msg={reply({ capturedGoals: [{ id: 'g1', label: '200 km in one ride' }] })} />)

    await userEvent.click(screen.getByRole('button', { name: /keep/i }))

    expect(mocks.removeGoalRemote).not.toHaveBeenCalled()
    expect(screen.getByText('Kept.')).toBeInTheDocument()
  })

  it('only proposes clearing the race, and clears it when the athlete confirms', async () => {
    render(
      <ReplyConfirmations msg={reply({ raceProposal: { raceDate: '2027-05-13', raceDescription: '80km 4000hm' } })} />,
    )
    expect(screen.getByText(/Remove the race from your profile \(80km 4000hm, 2027-05-13\)\?/)).toBeInTheDocument()
    expect(mocks.clearProfileRaceRemote).not.toHaveBeenCalled()

    await userEvent.click(screen.getByRole('button', { name: /remove race/i }))

    expect(mocks.clearProfileRaceRemote).toHaveBeenCalledWith('test-token')
    expect(await screen.findByText(/plans without a race/)).toBeInTheDocument()
    await waitFor(() => expect(getProfile()).toEqual({ name: 'Rider' }))
  })

  it('removes only the race that is off when there are several (ai-trainer-ops#432)', async () => {
    const race = (id: string, date: string) => ({ id, date, startTime: null, distanceKm: 100, elevationM: null })
    useAppStore.setState({ raceEvents: [race('r1', '2027-06-12'), race('r2', '2027-07-01')] })
    render(
      <ReplyConfirmations
        msg={reply({ raceProposal: { raceDate: '2027-06-12', raceDescription: 'Hill Six', eventId: 'r1' } })}
      />,
    )

    expect(screen.getByText(/Remove this race \(Hill Six, 2027-06-12\)\?/)).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: /remove race/i }))

    expect(mocks.deleteRaceEventRemote).toHaveBeenCalledWith('test-token', 'r1')
    expect(mocks.clearProfileRaceRemote).not.toHaveBeenCalled()
    expect(await screen.findByText(/rebuilt without it/)).toBeInTheDocument()
    expect(useAppStore.getState().raceEvents.map((e) => e.id)).toEqual(['r2'])
  })

  it('says that upcoming calendar races go too', () => {
    render(
      <ReplyConfirmations
        msg={reply({ raceProposal: { raceDate: '2027-05-13', raceDescription: 'Calendar race', calendarRaces: 2 } })}
      />,
    )
    expect(screen.getByText(/and 2 upcoming races in your calendar/)).toBeInTheDocument()
  })

  it('says so when the server refuses', async () => {
    mocks.removeGoalRemote.mockRejectedValue(new Error('404'))
    render(<ReplyConfirmations msg={reply({ capturedGoals: [{ id: 'g1', label: '200 km in one ride' }] })} />)

    await userEvent.click(screen.getByRole('button', { name: /remove/i }))

    expect(await screen.findByText(/Could not remove it/)).toBeInTheDocument()
  })
})

describe('ReplyConfirmations in German (ai-trainer-ops#121)', () => {
  it('says it kept a goal, a state, a pinned day and the race, in German', async () => {
    useAppStore.setState({ uiLanguage: 'de' })
    try {
      render(
        <ReplyConfirmations
          msg={reply({
            capturedGoals: [{ id: 'g1', label: 'Sub-3 marathon' }],
            capturedStates: [{ id: 's1', label: 'Cold', removable: true }],
            capturedConstraints: [{ id: 'c1', label: 'No training on Saturday', removable: true }],
            raceProposal: { raceDate: '2027-05-13', raceDescription: '80km 4000hm' },
          })}
        />,
      )
      for (const keep of screen.getAllByRole('button', { name: 'Behalten' })) await userEvent.click(keep)
      expect(screen.getAllByText('Behalten.')).toHaveLength(4)
      expect(screen.queryByText('Kept.')).not.toBeInTheDocument()
    } finally {
      useAppStore.setState({ uiLanguage: 'auto' })
    }
  })

  it('words the heart-rate caution in the interface language (ai-trainer-ops#184)', () => {
    useAppStore.setState({ uiLanguage: 'de' })
    try {
      render(
        <ReplyConfirmations
          msg={reply({
            capturedStates: [
              {
                id: 'heart-rate-caution',
                label: 'Heart-rate targets are off: your plan steers by effort and power',
                removable: true,
              },
            ],
          })}
        />,
      )
      expect(
        screen.getByText('Herzfrequenz-Ziele sind aus: Dein Plan richtet sich nach Anstrengung und Leistung'),
      ).toBeInTheDocument()
      expect(screen.getByRole('button', { name: /Entfernen/ })).toBeInTheDocument()
    } finally {
      useAppStore.setState({ uiLanguage: 'auto' })
    }
  })

  it('words a pinned day, a profile change and the race in the interface language', async () => {
    useAppStore.setState({ uiLanguage: 'de' })
    try {
      render(
        <ReplyConfirmations
          msg={reply({
            capturedConstraints: [{ id: 'c1', label: 'No training on Saturday 2026-10-24', removable: true }],
            profileProposal: { weeklyHours: 4, trainingDays: ['tuesday', 'saturday'], sports: ['cycling'] },
            raceProposal: { raceDate: '2027-05-13', raceDescription: '80km 4000hm', calendarRaces: 2 },
          })}
        />,
      )

      expect(screen.getByText('Für jeden Plan festgelegt:')).toBeInTheDocument()
      expect(screen.getByText('4 h pro Woche; Training am Dienstag, Samstag; Sportarten: Radfahren')).toBeInTheDocument()
      expect(screen.getByText(/Das Rennen aus deinem Profil entfernen und die 2 kommenden Rennen in deinem Kalender/)).toBeInTheDocument()
      expect(screen.getByRole('button', { name: 'Profil aktualisieren' })).toBeInTheDocument()
      expect(screen.getByRole('button', { name: 'Rennen entfernen' })).toBeInTheDocument()

      await userEvent.click(screen.getAllByRole('button', { name: /Entfernen/ })[0])
      expect(await screen.findByText('Entfernt.')).toBeInTheDocument()
      // Nothing English is left in the block (the server-built label aside).
      const text = document.body.textContent ?? ''
      for (const english of ['Keep', 'Remove', 'Pinned', 'Update your profile', 'train on', 'upcoming']) {
        expect(text).not.toContain(english)
      }
    } finally {
      useAppStore.setState({ uiLanguage: 'auto' })
    }
  })

  it('words the state chips, the pinned day, the goal and the race date in German', () => {
    useAppStore.setState({ uiLanguage: 'de' })
    try {
      render(
        <ReplyConfirmations
          msg={reply({
            capturedGoals: [{ id: 'g1', label: '160 km in one ride' }],
            capturedStates: [
              { id: 's1', label: 'Ill since 2026-12-18', removable: true },
              { id: 's2', label: 'Pain since 2026-12-17: no big-gear or low-cadence work', removable: true },
              { id: 's3', label: 'Well again: easy days until 2026-12-23', removable: false },
            ],
            capturedConstraints: [{ id: 'c1', label: 'No training on Saturday 2026-10-24', removable: true }],
            raceProposal: { raceDate: '2027-05-13', raceDescription: '80km 4000hm' },
          })}
        />,
      )
      expect(screen.getByText('Krank seit 18.12.2026')).toBeInTheDocument()
      expect(
        screen.getByText('Schmerzen seit 17.12.2026: keine dicken Gänge, keine niedrige Trittfrequenz'),
      ).toBeInTheDocument()
      expect(screen.getByText('Wieder gesund: lockere Tage bis 23.12.2026')).toBeInTheDocument()
      expect(screen.getByText('Kein Training am Samstag, 24.10.')).toBeInTheDocument()
      expect(screen.getByText('160 km in einer Fahrt')).toBeInTheDocument()
      expect(screen.getByText(/\(80km 4000hm, 13\.05\.2027\)/)).toBeInTheDocument()
      const text = document.body.textContent ?? ''
      for (const english of ['Ill', 'Pain', 'Well again', 'No training', 'in one ride', '2026-', '2027-']) {
        expect(text).not.toContain(english)
      }
    } finally {
      useAppStore.setState({ uiLanguage: 'auto' })
    }
  })

  it('keeps the ISO race date and the English chips in English', () => {
    render(
      <ReplyConfirmations
        msg={reply({
          capturedStates: [{ id: 's1', label: 'Ill since 2026-12-18', removable: true }],
          raceProposal: { raceDate: '2027-05-13', raceDescription: '80km 4000hm' },
        })}
      />,
    )
    expect(screen.getByText('Ill since 2026-12-18')).toBeInTheDocument()
    expect(screen.getByText(/\(80km 4000hm, 2027-05-13\)/)).toBeInTheDocument()
  })
})

// ai-trainer-ops#338 T1: the answer is kept with the reply, so a reload does
// not offer the change again.
describe('ReplyConfirmations remembers the answer', () => {
  it('updating the profile records an acceptance', async () => {
    render(<ReplyConfirmations msg={reply({ id: 'm1', profileProposal: { weeklyHours: 4 } })} />)

    await userEvent.click(screen.getByRole('button', { name: 'Update profile' }))

    await waitFor(() => expect(mockRemember).toHaveBeenCalledWith('test-token', 'm1', 'profileProposal', 'accepted'))
  })

  it('leaving the profile records a dismissal', async () => {
    render(<ReplyConfirmations msg={reply({ id: 'm1', profileProposal: { weeklyHours: 4 } })} />)

    await userEvent.click(screen.getByRole('button', { name: 'Leave it' }))

    expect(mockRemember).toHaveBeenCalledWith('test-token', 'm1', 'profileProposal', 'dismissed')
  })

  it('a profile update that fails records nothing', async () => {
    mocks.updateCurrentUser.mockRejectedValueOnce(new Error('offline'))
    render(<ReplyConfirmations msg={reply({ id: 'm1', profileProposal: { weeklyHours: 4 } })} />)

    await userEvent.click(screen.getByRole('button', { name: 'Update profile' }))

    expect(await screen.findByText('Could not update it. Try again later.')).toBeInTheDocument()
    expect(mockRemember).not.toHaveBeenCalled()
  })

  it('removing the race records an acceptance, keeping it a dismissal', async () => {
    const proposal = { raceDate: '2027-05-13', raceDescription: '80km 4000hm' }
    const { unmount } = render(<ReplyConfirmations msg={reply({ id: 'm2', raceProposal: proposal })} />)
    await userEvent.click(screen.getByRole('button', { name: 'Remove race' }))
    await waitFor(() => expect(mockRemember).toHaveBeenCalledWith('test-token', 'm2', 'raceProposal', 'accepted'))
    unmount()

    render(<ReplyConfirmations msg={reply({ id: 'm3', raceProposal: proposal })} />)
    await userEvent.click(screen.getByRole('button', { name: 'Keep it' }))
    expect(mockRemember).toHaveBeenCalledWith('test-token', 'm3', 'raceProposal', 'dismissed')
  })
})
