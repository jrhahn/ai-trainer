import { useState } from 'react'
import { ChevronDown } from 'lucide-react'
import type { TrainingDay } from '../store/useAppStore'
import { parseLocalDate } from '../utils/workout'
import { formatPlanDuration } from '../utils/planDuration'
import { localeTag, useLanguage, useT } from '../i18n'
import { usePlanText } from '../hooks/usePlanTranslations'
import { cardFrame, textButton } from './ui'
import SessionHero from './SessionHero'
import WeekStrip from './WeekStrip'
import WeekGlance from './WeekGlance'
import WeekProgressLine from './WeekProgressLine'
import { useLocalToday } from '../hooks/usePlanRefreshOnReturn'

/** Today's session in one line over the chat, and the week as seven small
 *  cards (owner, 2026-12-03, ai-trainer-ops#353; cards since 2026-12-14). A
 *  tap opens the day's details and the week to pick a day from; the calendar
 *  and the season are one link further. It replaces the greeting, the session
 *  card and the week strip on the dashboard, so the chat has the screen. */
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
  // Read again when the app comes back: a tab left open over night shows the
  // new day, and over a Sunday night the new week (ai-trainer-ops#391 U10).
  const today = useLocalToday()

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
        <ChevronDown
          size={18}
          aria-hidden="true"
          className={`shrink-0 text-gray-500 transition-transform ${open ? 'rotate-180' : ''}`}
        />
      </button>

      {/* The calendar week so far, for everyone: it counts up and does not
          grade (ai-trainer-ops#391 U1). */}
      <WeekProgressLine plan={plan} />

      {/* The week at a glance while closed: a small card a day, what it holds
          and nothing more; the details open with the bar (owner, 2026-12-14).
          A card opens the bar on its day. */}
      {!open && (
        <WeekGlance
          plan={plan}
          selectedDate={selectedDate}
          onPick={(date) => {
            onSelect(date)
            setOpen(true)
          }}
        />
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
