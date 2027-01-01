import type { PlanDayHistoryEntry } from '../services/user'
import type { TrainingDay } from '../types/domain'
import { english, translate, type Language, type Translate } from '../i18n'
import { formatMinutes } from './duration'

/**
 * Athlete-friendly labels for the raw backend trigger keys (issue #357). The
 * backend records the trigger verbatim (see services/plan_pipeline.PLAN_SOURCES);
 * the frontend owns the human-readable naming.
 */
const SOURCE_LABELS: Record<string, string> = {
  user_edit: 'Your edit',
  // Plain words for the chat's system line (ai-trainer-ops#391 U5).
  coach_chat: 'From our chat',
  next_ride: 'Suggestion for your next ride',
  generate: 'Your new plan',
  adapt: 'Automatic adjustment',
  auto_adapt: 'Automatic adjustment',
  nightly_maintenance: 'Nightly plan check',
  ride_review: 'After your ride',
  // The coach's one look at the rides an intervals.icu connect brought in (ai-trainer-ops#306);
  // older history still names it.
  history_review: 'Look at your imported rides',
  // The plan rebuilt from those rides, in place of the look (ai-trainer-ops#306, (c)).
  history_rebuild: 'Rebuilt from your imported rides',
  activity_import: 'After a synced activity',
  manual_match: 'Match you confirmed',
  // A ride counted as a session planned on a nearby day (ai-trainer-ops#391 C6).
  moved_session: 'Session you rode on another day',
  // A change the coach offered in the chat, added with its button (ai-trainer-ops#391 C8).
  coach_proposal: 'Added from our chat',
  workout_log: 'Activity you logged',
  heart_rate_caution: 'Heart-rate targets removed',
  // The zones moved with the athlete's rides, FTP or maximum (ai-trainer-ops#449).
  heart_rate_zones: 'Heart-rate targets follow your zones',
  // Well again: the sessions the illness turned into rest (ai-trainer-ops#232).
  illness_return: 'Sessions back after the illness',
  // A warning sign holds every session until a doctor has checked it (ai-trainer-ops#338).
  clearance_hold: 'Paused until a doctor has checked it',
  clearance_return: "Sessions back after the doctor's all-clear",
  // An illness rests every session while there is a fever and takes the intensity out
  // without one (ai-trainer-ops#384).
  illness_hold: 'Eased or paused while you are ill',
}

/** Title-case an unknown snake_case trigger key as a readable fallback. */
function titleCase(key: string): string {
  return key
    .split('_')
    .filter(Boolean)
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1))
    .join(' ')
}

export function sourceLabel(source: string, t: Translate = english): string {
  return t(SOURCE_LABELS[source] ?? titleCase(source))
}

/**
 * What a change did to a day, in plain words (ai-trainer-ops#391 U5): "rest
 * instead of endurance, 45 min instead of 1 h 30 min". It used to read like a
 * log ("type endurance → rest, duration 90 → 45 min"). Compares the fields an
 * athlete cares about (type, title, duration). Handles create/remove where one
 * side is null.
 */
export function summarizeDayChange(
  oldDay: Partial<TrainingDay> | null,
  newDay: Partial<TrainingDay> | null,
  t: Translate = english,
  shown: (text: string) => string = (text) => text,
): string {
  // The raw type ("endurance", "rest") is its own key, so English reads as before.
  const kind = (day: Partial<TrainingDay>) => t(day.workoutType ?? 'workout')
  // A title is the plan's own English text: `shown` gives it in the interface
  // language (ai-trainer-ops#258).
  const titled = (day: Partial<TrainingDay>) => (day.title ? ` — ${shown(day.title)}` : '')
  if (!oldDay && newDay) {
    return t('Added {kind}{title}', { kind: kind(newDay), title: titled(newDay) })
  }
  if (oldDay && !newDay) {
    return t('Removed {kind}{title}', { kind: kind(oldDay), title: titled(oldDay) })
  }
  if (!oldDay || !newDay) {
    return t('No change')
  }

  const parts: string[] = []
  const insteadOf = (to: string | null, from: string | null) =>
    to && from
      ? t('{to} instead of {from}', { to, from })
      : to
        ? t('now {to}', { to })
        : t('no longer {from}', { from: from ?? '' })
  if (oldDay.workoutType !== newDay.workoutType) {
    parts.push(
      insteadOf(newDay.workoutType ? t(newDay.workoutType) : null, oldDay.workoutType ? t(oldDay.workoutType) : null),
    )
  }
  if (oldDay.title !== newDay.title) {
    parts.push(
      insteadOf(
        newDay.title ? t('“{title}”', { title: shown(newDay.title) }) : null,
        oldDay.title ? t('“{title}”', { title: shown(oldDay.title) }) : null,
      ),
    )
  }
  if (oldDay.durationMinutes !== newDay.durationMinutes) {
    const minutes = (value: number | null | undefined) => (value ? formatMinutes(value) : null)
    parts.push(insteadOf(minutes(newDay.durationMinutes), minutes(oldDay.durationMinutes)))
  }
  if (!oldDay.completed && newDay.completed) {
    parts.push(t('marked as done'))
  }
  return parts.length > 0 ? parts.join(', ') : t('Minor adjustment')
}

/**
 * The athlete-facing sentence for one history entry. A blocked (`applied=false`)
 * automated attempt is framed as "wanted to … but kept your version".
 */
export function describeEntry(
  entry: PlanDayHistoryEntry,
  language: Language = 'en',
  shown: (text: string) => string = (text) => text,
): string {
  // One argument, so the words and the casing below cannot disagree.
  const t: Translate = (text, vars) => translate(language, text, vars)
  const label = sourceLabel(entry.source, t)
  const summary = summarizeDayChange(entry.oldDay, entry.newDay, t, shown)
  if (entry.applied) {
    return `${label}: ${summary}`
  }
  return t('{source}: suggested {change}, your version stayed', {
    source: label,
    // Mid-sentence in English; German nouns keep their capital.
    change: language === 'en' ? summary.charAt(0).toLowerCase() + summary.slice(1) : summary,
  })
}

/** One training day's worth of change entries, newest change first. */
export interface PlanHistoryDayGroup {
  date: string
  entries: PlanDayHistoryEntry[]
}

/**
 * Group history entries by their training-day `date` so the athlete sees the
 * changes made to each day together. Day groups are ordered by date descending
 * (latest training day first); within a day, entries keep newest-change-first
 * order (they arrive newest-first from the API).
 */
export function groupEntriesByDate(
  entries: PlanDayHistoryEntry[],
): PlanHistoryDayGroup[] {
  const byDate = new Map<string, PlanDayHistoryEntry[]>()
  for (const entry of entries) {
    const group = byDate.get(entry.date)
    if (group) {
      group.push(entry)
    } else {
      byDate.set(entry.date, [entry])
    }
  }
  return [...byDate.entries()]
    .sort((a, b) => (a[0] < b[0] ? 1 : a[0] > b[0] ? -1 : 0))
    .map(([date, group]) => ({ date, entries: group }))
}
