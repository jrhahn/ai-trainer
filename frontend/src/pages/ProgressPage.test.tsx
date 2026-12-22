import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import ProgressPage from './ProgressPage'
import { useAppStore } from '../store/useAppStore'

vi.mock('../services/user', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../services/user')>()),
  fetchEfficiencyFactor: vi.fn().mockRejectedValue(new Error('not in this test')),
}))

describe('ProgressPage (ai-trainer-ops#400)', () => {
  beforeEach(() => useAppStore.setState({ authToken: 'tok', metricsHistory: [] }))

  it.each([
    ['en', 'Progress', 'Athlete Progression', 'Efficiency Factor (EF)'],
    ['de', 'Fortschritt', 'Fitnessverlauf', 'Effizienzfaktor (EF)'],
  ] as const)('holds the fitness curve and the Efficiency Factor (%s)', async (uiLanguage, title, fitness, ef) => {
    useAppStore.setState({ uiLanguage })
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <ProgressPage />
      </QueryClientProvider>,
    )

    expect(screen.getByRole('heading', { level: 1, name: title })).toBeInTheDocument()
    expect(screen.getByRole('heading', { level: 3, name: fitness })).toBeInTheDocument()
    expect(screen.getByRole('heading', { level: 3, name: ef })).toBeInTheDocument()
  })
})
