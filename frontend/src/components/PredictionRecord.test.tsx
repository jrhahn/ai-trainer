import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import PredictionRecord from './PredictionRecord'
import { useAppStore } from '../store/useAppStore'
import type { AthletePrediction, AthletePredictionsResult } from '../services/user'

const mockFetch = vi.hoisted(() => vi.fn())

vi.mock('../services/user', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../services/user')>()),
  fetchAthletePredictions: mockFetch,
}))

function checkable(overrides: Partial<AthletePrediction>): AthletePrediction {
  return {
    id: 'p',
    prediction: 'Cycling CTL at least 52.0 on 2026-11-02',
    expectedOutcome: 'Cycling CTL at least 52.0 on 2026-11-02',
    actualOutcome: null,
    horizon: '2026-11-02',
    category: 'general',
    confidence: 0.9,
    statedConfidence: 0.7,
    metric: 'ctl',
    sport: 'cycling',
    comparison: 'at_least',
    targetValue: 52,
    dueDate: '2026-11-02',
    actualValue: 53.4,
    status: 'correct',
    createdAt: '2026-10-01T00:00:00Z',
    evaluatedAt: '2026-11-04T00:00:00Z',
    updatedAt: '2026-11-04T00:00:00Z',
    ...overrides,
  }
}

function renderRecord(result: AthletePredictionsResult) {
  mockFetch.mockResolvedValue(result)
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = render(
    <QueryClientProvider client={queryClient}>
      <PredictionRecord />
    </QueryClientProvider>,
  )
  return { ...view, queryClient }
}

const ROWS = [
  checkable({ id: 'hit' }),
  checkable({
    id: 'miss',
    metric: 'threshold_pace',
    sport: null,
    comparison: 'at_most',
    targetValue: 270,
    dueDate: '2026-11-09',
    actualValue: 281,
    statedConfidence: 0.6,
    status: 'incorrect',
  }),
  checkable({
    id: 'none',
    metric: 'ftp',
    sport: null,
    targetValue: 260,
    dueDate: '2026-10-26',
    actualValue: null,
    statedConfidence: 0.5,
    status: 'unverifiable',
  }),
  checkable({ id: 'open', status: 'pending', dueDate: '2026-12-01', actualValue: null }),
  // An old free-text prediction a model graded: not part of the record.
  checkable({
    id: 'old',
    prediction: 'You will be fresh on Saturday',
    metric: null,
    comparison: null,
    targetValue: null,
    dueDate: null,
  }),
]

describe('PredictionRecord (ai-trainer-ops#383)', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    useAppStore.setState({ authToken: 'tok', uiLanguage: 'auto', planTranslations: {} })
  })

  it('lists each checked prediction, newest due first, and no rate below 20', async () => {
    renderRecord({
      accuracy: { evaluated: 2, correct: 1, accuracy: null, hitRateFrom: 20 },
      predictions: ROWS,
    })

    expect(await screen.findByRole('heading', { name: 'Predicted → what happened' })).toBeInTheDocument()
    expect(
      screen.getByText('2 predictions checked so far. The hit rate shows from 20 checked predictions on.'),
    ).toBeInTheDocument()
    expect(screen.queryByText(/came true/)).toBeNull()

    const rows = screen.getAllByRole('listitem')
    expect(rows).toHaveLength(3)
    const [miss, hit, none] = rows
    expect(within(miss).getByText('Threshold pace 4:30 /km or faster')).toBeInTheDocument()
    expect(within(miss).getByText('stated 60%')).toBeInTheDocument()
    expect(within(miss).getByText('actual 4:41 /km')).toBeInTheDocument()
    expect(within(miss).getByText('Miss')).toBeInTheDocument()
    expect(within(hit).getByText('Cycling CTL at least 52.0')).toBeInTheDocument()
    // The confidence the coach stated, not the one the outcome moved.
    expect(within(hit).getByText('stated 70%')).toBeInTheDocument()
    expect(within(hit).getByText('actual 53.4')).toBeInTheDocument()
    expect(within(hit).getByText('Hit')).toBeInTheDocument()
    expect(within(none).getByText('Estimated FTP at least 260 W')).toBeInTheDocument()
    expect(within(none).getByText('no value that day')).toBeInTheDocument()
    expect(within(none).getByText('Not checkable')).toBeInTheDocument()
    expect(screen.queryByText('You will be fresh on Saturday')).toBeNull()
    expect(mockFetch).toHaveBeenCalledWith('tok', { includeResolved: true })
  })

  it('shows the hit rate from 20 checked predictions on', async () => {
    renderRecord({
      accuracy: { evaluated: 20, correct: 15, accuracy: 0.75, hitRateFrom: 20 },
      predictions: ROWS,
    })

    expect(await screen.findByText('15 of 20 checked predictions came true (75%).')).toBeInTheDocument()
    expect(screen.queryByText(/The hit rate shows from/)).toBeNull()
  })

  it('says why there is no rate when one or none is checked', async () => {
    const { unmount } = renderRecord({
      accuracy: { evaluated: 1, correct: 1, accuracy: null },
      predictions: [checkable({ id: 'hit' })],
    })
    expect(
      await screen.findByText('1 prediction checked so far. The hit rate shows from 20 checked predictions on.'),
    ).toBeInTheDocument()
    unmount()

    renderRecord({
      accuracy: { evaluated: 0, correct: 0, accuracy: null, hitRateFrom: 20 },
      predictions: [checkable({ id: 'open', status: 'pending', actualValue: null })],
    })
    expect(
      await screen.findByText('None checked yet. The hit rate shows from 20 checked predictions on.'),
    ).toBeInTheDocument()
    expect(screen.queryByRole('list')).toBeNull()
  })

  it('reads every metric in German (ai-trainer-ops#104)', async () => {
    useAppStore.setState({ uiLanguage: 'de' })
    renderRecord({
      accuracy: { evaluated: 22, correct: 11, accuracy: 0.5, hitRateFrom: 20 },
      predictions: [
        checkable({ id: 'a', sport: 'running', comparison: 'at_most', targetValue: 30.5, actualValue: 29.25 }),
        checkable({ id: 'b', sport: 'walking', dueDate: '2026-11-01' }),
        checkable({
          id: 'c',
          metric: 'critical_speed',
          sport: null,
          targetValue: 4,
          actualValue: 3.9,
          dueDate: '2026-10-31',
          status: 'incorrect',
        }),
        checkable({
          id: 'd',
          metric: 'critical_speed',
          sport: null,
          comparison: 'at_most',
          targetValue: 4,
          actualValue: 3.9,
          dueDate: '2026-10-30',
        }),
        checkable({
          id: 'e',
          metric: 'weekly_hours',
          sport: null,
          comparison: 'at_most',
          targetValue: 8,
          actualValue: 6.5,
          dueDate: '2026-10-29',
        }),
        checkable({
          id: 'f',
          metric: 'threshold_pace',
          sport: null,
          comparison: 'at_least',
          targetValue: 300,
          actualValue: 310,
          dueDate: '2026-10-28',
        }),
      ],
    })

    expect(await screen.findByText('Vorhergesagt → eingetreten')).toBeInTheDocument()
    expect(screen.getByText('11 von 22 geprüften Vorhersagen sind eingetroffen (50 %).')).toBeInTheDocument()
    expect(screen.getByText('CTL Laufen höchstens 30,5')).toBeInTheDocument()
    expect(screen.getByText('tatsächlich 29,3')).toBeInTheDocument()
    expect(screen.getByText('CTL Gehen mindestens 52,0')).toBeInTheDocument()
    // Critical speed reads as a pace: 4 m/s is 4:10 /km.
    expect(screen.getByText('Kritische Geschwindigkeit 4:10 /km oder schneller')).toBeInTheDocument()
    expect(screen.getByText('Kritische Geschwindigkeit 4:10 /km oder langsamer')).toBeInTheDocument()
    expect(screen.getByText('Trainingsstunden in den 7 Tagen bis dahin höchstens 8,0 h')).toBeInTheDocument()
    expect(screen.getByText('Schwellenpace 5:00 /km oder langsamer')).toBeInTheDocument()
    expect(screen.getAllByText('Treffer')).toHaveLength(5)
    expect(screen.getByText('Daneben')).toBeInTheDocument()
  })

  it('renders nothing without a checkable prediction', async () => {
    const { container, queryClient } = renderRecord({
      accuracy: { evaluated: 0, correct: 0, accuracy: null },
      predictions: [checkable({ metric: null, comparison: null, targetValue: null, dueDate: null })],
    })

    await waitFor(() =>
      expect(queryClient.getQueryCache().getAll()[0]?.state.status).toBe('success'),
    )
    expect(container).toBeEmptyDOMElement()
  })
})
