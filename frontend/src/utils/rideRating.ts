import type { Language, Translate } from '../i18n'
import type { MatchComponent } from '../types/domain'

/*
 * Why a ride got its rating, told from the scorer's own parts
 * (ai-trainer-ops#390). Asked about a "Solid (85%)", the coach called 111 min
 * against an 80–100 min window "right around" it, named the power figure
 * without saying which one, and gave a 2 % overshoot a paragraph of
 * correction. The parts and their verdicts come from the backend scorer
 * (`matchComponents`); this only puts them into words: what went well first,
 * a deviation inside the tolerance as a neutral note, at most one tip.
 */

/** How a rating colours its card: calm for a good one, nothing for an average
 *  one, a muted amber at most for a weak one, never red (owner, 2026-12-20:
 *  "sehr dezent … sonst demotiviert es"). */
export type RatingTone = 'positive' | 'neutral' | 'weak'

const POSITIVE_LABELS = new Set(['Perfect', 'Solid', 'Done', 'OK'])
const WEAK_LABELS = new Set(['Off plan', 'Needs work', 'Short', 'Skipped', 'Warning', 'Too much'])

/** The words a rating label is shown in, where the label itself misleads:
 *  "Close" read like a button that closes something (ai-trainer-ops#391 U2).
 *  The backend keeps its labels; only the word on the screen changes. */
const RATING_WORDS: Record<string, string> = {
  Close: 'Nearly on plan',
}

/** A rating label as the athlete reads it, in the interface language. */
export function ratingWord(label: string, t: Translate): string {
  return t(RATING_WORDS[label] ?? label)
}

export function ratingTone(label: string | null | undefined): RatingTone {
  if (label && POSITIVE_LABELS.has(label)) return 'positive'
  if (label && WEAK_LABELS.has(label)) return 'weak'
  return 'neutral'
}

/** The left edge of a ride card for its rating: a thin line, never a fill. */
export const RATING_TONE_BORDER: Record<RatingTone, string> = {
  positive: 'border-l-2 border-l-emerald-300',
  neutral: 'border-l-2 border-l-gray-200',
  weak: 'border-l-2 border-l-amber-200',
}

function decimal(value: number, digits: number, language: Language): string {
  const text = value.toFixed(digits)
  return language === 'de' ? text.replace('.', ',') : text
}

function paceText(secondsPerKm: number): string {
  const seconds = Math.round(secondsPerKm)
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}/km`
}

function value(c: MatchComponent, v: number, t: Translate, language: Language): string {
  switch (c.unit) {
    case 'min':
      return `${Math.round(v)} min`
    case 'W':
      return `${Math.round(v)} W`
    case 'bpm':
      return t('{n} bpm', { n: Math.round(v) })
    case 's/km':
      return paceText(v)
    case 'IF':
      return `IF ${decimal(v, 2, language)}`
    default:
      return `${Math.round(v)} ${c.unit}`
  }
}

function partName(c: MatchComponent, t: Translate): string {
  switch (c.kind) {
    case 'duration':
      return t('Duration')
    case 'power':
      return c.metric === 'NP' ? 'NP' : t('Average power')
    case 'heart rate':
      return t('Average heart rate')
    case 'pace':
      return t('Average pace')
    case 'intensity':
      return t('Intensity')
    default:
      return t('Load')
  }
}

/** The short name a part goes by in the "how the score is made" line. */
function shortName(c: MatchComponent, t: Translate): string {
  switch (c.kind) {
    case 'duration':
      return t('duration')
    case 'heart rate':
      return t('heart rate')
    case 'pace':
      return t('pace')
    default:
      return t('power')
  }
}

function range(c: MatchComponent, t: Translate, language: Language): string | null {
  if (c.low == null && c.high == null) return null
  if (c.low == null || c.high == null || c.low === c.high) {
    return value(c, (c.high ?? c.low) as number, t, language)
  }
  if (c.unit === 's/km') return `${paceText(c.low)}–${paceText(c.high)}`
  if (c.unit === 'bpm') return t('{low}–{high} bpm', { low: c.low, high: c.high })
  return `${c.low}–${value(c, c.high, t, language)}`
}

/** Whether the part cost points beyond the tolerance: only those are faults. */
function isFault(c: MatchComponent): boolean {
  if (c.weight === 0) return true
  return (c.verdict === 'over' || c.verdict === 'under') && c.score < 100
}

/** One part as a sentence, with the app's verdict on it. */
export function describePart(c: MatchComponent, t: Translate, language: Language): string {
  const name = partName(c, t)
  const actual = value(c, c.actual, t, language)
  const planned = range(c, t, language)
  if (c.weight === 0) {
    return t('{name} {actual} for {range} planned: on a recovery ride that long counts at most {score}.', {
      name, actual, range: planned ?? '', score: c.score,
    })
  }
  if (planned == null || c.verdict == null) {
    return t('{name} {actual}; the intervals had no target to compare.', { name, actual })
  }
  const upperOnly = c.low == null
  const vars = { name, actual, range: planned }
  switch (c.verdict) {
    case 'within':
      return upperOnly
        ? t('{name} {actual}, easy as planned (up to {range}).', vars)
        : t('{name} {actual}, inside the planned {range}.', vars)
    case 'slightly over':
      if (c.kind === 'pace') return t('{name} {actual} for {range} planned: just faster, within tolerance.', vars)
      return t('{name} {actual} for {range} planned: just above, within tolerance.', vars)
    case 'slightly under':
      if (c.kind === 'pace') return t('{name} {actual} for {range} planned: just slower, within tolerance.', vars)
      return t('{name} {actual} for {range} planned: just below, within tolerance.', vars)
    default:
      break
  }
  const over = c.verdict === 'over'
  if (c.kind === 'pace') {
    return over
      ? t('{name} {actual} for {range} planned: faster than planned.', vars)
      : t('{name} {actual} for {range} planned: slower than planned.', vars)
  }
  if (upperOnly) return t('{name} {actual}, above the easy limit of {range}.', vars)
  const bound = (over ? c.high : c.low) as number
  const diff = value(c, Math.abs(c.actual - bound), t, language)
  if (c.kind === 'duration') {
    return over
      ? t('{name} {actual} for {range} planned: {diff} longer.', { ...vars, diff })
      : t('{name} {actual} for {range} planned: {diff} shorter.', { ...vars, diff })
  }
  return over
    ? t('{name} {actual} for {range} planned: {diff} above.', { ...vars, diff })
    : t('{name} {actual} for {range} planned: {diff} below.', { ...vars, diff })
}

/** At most one tip, for the part that cost the most beyond the tolerance. */
function tipFor(c: MatchComponent, t: Translate, language: Language): string {
  const over = c.verdict === 'over' || c.weight === 0
  if (c.kind === 'duration') {
    return over
      ? t('Tip: next time, start rolling home at about {minutes} min.', { minutes: c.high ?? c.low ?? '' })
      : t('Tip: when your day allows, plan {minutes} min next time.', { minutes: c.low ?? c.high ?? '' })
  }
  if (c.kind === 'pace') {
    return over
      ? t('Tip: hold back a little to stay in the planned pace.')
      : t('Tip: pick up the pace a little to reach the planned range.')
  }
  if (c.kind === 'power' || c.kind === 'heart rate') {
    return over
      ? t('Tip: ease off a little earlier on climbs to stay under {limit}.', {
          limit: value(c, c.high as number, t, language),
        })
      : t('Tip: a little more pressure on the pedals brings you to {limit}.', {
          limit: value(c, c.low as number, t, language),
        })
  }
  return t('Tip: keep easy days really easy; it may feel almost too light.')
}

function composition(parts: MatchComponent[], t: Translate): string | null {
  if (parts.length !== 2 || parts.some((c) => c.weight === 0)) return null
  const [a, b] = parts.map((c) => `${shortName(c, t)} ${c.score}/100`)
  if (parts[0].weight === parts[1].weight) {
    return t('The score is the average of {a} and {b}.', { a, b })
  }
  return t('The score counts {b} three times and {a} once.', { a, b })
}

export interface RatingExplanation {
  heading: string
  /** What went well, first: parts on plan or inside the tolerance. */
  good: string[]
  /** Parts that cost points beyond the tolerance. */
  deviations: string[]
  /** How the parts make the score, when it is an average of two. */
  composition: string | null
  /** At most one, forward-looking. */
  tip: string | null
  /** Set when the label was set explicitly rather than computed. */
  override: string | null
}

/**
 * The "why this rating" for a ride, from the backend scorer's parts. Without
 * parts (a ride the backend has not scored) it says so rather than guessing.
 */
export function explainRating(
  components: MatchComponent[] | null | undefined,
  label: string,
  score: number | null,
  labelOverride: string | null | undefined,
  t: Translate,
  language: Language
): RatingExplanation {
  const shown = ratingWord(label, t)
  const heading =
    score != null ? t('Why "{label}" ({score}%)', { label: shown, score }) : t('Why "{label}"', { label: shown })
  const parts = components ?? []
  const faults = parts.filter(isFault)
  const good = parts.filter((c) => !isFault(c)).map((c) => describePart(c, t, language))
  const worst = [...faults].sort((x, y) => x.score - y.score)[0]
  return {
    heading,
    good:
      parts.length === 0
        ? [t('The app has no breakdown for this rating yet.')]
        : good.length > 0
          ? good
          : [t('Session done; that counts.')],
    deviations: faults.map((c) => describePart(c, t, language)),
    composition: composition(parts, t),
    tip: worst ? tipFor(worst, t, language) : null,
    override: labelOverride ? t('This rating was set explicitly.') : null,
  }
}
