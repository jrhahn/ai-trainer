import { useProfile } from '../queries/profile'
import { useT } from '../i18n'
import type { TrainingDay } from '../types/domain'
import { isCyclingSession } from '../utils/planSport'

/** A session's heart rate as every view shows it, or null without one. Worked
 *  out from fixed shares of the maximum it is only a rough guide, and says so
 *  (ai-trainer-ops#449). */
export function useHeartRateTarget(): (day: TrainingDay) => string | null {
  const t = useT()
  const zones = useProfile()?.heartRateZones
  return (day) => {
    if (!day.targetHeartRate) return null
    const { low, high } = day.targetHeartRate
    const rough = zones?.source === 'max_hr' && !zones.ownStated && isCyclingSession(day)
    return rough ? t('{low}–{high} bpm (rough)', { low, high }) : t('{low}–{high} bpm', { low, high })
  }
}
