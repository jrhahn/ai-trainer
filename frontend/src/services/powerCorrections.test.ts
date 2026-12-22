import { beforeEach, describe, expect, it, vi } from 'vitest'
import {
  createPowerCorrection,
  deletePowerCorrection,
  fetchPowerCorrections,
  truePower,
  updatePowerCorrection,
} from './powerCorrections'

const { mockApiFetch } = vi.hoisted(() => ({ mockApiFetch: vi.fn() }))
vi.mock('./api', () => ({ apiFetch: mockApiFetch }))

const BODY = { rideKind: 'mountain_bike' as const, startDate: null, endDate: '2026-07-10', deviationPct: 18 }

describe('power-meter corrections (ai-trainer-ops#399)', () => {
  beforeEach(() => {
    mockApiFetch.mockReset()
    mockApiFetch.mockResolvedValue({ corrections: [], recomputedRides: 0 })
  })

  it('divides by one plus the deviation', () => {
    expect(truePower(300, 18)).toBeCloseTo(254.24, 2)
    expect(truePower(300, 18)).not.toBeCloseTo(300 * 0.82, 0)
    expect(truePower(200, -20)).toBeCloseTo(250, 6)
  })

  it('lists, creates, edits and deletes through the API', async () => {
    mockApiFetch.mockResolvedValueOnce({ corrections: [{ id: 'c1' }] })
    expect(await fetchPowerCorrections('tok')).toEqual([{ id: 'c1' }])
    expect(mockApiFetch).toHaveBeenLastCalledWith('/users/me/power-corrections', { token: 'tok' })

    await createPowerCorrection('tok', BODY)
    expect(mockApiFetch).toHaveBeenLastCalledWith('/users/me/power-corrections', {
      token: 'tok',
      method: 'POST',
      body: BODY,
    })

    await updatePowerCorrection('tok', 'a/b', BODY)
    expect(mockApiFetch).toHaveBeenLastCalledWith('/users/me/power-corrections/a%2Fb', {
      token: 'tok',
      method: 'PUT',
      body: BODY,
    })

    await deletePowerCorrection('tok', 'c1')
    expect(mockApiFetch).toHaveBeenLastCalledWith('/users/me/power-corrections/c1', {
      token: 'tok',
      method: 'DELETE',
    })
  })
})
