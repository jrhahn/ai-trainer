import type { Language } from '../i18n'
import { formatHourRange, formatMinuteRange } from './duration'

/**
 * Planned-duration helpers for training days (#368).
 *
 * A planned activity may prescribe a duration *window* (e.g. 2.5–3h endurance)
 * via durationMinMinutes / durationMaxMinutes instead of a single durationMinutes.
 * A single value is simply the degenerate window where min === max. These helpers
 * give a consistent read/display/scoring view over either shape.
 */

export interface PlanDurationFields {
  durationMinutes?: number | null
  durationMinMinutes?: number | null
  durationMaxMinutes?: number | null
}

function positive(value: number | null | undefined): number | undefined {
  return typeof value === 'number' && value > 0 ? value : undefined
}

/**
 * The planned duration window `[lo, hi]` in minutes, or null when the day has
 * no usable duration (e.g. a rest day). A missing bound falls back to the
 * scalar `durationMinutes`, so a single-value day reads back as `[v, v]`.
 */
export function planDurationRange(day: PlanDurationFields | null | undefined): [number, number] | null {
  if (!day) return null
  const min = positive(day.durationMinMinutes)
  const max = positive(day.durationMaxMinutes)
  const scalar = positive(day.durationMinutes)
  const lo = min ?? scalar ?? max
  const hi = max ?? scalar ?? min
  if (lo === undefined || hi === undefined) return null
  return lo <= hi ? [lo, hi] : [hi, lo]
}

/**
 * Human-readable planned duration, in the app's one format (utils/duration):
 * "3 h" / "45 min" / "1 h 30 min" for a single value, or a window like
 * "2,5–3 h" (German) / "2.5–3 h" (English) or "50–70 min". Empty when unknown.
 */
export function formatPlanDuration(
  day: PlanDurationFields | null | undefined,
  language: Language = 'en'
): string {
  const range = planDurationRange(day)
  if (!range) return ''
  return formatMinuteRange(range[0], range[1], language)
}

/**
 * The planned minutes to compare an actual session against: an actual inside
 * the window is on-target (returns the actual, so a ratio-based score is 1.0);
 * otherwise the nearest bound. Falls back to `durationMinutes` when no window.
 */
export function effectivePlannedMinutes(
  day: PlanDurationFields | null | undefined,
  actualSeconds: number,
): number {
  const range = planDurationRange(day)
  if (!range) return positive(day?.durationMinutes) ?? 0
  const [lo, hi] = range
  const actualMinutes = actualSeconds / 60
  if (actualMinutes < lo) return lo
  if (actualMinutes > hi) return hi
  return actualMinutes
}

/**
 * The planned duration as short as it goes, for the week's day cards on a
 * phone, where a column is about 44 px wide. The same units as everywhere else
 * (ai-trainer-ops#391 U2): minutes up to two hours ("90 min", "45–60 min"),
 * hours with one decimal beyond ("2,5 h", "2–3 h"). Empty when there is none.
 */
export function formatPlanDurationShort(
  day: PlanDurationFields | null | undefined,
  language: Language = 'en',
): string {
  const range = planDurationRange(day)
  if (!range) return ''
  const [lo, hi] = range
  if (hi < 120) return lo === hi ? `${lo} min` : `${lo}–${hi} min`
  return formatHourRange(lo / 60, hi / 60, language)
}
