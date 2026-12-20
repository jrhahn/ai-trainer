import { afterEach, describe, expect, it, vi } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { addDays } from 'date-fns'
import WeekGlance from './WeekGlance'
import { shortSessionLabel } from '../utils/sessionShortLabel'
import { useAppStore, type TrainingDay } from '../store/useAppStore'
import { formatLocalDate } from '../utils/workout'
import { formatPlanDurationShort } from '../utils/planDuration'

const dayOffset = (offset: number) => formatLocalDate(addDays(new Date(), offset))

const plan = (offset: number, overrides: Partial<TrainingDay> = {}): TrainingDay => ({
  date: dayOffset(offset),
  workoutType: 'endurance',
  title: 'Session',
  description: 'Long details that belong to the open bar only.',
  durationMinutes: 60,
  ...overrides,
})

/** Ride, rest, strength, run, intervals, nothing, a two-a-day. */
const WEEK: TrainingDay[] = [
  plan(0, { title: 'Base Ride', durationMinutes: 90 }),
  plan(1, { workoutType: 'rest', title: 'Rest Day', durationMinutes: undefined }),
  plan(2, { workoutType: 'strength', sport: 'strength', title: 'Gym', durationMinutes: 45 }),
  plan(3, { sport: 'running', title: 'Easy Run', durationMinutes: 40 }),
  plan(4, { workoutType: 'intervals', title: '4x8 Threshold', durationMinMinutes: 120, durationMaxMinutes: 180 }),
  plan(6, { title: 'Spin', durationMinutes: 30, slot: 0 }),
  plan(6, { workoutType: 'strength', sport: 'strength', title: 'Core', durationMinutes: 20, slot: 1 }),
]

function renderGlance(options: { plan?: TrainingDay[]; selectedDate?: string; onPick?: (date: string) => void } = {}) {
  render(
    <WeekGlance
      plan={options.plan ?? WEEK}
      selectedDate={options.selectedDate ?? dayOffset(0)}
      onPick={options.onPick ?? vi.fn()}
    />,
  )
  return screen.getAllByTestId('week-card')
}

describe('WeekGlance', () => {
  afterEach(() => useAppStore.setState({ uiLanguage: 'auto' }))

  it('shows seven short day cards: ride, rest, strength, run, intervals, nothing, a two-a-day', () => {
    const cards = renderGlance()

    expect(cards).toHaveLength(7)
    expect(cards.map((card) => card.lastElementChild!.textContent)).toEqual([
      'Cycling90 min',
      'Rest day',
      'Strength45 min',
      'Running40 min',
      'Intervals2–3 h',
      '',
      '2 sessions50 min',
    ])
    // The label says it in full, for a screen reader.
    expect(cards[0]).toHaveAccessibleName(/: Cycling 1 h 30 min$/)
    expect(cards[1]).toHaveAccessibleName(/: Rest day$/)
    expect(cards[5]).toHaveAccessibleName(/: nothing planned$/)
    expect(cards[6]).toHaveAccessibleName(/: Cycling 30 min; Strength 20 min$/)
  })

  it('keeps the details out: no title, no description', () => {
    renderGlance()
    expect(screen.queryByText('Base Ride')).not.toBeInTheDocument()
    expect(screen.queryByText(/Long details/)).not.toBeInTheDocument()
  })

  it('speaks German, with the short words', () => {
    useAppStore.setState({ uiLanguage: 'de' })
    const cards = renderGlance()
    expect(cards.map((card) => card.lastElementChild!.textContent)).toEqual([
      'Radfahren90 min',
      'Ruhetag',
      'Kraft45 min',
      'Laufen40 min',
      'Intervalle2–3 h',
      '',
      '2 Einheiten50 min',
    ])
    expect(cards[5]).toHaveAccessibleName(/: nichts geplant$/)
  })

  it('marks today, starts with it and puts the selected day in the accent', () => {
    const cards = renderGlance({ selectedDate: dayOffset(2) })

    expect(cards[0]).toHaveAttribute('aria-current', 'date')
    expect(cards[0].firstElementChild).toHaveClass('font-semibold')
    expect(cards.slice(1).every((card) => !card.hasAttribute('aria-current'))).toBe(true)
    expect(cards[2]).toHaveClass('border-amber-500')
    expect(cards[0]).not.toHaveClass('border-amber-500')
    expect(cards[0].firstElementChild).toHaveTextContent(String(new Date().getDate()))
  })

  it('keeps the word on a phone only where there is no duration to show', () => {
    const cards = renderGlance()
    expect(within(cards[0]).getByText('Cycling')).toHaveClass('max-sm:hidden')
    expect(within(cards[1]).getByText('Rest day')).not.toHaveClass('max-sm:hidden')
    // Two lines broken at a hyphen, not one cut short: "Ruhetag" read "Ruh…" (ai-trainer-ops#391).
    expect(within(cards[1]).getByText('Rest day')).toHaveClass('line-clamp-2', 'hyphens-auto')
    expect(within(cards[1]).getByText('Rest day')).not.toHaveClass('truncate')
  })

  it('names the training on a day that also lists a rest slot', () => {
    const cards = renderGlance({
      plan: [plan(0, { workoutType: 'rest', title: 'Rest', durationMinutes: undefined, slot: 0 }), plan(0, { durationMinutes: 30, slot: 1 })],
    })
    expect(cards[0].lastElementChild).toHaveTextContent(/^Cycling30 min$/)
  })

  it('ticks a day that is done', () => {
    const cards = renderGlance({ plan: [plan(0, { completed: true }), plan(1)] })
    expect(cards[0]).toHaveAccessibleName(/\(Done\)$/)
    expect(cards[1]).not.toHaveAccessibleName(/Done/)
  })

  it('picks the day a card stands for', async () => {
    const onPick = vi.fn()
    const cards = renderGlance({ onPick })
    await userEvent.click(cards[3])
    expect(onPick).toHaveBeenCalledWith(dayOffset(3))
    expect(within(screen.getByTestId('week-cards')).getAllByRole('listitem')).toHaveLength(7)
  })
})

describe('shortSessionLabel', () => {
  it('names endurance by its sport and the rest by their type', () => {
    expect(shortSessionLabel(plan(0, { sport: 'walking' }))).toBe('Walking')
    expect(shortSessionLabel(plan(0, { sport: 'swimming' }))).toBe('Session')
    expect(shortSessionLabel(plan(0, { workoutType: 'recovery' }))).toBe('Recovery')
  })
})

describe('formatPlanDurationShort', () => {
  it('uses minutes up to two hours and hours beyond', () => {
    expect(formatPlanDurationShort({ durationMinutes: 45 })).toBe('45 min')
    expect(formatPlanDurationShort({ durationMinutes: 119 })).toBe('119 min')
    expect(formatPlanDurationShort({ durationMinMinutes: 45, durationMaxMinutes: 60 })).toBe('45–60 min')
    expect(formatPlanDurationShort({ durationMinutes: 120 })).toBe('2 h')
    expect(formatPlanDurationShort({ durationMinutes: 150 }, 'de')).toBe('2,5 h')
    expect(formatPlanDurationShort({ durationMinMinutes: 90, durationMaxMinutes: 150 }, 'en')).toBe('1.5–2.5 h')
    expect(formatPlanDurationShort({})).toBe('')
  })
})
