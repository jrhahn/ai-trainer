import { useState } from 'react'
import { addDays } from 'date-fns'
import { ChevronDown, ChevronUp } from 'lucide-react'
import type { TrainingDay } from '../store/useAppStore'
import { sessionsForDate } from '../utils/planSessions'
import { formatLocalDate, parseLocalDate } from '../utils/workout'
import { formatPlanDuration } from '../utils/planDuration'
import { localeTag, useLanguage, useT } from '../i18n'
import { usePlanText } from '../hooks/usePlanTranslations'
import { cardFrame, textButton } from './ui'
import SessionHero from './SessionHero'
import WeekStrip from './WeekStrip'

const DAYS_SHOWN = 7

/** Today's session in one line over the chat, and the week as seven bars
 *  (owner, 2026-12-03, ai-trainer-ops#353). A tap opens the day's details and
 *  the week to pick a day from; the calendar and the season are one link
 *  further. It replaces the greeting, the session card and the week strip on
 *  the dashboard, so the chat has the screen. */
export default function TodayBar({
  plan,
  selectedDate,
  onSelect,
  selectedSessions,
  doneKeys,
  onLog,
  onOpenOverview,
}: {
  plan: TrainingDay[]
  selectedDate: string
  onSelect: (date: string) => void
  selectedSessions: TrainingDay[]
  doneKeys: Set<string>
  onLog: (session: TrainingDay) => void
  onOpenOverview: () => void
}) {
  const t = useT()
  const language = useLanguage()
  const planText = usePlanText()
  const [open, setOpen] = useState(false)
  const now = new Date()
  const today = formatLocalDate(now)

  const weekday = parseLocalDate(selectedDate).toLocaleDateString(localeTag(language), { weekday: 'long' })
  const when = selectedDate === today ? `${t('Today')} · ${weekday}` : weekday
  const summary = selectedSessions.length
    ? selectedSessions
        .map((session) =>
          session.workoutType === 'rest'
            ? planText(session.title)
            : [planText(session.title), formatPlanDuration(session, language)].filter(Boolean).join(' · '),
        )
        .join(' + ')
    : t('nothing planned')

  const week = Array.from({ length: DAYS_SHOWN }, (_, index) => {
    const date = formatLocalDate(addDays(now, index))
    const sessions = sessionsForDate(plan, date)
    const rest = sessions.length === 0 || sessions.every((session) => session.workoutType === 'rest')
    const done = sessions.length > 0 && sessions.every((session) => session.completed)
    return { date, rest, done }
  })

  return (
    <section data-testid="today-bar" className={`${cardFrame} shrink-0 px-4 py-3`}>
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        aria-expanded={open}
        aria-controls="today-bar-details"
        className="flex w-full items-center justify-between gap-3 text-left"
      >
        <span className="min-w-0">
          <span className="block text-xs text-gray-500">{when}</span>
          <span className="block truncate font-semibold text-gray-900">{summary}</span>
        </span>
        {open ? (
          <ChevronUp size={18} aria-hidden="true" className="shrink-0 text-gray-500" />
        ) : (
          <ChevronDown size={18} aria-hidden="true" className="shrink-0 text-gray-500" />
        )}
      </button>

      {/* The week at a glance: today amber, training days grey, rest days
          light. Decoration: the strip below names every day. */}
      {!open && (
        <div aria-hidden="true" data-testid="week-bars" className="mt-2 grid grid-cols-7 gap-1.5">
          {week.map(({ date, rest, done }) => (
            <span key={date} className="flex flex-col items-center gap-1">
              <span className={`text-[11px] ${date === today ? 'font-semibold text-gray-900' : 'text-gray-500'}`}>
                {parseLocalDate(date).toLocaleDateString(localeTag(language), { weekday: 'short' }).slice(0, 2)}
              </span>
              <span
                className={`h-1.5 w-full rounded-full ${
                  date === selectedDate ? 'bg-amber-500' : done ? 'bg-gray-500' : rest ? 'bg-gray-200' : 'bg-gray-400'
                }`}
              />
            </span>
          ))}
        </div>
      )}

      {open && (
        <div id="today-bar-details" className="mt-3 max-h-[55dvh] space-y-4 overflow-y-auto">
          <WeekStrip plan={plan} selectedDate={selectedDate} onSelect={onSelect} />
          <SessionHero sessions={selectedSessions} date={selectedDate} doneKeys={doneKeys} onLog={onLog} bare />
          <button type="button" onClick={onOpenOverview} className={textButton}>
            {t('Calendar & season')}
          </button>
        </div>
      )}
    </section>
  )
}
