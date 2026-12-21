import { describe, expect, it, vi } from 'vitest'
import { act, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { addDays } from 'date-fns'
import TodayBar from './TodayBar'
import type { TrainingDay } from '../store/useAppStore'
import { formatLocalDate } from '../utils/workout'

const today = formatLocalDate(new Date())
const session: TrainingDay = { date: today, workoutType: 'endurance', title: 'Base Ride', description: 'Steady.', durationMinutes: 60 }

function renderBar(props: Partial<Parameters<typeof TodayBar>[0]> = {}) {
  const onOpenOverview = vi.fn()
  render(
    <TodayBar
      plan={[session]}
      selectedDate={today}
      onSelect={() => {}}
      selectedSessions={[session]}
      doneKeys={new Set()}
      onLog={() => {}}
      onOpenOverview={onOpenOverview}
      {...props}
    />,
  )
  return { onOpenOverview }
}

describe('TodayBar (ai-trainer-ops#353)', () => {
  it("names today's session in one line, with the week as small cards, closed", () => {
    renderBar()
    const toggle = screen.getByRole('button', { expanded: false })
    expect(toggle).toHaveTextContent(/Today · .*Base Ride · 1 h/)
    const cards = screen.getAllByTestId('week-card')
    expect(cards).toHaveLength(7)
    // Today is the first card, selected, so in the accent; short, no details.
    expect(cards[0]).toHaveAttribute('aria-current', 'date')
    expect(cards[0]).toHaveClass('border-amber-500')
    expect(cards[0]).toHaveTextContent('Cycling60 min')
    expect(screen.queryByTestId('session-hero')).not.toBeInTheDocument()
    expect(screen.queryByText('Steady.')).not.toBeInTheDocument()
  })

  it('opens on the day a card stands for', async () => {
    const onSelect = vi.fn()
    renderBar({ onSelect })
    await userEvent.click(screen.getAllByTestId('week-card')[2])

    expect(onSelect).toHaveBeenCalledWith(formatLocalDate(addDays(new Date(), 2)))
    expect(screen.getByRole('button', { expanded: true })).toBeInTheDocument()
    expect(screen.queryByTestId('week-cards')).not.toBeInTheDocument()
  })

  it('opens the week and the day, without a card in the card, and leads on to the season', async () => {
    const { onOpenOverview } = renderBar()
    await userEvent.click(screen.getByRole('button', { expanded: false }))

    expect(screen.getByRole('button', { expanded: true })).toBeInTheDocument()
    expect(screen.queryByTestId('week-cards')).not.toBeInTheDocument()
    expect(screen.getByText('Your week')).toBeInTheDocument()
    expect(screen.getByText('Steady.')).toBeInTheDocument()
    const hero = screen.getByTestId('session-hero')
    expect(hero.className).not.toMatch(/rounded-2xl/)
    expect(within(hero).getByRole('button', { name: 'Log it' })).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Calendar & season' }))
    expect(onOpenOverview).toHaveBeenCalledOnce()
  })

  it('names another day by its weekday, and an empty one as nothing planned', () => {
    const tomorrow = formatLocalDate(new Date(Date.now() + 86_400_000))
    renderBar({ selectedDate: tomorrow, selectedSessions: [] })
    const toggle = screen.getByRole('button', { expanded: false })
    expect(toggle).not.toHaveTextContent('Today')
    expect(toggle).toHaveTextContent('nothing planned')
  })

  it('shows the new week when the app comes back after a Sunday night (ai-trainer-ops#391 U10)', () => {
    vi.useFakeTimers({ toFake: ['Date'] })
    try {
      vi.setSystemTime(new Date(2026, 11, 20, 22, 0, 0)) // Sunday night
      const monday: TrainingDay = { ...session, date: '2026-12-21' }
      renderBar({ plan: [monday], selectedDate: '2026-12-21', selectedSessions: [monday] })
      // Last week held nothing planned: no line.
      expect(screen.queryByTestId('week-progress')).not.toBeInTheDocument()

      // The tab stayed open over night; nothing in the plan changed.
      vi.setSystemTime(new Date(2026, 11, 21, 7, 0, 0))
      act(() => {
        document.dispatchEvent(new Event('visibilitychange'))
      })

      expect(screen.getByTestId('week-progress')).toHaveTextContent('0 of 1 session')
      expect(screen.getByRole('button', { expanded: false })).toHaveTextContent(/^Today · /)
    } finally {
      vi.useRealTimers()
    }
  })
})
