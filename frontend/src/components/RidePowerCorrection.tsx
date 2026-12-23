import { useState, type FormEvent } from 'react'
import { useSaveStatus } from '../hooks/useSaveStatus'
import { useLanguage, useT } from '../i18n'
import { chooseRidePowerCorrection, reloadCorrectedRides, type RidePowerRule } from '../services/powerCorrections'
import { useAppStore } from '../store/useAppStore'
import type { RideMetricPoint } from '../store/useAppStore'
import {
  measuredPower,
  powerCorrectionSentence,
  signedDeviation,
  type DeviationDirection,
} from '../utils/powerCorrection'
import DeviationField from './DeviationField'
import SaveStatus from './SaveStatus'
import { button, chip, dotted, formLabel } from './ui'

// The power of one ride on its day, in expert mode only (ai-trainer-ops#403):
// what it was ridden and measured with, which rule its power follows, and the
// choice to correct this ride by itself or not at all.

const RULE_LABEL: Record<RidePowerRule, string> = {
  period: 'As in Settings',
  ride: 'This ride only',
  off: 'Do not correct',
}

const RULE_NOTE: Record<RidePowerRule, string | null> = {
  period: 'If a period in Settings covers this ride, it applies.',
  ride: null,
  off: 'The ride counts as measured, even if a period in Settings covers it.',
}

/** "Bike: … · Power meter: …", as far as intervals.icu names them. */
export function RideEquipmentLine({ ride }: { ride: RideMetricPoint }) {
  const t = useT()
  const isExpertMode = useAppStore((s) => s.isExpertMode)
  const names = [
    ride.equipment?.bike && t('Bike: {name}', { name: ride.equipment.bike }),
    ride.equipment?.powerMeter && t('Power meter: {name}', { name: ride.equipment.powerMeter }),
  ].filter((name): name is string => Boolean(name))
  if (!isExpertMode || names.length === 0) return null
  return (
    <p className="break-words text-gray-500">
      {names.map((name) => (
        <span key={name} className={dotted}>
          {name}
        </span>
      ))}
    </p>
  )
}

/** Which rule applies, in words, and the way to change it. */
export default function RidePowerCorrection({ ride }: { ride: RideMetricPoint }) {
  const t = useT()
  const language = useLanguage()
  const isExpertMode = useAppStore((s) => s.isExpertMode)
  const authToken = useAppStore((s) => s.authToken)
  const status = useSaveStatus()
  const [open, setOpen] = useState(false)
  const [rule, setRule] = useState<RidePowerRule>('ride')
  const [amount, setAmount] = useState('')
  const [direction, setDirection] = useState<DeviationDirection>('high')

  if (!isExpertMode || !ride.powerCorrectable) return null

  const applied = ride.powerCorrectionRule ?? null
  const corrected = powerCorrectionSentence(ride, t, language)
  const sentence =
    applied === 'off'
      ? t('Power correction switched off for this ride: the power counts as measured.')
      : corrected
        ? applied === 'period'
          ? `${corrected} ${t('This comes from a period in Settings.')}`
          : corrected
        : t('Power not corrected: it counts as measured.')

  const start = () => {
    const own = applied === 'ride' ? ride.powerCorrection?.deviationPct : undefined
    status.clearError()
    setRule(applied ?? 'ride')
    setAmount(own != null ? String(Math.abs(own)) : '')
    setDirection(own != null && own < 0 ? 'low' : 'high')
    setOpen(true)
  }

  const choose = (next: RidePowerRule) => {
    status.clearError()
    setRule(next)
  }

  const deviation = signedDeviation(amount, direction)

  const save = async (event: FormEvent) => {
    event.preventDefault()
    if (!authToken || status.state === 'saving') return
    if (rule === 'ride' && typeof deviation === 'string') return status.fail(deviation)
    const saved = await status.run(async () => {
      await chooseRidePowerCorrection(authToken, ride, rule, typeof deviation === 'number' ? deviation : null)
      await reloadCorrectedRides(authToken)
    })
    if (saved) setOpen(false)
  }

  const action = applied ? t('Change the correction') : t('Correct the power')
  return (
    <div>
      <p className="text-gray-500">{sentence}</p>
      {!open ? (
        <button
          type="button"
          className={`${button} mt-2`}
          // Several rides on one day: which one belongs in the name.
          aria-label={`${action}: ${ride.activityName ?? t('Activity')}`}
          onClick={start}
        >
          {action}
        </button>
      ) : (
        <form className="mt-2 space-y-3 pb-1" onSubmit={(event) => void save(event)} noValidate>
          <fieldset>
            <legend className={formLabel}>{t('Power correction for this ride')}</legend>
            <div className="mt-1.5 flex flex-wrap gap-2">
              {(Object.keys(RULE_LABEL) as RidePowerRule[]).map((option) => (
                <button
                  key={option}
                  type="button"
                  className={chip(rule === option)}
                  aria-pressed={rule === option}
                  onClick={() => choose(option)}
                >
                  {t(RULE_LABEL[option])}
                </button>
              ))}
            </div>
            {RULE_NOTE[rule] && <p className="mt-1.5 text-gray-500">{t(RULE_NOTE[rule])}</p>}
          </fieldset>
          {rule === 'ride' && (
            <DeviationField
              amount={amount}
              direction={direction}
              deviation={deviation}
              exampleWatts={measuredPower(ride) ?? 300}
              onAmount={(next) => {
                status.clearError()
                setAmount(next)
              }}
              onDirection={(next) => {
                status.clearError()
                setDirection(next)
              }}
            />
          )}
          <div className="flex flex-wrap items-center gap-2">
            <button type="submit" className={button} disabled={status.state === 'saving'}>
              {t('Save and recalculate')}
            </button>
            <button type="button" className={button} onClick={() => setOpen(false)}>
              {t('Cancel')}
            </button>
          </div>
        </form>
      )}
      {(open || typeof status.state !== 'object') && <SaveStatus state={status.state} />}
    </div>
  )
}
