import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import EfficiencyFactorCard from './EfficiencyFactorCard'
import { useAppStore } from '../store/useAppStore'
import type { EfficiencyFactorResponse } from '../types/api.gen'

const mockFetch = vi.hoisted(() => vi.fn())

vi.mock('../services/user', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../services/user')>()),
  fetchEfficiencyFactor: mockFetch,
}))

function response(overrides: Partial<EfficiencyFactorResponse> = {}): EfficiencyFactorResponse {
  return {
    points: [
      { date: '2026-11-02', ef: 1.48 },
      { date: '2026-11-09', ef: 1.5 },
      { date: '2026-11-16', ef: 1.52 },
      { date: '2026-11-30', ef: 1.58 },
      { date: '2026-12-07', ef: 1.6 },
      { date: '2026-12-14', ef: 1.61 },
    ],
    recentMedian: 1.6,
    previousMedian: 1.5,
    recentRides: 3,
    previousRides: 3,
    change: 0.0667,
    direction: 'rising',
    windowDays: 28,
    minRidesPerWindow: 3,
    afterIllness: false,
    healthNote: null,
    ...overrides,
  }
}

function renderCard(data: EfficiencyFactorResponse | Error) {
  if (data instanceof Error) mockFetch.mockRejectedValue(data)
  else mockFetch.mockResolvedValue(data)
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={queryClient}>
      <EfficiencyFactorCard />
    </QueryClientProvider>,
  )
}

describe('EfficiencyFactorCard', () => {
  beforeEach(() => {
    mockFetch.mockReset()
    useAppStore.setState({ authToken: 'tok', uiLanguage: 'en' })
  })

  it('shows the chart, the two medians and a rise as progress', async () => {
    renderCard(response())

    expect(await screen.findByText('Rising: a sign of aerobic progress.')).toBeInTheDocument()
    expect(screen.getByText('Median 1.60 over the last 28 days, 1.50 in the 28 days before (+7 %)')).toBeInTheDocument()
    expect(screen.getByLabelText('Efficiency Factor per comparable ride')).toBeInTheDocument()
    // Two decimals on the axis: an EF of about 1.5 rounded to a whole number says nothing.
    expect(screen.getByText('1.61')).toBeInTheDocument()
    expect(screen.getByText(/caffeine and wrist-optical heart rate distort EF/)).toBeInTheDocument()
    expect(mockFetch).toHaveBeenCalledWith('tok')
  })

  describe('with a fixed today', () => {
    beforeEach(() => {
      vi.useFakeTimers({ now: new Date('2026-12-20T09:00:00'), toFake: ['Date'] })
    })
    afterEach(() => {
      vi.useRealTimers()
    })

    it('shows a break without comparable rides as a gap in time (ai-trainer-ops#400)', async () => {
      const { container } = renderCard(
        response({
          points: [
            { date: '2025-12-21', ef: 1.4 },
            { date: '2026-01-04', ef: 1.42 },
            // Ten months without one; the last is three weeks before today.
            { date: '2026-11-15', ef: 1.5 },
            { date: '2026-11-29', ef: 1.52 },
          ],
        }),
      )

      const chart = await screen.findByLabelText('Efficiency Factor per comparable ride')
      const x = Array.from(chart.querySelectorAll('circle')).map((c) => Number(c.getAttribute('cx')))
      const perDay = 364 / 364 // units per day: the plot is 364 wide, the span 364 days
      expect(x[0]).toBeCloseTo(28, 0)
      expect(x[1] - x[0]).toBeCloseTo(14 * perDay, 0)
      expect(x[2] - x[1]).toBeCloseTo(315 * perDay, 0)
      expect(392 - x[3]).toBeCloseTo(21 * perDay, 0)
      expect(container.querySelectorAll('polyline')).toHaveLength(2)
      // The year, since both ends can be the same day.
      expect(screen.getByText('Dec 21, 2025')).toBeInTheDocument()
      expect(screen.getByText('Dec 20, 2026')).toBeInTheDocument()
    })

    it('writes the axis dates in German', async () => {
      useAppStore.setState({ uiLanguage: 'de' })
      renderCard(response())

      expect(await screen.findByText('20. Dez. 2026')).toBeInTheDocument()
      expect(screen.getByText('2. Nov. 2026')).toBeInTheDocument()
    })
  })

  it('says there are too few comparable rides until both windows hold enough', async () => {
    renderCard(
      response({
        points: [{ date: '2026-12-14', ef: 1.6 }],
        direction: 'insufficient',
        recentMedian: 1.6,
        previousMedian: null,
        change: null,
        recentRides: 1,
        previousRides: 0,
      }),
    )

    expect(await screen.findByText('Not enough comparable rides yet')).toBeInTheDocument()
    expect(screen.getByText(/each hold at least 3 comparable rides \(now 1 and 0\)/)).toBeInTheDocument()
    expect(screen.queryByLabelText('Efficiency Factor per comparable ride')).not.toBeInTheDocument()
    expect(screen.queryByText(/^Median/)).not.toBeInTheDocument()
    expect(screen.getByText(/^Mountain bike and gravel rides do not count/)).toBeInTheDocument()
  })

  it('in German', async () => {
    useAppStore.setState({ uiLanguage: 'de' })
    renderCard(response({ direction: 'insufficient', change: null, previousMedian: null }))

    expect(await screen.findByText('Noch zu wenige vergleichbare Fahrten')).toBeInTheDocument()
    expect(screen.getByText('Effizienzfaktor (EF)')).toBeInTheDocument()
    expect(screen.getByText(/Es zählen nur Rennradfahrten, draußen oder virtuell\./)).toBeInTheDocument()
    expect(screen.getByText(/^Fahrten mit dem Mountainbike oder Gravelbike zählen nicht/)).toBeInTheDocument()
    expect(screen.getByText('1,61')).toBeInTheDocument()
  })

  it('asks for care after a clear fall, and links an illness only with the not-a-doctor line', async () => {
    const note = "I'm not a doctor: what I say here is caution for your training."
    renderCard(
      response({ direction: 'falling', change: -0.0625, recentMedian: 1.5, previousMedian: 1.6, afterIllness: true, healthNote: note }),
    )

    expect(await screen.findByText('Clearly falling: take it more carefully for now.')).toBeInTheDocument()
    expect(screen.getByText(/\(−6 %\)/)).toBeInTheDocument()
    expect(screen.getByText('Since your illness your EF has dropped clearly: build back up gently.')).toBeInTheDocument()
    expect(screen.getByText(note)).toBeInTheDocument()
  })

  it('draws no health link for a fall without an illness', async () => {
    renderCard(response({ direction: 'falling', change: -0.05 }))

    expect(await screen.findByText('Clearly falling: take it more carefully for now.')).toBeInTheDocument()
    expect(screen.queryByText(/Since your illness/)).not.toBeInTheDocument()
  })

  it('says steady when the medians hold', async () => {
    renderCard(response({ direction: 'steady', change: 0.01 }))

    expect(await screen.findByText('Steady.')).toBeInTheDocument()
  })

  it('says when it could not load', async () => {
    renderCard(new Error('boom'))

    expect(await screen.findByText('Could not load the Efficiency Factor.')).toBeInTheDocument()
  })
})
