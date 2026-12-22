import type { Language, Translate } from '../i18n'
import { formatNumber } from '../i18n'
import type { RideMetricPoint } from '../store/useAppStore'

/** "Power corrected: the meter showed 18 % too much. Measured NP 300 W, counted 254 W." */
export function powerCorrectionSentence(
  ride: RideMetricPoint,
  t: Translate,
  language: Language,
): string | null {
  const correction = ride.powerCorrection
  if (!correction) return null
  const amount = formatNumber(Math.abs(correction.deviationPct), language)
  const how =
    correction.deviationPct < 0
      ? t('showed {amount} % too little', { amount })
      : t('showed {amount} % too much', { amount })
  const head = t('Power corrected: the meter {how}.', { how })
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
