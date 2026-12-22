import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import { PowerCorrectionInRow } from './PowerCorrectionNote'
import { powerCorrectionSentence } from '../utils/powerCorrection'
import { english } from '../i18n'
import type { RideMetricPoint } from '../store/useAppStore'

const state = vi.hoisted(() => ({ isExpertMode: true, uiLanguage: 'en' as 'en' | 'de' }))

vi.mock('../store/useAppStore', () => ({
  useAppStore: (selector: (s: typeof state) => unknown) => selector(state),
}))

const corrected = {
  stravaActivityId: 1,
  activityDate: '2026-07-01',
  normalizedPowerW: 254,
  avgPowerW: 237,
  powerCorrection: { deviationPct: 18, rawAvgPowerW: 280, rawNormalizedPowerW: 300 },
} as unknown as RideMetricPoint

describe('PowerCorrectionNote (ai-trainer-ops#399)', () => {
  beforeEach(() => {
    state.isExpertMode = true
    state.uiLanguage = 'en'
  })

  it('says how far the meter was off and what was measured', () => {
    expect(powerCorrectionSentence(corrected, english, 'en')).toBe(
      'Power corrected: the meter showed 18 % too much. Measured NP 300 W, counted 254 W.',
    )
  })

  it('falls back to the average, and to the deviation alone', () => {
    const averageOnly = {
      ...corrected,
      normalizedPowerW: undefined,
      powerCorrection: { deviationPct: -5.5, rawAvgPowerW: 190, rawNormalizedPowerW: null },
    } as unknown as RideMetricPoint
    expect(powerCorrectionSentence(averageOnly, english, 'en')).toBe(
      'Power corrected: the meter showed 5.5 % too little. Measured average 190 W, counted 237 W.',
    )
    const bare = { ...corrected, avgPowerW: undefined, normalizedPowerW: undefined } as unknown as RideMetricPoint
    expect(powerCorrectionSentence(bare, english, 'en')).toBe('Power corrected: the meter showed 18 % too much.')
    expect(powerCorrectionSentence({ ...corrected, powerCorrection: null }, english, 'en')).toBeNull()
  })

  it('says when the correction was chosen on the ride itself (ai-trainer-ops#403)', () => {
    expect(powerCorrectionSentence({ ...corrected, powerCorrectionRule: 'ride' }, english, 'en')).toBe(
      'Power corrected for this ride only: the meter showed 18 % too much. Measured NP 300 W, counted 254 W.',
    )
  })

  it('marks the ride in the row, in expert mode only', () => {
    const { rerender } = render(<PowerCorrectionInRow ride={corrected} />)
    expect(screen.getByText('power corrected')).toHaveAttribute('title', expect.stringContaining('Measured NP 300 W'))

    state.isExpertMode = false
    rerender(<PowerCorrectionInRow ride={corrected} />)
    expect(screen.queryByText(/corrected/i)).not.toBeInTheDocument()
  })

  it('says nothing about a ride as measured', () => {
    render(<PowerCorrectionInRow ride={{ ...corrected, powerCorrection: undefined }} />)
    expect(screen.queryByText(/corrected/i)).not.toBeInTheDocument()
  })

  it('speaks German', () => {
    state.uiLanguage = 'de'
    render(<PowerCorrectionInRow ride={corrected} />)
    expect(screen.getByText('Leistung korrigiert')).toHaveAttribute(
      'title',
      'Leistung korrigiert: Der Powermeter zeigte 18 % zu viel an. Gemessen NP 300 W, gewertet 254 W.',
    )
  })
})
