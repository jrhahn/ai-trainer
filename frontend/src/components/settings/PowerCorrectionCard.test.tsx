import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import PowerCorrectionCard from './PowerCorrectionCard'

const mocks = vi.hoisted(() => ({
  fetch: vi.fn(),
  create: vi.fn(),
  update: vi.fn(),
  remove: vi.fn(),
  rides: vi.fn(),
  metrics: vi.fn(),
  setRides: vi.fn(),
  setMetrics: vi.fn(),
  language: 'en' as 'en' | 'de',
}))

vi.mock('../../services/powerCorrections', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../services/powerCorrections')>()),
  fetchPowerCorrections: mocks.fetch,
  createPowerCorrection: mocks.create,
  updatePowerCorrection: mocks.update,
  deletePowerCorrection: mocks.remove,
}))

vi.mock('../../services/user', () => ({
  fetchRideMetricsHistory: mocks.rides,
  fetchMetricsHistory: mocks.metrics,
}))

vi.mock('../../store/useAppStore', () => ({
  useAppStore: (selector: (state: Record<string, unknown>) => unknown) =>
    selector({
      authToken: 'tok',
      uiLanguage: mocks.language,
      setRideMetricsHistory: mocks.setRides,
      setMetricsHistory: mocks.setMetrics,
    }),
}))

const MTB = {
  id: 'c1',
  rideKind: 'mountain_bike',
  startDate: null,
  endDate: '2026-07-10',
  deviationPct: 18,
}

function renderCard() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const invalidate = vi.spyOn(qc, 'invalidateQueries')
  render(
    <QueryClientProvider client={qc}>
      <PowerCorrectionCard />
    </QueryClientProvider>,
  )
  return { invalidate }
}

describe('PowerCorrectionCard (ai-trainer-ops#399)', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mocks.language = 'en'
    mocks.fetch.mockResolvedValue([])
    mocks.rides.mockResolvedValue([{ stravaActivityId: 1 }])
    mocks.metrics.mockResolvedValue([])
    mocks.create.mockResolvedValue({ corrections: [MTB], recomputedRides: 4 })
    mocks.update.mockResolvedValue({ corrections: [MTB], recomputedRides: 1 })
    mocks.remove.mockResolvedValue({ corrections: [], recomputedRides: 4 })
  })

  it('says what it does, and that nothing is entered yet', async () => {
    renderCard()

    expect(screen.getByRole('heading', { name: 'Power meter correction' })).toBeInTheDocument()
    expect(screen.getByText(/What the meter measured stays stored/)).toBeInTheDocument()
    expect(await screen.findByText('No corrections entered.')).toBeInTheDocument()
  })

  it('adds a mountain-bike period with an open start, and reloads the rides', async () => {
    const user = userEvent.setup()
    const { invalidate } = renderCard()
    await screen.findByText('No corrections entered.')

    await user.click(screen.getByRole('button', { name: 'Add a correction' }))
    expect(screen.getByRole('button', { name: 'Mountain bike' })).toHaveAttribute('aria-pressed', 'true')
    await user.type(screen.getByLabelText('Until, including that day'), '2026-07-10')
    await user.type(screen.getByLabelText('Deviation in percent'), '18')
    // The example makes the direction unmistakable: divided, not multiplied.
    expect(screen.getByTestId('power-correction-example')).toHaveTextContent('300 W measured counts as 254 W.')
    await user.click(screen.getByRole('button', { name: 'Save and recalculate' }))

    await waitFor(() =>
      expect(mocks.create).toHaveBeenCalledWith('tok', {
        rideKind: 'mountain_bike',
        startDate: null,
        endDate: '2026-07-10',
        deviationPct: 18,
      }),
    )
    expect(await screen.findByText('4 rides recalculated.')).toBeInTheDocument()
    expect(mocks.setRides).toHaveBeenCalledWith([{ stravaActivityId: 1 }])
    expect(mocks.setMetrics).toHaveBeenCalledWith([])
    const keys = invalidate.mock.calls.map(([filters]) => filters?.queryKey?.[0])
    expect(keys).toEqual(
      expect.arrayContaining(['power-corrections', 'athlete-performance-model', 'efficiency-factor']),
    )
    expect(screen.queryByRole('button', { name: 'Save and recalculate' })).not.toBeInTheDocument()
  })

  it('takes a meter that read too little as a negative deviation', async () => {
    const user = userEvent.setup()
    renderCard()
    await screen.findByText('No corrections entered.')

    await user.click(screen.getByRole('button', { name: 'Add a correction' }))
    await user.click(screen.getByRole('button', { name: /^Other bikes/ }))
    await user.type(screen.getByLabelText(/^From/), '2026-03-01')
    await user.type(screen.getByLabelText('Until, including that day'), '2026-03-31')
    await user.type(screen.getByLabelText('Deviation in percent'), '5,5')
    await user.click(screen.getByRole('button', { name: 'too little' }))
    expect(screen.getByTestId('power-correction-example')).toHaveTextContent('300 W measured counts as 317 W.')
    await user.click(screen.getByRole('button', { name: 'Save and recalculate' }))

    await waitFor(() =>
      expect(mocks.create).toHaveBeenCalledWith('tok', {
        rideKind: 'other_bike',
        startDate: '2026-03-01',
        endDate: '2026-03-31',
        deviationPct: -5.5,
      }),
    )
  })

  it.each([
    ['', 'high', 'Enter by how many percent the meter was off.'],
    ['0', 'high', 'Enter by how many percent the meter was off.'],
    ['101', 'high', 'At most 100 % too much.'],
    ['50', 'low', 'Less than 50 % too little.'],
  ])('refuses %s %% %s before sending', async (amount, direction, message) => {
    const user = userEvent.setup()
    renderCard()
    await screen.findByText('No corrections entered.')

    await user.click(screen.getByRole('button', { name: 'Add a correction' }))
    await user.type(screen.getByLabelText('Until, including that day'), '2026-07-10')
    if (amount) await user.type(screen.getByLabelText('Deviation in percent'), amount)
    if (direction === 'low') await user.click(screen.getByRole('button', { name: 'too little' }))
    await user.click(screen.getByRole('button', { name: 'Save and recalculate' }))

    expect(await screen.findByRole('alert')).toHaveTextContent(message)
    expect(mocks.create).not.toHaveBeenCalled()
  })

  it('needs an end date, and a start before it', async () => {
    const user = userEvent.setup()
    renderCard()
    await screen.findByText('No corrections entered.')
    await user.click(screen.getByRole('button', { name: 'Add a correction' }))
    await user.type(screen.getByLabelText('Deviation in percent'), '18')

    await user.click(screen.getByRole('button', { name: 'Save and recalculate' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Enter the last day the meter was off.')

    await user.type(screen.getByLabelText(/^From/), '2026-08-01')
    await user.type(screen.getByLabelText('Until, including that day'), '2026-07-10')
    await user.click(screen.getByRole('button', { name: 'Save and recalculate' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('The start date must not be after the end date.')
    expect(mocks.create).not.toHaveBeenCalled()
  })

  it('shows a refusal from the server in the card', async () => {
    mocks.create.mockRejectedValue(
      new Error('This period overlaps another correction for the same kind of ride. Change that one instead.'),
    )
    const user = userEvent.setup()
    renderCard()
    await screen.findByText('No corrections entered.')
    await user.click(screen.getByRole('button', { name: 'Add a correction' }))
    await user.type(screen.getByLabelText('Until, including that day'), '2026-07-10')
    await user.type(screen.getByLabelText('Deviation in percent'), '18')
    await user.click(screen.getByRole('button', { name: 'Save and recalculate' }))

    expect(await screen.findByRole('alert')).toHaveTextContent(/overlaps another correction/)
    expect(screen.getByRole('button', { name: 'Save and recalculate' })).toBeInTheDocument()
  })

  it('lists an entry, edits it and deletes it', async () => {
    mocks.fetch.mockResolvedValue([MTB])
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true)
    const user = userEvent.setup()
    renderCard()

    const list = await screen.findByRole('list', { name: 'Power meter corrections' })
    expect(within(list).getByText('Mountain bike')).toBeInTheDocument()
    expect(list).toHaveTextContent(/until Jul 10, 2026: the meter showed 18 % too much/)

    await user.click(screen.getByRole('button', { name: /^Edit the correction/ }))
    const amount = screen.getByLabelText('Deviation in percent')
    expect(amount).toHaveValue('18')
    await user.clear(amount)
    await user.type(amount, '15')
    await user.click(screen.getByRole('button', { name: 'Save and recalculate' }))
    await waitFor(() =>
      expect(mocks.update).toHaveBeenCalledWith('tok', 'c1', {
        rideKind: 'mountain_bike',
        startDate: null,
        endDate: '2026-07-10',
        deviationPct: 15,
      }),
    )
    expect(await screen.findByText('1 ride recalculated.')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /^Delete the correction/ }))
    expect(confirm).toHaveBeenCalled()
    await waitFor(() => expect(mocks.remove).toHaveBeenCalledWith('tok', 'c1'))
  })

  it('keeps an entry when the deletion is not confirmed', async () => {
    mocks.fetch.mockResolvedValue([{ ...MTB, startDate: '2026-01-01', deviationPct: -4 }])
    vi.spyOn(window, 'confirm').mockReturnValue(false)
    const user = userEvent.setup()
    renderCard()

    const list = await screen.findByRole('list', { name: 'Power meter corrections' })
    expect(list).toHaveTextContent(/Jan 1, 2026 to Jul 10, 2026: the meter showed 4 % too little/)
    await user.click(screen.getByRole('button', { name: /^Delete the correction/ }))

    expect(mocks.remove).not.toHaveBeenCalled()
  })

  it('cancels an edit without sending', async () => {
    mocks.fetch.mockResolvedValue([MTB])
    const user = userEvent.setup()
    renderCard()
    await screen.findByRole('list', { name: 'Power meter corrections' })

    await user.click(screen.getByRole('button', { name: /^Edit the correction/ }))
    await user.click(screen.getByRole('button', { name: 'Cancel' }))

    expect(screen.getByRole('button', { name: 'Add a correction' })).toBeInTheDocument()
    expect(mocks.update).not.toHaveBeenCalled()
  })

  it('speaks German', async () => {
    mocks.language = 'de'
    mocks.fetch.mockResolvedValue([MTB])
    renderCard()

    expect(screen.getByRole('heading', { name: 'Powermeter-Korrektur' })).toBeInTheDocument()
    const list = await screen.findByRole('list', { name: 'Powermeter-Korrekturen' })
    expect(list).toHaveTextContent(/Mountainbike, bis 10\. Juli 2026: der Powermeter zeigte 18 % zu viel an/)
  })
})
