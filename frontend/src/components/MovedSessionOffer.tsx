import { useState } from 'react'
import { useShallow } from 'zustand/shallow'
import { useAppStore } from '../store/useAppStore'
import { setPlan } from '../queries/plan'
import { chip, note, textButton } from './ui'
import { answerMovedSession, fetchRideMetricsHistory, fetchTrainingPlan } from '../services/user'
import type { RideMetricPoint } from '../store/useAppStore'
import { localeTag, useLanguage, useT } from '../i18n'
import { usePlanText } from '../hooks/usePlanTranslations'
import { parseLocalDate } from '../utils/workout'

/**
 * The offer under a ride that was a session planned on a nearby day
 * (ai-trainer-ops#391 C6): "Looks like your session from Wednesday – count it
 * as done?"
 *
 * The athlete rode Wednesday's session on Tuesday, a rest day, and the ride
 * stayed unmatched. The backend now notices such a ride and says which session
 * it was; this asks. Nothing moves without the tap. Accepting moves the session
 * to the ride's day, the two days trading places, and the ride is rated against
 * it; dismissing ends the offer for this ride.
 *
 * Renders nothing unless the ride has an offer, so a normal row costs nothing.
 * Part of the ride's row, in its text: no box, no icons (owner's review,
 * 2026-10-24).
 */
export default function MovedSessionOffer({ ride }: { ride: RideMetricPoint }) {
  const { authToken, updateRideMetric, setRideMetricsHistory } = useAppStore(
    useShallow((s) => ({
      authToken: s.authToken,
      updateRideMetric: s.updateRideMetric,
      setRideMetricsHistory: s.setRideMetricsHistory,
    }))
  )
  const [pending, setPending] = useState(false)
  const [failed, setFailed] = useState<'gone' | 'error' | null>(null)
  const [moved, setMoved] = useState(false)
  const t = useT()
  const language = useLanguage()
  const planText = usePlanText()

  const offer = ride.movedSessionOffer
  const weekday = (iso: string) =>
    parseLocalDate(iso).toLocaleDateString(localeTag(language), { weekday: 'long' })

  // Plain state rather than react-query, as in AmbiguousMatchResolver: a
  // one-shot action under every screen that shows an activity row.
  const answer = async (accept: boolean) => {
    if (!authToken || !offer || pending) return
    setPending(true)
    setFailed(null)
    try {
      const result = await answerMovedSession(authToken, ride, offer, accept)
      if (!accept) {
        updateRideMetric(result.ride)
        return
      }
      setMoved(true)
      // The move changed two plan days and may change another ride's match:
      // read both again rather than patching them here.
      const [rides, plan] = await Promise.all([
        fetchRideMetricsHistory(authToken),
        fetchTrainingPlan(authToken),
      ])
      setRideMetricsHistory(rides)
      setPlan(plan)
    } catch (error) {
      const status = (error as { status?: number }).status
      setFailed(status === 409 ? 'gone' : 'error')
    } finally {
      setPending(false)
    }
  }

  if (moved) {
    return (
      <p data-testid="moved-session-done" className={`mt-2 ${note(true)}`}>
        {t('Counted. Your plan now has this session on {day}.', { day: weekday(ride.activityDate) })}
      </p>
    )
  }
  if (!offer || !authToken) return null

  const fromDay = weekday(offer.fromDate)
  const title = planText(offer.title ?? null) || (offer.workoutType ? t(offer.workoutType) : null)

  return (
    <div data-testid="moved-session-offer" className="mt-2 text-sm">
      <p className="font-medium text-gray-900">
        {t('Looks like your session from {day} – count it as done?', { day: fromDay })}
      </p>
      <p className="text-gray-500">
        {title ? `${title}. ` : ''}
        {offer.swappedTitle
          ? t('“{title}” moves to {day} instead.', {
              title: planText(offer.swappedTitle) || offer.swappedTitle,
              day: fromDay,
            })
          : t('{day} becomes a rest day instead.', { day: fromDay })}
      </p>
      <div className="mt-2 flex flex-wrap items-center gap-3">
        <button
          type="button"
          disabled={pending}
          onClick={() => void answer(true)}
          className={`${chip(false)} disabled:opacity-50`}
        >
          {t('Yes, count it')}
        </button>
        <button type="button" disabled={pending} onClick={() => void answer(false)} className={textButton}>
          {t('No, it was something else')}
        </button>
      </div>
      {pending && <p className={`mt-2 ${note(true)}`}>{t('Saving…')}</p>}
      {failed === 'gone' && (
        <p className={`mt-2 ${note(false)}`}>
          {t('Your plan has changed since, so nothing was moved.')}
        </p>
      )}
      {failed === 'error' && (
        <p className={`mt-2 ${note(false)}`}>{t('Could not save that. Try again in a moment.')}</p>
      )}
    </div>
  )
}
