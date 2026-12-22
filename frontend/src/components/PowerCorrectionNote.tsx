import { useLanguage, useT } from '../i18n'
import { powerCorrectionSentence } from '../utils/powerCorrection'
import { useAppStore } from '../store/useAppStore'
import type { RideMetricPoint } from '../store/useAppStore'

// A ride a power-meter correction covers (ai-trainer-ops#399), in expert mode
// only: its power figures are the corrected ones everywhere, and this says so
// and what the meter measured. Grey text like the load beside it.

/** In a list of rides: "corrected", with the whole sentence on hover. */
export function PowerCorrectionInRow({ ride }: { ride: RideMetricPoint }) {
  const t = useT()
  const language = useLanguage()
  const isExpertMode = useAppStore((s) => s.isExpertMode)
  const sentence = powerCorrectionSentence(ride, t, language)
  if (!isExpertMode || !sentence) return null
  return (
    <span className="shrink-0 text-gray-500" title={sentence}>
      {t('power corrected')}
    </span>
  )
}

/** On the day: the whole sentence. */
export function PowerCorrectionLine({ ride }: { ride: RideMetricPoint }) {
  const t = useT()
  const language = useLanguage()
  const isExpertMode = useAppStore((s) => s.isExpertMode)
  const sentence = powerCorrectionSentence(ride, t, language)
  if (!isExpertMode || !sentence) return null
  return <p className="text-gray-500">{sentence}</p>
}
