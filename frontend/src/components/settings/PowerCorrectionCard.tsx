import { useState, type FormEvent } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Pencil, Trash2 } from 'lucide-react'
import { useShallow } from 'zustand/shallow'
import { useAuthToken } from '../../hooks/useAuthToken'
import { useSaveStatus } from '../../hooks/useSaveStatus'
import { formatNumber, localeTag, useLanguage, useT, type Language } from '../../i18n'
import {
  EFFICIENCY_FACTOR_QUERY_KEY,
  PERFORMANCE_MODEL_QUERY_KEY,
  POWER_CORRECTIONS_QUERY_KEY,
} from '../../queries/keys'
import {
  createPowerCorrection,
  deletePowerCorrection,
  fetchPowerCorrections,
  truePower,
  updatePowerCorrection,
  type PowerCorrectionRideKind,
  type PowerMeterCorrection,
  type PowerMeterCorrectionInput,
} from '../../services/powerCorrections'
import { fetchMetricsHistory, fetchRideMetricsHistory } from '../../services/user'
import { useAppStore } from '../../store/useAppStore'
import SaveStatus from '../SaveStatus'
import { button, card, cardTitle, chip, formLabel, iconButton, iconDeleteButton, input, note } from '../ui'

/** The example a deviation is shown on: what 300 W measured counts as. */
const EXAMPLE_WATTS = 300

const KIND_LABEL: Record<PowerCorrectionRideKind, string> = {
  mountain_bike: 'Mountain bike',
  other_bike: 'Other bikes (road, gravel, indoor)',
}

type Direction = 'high' | 'low'

interface Draft {
  rideKind: PowerCorrectionRideKind
  startDate: string
  endDate: string
  amount: string
  direction: Direction
}

const EMPTY: Draft = { rideKind: 'mountain_bike', startDate: '', endDate: '', amount: '', direction: 'high' }

function draftFrom(entry: PowerMeterCorrection): Draft {
  return {
    rideKind: entry.rideKind === 'other_bike' ? 'other_bike' : 'mountain_bike',
    startDate: entry.startDate ?? '',
    endDate: entry.endDate,
    amount: String(Math.abs(entry.deviationPct)),
    direction: entry.deviationPct < 0 ? 'low' : 'high',
  }
}

/** The signed deviation of a draft, or the reason it is not one yet. */
function draftDeviation(draft: Draft): number | string {
  const amount = Number(draft.amount.replace(',', '.'))
  if (!draft.amount.trim() || !Number.isFinite(amount) || amount <= 0) {
    return 'Enter by how many percent the meter was off.'
  }
  if (draft.direction === 'high' && amount > 100) return 'At most 100 % too much.'
  if (draft.direction === 'low' && amount >= 50) return 'Less than 50 % too little.'
  return draft.direction === 'low' ? -amount : amount
}

function inputFrom(draft: Draft, deviationPct: number): PowerMeterCorrectionInput {
  return {
    rideKind: draft.rideKind,
    startDate: draft.startDate || null,
    endDate: draft.endDate,
    deviationPct,
  }
}

function formatDay(iso: string, language: Language): string {
  const [year, month, day] = iso.split('-').map(Number)
  return new Date(year, month - 1, day).toLocaleDateString(localeTag(language), {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
  })
}

/** Settings → Activities, expert mode: periods in which the power meter read
 *  wrong (ai-trainer-ops#399). Saving one derives the rides it covers again,
 *  and with them the load, the fitness, the FTP estimate and the Efficiency
 *  Factor; what the meter measured stays stored. */
export default function PowerCorrectionCard() {
  const t = useT()
  const language = useLanguage()
  const authToken = useAuthToken()
  const queryClient = useQueryClient()
  const { setRideMetricsHistory, setMetricsHistory } = useAppStore(
    useShallow((s) => ({
      setRideMetricsHistory: s.setRideMetricsHistory,
      setMetricsHistory: s.setMetricsHistory,
    })),
  )
  const status = useSaveStatus()
  const [editing, setEditing] = useState<string | 'new' | null>(null)
  const [draft, setDraft] = useState<Draft>(EMPTY)
  const [recomputed, setRecomputed] = useState<number | null>(null)

  const { data: corrections = [], isLoading } = useQuery({
    queryKey: [POWER_CORRECTIONS_QUERY_KEY],
    queryFn: () => fetchPowerCorrections(authToken),
    enabled: !!authToken,
  })

  const deviation = draftDeviation(draft)

  /** Send a change, then reload what it changed: the rides and the charts. */
  const send = (change: () => Promise<{ recomputedRides?: number }>) =>
    status.run(async () => {
      const response = await change()
      setRecomputed(response.recomputedRides ?? 0)
      await queryClient.invalidateQueries({ queryKey: [POWER_CORRECTIONS_QUERY_KEY] })
      const [rides, metrics] = await Promise.all([
        fetchRideMetricsHistory(authToken),
        fetchMetricsHistory(authToken),
      ])
      setRideMetricsHistory(rides)
      setMetricsHistory(metrics)
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: [PERFORMANCE_MODEL_QUERY_KEY] }),
        queryClient.invalidateQueries({ queryKey: [EFFICIENCY_FACTOR_QUERY_KEY] }),
      ])
    })

  const save = async (event: FormEvent) => {
    event.preventDefault()
    if (!authToken || editing == null) return
    if (typeof deviation === 'string') return status.fail(deviation)
    if (!draft.endDate) return status.fail('Enter the last day the meter was off.')
    if (draft.startDate && draft.startDate > draft.endDate) {
      return status.fail('The start date must not be after the end date.')
    }
    const body = inputFrom(draft, deviation)
    const saved = await send(() =>
      editing === 'new' ? createPowerCorrection(authToken, body) : updatePowerCorrection(authToken, editing, body),
    )
    if (saved) setEditing(null)
  }

  const remove = async (entry: PowerMeterCorrection) => {
    if (!authToken) return
    if (!window.confirm(t('Delete this correction? The rides it covers count as measured again.'))) return
    await send(() => deletePowerCorrection(authToken, entry.id))
  }

  const open = (target: PowerMeterCorrection | 'new') => {
    status.clearError()
    setRecomputed(null)
    setDraft(target === 'new' ? EMPTY : draftFrom(target))
    setEditing(target === 'new' ? 'new' : target.id)
  }

  const update = (change: Partial<Draft>) => {
    status.clearError()
    setDraft((current) => ({ ...current, ...change }))
  }

  const describe = (entry: PowerMeterCorrection) => {
    const amount = formatNumber(Math.abs(entry.deviationPct), language)
    return entry.deviationPct < 0
      ? t('showed {amount} % too little', { amount })
      : t('showed {amount} % too much', { amount })
  }

  const period = (entry: PowerMeterCorrection) =>
    entry.startDate
      ? t('{from} to {to}', { from: formatDay(entry.startDate, language), to: formatDay(entry.endDate, language) })
      : t('until {to}', { to: formatDay(entry.endDate, language) })

  return (
    <section className={card} aria-labelledby="power-correction-title">
      <h3 id="power-correction-title" className={cardTitle}>
        {t('Power meter correction')}
      </h3>
      <p className="mt-1 text-sm text-gray-500">
        {t(
          'If your power meter read wrong for a while, enter the period here. Every figure made from power is then corrected: load, fitness, the FTP estimate and the Efficiency Factor. What the meter measured stays stored, so you can change or delete an entry at any time.',
        )}
      </p>

      {isLoading ? (
        <p className="mt-4 text-sm text-gray-500">{t('Loading…')}</p>
      ) : corrections.length === 0 ? (
        <p className="mt-4 text-sm text-gray-500">{t('No corrections entered.')}</p>
      ) : (
        <ul className="mt-4 divide-y divide-gray-100" aria-label={t('Power meter corrections')}>
          {corrections.map((entry) => (
            <li key={entry.id} className="flex items-center gap-2 py-2 text-sm text-gray-700">
              <span className="min-w-0 flex-1">
                <span className="font-medium text-gray-900">
                  {t(KIND_LABEL[entry.rideKind === 'other_bike' ? 'other_bike' : 'mountain_bike'])}
                </span>
                {', '}
                {period(entry)}
                {': '}
                {t('the meter {how}', { how: describe(entry) })}
              </span>
              <button
                type="button"
                className={iconButton}
                aria-label={t('Edit the correction {period}', { period: period(entry) })}
                onClick={() => open(entry)}
              >
                <Pencil size={13} aria-hidden="true" />
              </button>
              <button
                type="button"
                className={iconDeleteButton}
                aria-label={t('Delete the correction {period}', { period: period(entry) })}
                onClick={() => void remove(entry)}
              >
                <Trash2 size={13} aria-hidden="true" />
              </button>
            </li>
          ))}
        </ul>
      )}

      {editing == null ? (
        <button type="button" className={`${button} mt-4`} onClick={() => open('new')}>
          {t('Add a correction')}
        </button>
      ) : (
        <form className="mt-4 space-y-4" onSubmit={(event) => void save(event)} noValidate>
          <fieldset>
            <legend className={formLabel}>{t('Which bike')}</legend>
            <div className="mt-1.5 flex flex-wrap gap-2">
              {(Object.keys(KIND_LABEL) as PowerCorrectionRideKind[]).map((kind) => (
                <button
                  key={kind}
                  type="button"
                  className={chip(draft.rideKind === kind)}
                  aria-pressed={draft.rideKind === kind}
                  onClick={() => update({ rideKind: kind })}
                >
                  {t(KIND_LABEL[kind])}
                </button>
              ))}
            </div>
          </fieldset>

          <div className="grid gap-3 sm:grid-cols-2">
            <label className={formLabel}>
              {t('From (optional)')}
              <input
                type="date"
                className={`mt-1 font-normal ${input}`}
                value={draft.startDate}
                max={draft.endDate || undefined}
                onChange={(event) => update({ startDate: event.target.value })}
              />
              <span className="mt-1 block text-sm font-normal text-gray-500">
                {t('Empty: from your first ride.')}
              </span>
            </label>
            <label className={formLabel}>
              {t('Until, including that day')}
              <input
                type="date"
                required
                className={`mt-1 font-normal ${input}`}
                value={draft.endDate}
                min={draft.startDate || undefined}
                onChange={(event) => update({ endDate: event.target.value })}
              />
            </label>
          </div>

          <fieldset>
            <legend className={formLabel}>{t('The power meter showed')}</legend>
            <div className="mt-1.5 flex flex-wrap items-center gap-2">
              <span className="relative w-28">
                <input
                  type="text"
                  inputMode="decimal"
                  className={`${input} pr-8`}
                  aria-label={t('Deviation in percent')}
                  value={draft.amount}
                  onChange={(event) => update({ amount: event.target.value })}
                />
                <span className="pointer-events-none absolute right-3 top-2 text-sm text-gray-500">%</span>
              </span>
              {(['high', 'low'] as Direction[]).map((direction) => (
                <button
                  key={direction}
                  type="button"
                  className={chip(draft.direction === direction)}
                  aria-pressed={draft.direction === direction}
                  onClick={() => update({ direction })}
                >
                  {t(direction === 'high' ? 'too much' : 'too little')}
                </button>
              ))}
            </div>
            {typeof deviation === 'number' && (
              <p className="mt-1.5 text-sm text-gray-500" data-testid="power-correction-example">
                {t('{measured} W measured counts as {corrected} W.', {
                  measured: EXAMPLE_WATTS,
                  corrected: Math.round(truePower(EXAMPLE_WATTS, deviation)),
                })}
              </p>
            )}
          </fieldset>

          <div className="flex flex-wrap items-center gap-2">
            <button type="submit" className={button} disabled={status.state === 'saving'}>
              {t('Save and recalculate')}
            </button>
            <button type="button" className={button} onClick={() => setEditing(null)}>
              {t('Cancel')}
            </button>
          </div>
        </form>
      )}

      <SaveStatus state={status.state} />
      {recomputed != null && status.state !== 'saving' && typeof status.state !== 'object' && (
        <p className={note(true)} role="status">
          {recomputed === 1
            ? t('1 ride recalculated.')
            : t('{count} rides recalculated.', { count: recomputed })}
        </p>
      )}
    </section>
  )
}
