import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import RidePowerCorrection, { RideEquipmentLine } from './RidePowerCorrection'
import { queryClient } from '../lib/queryClient'
import { useAppStore } from '../store/useAppStore'
import type { RideMetricPoint } from '../store/useAppStore'

const api = vi.hoisted(() => ({ apiFetch: vi.fn(), rides: vi.fn(), metrics: vi.fn() }))
vi.mock('../services/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../services/api')>()),
  apiFetch: api.apiFetch,
}))
vi.mock('../services/user', () => ({ fetchRideMetricsHistory: api.rides, fetchMetricsHistory: api.metrics }))

const measured: RideMetricPoint = {
  stravaActivityId: 7,
  externalActivityId: 'i7',
  activityDate: '2026-07-01',
  activityName: 'Loop',
  sportType: 'Ride',
  normalizedPowerW: 300,
  avgPowerW: 280,
  powerCorrectable: true,
  powerCorrectionRule: null,
}
const applied = (rule: 'period' | 'ride', deviationPct: number, counted: number): RideMetricPoint => ({
  ...measured,
  normalizedPowerW: counted,
  powerCorrectionRule: rule,
  powerCorrection: { deviationPct, rawAvgPowerW: 280, rawNormalizedPowerW: 300 },
})

const start = (name: RegExp) => userEvent.click(screen.getByRole('button', { name }))
const pressed = () =>
  screen.getAllByRole('button', { pressed: true }).map((element) => element.textContent)

beforeEach(() => {
  vi.clearAllMocks()
  useAppStore.getState().resetAll()
  useAppStore.setState({ authToken: 'tok', isExpertMode: true, uiLanguage: 'en' })
  api.apiFetch.mockResolvedValue({ stravaActivityId: 7, recomputedRides: 1 })
  api.rides.mockResolvedValue([applied('ride', 18, 254)])
  api.metrics.mockResolvedValue([])
})
afterEach(() => {
  vi.restoreAllMocks()
  useAppStore.setState({ uiLanguage: 'en' })
})

describe('RidePowerCorrection (ai-trainer-ops#403)', () => {
  it.each([
    [measured, 'Power not corrected: it counts as measured.'],
    [
      applied('period', 18, 254),
      'Power corrected: the meter showed 18 % too much. Measured NP 300 W, counted 254 W. This comes from a period in Settings.',
    ],
    [
      applied('ride', -10, 333),
      'Power corrected for this ride only: the meter showed 10 % too little. Measured NP 300 W, counted 333 W.',
    ],
    [
      { ...measured, powerCorrectionRule: 'off' as const },
      'Power correction switched off for this ride: the power counts as measured.',
    ],
  ])('says in words which rule applies', (ride, sentence) => {
    render(<RidePowerCorrection ride={ride} />)
    expect(screen.getByText(sentence)).toBeInTheDocument()
  })

  it('is there in expert mode only, and only where a correction is possible', () => {
    const { container, rerender } = render(<RidePowerCorrection ride={{ ...measured, powerCorrectable: false }} />)
    expect(container).toBeEmptyDOMElement()
    useAppStore.setState({ isExpertMode: false })
    rerender(<RidePowerCorrection ride={measured} />)
    expect(container).toBeEmptyDOMElement()
  })

  it('sets a correction, shown on what this ride measured, and reads everything again', async () => {
    const invalidate = vi.spyOn(queryClient, 'invalidateQueries').mockResolvedValue()
    render(<RidePowerCorrection ride={{ ...measured, normalizedPowerW: 200 }} />)
    await start(/^Correct the power: Loop/)
    expect(pressed()).toEqual(['This ride only', 'too much'])

    await userEvent.type(screen.getByLabelText('Deviation in percent'), '5,5')
    await userEvent.click(screen.getByRole('button', { name: 'too little' }))
    expect(screen.getByTestId('power-correction-example')).toHaveTextContent('200 W measured counts as 212 W.')
    await userEvent.click(screen.getByRole('button', { name: 'Save and recalculate' }))

    await waitFor(() => expect(screen.queryByRole('group')).not.toBeInTheDocument())
    expect(api.apiFetch).toHaveBeenCalledWith('/users/me/ride-power-correction/7', {
      token: 'tok',
      method: 'PUT',
      body: { rule: 'ride', deviationPct: -5.5, externalActivityId: 'i7' },
    })
    expect(useAppStore.getState().rideMetricsHistory).toEqual([applied('ride', 18, 254)])
    expect(invalidate.mock.calls.map(([filters]) => filters?.queryKey?.[0])).toEqual([
      'athlete-performance-model',
      'efficiency-factor',
    ])
    expect(screen.getByRole('status')).toHaveTextContent('Saved')
  })

  it('opens on the correction the ride has, and takes it back without a deviation', async () => {
    render(<RidePowerCorrection ride={applied('ride', -10, 333)} />)
    await start(/^Change the correction/)
    expect(screen.getByLabelText('Deviation in percent')).toHaveValue('10')
    expect(pressed()).toEqual(['This ride only', 'too little'])
    // Shown on the measured 300 W, not on the 333 W it counts as.
    expect(screen.getByTestId('power-correction-example')).toHaveTextContent('300 W measured counts as 333 W.')

    await userEvent.click(screen.getByRole('button', { name: 'As in Settings' }))
    expect(screen.getByText('If a period in Settings covers this ride, it applies.')).toBeInTheDocument()
    expect(screen.queryByLabelText('Deviation in percent')).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Save and recalculate' }))
    await waitFor(() =>
      expect(api.apiFetch).toHaveBeenCalledWith(
        expect.any(String),
        expect.objectContaining({ body: { rule: 'period', deviationPct: null, externalActivityId: 'i7' } }),
      ),
    )
  })

  it('switches the correction off for a ride inside a period', async () => {
    render(<RidePowerCorrection ride={applied('period', 18, 254)} />)
    await start(/^Change the correction/)
    expect(pressed()).toEqual(['As in Settings'])
    await userEvent.click(screen.getByRole('button', { name: 'Do not correct' }))
    expect(screen.getByText(/counts as measured, even if a period/)).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Save and recalculate' }))
    await waitFor(() =>
      expect(api.apiFetch).toHaveBeenCalledWith(
        expect.any(String),
        expect.objectContaining({ body: { rule: 'off', deviationPct: null, externalActivityId: 'i7' } }),
      ),
    )
  })

  it('refuses a deviation that is none, and says when saving failed', async () => {
    render(<RidePowerCorrection ride={measured} />)
    await start(/^Correct the power/)
    const save = screen.getByRole('button', { name: 'Save and recalculate' })
    await userEvent.click(save)
    expect(screen.getByRole('alert')).toHaveTextContent('Enter by how many percent the meter was off.')
    // `resetAll` above signs out, which is a call of its own.
    expect(api.apiFetch).not.toHaveBeenCalledWith(expect.stringContaining('ride-power-correction'), expect.anything())

    api.apiFetch.mockRejectedValue(new Error('Only a recorded bike ride with power can be corrected.'))
    await userEvent.type(screen.getByLabelText('Deviation in percent'), '5')
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    await userEvent.click(save)
    expect(await screen.findByRole('alert')).toHaveTextContent('Only a recorded bike ride')
    // The form stays, with what was entered; closing it takes the error along.
    expect(screen.getByLabelText('Deviation in percent')).toHaveValue('5')
    await userEvent.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('speaks German', async () => {
    useAppStore.setState({ uiLanguage: 'de' })
    render(<RidePowerCorrection ride={measured} />)
    expect(screen.getByText('Leistung nicht korrigiert: Es zählt, was gemessen wurde.')).toBeInTheDocument()
    await start(/^Leistung korrigieren: Loop/)
    expect(screen.getByRole('group', { name: 'Leistungskorrektur für diese Fahrt' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Wie in den Einstellungen' })).toBeInTheDocument()
  })
})

describe('RideEquipmentLine (ai-trainer-ops#403)', () => {
  it('names the bike and the power meter, as far as they are known', () => {
    const { container, rerender } = render(
      <RideEquipmentLine ride={{ ...measured, equipment: { bike: 'Testbike', powerMeter: 'Testmeter' } }} />,
    )
    expect(container).toHaveTextContent('Bike: TestbikePower meter: Testmeter')
    rerender(<RideEquipmentLine ride={{ ...measured, equipment: { powerMeter: 'Testmeter' } }} />)
    expect(container).toHaveTextContent(/^Power meter: Testmeter$/)
    rerender(<RideEquipmentLine ride={measured} />)
    expect(container).toBeEmptyDOMElement()
  })

  it('stays out of the plain view', () => {
    useAppStore.setState({ isExpertMode: false })
    const { container } = render(<RideEquipmentLine ride={{ ...measured, equipment: { bike: 'Testbike' } }} />)
    expect(container).toBeEmptyDOMElement()
  })
})
