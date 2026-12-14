import { useScoredPredictions } from '../hooks/useScoredPredictions'
import { useLanguage, useT } from '../i18n'
import { isCheckable, metricValue, predictionClaim } from '../utils/predictionClaim'
import { textButton } from './ui'

/**
 * The coach's hit rate, with the misses one click away (ai-trainer-ops#16).
 *
 * The misses are the point: a hit rate nobody can check is a claim, and the
 * wrong calls are what make the right ones believable. So they are listed with
 * what the app measured instead, not summarised away.
 *
 * Only predictions the app checked against its own numbers count, and only
 * from 20 of them on (ai-trainer-ops#383): the backend sends no rate before
 * that, and this card stays away until it does. Expert mode lists every
 * checked prediction.
 *
 * Deliberately no confidence figure. Whether `confidence` is a frequency
 * ("0.6 = right 60% of the time") is still undecided (ai-trainer-ops#39 Q4),
 * and a hit rate means the same under either answer.
 *
 * Shares the predictions query key prefix with Settings, so a change there
 * refreshes this card too.
 *
 * A section of the dashboard's "More" card, not a card of its own inside it
 * (owner's review, 2026-10-24: rows, not boxes in boxes).
 */
export default function PredictionScoreboard() {
  const { data } = useScoredPredictions()
  const t = useT()
  const language = useLanguage()

  const accuracy = data?.accuracy
  const rate = accuracy?.accuracy
  if (!data || !accuracy || typeof rate !== 'number') return null

  const misses = data.predictions.filter(isCheckable).filter((p) => p.status === 'incorrect')
  const percent = Math.round(rate * 100)

  return (
    <section aria-labelledby="prediction-scoreboard-heading" className="text-sm">
      <h2 id="prediction-scoreboard-heading" className="font-semibold text-gray-900">
        {t("Your coach's track record")}
      </h2>
      <p className="text-gray-700">
        {t('Your coach made {n} checkable predictions about you.', { n: accuracy.evaluated })}{' '}
        <span className="font-medium text-gray-900">{t('{correct} came true ({percent}%)', { correct: accuracy.correct, percent })}</span>
        {misses.length > 0 ? '.' : t(', none missed so far.')}
      </p>

      {misses.length > 0 && (
        <details className="mt-2">
          <summary className={`cursor-pointer ${textButton}`}>
            {t('The {n} it got wrong', { n: misses.length })}
          </summary>
          <ul className="mt-1 divide-y divide-gray-100">
            {misses.map((miss) => (
              <li key={miss.id} className="py-2">
                <p className="text-gray-900">{predictionClaim(t, miss, language)}</p>
                <p className="text-gray-700">
                  {typeof miss.actualValue === 'number'
                    ? t('What happened instead: {outcome}', {
                        outcome: metricValue(miss.metric, miss.actualValue, language),
                      })
                    : t('What happened instead: {outcome}', { outcome: t('not recorded') })}
                </p>
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  )
}
