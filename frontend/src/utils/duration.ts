import { formatNumber, type Language } from '../i18n'

/**
 * The one way the app writes a duration (ai-trainer-ops#391 U2).
 *
 * Durations used to appear in five spellings: "1h 30m", "1 h 30 min", "2.5–3h",
 * "45m" and "90′". Now every duration is hours and minutes with a space before
 * the unit, in both languages: "45 min", "2 h", "1 h 30 min". A window of whole
 * hours reads "2,5–3 h" in German and "2.5–3 h" in English: the decimal mark is
 * the interface language's.
 */

/** Minutes as "0 min", "45 min", "2 h" or "1 h 30 min", the same in both
 *  languages. Rounds to the minute. */
export function formatMinutes(minutes: number): string {
  const total = Math.max(0, Math.round(minutes))
  if (total < 60) return `${total} min`
  const hours = Math.floor(total / 60)
  const rest = total % 60
  return rest === 0 ? `${hours} h` : `${hours} h ${rest} min`
}

/** A recorded duration in seconds; empty when there is none. */
export function formatSeconds(seconds: number | null | undefined): string {
  if (!seconds || seconds <= 0) return ''
  return formatMinutes(seconds / 60)
}

/** Hours with at most `digits` decimals, in the language's decimal mark: 150 → "2,5". */
export function hoursNumber(minutes: number, language: Language, digits = 2): string {
  return formatNumber(minutes / 60, language, digits)
}

/**
 * A window of minutes: "45–60 min" up to the hour, "2,5–3 h" when both ends are
 * an hour or more, "50 min–1 h 30 min" across it. One value when both ends meet.
 */
export function formatMinuteRange(lo: number, hi: number, language: Language): string {
  if (lo === hi) return formatMinutes(lo)
  if (lo >= 60 && hi >= 60) return `${hoursNumber(lo, language)}–${hoursNumber(hi, language)} h`
  // A window ending at the hour stays in minutes: "45–60 min", not "45 min–1 h".
  if (lo < 60 && hi <= 60) return `${Math.round(lo)}–${Math.round(hi)} min`
  return `${formatMinutes(lo)}–${formatMinutes(hi)}`
}

/** A window of hours, such as a week's target: "3–3,5 h", or "4 h" for one value. */
export function formatHourRange(lo: number, hi: number, language: Language): string {
  const low = formatNumber(lo, language, 1)
  const high = formatNumber(hi, language, 1)
  return low === high ? `${high} h` : `${low}–${high} h`
}
