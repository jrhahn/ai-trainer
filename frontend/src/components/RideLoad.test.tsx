import { afterEach, describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import { RideLoadInRow, RideLoadLine } from './RideLoad'
import { useAppStore } from '../store/useAppStore'
import type { RideMetricPoint } from '../store/useAppStore'

const ride = (fields: Partial<RideMetricPoint>): RideMetricPoint => ({
  stravaActivityId: 1,
  activityDate: '2026-10-27',
  sportType: 'Ride',
  ...fields,
})

afterEach(() => useAppStore.setState({ isExpertMode: false, uiLanguage: 'en', rideMetricsHistory: [] }))

describe('a ride’s load in expert mode (ai-trainer-ops#311)', () => {
  it('shows a measured load plainly in the row', () => {
    useAppStore.setState({ isExpertMode: true, uiLanguage: 'en' })
    render(<RideLoadInRow ride={ride({ tss: 85, tssSource: 'power' })} />)

    const load = screen.getByText('Load 85')
    expect(load).not.toHaveAttribute('title')
  })

  it('marks an estimate in the row and says on hover what it came from', () => {
    useAppStore.setState({ isExpertMode: true, uiLanguage: 'en' })
    render(<RideLoadInRow ride={ride({ tss: 45, tssSource: 'heart_rate' })} />)

    expect(screen.getByText('Load ≈ 45')).toHaveAttribute('title', 'Load estimated from your heart rate')
  })

  it('says on the day what each estimate came from', () => {
    useAppStore.setState({ isExpertMode: true, uiLanguage: 'en' })
    render(
      <>
        <RideLoadLine ride={ride({ tss: 30, tssSource: 'duration' })} />
        <RideLoadLine ride={ride({ stravaActivityId: 2, tss: 52, tssSource: 'rpe' })} />
        <RideLoadLine ride={ride({ stravaActivityId: 3, tss: 85, tssSource: 'power' })} />
        <RideLoadLine ride={ride({ stravaActivityId: 4, tss: 41, tssSource: 'provider' })} />
      </>,
    )

    expect(screen.getByText('Load ≈ 30 · estimated from the duration only')).toBeInTheDocument()
    expect(screen.getByText('Load ≈ 52 · estimated from the effort you logged')).toBeInTheDocument()
    expect(screen.getByText('Load 85')).toBeInTheDocument()
    expect(screen.getByText('Load ≈ 41 · taken from the import source')).toBeInTheDocument()
  })

  it('reads German on a German screen', () => {
    useAppStore.setState({ isExpertMode: true, uiLanguage: 'de' })
    render(
      <>
        <RideLoadInRow ride={ride({ tss: 45, tssSource: 'heart_rate' })} />
        <RideLoadLine ride={ride({ stravaActivityId: 2, tss: 45, tssSource: 'heart_rate' })} />
      </>,
    )

    expect(screen.getByText('Belastung ≈ 45')).toHaveAttribute('title', 'Belastung aus deiner Herzfrequenz geschätzt')
    expect(screen.getByText('Belastung ≈ 45 · aus deiner Herzfrequenz geschätzt')).toBeInTheDocument()
  })

  it('shows nothing outside expert mode', () => {
    useAppStore.setState({ isExpertMode: false, uiLanguage: 'en' })
    const { container } = render(
      <>
        <RideLoadInRow ride={ride({ tss: 45, tssSource: 'heart_rate' })} />
        <RideLoadLine ride={ride({ tss: 85, tssSource: 'power' })} />
      </>,
    )

    expect(container).toBeEmptyDOMElement()
  })

  it('shows nothing for a ride without a load', () => {
    useAppStore.setState({ isExpertMode: true, uiLanguage: 'en' })
    const { container } = render(<RideLoadLine ride={ride({})} />)

    expect(container).toBeEmptyDOMElement()
  })
})

describe('a ride’s load in a word, for everyone (ai-trainer-ops#313)', () => {
  const week = [10, 20, 30, 40, 50, 60].map((tss, i) =>
    ride({ stravaActivityId: 100 + i, tss, tssSource: 'power' }),
  )

  it('says how hard a ride was against the athlete’s own recent rides', () => {
    const hardest = ride({ stravaActivityId: 106, tss: 90, tssSource: 'heart_rate' })
    useAppStore.setState({ isExpertMode: false, uiLanguage: 'en', rideMetricsHistory: [...week, hardest] })
    render(
      <>
        <RideLoadLine ride={hardest} />
        <RideLoadLine ride={week[0]} />
        <RideLoadInRow ride={hardest} />
      </>,
    )

    expect(screen.getByText('Load: high (estimated from your heart rate)')).toHaveAttribute(
      'title',
      'Compared with your rides of the same sport in the last six weeks',
    )
    expect(screen.getByText('Load: light')).toBeInTheDocument()
    expect(screen.queryByText(/90/)).toBeNull()
  })

  it('adds the number in expert mode', () => {
    const hardest = ride({ stravaActivityId: 106, tss: 90, tssSource: 'heart_rate' })
    useAppStore.setState({ isExpertMode: true, uiLanguage: 'en', rideMetricsHistory: [...week, hardest] })
    render(
      <>
        <RideLoadLine ride={hardest} />
        <RideLoadLine ride={week[2]} />
      </>,
    )

    expect(screen.getByText('Load: high (≈ 90, estimated from your heart rate)')).toBeInTheDocument()
    expect(screen.getByText('Load: moderate (30)')).toBeInTheDocument()
  })

  it('reads German on a German screen', () => {
    useAppStore.setState({ isExpertMode: false, uiLanguage: 'de', rideMetricsHistory: week })
    render(
      <>
        <RideLoadLine ride={week[5]} />
        <RideLoadLine ride={week[3]} />
      </>,
    )

    expect(screen.getByText('Belastung: hoch')).toHaveAttribute(
      'title',
      'Verglichen mit deinen Einheiten derselben Sportart aus den letzten sechs Wochen',
    )
    expect(screen.getByText('Belastung: mittel')).toBeInTheDocument()
  })
})
