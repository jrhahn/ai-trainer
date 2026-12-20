import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { addDays } from 'date-fns'
import SessionHero from './SessionHero'
import type { TrainingDay } from '../store/useAppStore'
import { useAppStore } from '../store/useAppStore'
import { formatLocalDate } from '../utils/workout'
import { sessionKey } from '../utils/planSessions'

const TODAY = formatLocalDate(new Date())
const TOMORROW = formatLocalDate(addDays(new Date(), 1))

const day = (overrides: Partial<TrainingDay> = {}): TrainingDay => ({
  date: TODAY,
  workoutType: 'intervals',
  title: '4 x 8 min threshold',
  description: '4 x 8 min at 265-280 W, 4 min easy between.',
  durationMinutes: 75,
  ...overrides,
})

function renderHero(
  props: { day?: TrainingDay; sessions?: TrainingDay[]; date?: string; done?: string[] } = {}
) {
  // `day: undefined` means "the plan has nothing"; omitting it means "the usual one".
  const sessions =
    props.sessions ?? ('day' in props ? (props.day ? [props.day] : []) : [day()])
  render(
    <MemoryRouter>
      <SessionHero
        sessions={sessions}
        date={props.date ?? TODAY}
        doneKeys={new Set(props.done ?? [])}
      />
    </MemoryRouter>
  )
}

beforeEach(() => {
  useAppStore.getState().resetAll()
})

describe('SessionHero', () => {
  it('shows the plan in German in a German interface, from the translations (ai-trainer-ops#121)', () => {
    useAppStore.setState({
      uiLanguage: 'de',
      planTranslations: {
        '4 x 8 min threshold': '4 x 8 min Schwelle',
        '4 x 8 min at 265-280 W, 4 min easy between.': '4 x 8 min bei 265-280 W, dazwischen 4 min locker.',
        'Keep cadence smooth and high': 'Trittfrequenz rund und hoch halten',
        'Raises the power you can hold for an hour.': 'Hebt die Leistung, die du eine Stunde halten kannst.',
      },
    })
    try {
      renderHero({
        day: day({
          keyFocusPoints: ['Keep cadence smooth and high'],
          workoutPurpose: 'Raises the power you can hold for an hour.',
        }),
      })

      expect(screen.getByRole('heading', { name: '4 x 8 min Schwelle' })).toBeInTheDocument()
      expect(screen.getByText('4 x 8 min bei 265-280 W, dazwischen 4 min locker.')).toBeInTheDocument()
      expect(screen.getByText('Trittfrequenz rund und hoch halten')).toBeInTheDocument()
      expect(screen.getByText('Hebt die Leistung, die du eine Stunde halten kannst.')).toBeInTheDocument()
      expect(screen.queryByText(/threshold/)).not.toBeInTheDocument()
    } finally {
      useAppStore.setState({ uiLanguage: 'auto' })
    }
  })

  it('dims the English and says the German follows while it is being written (ai-trainer-ops#271)', () => {
    useAppStore.setState({
      uiLanguage: 'de',
      planTranslationsPending: true,
      planTranslations: { '4 x 8 min threshold': '4 x 8 min Schwelle' },
    })
    try {
      renderHero({ day: day({ workoutPurpose: 'Raises the power you can hold for an hour.' }) })

      // The title has its German; the description and the purpose are on their way.
      expect(screen.getByText('Übersetzung folgt …')).toBeInTheDocument()
      expect(screen.getByRole('heading', { name: '4 x 8 min Schwelle' })).toHaveClass('opacity-60')
      expect(screen.getByText('4 x 8 min at 265-280 W, 4 min easy between.')).toHaveClass('opacity-60')
      expect(screen.getByText('Raises the power you can hold for an hour.').closest('.opacity-60')).not.toBeNull()
    } finally {
      useAppStore.setState({ uiLanguage: 'auto' })
    }
  })

  it('reads as before once every text of the session has its German, or the writes are over', () => {
    useAppStore.setState({
      uiLanguage: 'de',
      planTranslationsPending: true,
      planTranslations: {
        '4 x 8 min threshold': '4 x 8 min Schwelle',
        '4 x 8 min at 265-280 W, 4 min easy between.': '4 x 8 min bei 265-280 W, dazwischen 4 min locker.',
      },
    })
    try {
      renderHero()
      expect(screen.queryByText('Übersetzung folgt …')).not.toBeInTheDocument()
      expect(screen.getByRole('heading', { name: '4 x 8 min Schwelle' })).not.toHaveClass('opacity-60')
    } finally {
      useAppStore.setState({ uiLanguage: 'auto' })
    }
  })

  it('says nothing of a translation in an English interface', () => {
    useAppStore.setState({ planTranslationsPending: true })
    renderHero()

    expect(screen.queryByText('Translation on its way …')).not.toBeInTheDocument()
    expect(screen.getByRole('heading', { name: '4 x 8 min threshold' })).not.toHaveClass('opacity-60')
  })

  it('names the session and what it asks for', () => {
    renderHero({ day: day({ targetPower: { low: 265, high: 280 } }) })

    expect(screen.getByRole('heading', { name: '4 x 8 min threshold' })).toBeInTheDocument()
    expect(screen.getByText(/4 x 8 min at 265-280 W/)).toBeInTheDocument()
    expect(screen.getByText('265–280 W')).toBeInTheDocument()
    expect(screen.getByText('1 h 15 min')).toBeInTheDocument()
  })

  it('shows the instructions without a second click', () => {
    renderHero({
      day: day({
        keyFocusPoints: ['Keep cadence smooth and high'],
        workoutPurpose: 'Raises the power you can hold for an hour.',
      }),
    })

    // "Show details" and its overlay are gone: the card is the details (#634).
    expect(screen.queryByRole('button', { name: /show details/i })).not.toBeInTheDocument()
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(screen.getByText('Keep cadence smooth and high')).toBeInTheDocument()
    expect(screen.getByText('Raises the power you can hold for an hour.')).toBeInTheDocument()
  })

  it('shows the interval breakdown inline', () => {
    renderHero({ day: day({ intervals: [{ duration: 480, power: 270, rest: 240 }] }) })

    expect(screen.getByText('Interval Breakdown')).toBeInTheDocument()
    expect(screen.getByText('8:00')).toBeInTheDocument()
    expect(screen.getByText('270W')).toBeInTheDocument()
  })

  it('states the duration once, not twice', () => {
    // The hero's own summary row replaces WorkoutDetails' plainer one.
    renderHero()

    expect(screen.getAllByText('1 h 15 min')).toHaveLength(1)
  })

  it('offers no way off the card', () => {
    // The card is the session; the workout page is reached from the calendar
    // behind "Calendar" instead.
    renderHero({ day: day({ date: '2026-08-26' }), date: '2026-08-26' })

    expect(screen.queryAllByRole('link')).toHaveLength(0)
    expect(screen.queryByText(/open the full session page/i)).not.toBeInTheDocument()
    expect(screen.queryByText(/review and log this session/i)).not.toBeInTheDocument()
  })

  it('counts a logged ride as done even when the plan day was never ticked', () => {
    renderHero({ day: day({ completed: false }), done: [`${TODAY}#0`] })

    expect(screen.getByText('Done')).toBeInTheDocument()
  })

  it('says which day it is showing', () => {
    renderHero({ day: day({ date: TOMORROW }), date: TOMORROW })

    const weekday = new Date(`${TOMORROW}T00:00:00`).toLocaleDateString(undefined, {
      weekday: 'long',
    })
    expect(screen.getByText(weekday)).toBeInTheDocument()
    expect(screen.queryByText('Today')).not.toBeInTheDocument()
  })

  it('reads "Today" only when it is', () => {
    renderHero()

    expect(screen.getByText('Today')).toBeInTheDocument()
  })

  it('drops the duration on a rest day rather than showing 0 min', () => {
    renderHero({ day: day({ workoutType: 'rest', title: 'Rest day', durationMinutes: 0 }) })

    expect(screen.getByRole('heading', { name: 'Rest day' })).toBeInTheDocument()
    expect(screen.queryByText('0 min')).not.toBeInTheDocument()
  })

  it('names the empty day rather than always blaming today', () => {
    renderHero({ day: undefined, date: TOMORROW })

    const weekday = new Date(`${TOMORROW}T00:00:00`).toLocaleDateString(undefined, {
      weekday: 'long',
    })
    expect(screen.getByText(new RegExp(`no session planned for ${weekday}`, 'i'))).toBeInTheDocument()
  })

  it('says so when the plan has nothing for today', () => {
    renderHero({ day: undefined })

    expect(screen.getByText(/no session planned for today/i)).toBeInTheDocument()
  })

  // -------------------------------------------------------------------------
  // Two-a-days (#645). The redesign took a single TrainingDay, so the caller
  // picked one with `plan.find()` — the pattern #496 removed — and the second
  // session vanished from the dashboard.
  // -------------------------------------------------------------------------

  const morning = day({ slot: 0, title: 'Morning intervals' })
  const evening = day({ slot: 1, title: 'Evening endurance', workoutType: 'endurance' })

  it('shows both sessions of a two-a-day', () => {
    renderHero({ sessions: [morning, evening] })

    expect(screen.getByRole('heading', { name: 'Morning intervals' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Evening endurance' })).toBeInTheDocument()
  })

  it('labels each session so they cannot be confused', () => {
    renderHero({ sessions: [morning, evening] })

    expect(screen.getByText('1/2')).toBeInTheDocument()
    expect(screen.getByText('2/2')).toBeInTheDocument()
  })

  it('does not label a single session as one of several', () => {
    renderHero()

    expect(screen.queryByText('1/1')).not.toBeInTheDocument()
    expect(screen.queryByText(/^1\/\d$/)).not.toBeInTheDocument()
  })

  it('names the day once however many sessions it holds', () => {
    renderHero({ sessions: [morning, evening] })

    expect(screen.getAllByText('Today')).toHaveLength(1)
  })

  it('marks only the session that was actually ridden', () => {
    // One ride on a two-a-day must not tick both off.
    renderHero({ sessions: [morning, evening], done: [`${TODAY}#0`] })

    expect(screen.getAllByText('Done')).toHaveLength(1)
  })

  it('says when the session is not a ride', () => {
    // An "endurance" chip over a planned run reads as a ride, and a ride is
    // then what the athlete goes out and does (#710).
    renderHero({ day: day({ workoutType: 'endurance', sport: 'running' }) })

    expect(screen.getByText('Endurance')).toBeInTheDocument()
    expect(screen.getByText('Running')).toBeInTheDocument()
  })

  it('names a strength session once, as type and sport are the same word (ai-trainer-ops#302)', () => {
    renderHero({ day: day({ workoutType: 'strength', durationMinutes: 45 }) })

    expect(screen.getAllByText('Strength')).toHaveLength(1)
  })

  it('stays silent about cycling, which is what the plan is unless stated', () => {
    renderHero({ day: day({ workoutType: 'endurance' }) })

    expect(screen.queryByText('Cycling')).not.toBeInTheDocument()
  })
})

// ---------------------------------------------------------------------------
// Log it from the card (ai-trainer-ops#52)
// ---------------------------------------------------------------------------

describe('SessionHero — Log it', () => {
  const YESTERDAY = formatLocalDate(addDays(new Date(), -1))

  function renderWithLog(sessions: TrainingDay[], date: string, done: string[] = []) {
    const onLog = vi.fn()
    render(
      <MemoryRouter>
        <SessionHero sessions={sessions} date={date} doneKeys={new Set(done)} onLog={onLog} />
      </MemoryRouter>
    )
    return onLog
  }

  it("offers to log today's session and hands it over", async () => {
    const session = day()
    const onLog = renderWithLog([session], TODAY)
    await userEvent.click(screen.getByRole('button', { name: 'Log it' }))
    expect(onLog).toHaveBeenCalledWith(session)
  })

  it('offers it for a past day too, which is when a session gets logged late', () => {
    renderWithLog([day({ date: YESTERDAY })], YESTERDAY)
    expect(screen.getByRole('button', { name: 'Log it' })).toBeInTheDocument()
  })

  it('does not offer it for a session already done', () => {
    const session = day()
    renderWithLog([session], TODAY, [sessionKey(session)])
    expect(screen.queryByRole('button', { name: /^Log/ })).not.toBeInTheDocument()
  })

  it('does not offer it on a rest day', () => {
    renderWithLog([day({ workoutType: 'rest', durationMinutes: 0 })], TODAY)
    expect(screen.queryByRole('button', { name: /^Log/ })).not.toBeInTheDocument()
  })

  it('does not offer it for a session still to come', () => {
    renderWithLog([day({ date: TOMORROW })], TOMORROW)
    expect(screen.queryByRole('button', { name: /^Log/ })).not.toBeInTheDocument()
  })

  it('names which session on a two-a-day', () => {
    renderWithLog(
      [day({ slot: 0, timeOfDay: 'am' }), day({ slot: 1, timeOfDay: 'pm', workoutType: 'strength' })],
      TODAY
    )
    expect(screen.getByRole('button', { name: 'Log AM' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Log PM' })).toBeInTheDocument()
  })

  it('offers nothing where no one asked it to', () => {
    renderHero()
    expect(screen.queryByRole('button', { name: /^Log/ })).not.toBeInTheDocument()
  })

  it('offers the two thumbs on each planned session (ai-trainer-ops#94, owner 2026-12-04)', () => {
    useAppStore.setState({ authToken: 'tok' })
    renderHero({ sessions: [day({ slot: 0 }), day({ slot: 1, title: 'Easy spin' })] })

    expect(screen.getAllByRole('button', { name: 'Something is off' })).toHaveLength(2)
    expect(screen.getAllByRole('button', { name: 'This session fits' })).toHaveLength(2)
  })
})
