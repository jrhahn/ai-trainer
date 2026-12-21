import { MessageCircle } from 'lucide-react'
import { useLanguage, useT } from '../i18n'
import type { RideMetricPoint } from '../types/domain'
import { explainRating } from '../utils/rideRating'
import { textButton } from './ui'

/**
 * Why a ride got its rating, under the ride (ai-trainer-ops#390): what went
 * well first, then what cost points, how the score is made, and one tip at
 * most. Told from the scorer's own parts, not by the model; the coach is one
 * tap further for anyone who wants to talk it over.
 */
export default function RatingExplanation({
  id,
  ride,
  label,
  score,
  expert = false,
  onAskCoach,
}: {
  id: string
  ride: RideMetricPoint
  label: string
  score: number | null
  /** Expert mode: the score and how it is made show too (U11). */
  expert?: boolean
  onAskCoach: () => void
}) {
  const t = useT()
  const language = useLanguage()
  const explanation = explainRating(ride.matchComponents, label, score, ride.labelOverride, t, language, expert)
  return (
    <div
      id={id}
      data-testid="rating-explanation"
      className="mt-1 space-y-1 border-l border-gray-200 pl-3 text-gray-700 sm:ml-26"
    >
      <p className="font-medium text-gray-900">{explanation.heading}</p>
      {explanation.override && <p className="text-gray-500">{explanation.override}</p>}
      {explanation.good.map((line) => (
        <p key={line}>{line}</p>
      ))}
      {explanation.deviations.map((line) => (
        <p key={line}>{line}</p>
      ))}
      {explanation.composition && <p className="text-gray-500">{explanation.composition}</p>}
      {explanation.tip && <p>{explanation.tip}</p>}
      <button type="button" onClick={onAskCoach} className={`${textButton} inline-flex items-center gap-1`}>
        <MessageCircle size={12} aria-hidden="true" />
        {t('Ask the coach about it')}
      </button>
    </div>
  )
}
