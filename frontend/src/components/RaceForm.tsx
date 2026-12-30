import { useState, type ReactNode } from 'react'
import { useProfile } from '../queries/profile'
import { useRaceActions } from '../hooks/useRaceActions'
import type { RaceEvent } from '../store/useAppStore'
import { DISCIPLINES } from '../utils/raceEvent'
import { useT } from '../i18n'
import { button, chip, formLabel, input, note, unit } from './ui'

const text = (value: number | null | undefined) => (value == null ? '' : String(value))
/** An empty field is "not known", never 0. */
const number = (value: string) => (value.trim() === '' ? null : Number(value))

/**
 * The one form for a race: from the calendar, from "+ Add race", and from the
 * chat's offer (ai-trainer-ops#429).
 *
 * Name and date are asked for, and what sets the race: a distance, or a fixed
 * time ("6 h race"), which then needs that time. Everything else may stay
 * empty. When the button is grey, the line beside it says what is missing.
 */
export default function RaceForm({
  event = null,
  date = '',
  facts,
  hint,
  onSaved,
}: {
  /** The race to change; without it the form adds one. */
  event?: RaceEvent | null
  /** ISO date a new race starts from; the athlete may change it. */
  date?: string
  /** What the athlete already said of a new race in the chat (ai-trainer-ops#432). */
  facts?: Partial<RaceEvent> | null
  hint?: ReactNode
  onSaved: (event: RaceEvent) => void
}) {
  const t = useT()
  const { save: saveRace } = useRaceActions()
  const sports = useProfile()?.sports ?? []
  const known = event ?? facts
  const [form, setForm] = useState({
    name: known?.name ?? '',
    date: event?.date ?? date,
    startTime: known?.startTime ?? '',
    fixedTime: known?.fixedTime ?? false,
    hours: known?.durationMinutes ? String(Number((known.durationMinutes / 60).toFixed(2))) : '',
    distanceKm: text(known?.distanceKm),
    elevationM: text(known?.elevationM),
    discipline: known?.discipline ?? '',
  })
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const set = (change: Partial<typeof form>) => setForm((prev) => ({ ...prev, ...change }))

  const missing = [
    // A race from before the form asked for a name can be corrected without one.
    !form.name.trim() && !(event && !event.name) && 'Name',
    !form.date && 'Date',
    form.fixedTime && !(Number(form.hours) > 0) && 'Duration',
  ].filter((field): field is string => Boolean(field))

  // The athlete's own sports; both when none is known, and always the one the
  // race already has.
  const groups = (['cycling', 'running'] as const).filter(
    (sport) =>
      sports.includes(sport) ||
      form.discipline in DISCIPLINES[sport] ||
      !(sports.includes('cycling') || sports.includes('running')),
  )

  const submit = async () => {
    if (missing.length > 0 || saving) return
    setSaving(true)
    setError(null)
    const hours = number(form.hours)
    const climb = number(form.elevationM)
    try {
      const saved = await saveRace(event?.id ?? null, {
        date: form.date,
        startTime: form.startTime || null,
        name: form.name.trim() || null,
        // 0 in a field that may stay empty means the same as empty.
        distanceKm: number(form.distanceKm) || null,
        elevationM: climb == null ? null : Math.round(climb),
        durationMinutes: hours ? Math.round(hours * 60) : null,
        fixedTime: form.fixedTime,
        discipline: form.discipline || null,
      })
      if (saved) onSaved(saved)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not save race event')
    } finally {
      setSaving(false)
    }
  }

  const measure = (label: string, field: 'hours' | 'distanceKm' | 'elevationM', unitText: string) => (
    <label className={formLabel}>
      {t(label)}
      <div className="relative mt-1.5">
        <input
          type="number"
          inputMode="decimal"
          min="0"
          step={field === 'elevationM' ? '1' : 'any'}
          value={form[field]}
          onChange={(e) => set({ [field]: e.target.value })}
          className={`pr-10 ${input}`}
        />
        <span className={unit}>{unitText}</span>
      </div>
    </label>
  )

  return (
    <form
      className="space-y-4"
      noValidate
      onSubmit={(e) => {
        e.preventDefault()
        void submit()
      }}
    >
      <label className={formLabel}>
        {t('Name')}
        <input
          type="text"
          maxLength={120}
          value={form.name}
          onChange={(e) => set({ name: e.target.value })}
          className={`mt-1.5 ${input}`}
        />
      </label>
      <div className="grid gap-3 min-[360px]:grid-cols-2">
        <label className={formLabel}>
          {t('Date')}
          <input
            type="date"
            value={form.date}
            onChange={(e) => set({ date: e.target.value })}
            className={`mt-1.5 ${input}`}
          />
        </label>
        <label className={formLabel}>
          {t('Start (optional)')}
          <input
            type="time"
            value={form.startTime}
            onChange={(e) => set({ startTime: e.target.value })}
            className={`mt-1.5 ${input}`}
          />
        </label>
      </div>
      <div role="group" aria-label={t('The race goes over')}>
        <p className={formLabel}>{t('The race goes over')}</p>
        <div className="mt-1.5 flex flex-wrap gap-2">
          <button
            type="button"
            aria-pressed={!form.fixedTime}
            onClick={() => set({ fixedTime: false })}
            className={chip(!form.fixedTime)}
          >
            {t('a distance')}
          </button>
          <button
            type="button"
            aria-pressed={form.fixedTime}
            onClick={() => set({ fixedTime: true })}
            className={chip(form.fixedTime)}
          >
            {t('a fixed time')}
          </button>
        </div>
      </div>
      <div className="grid grid-cols-2 items-end gap-3">
        {form.fixedTime ? (
          <>
            {measure('Duration', 'hours', 'h')}
            {measure('Climb (optional)', 'elevationM', 'm')}
          </>
        ) : (
          <>
            {measure('Distance (optional)', 'distanceKm', 'km')}
            {measure('Climb (optional)', 'elevationM', 'm')}
            {measure('Expected time (optional)', 'hours', 'h')}
          </>
        )}
        {form.fixedTime && measure('Expected distance (optional)', 'distanceKm', 'km')}
        <label className={formLabel}>
          {t('Discipline (optional)')}
          <select
            value={form.discipline}
            onChange={(e) => set({ discipline: e.target.value })}
            className={`mt-1.5 ${input}`}
          >
            <option value="">{t('Not given')}</option>
            {groups.map((sport) => (
              <optgroup key={sport} label={t(sport === 'cycling' ? 'Cycling' : 'Running')}>
                {Object.entries(DISCIPLINES[sport]).map(([value, label]) => (
                  <option key={value} value={value}>
                    {t(label)}
                  </option>
                ))}
              </optgroup>
            ))}
          </select>
        </label>
      </div>
      {hint && <p className="text-sm text-gray-500">{hint}</p>}
      {error && (
        <p role="alert" className={note(false)}>
          {t(error)}
        </p>
      )}
      <div className="flex items-center justify-end gap-3">
        {missing.length > 0 && (
          <p className={note(true)}>
            {t('Still missing: {fields}', { fields: missing.map((field) => t(field)).join(', ') })}
          </p>
        )}
        <button type="submit" disabled={missing.length > 0 || saving} className={button}>
          {event ? t('Save race') : t('Add race')}
        </button>
      </div>
    </form>
  )
}
