import { useT } from '../i18n'
import { truePower } from '../services/powerCorrections'
import type { DeviationDirection } from '../utils/powerCorrection'
import { chip, formLabel, input } from './ui'

/** "The power meter showed 18 % too much": the amount, the direction, and what
 *  `exampleWatts` measured count as. For a period (ai-trainer-ops#399) and for
 *  one ride (#403). */
export default function DeviationField({
  amount,
  direction,
  deviation,
  exampleWatts,
  onAmount,
  onDirection,
}: {
  amount: string
  direction: DeviationDirection
  /** The signed deviation, or the reason it is not one yet. */
  deviation: number | string
  exampleWatts: number
  onAmount: (amount: string) => void
  onDirection: (direction: DeviationDirection) => void
}) {
  const t = useT()
  return (
    <fieldset>
      <legend className={formLabel}>{t('The power meter showed')}</legend>
      <div className="mt-1.5 flex flex-wrap items-center gap-2">
        <span className="relative w-28">
          <input
            type="text"
            inputMode="decimal"
            className={`${input} pr-8`}
            aria-label={t('Deviation in percent')}
            value={amount}
            onChange={(event) => onAmount(event.target.value)}
          />
          <span className="pointer-events-none absolute right-3 top-2 text-sm text-gray-500">%</span>
        </span>
        {(['high', 'low'] as DeviationDirection[]).map((option) => (
          <button
            key={option}
            type="button"
            className={chip(direction === option)}
            aria-pressed={direction === option}
            onClick={() => onDirection(option)}
          >
            {t(option === 'high' ? 'too much' : 'too little')}
          </button>
        ))}
      </div>
      {typeof deviation === 'number' && (
        <p className="mt-1.5 text-sm text-gray-500" data-testid="power-correction-example">
          {t('{measured} W measured counts as {corrected} W.', {
            measured: exampleWatts,
            corrected: Math.round(truePower(exampleWatts, deviation)),
          })}
        </p>
      )}
    </fieldset>
  )
}
