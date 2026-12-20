import { describe, expect, it } from 'vitest'
import { english, translate, type Translate } from '../i18n'
import type { MatchComponent, RideMetricPoint, TrainingDay } from '../types/domain'
import { buildMatchCoachPrompt } from './rideMatch'
import { RATING_TONE_BORDER, describePart, explainRating, ratingTone, ratingWord } from './rideRating'

const de: Translate = (text, vars) => translate('de', text, vars)

// The case of ai-trainer-ops#390, as the backend scorer returns it: 111 min
// against an 80–100 min window, 184 W NP against 135–180 W, "Solid (85%)".
const DURATION: MatchComponent = {
  kind: 'duration', actual: 111.45, low: 80, high: 100, unit: 'min', score: 77, weight: 0.5, verdict: 'over',
}
const POWER: MatchComponent = {
  kind: 'power', actual: 184, low: 135, high: 180, unit: 'W', score: 93, weight: 0.5, verdict: 'slightly over',
  metric: 'NP',
}
const OWNER_CASE = [DURATION, POWER]

describe('explainRating for the reported ride (ai-trainer-ops#390)', () => {
  it('reads in German exactly as the owner will see it', () => {
    const explanation = explainRating(OWNER_CASE, 'Solid', 85, null, de, 'de')
    expect(explanation).toEqual({
      heading: 'Warum „Solide“ (85 %)',
      good: ['NP 184 W bei geplanten 135–180 W: knapp darüber, im Toleranzbereich.'],
      deviations: ['Dauer 111 min bei geplanten 80–100 min: 11 min länger.'],
      composition: 'Die Bewertung ist der Mittelwert aus Dauer 77/100 und Leistung 93/100.',
      tip: 'Tipp: Beim nächsten Mal nach etwa 100 min ausrollen.',
      override: null,
    })
  })

  it('reads in English for an English interface', () => {
    const explanation = explainRating(OWNER_CASE, 'Solid', 85, null, english, 'en')
    expect(explanation.heading).toBe('Why "Solid" (85%)')
    expect(explanation.good).toEqual(['NP 184 W for 135–180 W planned: just above, within tolerance.'])
    expect(explanation.deviations).toEqual(['Duration 111 min for 80–100 min planned: 11 min longer.'])
    expect(explanation.tip).toBe('Tip: next time, start rolling home at about 100 min.')
  })

  it('never makes a deviation inside the tolerance the fault or the tip', () => {
    const explanation = explainRating([{ ...DURATION, actual: 95, verdict: 'within', score: 100 }, POWER], 'Perfect', 97, null, english, 'en')
    expect(explanation.deviations).toEqual([])
    expect(explanation.tip).toBeNull()
    expect(explanation.good).toHaveLength(2)
  })

  it('gives one tip, for the part that cost the most', () => {
    const power: MatchComponent = { ...POWER, actual: 200, verdict: 'over', score: 67 }
    // Power in the middle, so neither the first nor the last part is simply taken.
    const explanation = explainRating([DURATION, power, { ...DURATION, score: 80 }], 'Close', 72, null, english, 'en')
    expect(explanation.deviations).toHaveLength(3)
    expect(explanation.tip).toBe('Tip: ease off a little earlier on climbs to stay under 180 W.')
  })

  it('leads with the session done when no part went to plan', () => {
    const power: MatchComponent = { ...POWER, actual: 200, verdict: 'over', score: 67 }
    expect(explainRating([DURATION, power], 'Close', 72, null, english, 'en').good).toEqual(['Session done; that counts.'])
  })

  it('says so rather than guessing when the backend sent no parts', () => {
    const explanation = explainRating(null, 'Solid', 85, null, english, 'en')
    expect(explanation.good).toEqual(['The app has no breakdown for this rating yet.'])
    expect(explanation.deviations).toEqual([])
    expect(explanation.composition).toBeNull()
    expect(explanation.tip).toBeNull()
  })

  it('notes an explicitly set label, and a heading without a score', () => {
    const explanation = explainRating(OWNER_CASE, 'Too much', null, 'Too much', english, 'en')
    expect(explanation.heading).toBe('Why "Too much"')
    expect(explanation.override).toBe('This rating was set explicitly.')
  })

  it('names an interval session weighting power three times', () => {
    const parts = [{ ...DURATION, weight: 0.25 }, { ...POWER, weight: 0.75 }]
    expect(explainRating(parts, 'Solid', 89, null, english, 'en').composition).toBe(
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
  const tip = (c: MatchComponent) => explainRating([c], 'Close', 60, null, english, 'en').tip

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

describe('ratingTone', () => {
  it('is calm for good ratings, nothing for average ones, muted for weak ones', () => {
    for (const label of ['Perfect', 'Solid', 'Done', 'OK']) expect(ratingTone(label)).toBe('positive')
    for (const label of ['Close', 'Partial', 'Recovery', '?', 'Something custom']) expect(ratingTone(label)).toBe('neutral')
    for (const label of ['Off plan', 'Needs work', 'Short', 'Skipped', 'Warning', 'Too much']) {
      expect(ratingTone(label)).toBe('weak')
    }
    expect(ratingTone(null)).toBe('neutral')
  })

  it('never uses red, and stays a thin line', () => {
    for (const classes of Object.values(RATING_TONE_BORDER)) {
      expect(classes).not.toMatch(/red|rose/)
      expect(classes).toMatch(/^border-l-2 /)
      expect(classes).not.toMatch(/bg-/)
    }
    expect(RATING_TONE_BORDER.weak).toContain('amber-200')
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
    matchLabel: 'Solid',
    matchComponents: OWNER_CASE,
  } as RideMetricPoint
  const plan = {
    title: 'Sunday Aerobic Base Ride',
    workoutType: 'endurance',
    durationMinutes: 90,
    durationMinMinutes: 80,
    durationMaxMinutes: 100,
    targetPower: { low: 135, high: 180 },
  } as Partial<TrainingDay>

  it('asks in German with the verdicts, minutes on both sides', () => {
    expect(buildMatchCoachPrompt(ride, plan, 85, de, 'de')).toBe(
      'Wie lief „Darmstadt Road Cycling“ im Vergleich zum Plan „Sunday Aerobic Base Ride“? Die App zeigt „Solide (85%)“. ' +
        'Dauer 111 min bei geplanten 80–100 min: 11 min länger. ' +
        'NP 184 W bei geplanten 135–180 W: knapp darüber, im Toleranzbereich.'
    )
  })

  it('asks in English for an English interface', () => {
    const prompt = buildMatchCoachPrompt(ride, plan, 85)
    expect(prompt).toContain('The app shows "Solid (85%)". Duration 111 min for 80–100 min planned: 11 min longer.')
    expect(prompt).not.toMatch(/1\.33|1\.67h/)
  })

  it('without parts still keeps minutes on both sides and names the power figure', () => {
    const bare = { ...ride, matchComponents: null }
    const prompt = buildMatchCoachPrompt(bare, plan, 85)
    expect(prompt).toContain('I did 111 min, 184 W NP; the plan had "Sunday Aerobic Base Ride" for 80–100 min, 135–180 W.')
    const average = buildMatchCoachPrompt({ ...bare, normalizedPowerW: undefined }, { title: 'Ride', durationMinutes: 60 }, 85)
    expect(average).toContain('I did 111 min, 184 W average; the plan had "Ride" for 60 min.')
  })
})

describe('ratingWord (ai-trainer-ops#391 U2)', () => {
  const german: Translate = (text, vars) => translate('de', text, vars)

  it('shows "Close" as words that cannot pass for a close button', () => {
    expect(ratingWord('Close', english)).toBe('Nearly on plan')
    expect(ratingWord('Close', german)).toBe('Knapp')
  })

  it('leaves every other label as it was', () => {
    expect(ratingWord('Solid', english)).toBe('Solid')
    expect(ratingWord('Solid', german)).toBe('Solide')
  })

  it('names the rating in the heading of its explanation', () => {
    expect(explainRating([], 'Close', 72, null, english, 'en').heading).toBe('Why "Nearly on plan" (72%)')
  })
})
