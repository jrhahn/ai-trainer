import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import PredictionScoreboard from './PredictionScoreboard'
import { useAppStore } from '../store/useAppStore'
import type { AthletePrediction, AthletePredictionsResult } from '../services/user'

const mockFetch = vi.hoisted(() => vi.fn())

vi.mock('../services/user', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../services/user')>()),
  fetchAthletePredictions: mockFetch,
}))

/** A checkable prediction (ai-trainer-ops#383): estimated FTP at least 255 W. */
function prediction(overrides: Partial<AthletePrediction>): AthletePrediction {
  return {
    id: 'p',
    prediction: 'Estimated FTP at least 255 W on 2026-10-03',
    expectedOutcome: 'Estimated FTP at least 255 W on 2026-10-03',
    actualOutcome: null,
    horizon: '2026-10-03',
    category: 'general',
    confidence: 0.5,
    statedConfidence: 0.5,
    metric: 'ftp',
    sport: null,
    comparison: 'at_least',
    targetValue: 255,
    dueDate: '2026-10-03',
    actualValue: 262,
    status: 'correct',
    createdAt: '2026-10-01T00:00:00Z',
    evaluatedAt: '2026-10-04T00:00:00Z',
    updatedAt: '2026-10-04T00:00:00Z',
    ...overrides,
  }
}

function renderCard(result: AthletePredictionsResult) {
  mockFetch.mockResolvedValue(result)
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = render(
    <QueryClientProvider client={queryClient}>
      <PredictionScoreboard />
    </QueryClientProvider>
  )
  return { ...view, queryClient }
}

describe('PredictionScoreboard (ai-trainer-ops#16)', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    useAppStore.setState({ authToken: 'tok', uiLanguage: 'auto', planTranslations: {} })
  })

  it('shows the hit rate and lists every checked miss with what the app measured', async () => {
    renderCard({
      accuracy: { evaluated: 24, correct: 18, accuracy: 0.75, hitRateFrom: 20 },
      predictions: [
        prediction({ id: 'a', status: 'correct' }),
        prediction({ id: 'b', status: 'incorrect', actualValue: 250 }),
        prediction({
          id: 'c',
          status: 'incorrect',
          metric: 'ctl',
          sport: 'running',
          comparison: 'at_most',
          targetValue: 30,
          actualValue: null,
        }),
        prediction({ id: 'd', status: 'unverifiable', actualValue: null }),
        prediction({ id: 'e', status: 'pending', actualValue: null }),
        // An old free-text miss, graded by a model: not the app's record.
        prediction({
          id: 'f',
          status: 'incorrect',
          prediction: 'You will be fresh on Saturday',
          metric: null,
          comparison: null,
          targetValue: null,
          dueDate: null,
        }),
      ],
    })

    expect(await screen.findByText('18 came true (75%)')).toBeInTheDocument()
    expect(screen.getByText(/made 24 checkable predictions/)).toBeInTheDocument()
    expect(mockFetch).toHaveBeenCalledWith('tok', { includeResolved: true })

    await userEvent.click(screen.getByText('The 2 it got wrong'))
    expect(screen.getByText('Estimated FTP at least 255 W')).toBeVisible()
    expect(screen.getByText('What happened instead: 250 W')).toBeVisible()
    expect(screen.getByText('Running CTL at most 30.0')).toBeVisible()
    expect(screen.getByText('What happened instead: not recorded')).toBeVisible()
    expect(screen.queryByText('You will be fresh on Saturday')).toBeNull()
    // No confidence figure until ai-trainer-ops#39 Q4 says what it means.
    expect(screen.queryByText(/confidence/i)).toBeNull()
  })

  it('reads German when the interface is German (ai-trainer-ops#104)', async () => {
    useAppStore.setState({ uiLanguage: 'de' })
    renderCard({
      accuracy: { evaluated: 20, correct: 20, accuracy: 1, hitRateFrom: 20 },
      predictions: [prediction({ id: 'a', status: 'correct' })],
    })

    expect(await screen.findByText('Eingetroffen: 20 (100 %)')).toBeInTheDocument()
    expect(screen.getByText(/Dein Coach hat 20 überprüfbare Vorhersagen über dich gemacht\./)).toBeInTheDocument()
    expect(screen.getByText(/bisher keine daneben/)).toBeInTheDocument()
  })

  it('renders nothing while there is no hit rate, even with checked predictions', async () => {
    // 19 checked: the backend sends no rate below 20 (ai-trainer-ops#383).
    const { container, queryClient } = renderCard({
      accuracy: { evaluated: 19, correct: 19, accuracy: null, hitRateFrom: 20 },
      predictions: [prediction({ status: 'correct' })],
    })

    // Settled, not merely started: before the data arrives the card is empty
    // for an unrelated reason.
    await waitFor(() =>
      expect(queryClient.getQueryCache().getAll()[0]?.state.status).toBe('success')
    )
    expect(container).toBeEmptyDOMElement()
  })
})
