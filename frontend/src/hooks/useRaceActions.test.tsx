import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, render, renderHook, screen } from '@testing-library/react'
import { REBUILD_SETTLE_MS, usePlanAutoRebuild } from './usePlanAutoRebuild'
import { useRaceActions } from './useRaceActions'
import RaceOffer from '../components/RaceOffer'
import { useAppStore } from '../store/useAppStore'
import type { UserProfile } from '../store/useAppStore'
import { setProfile } from '../queries/profile'

const { mockChanged, mockRebuild, mockCreate, mockUpdate, mockFetchUser } = vi.hoisted(() => ({
  mockChanged: vi.fn(),
  mockRebuild: vi.fn(),
  mockCreate: vi.fn(),
  mockUpdate: vi.fn(),
  mockFetchUser: vi.fn(),
}))
vi.mock('../services/ai', () => ({
  fetchPlanInputsChanged: mockChanged,
  rebuildPlanIfChanged: mockRebuild,
  refreshLoginSummary: vi.fn(),
}))
vi.mock('../services/user', () => ({
  createRaceEvent: mockCreate,
  updateRaceEventRemote: mockUpdate,
  fetchCurrentUser: mockFetchUser,
}))
vi.mock('../services/chatOffers', () => ({ rememberOfferAnswer: vi.fn() }))

const PROFILE = { name: 'Mara', trainingGoal: 'general_fitness', sports: ['cycling'] } as UserProfile
const RACE = { date: '2027-06-12', startTime: null, distanceKm: 90, elevationM: null }
const REBUILD_TAKES_MS = 20_000

/** Let the timers and the promises behind them run. */
async function settle(ms = 0) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms)
  })
}

beforeEach(() => {
  vi.useFakeTimers()
  useAppStore.getState().resetAll()
  vi.clearAllMocks()
})

afterEach(() => {
  vi.useRealTimers()
})

describe('a race and the plan that follows it (ai-trainer-ops#429, #430)', () => {
  // Two things change here, the race and, once read again, the profile's copy of it.
  it.each([
    ['race', 'at once', 0],
    ['race', 'after the rebuild was asked for', REBUILD_SETTLE_MS + 5_000],
    ['race', 'after the rebuild', REBUILD_SETTLE_MS + REBUILD_TAKES_MS + 5_000],
    ['unrecorded', 'at once', 0],
    ['unrecorded', 'after the rebuild was asked for', REBUILD_SETTLE_MS + 5_000],
  ])('is rebuilt once for the reason "%s" when the profile follows %s', async (reason, _when, profileAfter) => {
    // As the server answers: news until a rebuild has read it.
    let news = false
    mockChanged.mockImplementation(async () => ({ changed: news, reasons: news ? [reason] : [], rebuildsLeft: 6 }))
    mockRebuild.mockImplementation(async () => {
      await new Promise((resolve) => setTimeout(resolve, REBUILD_TAKES_MS))
      news = false
      return { rebuilt: true, reasons: [reason], plan: [{ date: '2027-01-02', workoutType: 'rest', title: 'Rest' }] }
    })
    mockCreate.mockImplementation(async () => {
      news = true
      return { id: 'r1', ...RACE }
    })
    mockFetchUser.mockImplementation(async () => {
      await new Promise((resolve) => setTimeout(resolve, profileAfter))
      return { profile: { ...PROFILE, trainingGoal: 'race', raceDate: RACE.date } }
    })
    setProfile(PROFILE)
    useAppStore.setState({ authToken: 'tok', isOnboarded: true })
    const { result } = renderHook(() => {
      usePlanAutoRebuild()
      return useRaceActions()
    })
    await settle()
    expect(mockRebuild).not.toHaveBeenCalled()

    await act(async () => {
      await result.current.save(null, RACE)
    })
    await settle(2 * (REBUILD_SETTLE_MS + REBUILD_TAKES_MS) + profileAfter)

    expect(mockRebuild).toHaveBeenCalledTimes(1)
    expect(useAppStore.getState().planRebuilding).toBe(false)
  })
})

describe('a race accepted from the chat (ai-trainer-ops#432)', () => {
  function Chat({ moved }: { moved: boolean }) {
    usePlanAutoRebuild()
    return (
      <RaceOffer
        date={RACE.date}
        facts={{ name: 'Hill Six' }}
        replaces={moved ? { date: '2027-05-01', kind: 'calendar', eventId: 'r1' } : null}
      />
    )
  }

  it.each([
    ['race', false],
    ['race', true],
    ['unrecorded', false],
    ['unrecorded', true],
  ])('rebuilds the plan once for the reason "%s" (moved: %s)', async (reason, moved) => {
    let news = false
    mockChanged.mockImplementation(async () => ({ changed: news, reasons: news ? [reason] : [], rebuildsLeft: 6 }))
    mockRebuild.mockImplementation(async () => {
      news = false
      return { rebuilt: true, reasons: [reason], plan: [{ date: '2027-01-02', workoutType: 'rest', title: 'Rest' }] }
    })
    const store = async () => {
      news = true
      return { id: 'r1', ...RACE }
    }
    mockCreate.mockImplementation(store)
    mockUpdate.mockImplementation(store)
    mockFetchUser.mockResolvedValue({ profile: { ...PROFILE, trainingGoal: 'race', raceDate: RACE.date } })
    setProfile(PROFILE)
    useAppStore.setState({
      authToken: 'tok',
      isOnboarded: true,
      raceEvents: moved ? [{ id: 'r1', ...RACE, date: '2027-05-01' }] : [],
    })
    render(<Chat moved={moved} />)
    await settle()
    expect(mockRebuild).not.toHaveBeenCalled()

    if (moved) {
      fireEvent.click(screen.getByRole('button', { name: 'Move' }))
    } else {
      fireEvent.click(screen.getByRole('button', { name: 'Add' }))
      fireEvent.click(screen.getByRole('button', { name: 'Add race' }))
    }
    await settle(4 * REBUILD_SETTLE_MS)

    expect(moved ? mockUpdate : mockCreate).toHaveBeenCalledTimes(1)
    expect(mockRebuild).toHaveBeenCalledTimes(1)
  })
})
