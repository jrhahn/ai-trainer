import type { Language, Translate } from '../i18n'
import { formatNumber } from '../i18n'
import type { RideMetricPoint } from '../store/useAppStore'

/** Whether the meter showed more or less than the truth. */
export type DeviationDirection = 'high' | 'low'

/** The signed deviation from what the athlete typed, or the reason it is not one yet. */
export function signedDeviation(typed: string, direction: DeviationDirection): number | string {
  const amount = Number(typed.replace(',', '.'))
  if (!typed.trim() || !Number.isFinite(amount) || amount <= 0) {
    return 'Enter by how many percent the meter was off.'
  }
  if (direction === 'high' && amount > 100) return 'At most 100 % too much.'
  if (direction === 'low' && amount >= 50) return 'Less than 50 % too little.'
  return direction === 'low' ? -amount : amount
}

/** "showed 18 % too much", "showed 5.5 % too little". */
export function deviationText(deviationPct: number, t: Translate, language: Language): string {
  const amount = formatNumber(Math.abs(deviationPct), language)
  return deviationPct < 0 ? t('showed {amount} % too little', { amount }) : t('showed {amount} % too much', { amount })
}

/** "Power corrected: the meter showed 18 % too much. Measured NP 300 W, counted 254 W."
 *  A correction chosen on the ride says "for this ride only" (ai-trainer-ops#403). */
export function powerCorrectionSentence(
  ride: RideMetricPoint,
  t: Translate,
  language: Language,
): string | null {
  const correction = ride.powerCorrection
  if (!correction) return null
  const how = deviationText(correction.deviationPct, t, language)
  const head =
    ride.powerCorrectionRule === 'ride'
      ? t('Power corrected for this ride only: the meter {how}.', { how })
      : t('Power corrected: the meter {how}.', { how })
  if (correction.rawNormalizedPowerW != null && ride.normalizedPowerW != null) {
    return `${head} ${t('Measured NP {raw} W, counted {value} W.', {
      raw: correction.rawNormalizedPowerW,
      value: ride.normalizedPowerW,
    })}`
  }
  if (correction.rawAvgPowerW != null && ride.avgPowerW != null) {
    return `${head} ${t('Measured average {raw} W, counted {value} W.', {
      raw: correction.rawAvgPowerW,
      value: ride.avgPowerW,
    })}`
  }
  return head
}

/** What the meter measured on the ride: NP, or the average where there is none. */
export function measuredPower(ride: RideMetricPoint): number | null {
  const raw = ride.powerCorrection
  return raw
    ? (raw.rawNormalizedPowerW ?? raw.rawAvgPowerW ?? null)
    : (ride.normalizedPowerW ?? ride.avgPowerW ?? null)
}
