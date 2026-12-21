import { english, type Language, type Translate } from '../i18n'
import type { RideMetricPoint, TrainingDay } from '../types/domain'
import { planDurationRange } from './planDuration'
import { describePart, ratingWord } from './rideRating'
import { sessionAtSlot, sessionSlot, sessionsForDate } from './planSessions'

/*
 * How a ride compares with its planned session: its rating, and the question
 * to the coach about it. Out of `DashboardPage` (ai-trainer-ops#274).
 *
 * The rating is the backend's: `backend/domain/plan_compliance.py` scores the
 * ride against the session it was matched to and stores the level, and that is
 * what this shows. The copy of the scorer that used to run here for unscored
 * rides is gone (ai-trainer-ops#391 U11): it rated free rides against
 * whatever was planned that day, and knew neither terrain nor rides without
 * power. A ride the backend has not rated has no plan or no data to compare,
 * and shows no rating.
 */

export function planForRide(
  ride: RideMetricPoint,
  trainingPlan: TrainingDay[]
): Partial<TrainingDay> | null {
  const snapshot = ride.matchedPlanSnapshot ?? null
  const sessions = sessionsForDate(trainingPlan, ride.activityDate)

  // A matched ride records the session it chose, slot included — so ask for that
  // session rather than for "the day", which on a two-a-day is the morning one
  // whatever the athlete actually rode (#648).
  if (ride.matchedPlanDate === ride.activityDate) {
    const matched = sessionAtSlot(trainingPlan, ride.activityDate, sessionSlot(snapshot))
    if (matched) return matched
  }

  // Unmatched, one session: nothing to confuse it with.
  if (sessions.length === 1) return sessions[0]

  const snapshotDate = typeof snapshot?.date === 'string' ? snapshot.date : null
  const staleMatchedDate = !!ride.matchedPlanDate && ride.matchedPlanDate !== ride.activityDate
  const staleSnapshotDate = !!snapshotDate && snapshotDate !== ride.activityDate

  // Still worth trying before giving up: a snapshot names one specific session,
  // and it survives the plan day dropping out of the loaded window.
  if (snapshot && !staleMatchedDate && !staleSnapshotDate) {
    return snapshot
  }

  // Two sessions and nothing that says which: we cannot tell, and "planned:
  // Morning intervals" against what may have been the evening ride is worse
  // than saying nothing at all.
  return null
}

export interface RideBadge {
  /** The score behind a computed level; shown in expert mode only. */
  score: number | null
  /** One of the four levels, or null for a ride without a rating. */
  label: string | null
}

/**
 * The rating to render for a ride: an explicit label first, else the level
 * the backend scored. Its score goes with the computed level only; an explicit
 * label has none.
 *
 * A word, not a coloured badge, since the owner's review of 2026-10-24: green,
 * lime, amber, orange, red and blue side by side was the "Kunterbunt" they
 * asked to remove. The card's left edge carries the level very quietly.
 */
export function rideMatchBadge(ride: RideMetricPoint): RideBadge {
  if (ride.labelOverride) return { score: null, label: ride.labelOverride }
  if (ride.matchLabel) return { score: ride.matchScore ?? null, label: ride.matchLabel }
  return { score: null, label: null }
}

/** The athlete's question about a ride against its plan.
 *
 * Sent in the athlete's name, so in the interface's language: the backend reads
 * the reply language off it, and an English prompt made the coach answer, and
 * the summaries after it, in English (ai-trainer-ops#121).
 *
 * With the scorer's parts it carries their verdicts, worded as on the card, so
 * the coach starts from "111 min for 80–100 min planned: 11 min longer" rather
 * than from "111 min" against "1.33–1.67h", which it read as "right around" the
 * window (ai-trainer-ops#390). Durations stay in minutes on both sides.
 */
export function buildMatchCoachPrompt(
  ride: RideMetricPoint,
  plan: Partial<TrainingDay>,
  badge: RideBadge,
  t: Translate = english,
  language: Language = 'en',
  expert = false
): string {
  const rideName = ride.activityName ?? t('my ride')
  const planLabel = plan.title ?? plan.workoutType ?? t('the planned session')
  const label = badge.label ? ratingWord(badge.label, t) : t('no rating')
  // The score only where the athlete sees it: in expert mode (U11).
  const shown = expert && badge.score !== null ? `${label} (${badge.score}%)` : label

  if (ride.matchComponents?.length) {
    const parts = ride.matchComponents.map((c) => describePart(c, t, language)).join(' ')
    return t('How did "{ride}" go against the plan "{plan}"? The app shows "{label}". {parts}', {
      ride: rideName,
      plan: planLabel,
      label: shown,
      parts,
    })
  }

  const actualMin = ride.durationSeconds ? Math.round(ride.durationSeconds / 60) : null
  const actualPower = ride.normalizedPowerW ?? ride.avgPowerW
  const powerName = ride.normalizedPowerW != null ? 'NP' : t('average')

  const actualParts = [
    actualMin ? `${actualMin} min` : null,
    actualPower ? `${Math.round(actualPower)} W ${powerName}` : null,
  ].filter(Boolean).join(', ')

  const window = planDurationRange(plan)
  const planParts = [
    // Minutes, like the actual: "111 min" against "1.33–1.67h" was read as
    // inside the window (ai-trainer-ops#390).
    window ? (window[0] === window[1] ? `${window[0]} min` : `${window[0]}–${window[1]} min`) : null,
    plan.targetPower ? `${plan.targetPower.low}–${plan.targetPower.high} W` : null,
  ].filter(Boolean).join(', ')

  // A question the athlete could have written: it goes out in their name. It
  // carried an instruction to the model ("Treat this as the current app state
  // and do not invent data-quality causes…"), which the athlete then read as
  // their own words (review of 2026-11-01, ai-trainer-ops#338).
  return t(
    'How did "{ride}" go against the plan? I did {actual}; the plan had "{plan}" for {planned}. The app shows "{label}".',
    { ride: rideName, actual: actualParts, plan: planLabel, planned: planParts, label: shown }
  )
}
