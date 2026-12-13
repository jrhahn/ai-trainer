import { formatDecimal, type Language, type Translate } from '../i18n'
import type { AthletePrediction, PredictionComparison, PredictionMetric } from '../services/user'
import { formatPaceFromSeconds } from './pace'

/**
 * A checkable prediction in the athlete's words (ai-trainer-ops#383).
 *
 * The backend stores the claim as one English line too, but that is the key a
 * repeat is found by, not the text to show: the screen builds it from the
 * fields the check reads, so what the athlete sees is what was checked, in
 * their language.
 */

export type CheckablePrediction = AthletePrediction & {
  metric: PredictionMetric
  comparison: PredictionComparison
  targetValue: number
  dueDate: string
}

export function isCheckable(prediction: AthletePrediction): prediction is CheckablePrediction {
  return (
    !!prediction.metric &&
    !!prediction.comparison &&
    typeof prediction.targetValue === 'number' &&
    !!prediction.dueDate
  )
}

function subject(t: Translate, metric: PredictionMetric, sport: string | null | undefined): string {
  switch (metric) {
    case 'ctl':
      if (sport === 'running') return t('Running CTL')
      if (sport === 'walking') return t('Walking CTL')
      return t('Cycling CTL')
    case 'ftp':
      return t('Estimated FTP')
    case 'threshold_pace':
      return t('Threshold pace')
    case 'critical_speed':
      return t('Critical speed')
    case 'weekly_hours':
      return t('Training hours in the 7 days to that date')
  }
}

/** Seconds per km for a speed in m/s: a runner reads a speed as a pace. */
function paceOf(speed: number): number {
  return 1000 / speed
}

/** A metric's value as an athlete reads it: `52.0`, `262 W`, `4:30 /km`, `6.5 h`. */
export function metricValue(metric: PredictionMetric, value: number, language: Language): string {
  switch (metric) {
    case 'ctl':
      return formatDecimal(value, 1, language)
    case 'ftp':
      return `${Math.round(value)} W`
    case 'threshold_pace':
      return `${formatPaceFromSeconds(value)} /km`
    case 'critical_speed':
      return `${formatPaceFromSeconds(paceOf(value))} /km`
    case 'weekly_hours':
      return `${formatDecimal(value, 1, language)} h`
  }
}

/**
 * The claim: "Cycling CTL at least 52.0", "Threshold pace 4:30 /km or faster".
 *
 * A pace is seconds, so "at most 270 s/km" is a claim to be that fast or
 * faster; critical speed is shown as a pace, where "at least" is the faster
 * side. Both read as "or faster" / "or slower" rather than as a number bound.
 */
export function predictionClaim(t: Translate, prediction: CheckablePrediction, language: Language): string {
  const vars = {
    subject: subject(t, prediction.metric, prediction.sport),
    value: metricValue(prediction.metric, prediction.targetValue, language),
  }
  const faster =
    prediction.metric === 'threshold_pace'
      ? prediction.comparison === 'at_most'
      : prediction.metric === 'critical_speed'
        ? prediction.comparison === 'at_least'
        : null
  if (faster === true) return t('{subject} {value} or faster', vars)
  if (faster === false) return t('{subject} {value} or slower', vars)
  return prediction.comparison === 'at_least'
    ? t('{subject} at least {value}', vars)
    : t('{subject} at most {value}', vars)
}
