import { useId } from 'react'
import type { TrainingDay } from '../store/useAppStore'
import { useAppStore } from '../store/useAppStore'
import { useLanguage, useT } from '../i18n'
import { formatMinuteRange, formatMinutes } from '../utils/duration'
import { weekProgress } from '../utils/weekProgress'
import { formatLocalDate } from '../utils/workout'

/**
 * "This week 3 h 10 min of 5 h · 2 of 4 sessions", for every athlete
 * (ai-trainer-ops#391 U1). Without expert mode the per-ride rating was the only
 * feedback, and it measures how closely a ride followed the plan. This line only
 * counts up as the rides come in: no grade, no warning past the plan.
 *
 * It reads the plan and the activities the dashboard already holds, so it moves
 * whenever either list is refreshed: a logged session, an added activity, a sync,
 * a changed plan.
 *
 * A week without a planned session shows the time done, and nothing while there
 * is none: an empty "0 min" would only ask what is missing.
 */
export default function WeekProgressLine({ plan }: { plan: TrainingDay[] }) {
  const t = useT()
  const language = useLanguage()
  const rides = useAppStore((s) => s.rideMetricsHistory)
  const id = useId()
  const today = formatLocalDate(new Date())
  const { doneMinutes, plannedMinutes, plannedSessions, doneSessions } = weekProgress(plan, rides, today)
  const [plannedLo, plannedHi] = plannedMinutes

  if (plannedSessions === 0 && doneMinutes < 1) return null

  const done = formatMinutes(doneMinutes)
  const time =
    plannedHi > 0
      ? t('{done} of {planned}', {
          done,
          planned: plannedLo === plannedHi ? formatMinutes(plannedHi) : formatMinuteRange(plannedLo, plannedHi, language),
        })
      : done
  const sessions =
    plannedSessions > 0
      ? t(plannedSessions === 1 ? '{count} of {total} session' : '{count} of {total} sessions', {
          count: doneSessions,
          total: plannedSessions,
        })
      : ''
  // The bar fills to the lower end of a planned window: inside it the week is
  // as planned, as a ride inside its window is on target (planDuration.ts).
  const percent = plannedLo > 0 ? Math.min(100, Math.round((doneMinutes / plannedLo) * 100)) : null

  return (
    <div data-testid="week-progress" className="mt-2">
      {/* One text node, read as one sentence. */}
      <p id={id} className="text-xs tabular-nums text-gray-600">
        {[`${t('This week')} ${time}`, sessions].filter(Boolean).join(' · ')}
      </p>
      {percent !== null && (
        <div
          role="progressbar"
          aria-labelledby={id}
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={percent}
          className="mt-1 h-1 w-full overflow-hidden rounded-full bg-gray-100"
        >
          <div className="h-full rounded-full bg-amber-400" style={{ width: `${percent}%` }} />
        </div>
      )}
    </div>
  )
}
