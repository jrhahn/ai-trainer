import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import ProgressionChart from './ProgressionChart'
import { LineChart } from './charts/LineChart'
import type { AthleteMetricSnapshot, StravaConnection } from '../store/useAppStore'

interface StoreState {
  metricsHistory: AthleteMetricSnapshot[]
  authToken: string | null
  stravaConnection: StravaConnection | null
  uiLanguage?: string
}

let storeState: StoreState = { metricsHistory: [], authToken: 'tok', stravaConnection: null }
vi.mock('../store/useAppStore', () => ({
  useAppStore: (selector: (s: StoreState) => unknown) => selector(storeState),
}))

// The real chart, watched, so a test can read what was plotted.
vi.mock('./charts/LineChart', async (importOriginal) => {
  const actual = await importOriginal<typeof import('./charts/LineChart')>()
  return { LineChart: vi.fn(actual.LineChart) }
})

const mockRecalculateAll = vi.hoisted(() => vi.fn())
vi.mock('../hooks/useMetricsPipeline', () => ({
  useMetricsPipeline: () => ({ recalculateAll: mockRecalculateAll }),
}))

const { mockTriggerImport, mockGetProgress } = vi.hoisted(() => ({
  mockTriggerImport: vi.fn(),
  mockGetProgress: vi.fn(),
}))
vi.mock('../services/strava', () => ({
  triggerStravaHistoryImport: mockTriggerImport,
  getStravaImportProgress: mockGetProgress,
}))

function snapshot(overrides: Partial<AthleteMetricSnapshot> = {}): AthleteMetricSnapshot {
  return { recordedAt: '2024-05-01T00:00:00Z', source: 'analysis', ...overrides }
}

function renderChart() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <ProgressionChart />
    </QueryClientProvider>
  )
}

beforeEach(() => {
  vi.clearAllMocks()
  storeState = { metricsHistory: [], authToken: 'tok', stravaConnection: null }
  mockRecalculateAll.mockResolvedValue(undefined)
})

describe('ProgressionChart', () => {
  it('shows the empty state with fewer than two snapshots', () => {
    storeState.metricsHistory = [snapshot({ ctl: 50 })]
    renderChart()
    expect(
      screen.getByText('Come back after your next analysis to see your fitness progression chart.')
    ).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Recalculate/ })).toBeInTheDocument()
  })

  it('renders summary badges and charts for a populated history', () => {
    storeState.metricsHistory = [
      snapshot({ recordedAt: '2024-04-01T00:00:00Z', ftp: 250, thresholdHR: 160, ctl: 40, atl: 55, tsb: -15 }),
      snapshot({ recordedAt: '2024-05-01T00:00:00Z', ftp: 265, thresholdHR: 165, ctl: 52.4, atl: 61.1, tsb: 8.2 }),
    ]
    renderChart()

    expect(screen.getByText('2 data points')).toBeInTheDocument()
    expect(screen.getByText('FTP')).toBeInTheDocument()
    expect(screen.getByText('Fitness (CTL)')).toBeInTheDocument()
    expect(screen.getByText('52.4')).toBeInTheDocument()
    expect(screen.getByText('+8.2')).toBeInTheDocument() // positive TSB
    expect(screen.getByLabelText('FTP in Watts')).toBeInTheDocument()
    expect(screen.getByLabelText('Threshold HR in bpm')).toBeInTheDocument()
    expect(screen.getByLabelText('Training stress score')).toBeInTheDocument()
  })

  it('shows the main sport fitness after a gym session, not the strength rung', () => {
    storeState.metricsHistory = [
      snapshot({ recordedAt: '2026-10-13T00:00:00Z', ctl: 35.4, formCtl: 35.4, atl: 60.1, tsb: -24.7 }),
      // A gym hour logged last: its own rung is 0.9, the rider's fitness is not.
      snapshot({ recordedAt: '2026-10-14T00:00:00Z', ctl: 0.9, formCtl: 35.0, atl: 65.2, tsb: -30.2 }),
    ]
    renderChart()

    expect(screen.getByText('Fitness (CTL)').nextElementSibling).toHaveTextContent('35.0')
    // The load chart is the one with a TSB series; its first line is fitness.
    const loadChart = vi.mocked(LineChart).mock.calls.find(([props]) => props.data3)
    expect(loadChart?.[0].data).toEqual([35.4, 35.0])
  })

  it('recalculates without a Strava import when not connected', async () => {
    storeState.metricsHistory = [
      snapshot({ ctl: 40, atl: 55, tsb: -15 }),
      snapshot({ recordedAt: '2024-05-01T00:00:00Z', ctl: 52, atl: 61, tsb: -9 }),
    ]
    renderChart()

    await userEvent.click(screen.getByRole('button', { name: /Recalculate/ }))

    await waitFor(() => expect(mockRecalculateAll).toHaveBeenCalledTimes(1))
    expect(mockTriggerImport).not.toHaveBeenCalled()
    expect(await screen.findByText('Done!')).toBeInTheDocument()
  })
})

describe('ProgressionChart in German (ai-trainer-ops#104)', () => {
  it('names the chart and dates its axis in German', () => {
    storeState = {
      metricsHistory: [
        snapshot({ recordedAt: '2024-05-01T12:00:00Z', ctl: 40, atl: 50, tsb: -10 }),
        snapshot({ recordedAt: '2024-05-08T12:00:00Z', ctl: 42, atl: 45, tsb: -3 }),
      ],
      authToken: 'tok',
      stravaConnection: null,
      uiLanguage: 'de',
    }
    renderChart()

    expect(screen.getByRole('heading', { name: 'Fitnessverlauf' })).toBeInTheDocument()
    expect(screen.getByText('Ermüdung (ATL)')).toBeInTheDocument()
    const loadChart = vi.mocked(LineChart).mock.calls.find(([props]) => props.data3)
    expect(loadChart?.[0].labels).toEqual(['1. Mai', '8. Mai'])
  })
})
