import type { RaceEvent } from '../types/domain'
import type { Language, Translate } from '../i18n'
import { formatDistance } from './calendarGrid'
import { formatMinutes } from './duration'

/** What kinds of race there are, by sport: the stored value and its label.
 *  The backend holds the same keys (`domain/race_facts.py`), and its
 *  `test_race_facts_429.py` compares the two (ai-trainer-ops#429). */
export const DISCIPLINES = {
  cycling: {
    road: 'Road race',
    criterium: 'Criterium',
    time_trial: 'Time trial',
    hill_climb: 'Hill climb',
    gravel: 'Gravel',
    cyclocross: 'Cyclocross',
    mtb: 'MTB',
    mtb_xc: 'MTB cross-country (XC)',
    mtb_marathon: 'MTB marathon',
  },
  running: {
    run_road: 'Road run',
    run_trail: 'Trail run',
    run_mountain: 'Mountain run',
    run_cross: 'Cross-country run',
    run_track: 'Track race',
  },
} as const satisfies Record<string, Record<string, string>>

const LABELS: Record<string, string> = { ...DISCIPLINES.cycling, ...DISCIPLINES.running }

/** What is known of a race, in the order it matters: "MTB marathon · 6 h ·
 *  2400 m climbing". What is missing is left out, never "0 km". */
export function raceFacts(event: RaceEvent, t: Translate, language: Language): string {
  const { discipline, durationMinutes, fixedTime, distanceKm, elevationM } = event
  return [
    discipline && LABELS[discipline] ? t(LABELS[discipline]) : null,
    durationMinutes
      ? fixedTime
        ? formatMinutes(durationMinutes)
        : t('about {duration}', { duration: formatMinutes(durationMinutes) })
      : null,
    distanceKm ? `${formatDistance(distanceKm, language)} km` : null,
    elevationM ? t('{elevation} m climbing', { elevation: elevationM }) : null,
  ]
    .filter(Boolean)
    .join(' · ')
}

/** The race in as few words as a calendar cell has: its name, else its facts. */
export function raceTitle(event: RaceEvent, t: Translate, language: Language): string {
  return event.name || raceFacts(event, t, language) || t('Race')
}
