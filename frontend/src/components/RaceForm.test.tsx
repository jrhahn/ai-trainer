import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import RaceForm from './RaceForm'
import { useAppStore } from '../store/useAppStore'
import type { RaceEvent } from '../store/useAppStore'
import { setProfile } from '../queries/profile'
import { createRaceEvent, updateRaceEventRemote } from '../services/user'

vi.mock('../services/user', () => ({
  createRaceEvent: vi.fn(),
  updateRaceEventRemote: vi.fn(),
  fetchCurrentUser: vi.fn().mockRejectedValue(new Error('offline')),
}))

const race: RaceEvent = { id: 'r1', date: '2027-06-12', name: 'Hill Six' }

beforeEach(() => {
  useAppStore.getState().resetAll()
  useAppStore.setState({ authToken: 'tok' })
  vi.clearAllMocks()
  vi.spyOn(console, 'error').mockImplementation(() => {})
  vi.mocked(createRaceEvent).mockResolvedValue(race)
  vi.mocked(updateRaceEventRemote).mockResolvedValue(race)
})

describe('RaceForm (ai-trainer-ops#429)', () => {
  it('says what is missing until name, date and a chosen fixed time are there', async () => {
    const onSaved = vi.fn()
    render(<RaceForm onSaved={onSaved} />)
    const add = screen.getByRole('button', { name: 'Add race' })

    expect(screen.getByText('Still missing: Name, Date')).toBeInTheDocument()
    expect(add).toBeDisabled()
    await userEvent.type(screen.getByLabelText('Name'), 'Hill Six')
    await userEvent.type(screen.getByLabelText('Date'), '2027-06-12')
    expect(screen.queryByText(/Still missing/)).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'a fixed time' }))
    expect(screen.getByText('Still missing: Duration')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'a distance' }))
    await userEvent.click(add)

    // Nothing else is needed, and what is empty is sent as unknown, not as 0.
    // A profile that cannot be read again does not undo the save.
    await waitFor(() => expect(onSaved).toHaveBeenCalledWith(race))
    expect(vi.mocked(createRaceEvent).mock.calls[0][1]).toEqual({
      date: '2027-06-12',
      startTime: null,
      name: 'Hill Six',
      distanceKm: null,
      elevationM: null,
      durationMinutes: null,
      fixedTime: false,
      discipline: null,
    })
  })

  it.each([90, 100, 360])('gives a duration of %i min back as it was', async (durationMinutes) => {
    render(<RaceForm event={{ ...race, durationMinutes, fixedTime: true }} onSaved={vi.fn()} />)

    await userEvent.click(screen.getByRole('button', { name: 'Save race' }))

    await waitFor(() =>
      expect(vi.mocked(updateRaceEventRemote).mock.calls[0][2]).toMatchObject({ durationMinutes, fixedTime: true })
    )
  })

  it("offers the disciplines of the athlete's sports, and the one the race has", () => {
    setProfile({ name: 'Lena', sports: ['cycling'] } as never)
    const { unmount } = render(<RaceForm onSaved={vi.fn()} />)
    expect(screen.getByRole('option', { name: 'MTB cross-country (XC)' })).toBeInTheDocument()
    expect(screen.queryByRole('option', { name: 'Trail run' })).not.toBeInTheDocument()
    unmount()

    render(<RaceForm event={{ ...race, discipline: 'run_trail' }} onSaved={vi.fn()} />)
    expect(screen.getByRole('option', { name: 'Trail run' })).toBeInTheDocument()
  })
})
