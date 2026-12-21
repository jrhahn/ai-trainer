import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, renderHook, waitFor } from '@testing-library/react'
import { useAppStore } from '../store/useAppStore'
import type { TrainingDay, WorkoutFeedback } from '../types/domain'
import { getPlan, getWorkoutLogs, logWorkout, planWrites, setPlan, setPlanAndLogs, usePlan } from '../queries/plan'
import {
  RETURN_REFRESH_AFTER_MS,
  refreshPlanFromServer,
  returnWantsRefresh,
  useLocalToday,
  usePlanRefreshOnReturn,
} from './usePlanRefreshOnReturn'

const { mockFetchPlan, mockFetchLogs } = vi.hoisted(() => ({
  mockFetchPlan: vi.fn(),
  mockFetchLogs: vi.fn(),
}))
vi.mock('../services/user', () => ({
  fetchTrainingPlanWithTranslations: mockFetchPlan,
  fetchWorkoutLogs: mockFetchLogs,
}))

const day = (date: string, title: string): TrainingDay => ({
  date,
  workoutType: 'endurance',
  title,
  description: '',
  durationMinutes: 60,
})
const feedback: WorkoutFeedback = {
  actualDurationMinutes: 60,
  perceivedEffort: 3,
  notes: '',
  completedAt: '2026-12-21T10:00:00Z',
}

const HELD = [day('2026-12-21', 'Easy ride')]
const ADAPTED = [day('2026-12-21', 'Recovery spin'), day('2026-12-22', 'Tempo')]

let visibility: DocumentVisibilityState = 'visible'

function goAway() {
  visibility = 'hidden'
  act(() => {
    document.dispatchEvent(new Event('visibilitychange'))
  })
}

function comeBack(afterMs: number) {
  vi.setSystemTime(Date.now() + afterMs)
  visibility = 'visible'
  act(() => {
    document.dispatchEvent(new Event('visibilitychange'))
  })
}

function deferred<T>() {
  let resolve!: (value: T) => void
  const promise = new Promise<T>((r) => {
    resolve = r
  })
  return { promise, resolve }
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(new Date(2026, 11, 21, 10, 0, 0))
  visibility = 'visible'
  vi.spyOn(document, 'visibilityState', 'get').mockImplementation(() => visibility)
  useAppStore.getState().resetAll()
  useAppStore.setState({ authToken: 'tok', isLoadingUserData: false })
  setPlanAndLogs(HELD, {})
  mockFetchPlan.mockReset().mockResolvedValue({ plan: ADAPTED, translations: { Tempo: 'Tempo (de)' } })
  mockFetchLogs.mockReset().mockResolvedValue({ '2026-12-21': feedback })
})

afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
})

describe('usePlanRefreshOnReturn', () => {
  it('shows the plan the server changed while the app was away', async () => {
    renderHook(() => usePlanRefreshOnReturn())
    const { result } = renderHook(() => usePlan())
    expect(result.current.map((d) => d.title)).toEqual(['Easy ride'])

    goAway()
    comeBack(RETURN_REFRESH_AFTER_MS)

    await waitFor(() => expect(result.current.map((d) => d.title)).toEqual(['Recovery spin', 'Tempo']))
    expect(mockFetchPlan).toHaveBeenCalledWith('tok')
    expect(result.current[0].completed).toBe(true)
    expect(useAppStore.getState().planTranslations).toMatchObject({ Tempo: 'Tempo (de)' })
  })

  it('does not load for a glance at another tab', () => {
    renderHook(() => usePlanRefreshOnReturn())
    goAway()
    comeBack(RETURN_REFRESH_AFTER_MS - 1000)
    expect(mockFetchPlan).not.toHaveBeenCalled()
  })

  it('loads on a new day, however short the absence', async () => {
    vi.setSystemTime(new Date(2026, 11, 21, 23, 59, 50))
    renderHook(() => usePlanRefreshOnReturn())
    goAway()
    comeBack(20_000)
    await waitFor(() => expect(getPlan().map((d) => d.title)).toEqual(['Recovery spin', 'Tempo']))
  })

  it('loads once for the return, not again for the next glance', async () => {
    renderHook(() => usePlanRefreshOnReturn())
    goAway()
    comeBack(RETURN_REFRESH_AFTER_MS)
    await waitFor(() => expect(getPlan()).toHaveLength(2))
    goAway()
    comeBack(1000)
    expect(mockFetchPlan).toHaveBeenCalledTimes(1)
  })

  it('counts the time away from a start out of sight', async () => {
    visibility = 'hidden'
    renderHook(() => usePlanRefreshOnReturn())
    comeBack(RETURN_REFRESH_AFTER_MS)
    await waitFor(() => expect(mockFetchPlan).toHaveBeenCalledTimes(1))
  })

  it('counts no time away for a return it did not see leave', () => {
    renderHook(() => usePlanRefreshOnReturn())
    comeBack(RETURN_REFRESH_AFTER_MS)
    expect(mockFetchPlan).not.toHaveBeenCalled()
  })

  it('leaves it to the first load while that runs', () => {
    useAppStore.setState({ isLoadingUserData: true })
    renderHook(() => usePlanRefreshOnReturn())
    goAway()
    comeBack(RETURN_REFRESH_AFTER_MS)
    expect(mockFetchPlan).not.toHaveBeenCalled()
  })

  it('does nothing while signed out', () => {
    useAppStore.setState({ authToken: null })
    renderHook(() => usePlanRefreshOnReturn())
    goAway()
    comeBack(RETURN_REFRESH_AFTER_MS)
    expect(mockFetchPlan).not.toHaveBeenCalled()
  })

  it('stops listening when unmounted', () => {
    const { unmount } = renderHook(() => usePlanRefreshOnReturn())
    unmount()
    goAway()
    comeBack(RETURN_REFRESH_AFTER_MS)
    expect(mockFetchPlan).not.toHaveBeenCalled()
  })
})

describe('refreshPlanFromServer', () => {
  it('keeps a plan written here while the load ran: it is newer', async () => {
    const plan = deferred<{ plan: TrainingDay[]; translations: Record<string, string> }>()
    mockFetchPlan.mockReturnValue(plan.promise)
    const running = refreshPlanFromServer('tok')
    // A chat reply changed the plan meanwhile.
    const fromChat = [day('2026-12-21', 'Chat change')]
    setPlan(fromChat)
    plan.resolve({ plan: ADAPTED, translations: {} })
    await running
    expect(getPlan().map((d) => d.title)).toEqual(['Chat change'])
    // The logs nobody touched still come in.
    expect(getWorkoutLogs()).toEqual({ '2026-12-21': feedback })
  })

  it('keeps a session logged here while the load ran', async () => {
    const logs = deferred<Record<string, WorkoutFeedback>>()
    mockFetchLogs.mockReturnValue(logs.promise)
    const running = refreshPlanFromServer('tok')
    const mine = { ...feedback, notes: 'logged just now' }
    logWorkout('2026-12-21', mine)
    logs.resolve({})
    await running
    expect(getWorkoutLogs()).toEqual({ '2026-12-21': mine })
    expect(getPlan().map((d) => d.title)).toEqual(['Recovery spin', 'Tempo'])
  })

  it('keeps what is held when a read fails', async () => {
    mockFetchPlan.mockRejectedValue(new Error('offline'))
    await refreshPlanFromServer('tok')
    expect(getPlan().map((d) => d.title)).toEqual(['Easy ride'])
    expect(getWorkoutLogs()).toEqual({ '2026-12-21': feedback })
  })

  it('writes nothing for an account that signed out meanwhile', async () => {
    const plan = deferred<{ plan: TrainingDay[]; translations: Record<string, string> }>()
    mockFetchPlan.mockReturnValue(plan.promise)
    const running = refreshPlanFromServer('tok')
    useAppStore.setState({ authToken: 'other' })
    plan.resolve({ plan: ADAPTED, translations: {} })
    await running
    expect(getPlan().map((d) => d.title)).toEqual(['Easy ride'])
  })

  it('reads once more after a load already on its way, for every call meanwhile', async () => {
    const first = deferred<{ plan: TrainingDay[]; translations: Record<string, string> }>()
    mockFetchPlan.mockReturnValueOnce(first.promise)
    const running = refreshPlanFromServer('tok')
    // An import finished while the load ran: the server answered that load
    // before it matched the new rides to the plan.
    const afterImport = refreshPlanFromServer('tok')
    const another = refreshPlanFromServer('tok')
    expect(mockFetchPlan).toHaveBeenCalledTimes(1)
    first.resolve({ plan: HELD, translations: {} })
    await Promise.all([running, afterImport, another])
    expect(mockFetchPlan).toHaveBeenCalledTimes(2)
    expect(getPlan().map((d) => d.title)).toEqual(['Recovery spin', 'Tempo'])
    await refreshPlanFromServer('tok')
    expect(mockFetchPlan).toHaveBeenCalledTimes(3)
  })

  it('takes no texts for a plan it did not keep', async () => {
    const plan = deferred<{ plan: TrainingDay[]; translations: Record<string, string> }>()
    mockFetchPlan.mockReturnValue(plan.promise)
    const running = refreshPlanFromServer('tok')
    setPlan([day('2026-12-21', 'Chat change')])
    plan.resolve({ plan: ADAPTED, translations: { Tempo: 'Tempo (de)' } })
    await running
    expect(useAppStore.getState().planTranslations).not.toHaveProperty('Tempo')
  })
})

describe('planWrites', () => {
  it('counts nothing before the first load', () => {
    useAppStore.getState().resetAll()
    expect(planWrites()).toEqual({ plan: 0, logs: 0 })
  })
})

describe('returnWantsRefresh', () => {
  it('wants a load after a while away or on a new day', () => {
    expect(returnWantsRefresh(RETURN_REFRESH_AFTER_MS, '2026-12-21', '2026-12-21')).toBe(true)
    expect(returnWantsRefresh(0, '2026-12-21', '2026-12-22')).toBe(true)
    expect(returnWantsRefresh(RETURN_REFRESH_AFTER_MS - 1, '2026-12-21', '2026-12-21')).toBe(false)
  })
})

describe('useLocalToday', () => {
  it('reads the date again when the app comes back on a new day', () => {
    vi.setSystemTime(new Date(2026, 11, 20, 22, 0, 0)) // a Sunday night
    const { result } = renderHook(() => useLocalToday())
    expect(result.current).toBe('2026-12-20')
    goAway()
    comeBack(12 * 60 * 60 * 1000)
    expect(result.current).toBe('2026-12-21')
  })

  it('stays on the day while the app is away', () => {
    const { result } = renderHook(() => useLocalToday())
    vi.setSystemTime(new Date(2026, 11, 22, 8, 0, 0))
    goAway()
    expect(result.current).toBe('2026-12-21')
  })
})
