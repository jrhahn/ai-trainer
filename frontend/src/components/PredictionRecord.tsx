import { useScoredPredictions } from '../hooks/useScoredPredictions'
import { localeTag, useLanguage, useT } from '../i18n'
import { isCheckable, metricValue, predictionClaim, type CheckablePrediction } from '../utils/predictionClaim'
import { parseLocalDate } from '../utils/workout'
import { dotted } from './ui'

const CHECKED = new Set(['correct', 'incorrect', 'unverifiable'])
/** The backend says from how many on; this is only its default. */
const DEFAULT_HIT_RATE_FROM = 20

/**
 * Expert mode: what the coach predicted and what happened (ai-trainer-ops#383).
 *
 * Every row is a prediction the app checked against its own numbers on the due
 * date; the coach never graded one. The hit rate stands above the list only
 * once enough are checked (the backend's `hitRateFrom`, 20): below that, one
 * call moves it by five points or more, and the list says so instead.
 * Calibration figures (Brier, ECE) stay internal.
 */
export default function PredictionRecord() {
  const { data } = useScoredPredictions()
  const t = useT()
  const language = useLanguage()

  const checkable = (data?.predictions ?? []).filter(isCheckable)
  if (!data || checkable.length === 0) return null

  const checked = checkable
    .filter((prediction) => CHECKED.has(prediction.status))
    .sort((a, b) => b.dueDate.localeCompare(a.dueDate))
  const { evaluated, correct, accuracy } = data.accuracy
  const from = data.accuracy.hitRateFrom ?? DEFAULT_HIT_RATE_FROM

  let summary: string
  if (accuracy !== null && accuracy !== undefined) {
    summary = t('{correct} of {checked} checked predictions came true ({percent}%).', {
      correct,
      checked: evaluated,
      percent: Math.round(accuracy * 100),
    })
  } else if (evaluated === 0) {
    summary = t('None checked yet. The hit rate shows from {from} checked predictions on.', { from })
  } else {
    summary = t(
      evaluated === 1
        ? '{checked} prediction checked so far. The hit rate shows from {from} checked predictions on.'
        : '{checked} predictions checked so far. The hit rate shows from {from} checked predictions on.',
      { checked: evaluated, from },
    )
  }

  const outcome = (prediction: CheckablePrediction) => {
    if (prediction.status === 'correct') return { label: t('Hit'), className: 'text-emerald-700' }
    if (prediction.status === 'incorrect') return { label: t('Miss'), className: 'text-red-700' }
    return { label: t('Not checkable'), className: 'text-gray-500' }
  }

  return (
    <section aria-labelledby="prediction-record-heading" className="border-t border-gray-100 pt-5">
      <h3 id="prediction-record-heading" className="text-base font-semibold text-gray-900 mb-1">
        {t('Predicted → what happened')}
      </h3>
      <p className="text-sm text-gray-500 mb-1">
        {t('Each prediction names a number the app computes. On the due date the app checks it, not the coach.')}
      </p>
      <p className="text-sm font-medium text-gray-900 mb-2">{summary}</p>
      {checked.length > 0 && (
        <ul className="divide-y divide-gray-100">
          {checked.map((prediction) => {
            const { label, className } = outcome(prediction)
            const stated = prediction.statedConfidence ?? prediction.confidence
            return (
              <li key={prediction.id} className="py-2.5 text-sm">
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <p className="text-gray-900">{predictionClaim(t, prediction, language)}</p>
                    <p className="text-gray-500 mt-0.5">
                      <span className={dotted}>
                        {parseLocalDate(prediction.dueDate).toLocaleDateString(localeTag(language), {
                          day: 'numeric',
                          month: 'short',
                          year: 'numeric',
                        })}
                      </span>
                      <span className={dotted}>{t('stated {percent}%', { percent: Math.round(stated * 100) })}</span>
                      <span className={dotted}>
                        {typeof prediction.actualValue === 'number'
                          ? t('actual {value}', { value: metricValue(prediction.metric, prediction.actualValue, language) })
                          : t('no value that day')}
                      </span>
                    </p>
                  </div>
                  <span className={`shrink-0 font-medium ${className}`}>{label}</span>
                </div>
              </li>
            )
          })}
        </ul>
      )}
    </section>
  )
}
