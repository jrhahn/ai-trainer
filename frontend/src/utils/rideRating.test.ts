import { describe, expect, it } from 'vitest'
import { english, translate, type Translate } from '../i18n'
import type { MatchComponent, RideMetricPoint, TrainingDay } from '../types/domain'
import { buildMatchCoachPrompt, type RideBadge } from './rideMatch'
import { RATING_LEVELS, RATING_TONE_BORDER, describePart, explainRating, ratingTone, ratingWord } from './rideRating'

const de: Translate = (text, vars) => translate('de', text, vars)

// The case of ai-trainer-ops#390, as the backend scorer returns it: 111 min
// against an 80–100 min window, 184 W NP against 135–180 W, scored 85: "Close
// to plan" since U11.
const DURATION: MatchComponent = {
  kind: 'duration', actual: 111.45, low: 80, high: 100, unit: 'min', score: 77, weight: 0.5, verdict: 'over',
}
const POWER: MatchComponent = {
  kind: 'power', actual: 184, low: 135, high: 180, unit: 'W', score: 93, weight: 0.5, verdict: 'slightly over',
  metric: 'NP',
}
const OWNER_CASE = [DURATION, POWER]

describe('explainRating for the reported ride (ai-trainer-ops#390)', () => {
  it('reads in German exactly as the owner will see it in expert mode', () => {
    const explanation = explainRating(OWNER_CASE, 'Close to plan', 85, null, de, 'de', true)
    expect(explanation).toEqual({
      heading: 'Warum „Nah dran“ (85 %)',
      good: ['NP 184 W bei geplanten 135–180 W: knapp darüber, im Toleranzbereich.'],
      deviations: ['Dauer 111 min bei geplanten 80–100 min: 11 min länger.'],
      composition: 'Die Bewertung ist der Mittelwert aus Dauer 77/100 und Leistung 93/100.',
      tip: 'Tipp: Beim nächsten Mal nach etwa 100 min ausrollen.',
      override: null,
    })
  })

  it('shows neither the score nor how it is made outside expert mode (ai-trainer-ops#391 U11)', () => {
    const explanation = explainRating(OWNER_CASE, 'Close to plan', 85, null, de, 'de')
    expect(explanation.heading).toBe('Warum „Nah dran“')
    expect(explanation.composition).toBeNull()
    expect(JSON.stringify(explanation)).not.toContain('/100')
    expect(explanation.deviations).toEqual(['Dauer 111 min bei geplanten 80–100 min: 11 min länger.'])
  })

  it('reads in English for an English interface', () => {
    const explanation = explainRating(OWNER_CASE, 'Close to plan', 85, null, english, 'en', true)
    expect(explanation.heading).toBe('Why "Close to plan" (85%)')
    expect(explanation.good).toEqual(['NP 184 W for 135–180 W planned: just above, within tolerance.'])
    expect(explanation.deviations).toEqual(['Duration 111 min for 80–100 min planned: 11 min longer.'])
    expect(explanation.tip).toBe('Tip: next time, start rolling home at about 100 min.')
  })

  it('never makes a deviation inside the tolerance the fault or the tip', () => {
    const explanation = explainRating([{ ...DURATION, actual: 95, verdict: 'within', score: 100 }, POWER], 'As planned', 97, null, english, 'en')
    expect(explanation.deviations).toEqual([])
    expect(explanation.tip).toBeNull()
    expect(explanation.good).toHaveLength(2)
  })

  it('gives one tip, for the part that cost the most', () => {
    const power: MatchComponent = { ...POWER, actual: 200, verdict: 'over', score: 67 }
    // Power in the middle, so neither the first nor the last part is simply taken.
    const explanation = explainRating([DURATION, power, { ...DURATION, score: 80 }], 'Close to plan', 72, null, english, 'en')
    expect(explanation.deviations).toHaveLength(3)
    expect(explanation.tip).toBe('Tip: ease off a little earlier on climbs to stay under 180 W.')
  })

  it('leads with the session done when no part went to plan', () => {
    const power: MatchComponent = { ...POWER, actual: 200, verdict: 'over', score: 67 }
    expect(explainRating([DURATION, power], 'Close to plan', 72, null, english, 'en').good).toEqual(['Session done; that counts.'])
  })

  it('says so rather than guessing when the backend sent no parts', () => {
    const explanation = explainRating(null, 'Close to plan', 85, null, english, 'en', true)
    expect(explanation.good).toEqual(['The app has no breakdown for this rating yet.'])
    expect(explanation.deviations).toEqual([])
    expect(explanation.composition).toBeNull()
    expect(explanation.tip).toBeNull()
  })

  it('notes an explicitly set label, and a heading without a score', () => {
    const explanation = explainRating(OWNER_CASE, 'Very different', null, 'Very different', english, 'en', true)
    expect(explanation.heading).toBe('Why "Very different"')
    expect(explanation.override).toBe('This rating was set explicitly.')
  })

  it('names an interval session weighting power three times', () => {
    const parts = [{ ...DURATION, weight: 0.25 }, { ...POWER, weight: 0.75 }]
    expect(explainRating(parts, 'Close to plan', 89, null, english, 'en', true).composition).toBe(
      'The score counts power 93/100 three times and duration 77/100 once.'
    )
  })
})

describe('describePart', () => {
  const en = (c: MatchComponent) => describePart(c, english, 'en')

  it('names average power when the score used it', () => {
    expect(en({ ...POWER, metric: 'average', actual: 150, verdict: 'within', score: 100 })).toBe(
      'Average power 150 W, inside the planned 135–180 W.'
    )
  })

  it('words a duration under and a slight under', () => {
    expect(en({ ...DURATION, actual: 60, verdict: 'under', score: 50 })).toBe(
      'Duration 60 min for 80–100 min planned: 20 min shorter.'
    )
    expect(en({ ...DURATION, actual: 78, verdict: 'slightly under', score: 95 })).toBe(
      'Duration 78 min for 80–100 min planned: just below, within tolerance.'
    )
  })

  it('words power below and above with the difference', () => {
    expect(en({ ...POWER, actual: 120, verdict: 'under', score: 67 })).toBe('NP 120 W for 135–180 W planned: 15 W below.')
    expect(en({ ...POWER, actual: 200, verdict: 'over', score: 67 })).toBe('NP 200 W for 135–180 W planned: 20 W above.')
  })

  it('words heart rate in its unit, in German too', () => {
    const hr: MatchComponent = {
      kind: 'heart rate', actual: 150, low: 160, high: 170, unit: 'bpm', score: 85, weight: 0.75, verdict: 'under',
    }
    expect(en(hr)).toBe('Average heart rate 150 bpm for 160–170 bpm planned: 10 bpm below.')
    expect(describePart(hr, de, 'de')).toBe(
      'Durchschnittspuls 150 Schläge/min bei geplanten 160–170 Schläge/min: 10 Schläge/min darunter.'
    )
  })

  it('words a pace as faster or slower', () => {
    const pace: MatchComponent = {
      kind: 'pace', actual: 240, low: 270, high: 300, unit: 's/km', score: 70, weight: 0.75, verdict: 'over',
    }
    expect(en(pace)).toBe('Average pace 4:00/km for 4:30/km–5:00/km planned: faster than planned.')
    expect(en({ ...pace, actual: 320, verdict: 'under' })).toBe(
      'Average pace 5:20/km for 4:30/km–5:00/km planned: slower than planned.'
    )
    expect(en({ ...pace, actual: 265, verdict: 'slightly over' })).toBe(
      'Average pace 4:25/km for 4:30/km–5:00/km planned: just faster, within tolerance.'
    )
    expect(en({ ...pace, actual: 305, verdict: 'slightly under' })).toBe(
      'Average pace 5:05/km for 4:30/km–5:00/km planned: just slower, within tolerance.'
    )
  })

  it('words a recovery intensity against its easy limit, with a decimal comma in German', () => {
    const intensity: MatchComponent = {
      kind: 'intensity', actual: 0.55, low: null, high: 0.6, unit: 'IF', score: 100, weight: 1, verdict: 'within',
    }
    expect(describePart(intensity, de, 'de')).toBe('Intensität IF 0,55, locker wie geplant (bis IF 0,60).')
    expect(en({ ...intensity, actual: 0.7, verdict: 'over', score: 55 })).toBe(
      'Intensity IF 0.70, above the easy limit of IF 0.60.'
    )
  })

  it('words a load without a target, and a cap', () => {
    expect(en({ kind: 'interval load', actual: 80, low: null, high: null, unit: 'TSS', score: 88, weight: 1, verdict: null })).toBe(
      'Load 80 TSS; the intervals had no target to compare.'
    )
    expect(en({ ...DURATION, low: 40, high: 40, actual: 70, score: 85, weight: 0 })).toBe(
      'Duration 70 min for 40 min planned: on a recovery ride that long counts at most 85.'
    )
  })
})

describe('tips', () => {
  const tip = (c: MatchComponent) => explainRating([c], 'Different from plan', 60, null, english, 'en').tip

  it('suggests more time when a ride ran short', () => {
    expect(tip({ ...DURATION, actual: 60, verdict: 'under', score: 50, weight: 1 })).toBe(
      'Tip: when your day allows, plan 80 min next time.'
    )
  })

  it('suggests a little more pressure when power was low', () => {
    expect(tip({ ...POWER, actual: 120, verdict: 'under', score: 67, weight: 1 })).toBe(
      'Tip: a little more pressure on the pedals brings you to 135 W.'
    )
  })

  it('suggests holding back or picking up a pace', () => {
    const pace: MatchComponent = {
      kind: 'pace', actual: 240, low: 270, high: 300, unit: 's/km', score: 70, weight: 1, verdict: 'over',
    }
    expect(tip(pace)).toBe('Tip: hold back a little to stay in the planned pace.')
    expect(tip({ ...pace, verdict: 'under' })).toBe('Tip: pick up the pace a little to reach the planned range.')
  })

  it('keeps easy days easy', () => {
    expect(tip({ kind: 'load', actual: 50, low: null, high: 30, unit: 'TSS', score: 55, weight: 1, verdict: 'over' })).toBe(
      'Tip: keep easy days really easy; it may feel almost too light.'
    )
  })

  it('treats a cap as running over', () => {
    expect(tip({ ...DURATION, low: 40, high: 40, actual: 70, score: 85, weight: 0, verdict: 'over' })).toBe(
      'Tip: next time, start rolling home at about 40 min.'
    )
  })

  it('does not tip on a strength session that ran over, which cost nothing', () => {
    expect(tip({ ...DURATION, low: 60, high: 60, actual: 70, score: 100, weight: 1, verdict: 'over' })).toBeNull()
  })
})

describe('ratingTone (ai-trainer-ops#391 U11)', () => {
  it('gives each of the four levels its own tone, and none to a ride without a rating', () => {
    expect(RATING_LEVELS.map((label) => ratingTone(label))).toEqual(['planned', 'close', 'different', 'veryDifferent'])
    for (const label of [null, undefined, '', 'Perfect', 'Needs work', 'Something custom']) {
      expect(ratingTone(label)).toBe('none')
    }
  })

  it('keeps the edges of #1437: calm green, the card grey, pale amber, and never red', () => {
    expect(RATING_TONE_BORDER.planned).toBe('border-l-2 border-l-emerald-300')
    expect(RATING_TONE_BORDER.close).toBe('border-l-2 border-l-emerald-200')
    expect(RATING_TONE_BORDER.different).toBe('border-l-2 border-l-amber-200')
    expect(RATING_TONE_BORDER.veryDifferent).toBe('border-l-2 border-l-amber-300')
    expect(RATING_TONE_BORDER.none).toBe('border-l-2 border-l-gray-200')
    for (const classes of Object.values(RATING_TONE_BORDER)) {
      expect(classes).not.toMatch(/red|rose/)
      expect(classes).toMatch(/^border-l-2 /)
      expect(classes).not.toMatch(/bg-/)
    }
    expect(new Set(Object.values(RATING_TONE_BORDER)).size).toBe(5)
  })
})

describe('buildMatchCoachPrompt with the scorer parts (ai-trainer-ops#390)', () => {
  const ride = {
    activityDate: '2026-12-20',
    sportType: 'Ride',
    activityName: 'Darmstadt Road Cycling',
    durationSeconds: 6687,
    normalizedPowerW: 184,
    avgPowerW: 184,
    matchScore: 85,
    matchLabel: 'Close to plan',
    matchComponents: OWNER_CASE,
  } as RideMetricPoint
  const badge: RideBadge = { score: 85, label: 'Close to plan' }
  const plan = {
    title: 'Sunday Aerobic Base Ride',
    workoutType: 'endurance',
    durationMinutes: 90,
    durationMinMinutes: 80,
    durationMaxMinutes: 100,
    targetPower: { low: 135, high: 180 },
  } as Partial<TrainingDay>

  it('asks in German with the verdicts, minutes on both sides', () => {
    expect(buildMatchCoachPrompt(ride, plan, badge, de, 'de')).toBe(
      'Wie lief „Darmstadt Road Cycling“ im Vergleich zum Plan „Sunday Aerobic Base Ride“? Die App zeigt „Nah dran“. ' +
        'Dauer 111 min bei geplanten 80–100 min: 11 min länger. ' +
        'NP 184 W bei geplanten 135–180 W: knapp darüber, im Toleranzbereich.'
    )
  })

  it('asks in English for an English interface', () => {
    const prompt = buildMatchCoachPrompt(ride, plan, badge, english, 'en', true)
    expect(prompt).toContain('The app shows "Close to plan (85%)". Duration 111 min for 80–100 min planned: 11 min longer.')
    expect(prompt).not.toMatch(/1\.33|1\.67h/)
  })

  it('without parts still keeps minutes on both sides and names the power figure', () => {
    const bare = { ...ride, matchComponents: null }
    const prompt = buildMatchCoachPrompt(bare, plan, badge)
    expect(prompt).toContain('I did 111 min, 184 W NP; the plan had "Sunday Aerobic Base Ride" for 80–100 min, 135–180 W.')
    const average = buildMatchCoachPrompt({ ...bare, normalizedPowerW: undefined }, { title: 'Ride', durationMinutes: 60 }, badge)
    expect(average).toContain('I did 111 min, 184 W average; the plan had "Ride" for 60 min.')
  })
})

describe('ratingWord (ai-trainer-ops#391 U11)', () => {
  const german: Translate = (text, vars) => translate('de', text, vars)

  it('shows the four levels in calm words, in German too', () => {
    expect(RATING_LEVELS.map((label) => ratingWord(label, english))).toEqual([
      'As planned',
      'Close to plan',
      'Different from plan',
      'Very different',
    ])
    expect(RATING_LEVELS.map((label) => ratingWord(label, german))).toEqual([
      'Wie geplant',
      'Nah dran',
      'Anders als geplant',
      'Ganz anders',
    ])
  })

  it('writes the expert score with a German space', () => {
    expect(german('· {score}%', { score: 85 })).toBe('· 85 %')
  })

  it('names the rating in the heading of its explanation', () => {
    expect(explainRating([], 'Close to plan', 72, null, english, 'en').heading).toBe('Why "Close to plan"')
    expect(explainRating([], 'Close to plan', 72, null, german, 'de', true).heading).toBe('Warum „Nah dran“ (72 %)')
  })
})
