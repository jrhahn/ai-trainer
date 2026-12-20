import { addDays } from 'date-fns'
import { Check } from 'lucide-react'
import type { TrainingDay } from '../store/useAppStore'
import { sessionsForDate } from '../utils/planSessions'
import { formatLocalDate, parseLocalDate } from '../utils/workout'
import { sessionIcon } from '../utils/sessionIcon'
import { shortSessionLabel } from '../utils/sessionShortLabel'
import { formatPlanDuration, formatPlanDurationShort, planDurationRange } from '../utils/planDuration'
import { localeTag, useLanguage, useT } from '../i18n'

/** Today and the six days after it, as in the week strip (#672). */
const DAYS_SHOWN = 7

/** The week at a glance while the bar is closed: seven small cards, one a day,
 *  each saying what the day holds and nothing more (owner, 2026-12-14: "kurz
 *  und knapp, die Details sieht man nur beim Aufklappen"). A card selects its
 *  day and opens the bar on it.
 *
 *  A phone leaves about 44 px a column, so there a card is the weekday, the
 *  date, the session's icon and its duration ("90′"); from `sm` up the word
 *  joins it ("Bike 90′"). The card's label names everything in full. */
export default function WeekGlance({
  plan,
  selectedDate,
  onPick,
}: {
  plan: TrainingDay[]
  selectedDate: string
  onPick: (date: string) => void
}) {
  const t = useT()
  const language = useLanguage()
  const now = new Date()
  const today = formatLocalDate(now)
  const locale = localeTag(language)

  return (
    <ul data-testid="week-cards" aria-label={t('Your week')} className="mt-3 grid grid-cols-7 gap-1 sm:gap-1.5">
      {Array.from({ length: DAYS_SHOWN }, (_, index) => {
        const date = formatLocalDate(addDays(now, index))
        const day = parseLocalDate(date)
        const sessions = sessionsForDate(plan, date)
        const isToday = date === today
        const isSelected = date === selectedDate
        const rest = sessions.length > 0 && sessions.every((session) => session.workoutType === 'rest')
        const done = sessions.length > 0 && !rest && sessions.every((session) => session.completed)
        const training = sessions.filter((session) => session.workoutType !== 'rest')

        // A two-a-day shows the day's total, as the week strip does.
        const ranges = training.map((session) => planDurationRange(session))
        const duration =
          training.length && ranges.every((range) => range)
            ? formatPlanDurationShort(
                {
                  durationMinMinutes: ranges.reduce((sum, range) => sum + range![0], 0),
                  durationMaxMinutes: ranges.reduce((sum, range) => sum + range![1], 0),
                },
                language,
              )
            : ''
        const word =
          sessions.length === 0
            ? ''
            : rest
              ? t('Rest day')
              : training.length > 1
                ? t('{count} sessions', { count: training.length })
                : t(shortSessionLabel(training[0]))
        const icons = (training.length ? training : sessions).map((session) => sessionIcon(session))

        const label = `${day.toLocaleDateString(locale, { weekday: 'long', day: 'numeric', month: 'long' })}: ${
          sessions.length
            ? sessions
                .map((session) => [t(shortSessionLabel(session)), formatPlanDuration(session, language)].filter(Boolean).join(' '))
                .join('; ')
            : t('nothing planned')
        }${done ? ` (${t('Done')})` : ''}`

        // The selected day in the one accent, as in the strip; rest days quiet.
        const chrome = isSelected
          ? 'border-amber-500 bg-amber-50 text-gray-900'
          : rest || sessions.length === 0
            ? 'border-gray-100 bg-gray-50 text-gray-400 hover:border-gray-300'
            : 'border-gray-200 bg-white text-gray-700 hover:border-gray-300'

        return (
          <li key={date} className="min-w-0">
            <button
              type="button"
              onClick={() => onPick(date)}
              aria-label={label}
              aria-current={isToday ? 'date' : undefined}
              data-testid="week-card"
              className={`flex h-full min-h-[4.5rem] w-full flex-col items-center gap-1 rounded-xl border px-0.5 py-1.5 text-center transition-colors ${chrome}`}
            >
              <span className={`text-[11px] leading-none sm:text-xs ${isToday ? 'font-semibold text-gray-900' : 'text-gray-500'}`}>
                {day.toLocaleDateString(locale, { weekday: 'short' }).slice(0, 2)}{' '}
                <span className="tabular-nums">{day.getDate()}</span>
              </span>
              <span aria-hidden="true" className={`flex h-4 items-center gap-0.5 ${done ? 'text-gray-400' : ''}`}>
                {icons.length === 0 ? (
                  <span className="h-1.5 w-1.5 rounded-full bg-gray-300" />
                ) : (
                  icons.map((Icon, i) => <Icon key={i} size={14} />)
                )}
                {done && <Check size={12} className="text-gray-500" />}
              </span>
              <span aria-hidden="true" className="flex w-full min-w-0 flex-col items-center text-[11px] leading-tight sm:text-xs">
                {/* On a phone the icon says the sport and the duration fits
                    under it; a day without a duration keeps its word. */}
                {/* Two lines, broken at a hyphen: "Ruhetag" read "Ruh…" on one
                    (ai-trainer-ops#391 U2/U3). */}
                {word && (
                  <span className={`${duration ? 'max-sm:hidden ' : ''}line-clamp-2 w-full break-normal hyphens-auto`}>
                    {word}
                  </span>
                )}
                {duration && <span className="tabular-nums">{duration}</span>}
              </span>
            </button>
          </li>
        )
      })}
    </ul>
  )
}
