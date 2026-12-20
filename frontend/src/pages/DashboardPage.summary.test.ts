import { describe, expect, it } from 'vitest'
import { splitTrainingSummary } from '../utils/trainingSummary'
import { formatDuration } from '../utils/workout'
import {
  computeMatchScore,
  matchScoreLabel,
  buildMatchCoachPrompt,
  rideMatchBadge,
} from '../utils/rideMatch'
import type { RideMetricPoint, TrainingDay } from '../store/useAppStore'
import { translate, type Translate } from '../i18n'

describe('formatDuration', () => {
  it('returns empty string for undefined', () => {
    expect(formatDuration(undefined)).toBe('')
  })

  it('returns empty string for zero seconds', () => {
    expect(formatDuration(0)).toBe('')
  })

  it('formats a minutes-only duration', () => {
    expect(formatDuration(45 * 60)).toBe('45 min')
  })

  it('formats hours and minutes in German (ai-trainer-ops#121)', () => {
    expect(formatDuration(90 * 60, 'de')).toBe('1 h 30 min')
    expect(formatDuration(45 * 60, 'de')).toBe('45 min')
  })

  it('formats hours and minutes', () => {
    expect(formatDuration(90 * 60)).toBe('1h 30m')
  })

  it('formats exact hours with zero minutes', () => {
    expect(formatDuration(2 * 3600)).toBe('2h 0m')
  })
})

describe('splitTrainingSummary', () => {
  it('parses JSON summary payloads with intro and bulletPoints', () => {
    const summary = JSON.stringify({
      intro: "Here's a quick look at your recent training, Jürgen.",
      bulletPoints: [
        '- Recent Ride: You completed a very demanding mountain bike ride, nearly 4.5 hours with close to 1900m of climbing.\n\n    This shows your excellent capacity for long, hard efforts in challenging terrain.',
        '- Effort &amp; Recovery: The ride was far more intense than your planned recovery session.\n    While you put out impressive power, the consistent heart rate drift suggests your body was working very hard.\n    Immediate and diligent recovery is paramount.',
        '- Plan Alignment: This demanding ride significantly overshot your planned recovery day.\n    We need to adjust the immediate training to prevent over-fatigue before your target race.',
        '- Next Action: Strictly adhere to the modified plan for tomorrow to ensure you are fully recovered and primed for your upcoming race.',
      ],
    })

    const parsed = splitTrainingSummary(summary)

    expect(parsed.intro).toBe("Here's a quick look at your recent training, Jürgen.")
    expect(parsed.bullets).toHaveLength(4)
    expect(parsed.bullets[0]).toEqual({
      label: 'Recent Ride',
      text: 'You completed a very demanding mountain bike ride, nearly 4.5 hours with close to 1900m of climbing. This shows your excellent capacity for long, hard efforts in challenging terrain.',
    })
    expect(parsed.bullets[1]).toEqual({
      label: 'Effort & Recovery',
      text: 'The ride was far more intense than your planned recovery session. While you put out impressive power, the consistent heart rate drift suggests your body was working very hard. Immediate and diligent recovery is paramount.',
    })
  })

  it('parses JSON summary payloads with intro and bullets', () => {
    const summary = JSON.stringify({
      intro: 'Great to see your recent effort. Here’s a quick summary of your training:',
      bullets: [
        '- Ride Category: Your latest mountain bike ride was a highly demanding mixed-interval session.',
        '- Next Steps: Prioritizing rest and recovery is essential.',
      ],
    })

    const parsed = splitTrainingSummary(summary)

    expect(parsed.intro).toBe('Great to see your recent effort. Here’s a quick summary of your training:')
    expect(parsed.bullets).toEqual([
      {
        label: 'Ride Category',
        text: 'Your latest mountain bike ride was a highly demanding mixed-interval session.',
      },
      { label: 'Next Steps', text: 'Prioritizing rest and recovery is essential.' },
    ])
  })

  it('parses legacy JSON object summaries as bullet values', () => {
    const summary = JSON.stringify({
      '1_WHAT_YOU_DID': 'Over the past week you completed two rides totalling 3h.',
      '2_PLAN_ALIGNMENT': 'You hit your endurance session well.',
    })

    const parsed = splitTrainingSummary(summary)

    expect(parsed.intro).toBe('')
    expect(parsed.bullets).toEqual([
      { text: 'Over the past week you completed two rides totalling 3h.' },
      { text: 'You hit your endurance session well.' },
    ])
  })

  it('still parses plain text bullet summaries', () => {
    const parsed = splitTrainingSummary(
      'Intro sentence.\n- Plan Alignment: Keep tomorrow easy.\n- Next Action: Follow the plan.',
    )

    expect(parsed.intro).toBe('Intro sentence.')
    expect(parsed.bullets).toEqual([
      { label: 'Plan Alignment', text: 'Keep tomorrow easy.' },
      { label: 'Next Action', text: 'Follow the plan.' },
    ])
  })
})

// ---------------------------------------------------------------------------
// computeMatchScore
// ---------------------------------------------------------------------------

const basePlan: Partial<TrainingDay> = {
  workoutType: 'intervals',
  title: 'VO2max',
  durationMinutes: 60,
  targetPower: { low: 280, high: 320 },
}

function makeRideForScore(overrides: Partial<RideMetricPoint> = {}): RideMetricPoint {
  return {
    stravaActivityId: 1,
    activityDate: '2026-05-20',
    sportType: 'Ride',
    ...overrides,
  }
}

describe('computeMatchScore', () => {
  it('rates a no-target plan as OK when the activity has no duration or power', () => {
    const score = computeMatchScore(makeRideForScore(), {})

    expect(score).toBe(90)
    expect(matchScoreLabel(score, {})).toBe('OK')
  })

  it('returns 100 when duration matches exactly and power is in zone', () => {
    const ride = makeRideForScore({ durationSeconds: 60 * 60, normalizedPowerW: 300 })
    expect(computeMatchScore(ride, basePlan)).toBe(100)
  })

  it('scores duration-only when no power target exists', () => {
    const ride = makeRideForScore({ durationSeconds: 60 * 60 })
    const score = computeMatchScore(ride, { durationMinutes: 60 })
    expect(score).toBe(100)
  })

  it('penalises duration deviation', () => {
    // Actual 48 min vs planned 60 min (−20 %): 15 % past the tolerance on the
    // gentle curve (ai-trainer-ops#390) → 100 − 200 × (0.15 − 0.025) = 75
    const ride = makeRideForScore({ durationSeconds: 48 * 60 })
    const score = computeMatchScore(ride, { durationMinutes: 60 })
    expect(score).toBe(75)
  })

  it('scores half the planned duration clearly low', () => {
    const ride = makeRideForScore({ durationSeconds: 30 * 60 })
    const score = computeMatchScore(ride, { durationMinutes: 60 })
    expect(score).toBe(15)
  })

  it('penalises power outside the target zone', () => {
    // NP = 380 W, zone high = 320 W → deviation ≈ 18.8 % → power 66, averaged with duration 100
    const ride = makeRideForScore({ normalizedPowerW: 380, durationSeconds: 60 * 60 })
    const score = computeMatchScore(ride, basePlan)
    expect(score).toBeGreaterThan(0)
    expect(score).toBeLessThan(90)
  })

  it('averages duration and power components', () => {
    // Perfect duration (100), power out of zone → average < 100
    const ride = makeRideForScore({ durationSeconds: 60 * 60, normalizedPowerW: 400 })
    const score = computeMatchScore(ride, basePlan)
    expect(score).not.toBeNull()
    expect(score!).toBeLessThan(100)
  })

  it('falls back to avgPowerW when normalizedPowerW is absent', () => {
    const ride = makeRideForScore({ avgPowerW: 300, durationSeconds: 60 * 60 })
    expect(computeMatchScore(ride, basePlan)).toBe(100)
  })

  it('rates a longer VO2 interval ride as solid when the session intensity is plausible', () => {
    const plan: Partial<TrainingDay> = {
      workoutType: 'intervals',
      title: 'VO2 Max',
      durationMinutes: 80,
      targetPower: { low: 320, high: 380 },
      intervals: [
        { duration: 240, power: 350, rest: 240 },
        { duration: 240, power: 350, rest: 240 },
        { duration: 240, power: 350, rest: 240 },
        { duration: 240, power: 350, rest: 240 },
        { duration: 240, power: 350, rest: 240 },
      ],
    }

    const score = computeMatchScore(
      makeRideForScore({ durationSeconds: 115 * 60, normalizedPowerW: 268, tss: 135 }),
      plan
    )

    expect(score).toBeGreaterThanOrEqual(75)
    expect(matchScoreLabel(score, plan)).toBe('Solid')
  })

  it('takes the power target only from the intervals that give watts', () => {
    // A heart-rate or pace interval has no power (ai-trainer-ops#117).
    const plan: Partial<TrainingDay> = {
      workoutType: 'intervals',
      title: 'Threshold',
      durationMinutes: 60,
      intervals: [
        { duration: 600, power: 280, rest: 300 },
        { duration: 600, heartRate: 165, rest: 300 },
        { duration: 600, pace: '4:10/km', rest: 300 },
      ],
    }

    const ride = makeRideForScore({ durationSeconds: 60 * 60, normalizedPowerW: 280 })

    expect(computeMatchScore(ride, plan)).toBe(100)
  })

  it('infers no power target from heart-rate intervals', () => {
    const plan: Partial<TrainingDay> = {
      workoutType: 'intervals',
      title: 'Threshold',
      durationMinutes: 60,
      intervals: [{ duration: 600, heartRate: 165, rest: 300 }],
    }

    const ride = makeRideForScore({ durationSeconds: 60 * 60, normalizedPowerW: 280 })

    // Heart-rate intervals are not scored on watts the plan did not ask for, and
    // this ride has no heart rate: the clock is all there is (ai-trainer-ops#133).
    expect(computeMatchScore(ride, plan)).toBe(100)
  })

  it('does not mark a long VO2 row as needs work when the snapshot only has title and duration', () => {
    const plan: Partial<TrainingDay> = {
      workoutType: 'intervals',
      title: 'VO2 Max Intervals',
      durationMinutes: 60,
    }

    const score = computeMatchScore(
      makeRideForScore({ durationSeconds: 115 * 60, normalizedPowerW: 268, tss: 135 }),
      plan
    )

    expect(score).toBeGreaterThanOrEqual(75)
    expect(matchScoreLabel(score, plan)).toBe('Solid')
  })

  it('marks a low-TSS rest-day activity as recovery effort', () => {
    const plan: Partial<TrainingDay> = { workoutType: 'rest', durationMinutes: 0 }
    const score = computeMatchScore(makeRideForScore({ durationSeconds: 30 * 60, normalizedPowerW: 120, tss: 18 }), plan)

    expect(score).toBe(80)
    expect(matchScoreLabel(score, plan)).toBe('Recovery')
  })

  it('marks a medium-TSS rest-day activity as a warning', () => {
    const plan: Partial<TrainingDay> = { workoutType: 'rest', durationMinutes: 0 }
    const score = computeMatchScore(makeRideForScore({ durationSeconds: 60 * 60, normalizedPowerW: 180, tss: 48 }), plan)

    expect(score).toBe(55)
    expect(matchScoreLabel(score, plan)).toBe('Warning')
  })

  it('marks a high-TSS rest-day activity as too much', () => {
    const plan: Partial<TrainingDay> = { workoutType: 'rest', durationMinutes: 0 }
    const score = computeMatchScore(makeRideForScore({ durationSeconds: 2 * 60 * 60, normalizedPowerW: 240, tss: 95 }), plan)

    expect(score).toBe(20)
    expect(matchScoreLabel(score, plan)).toBe('Too much')
  })
})

// ---------------------------------------------------------------------------
// buildMatchCoachPrompt
// ---------------------------------------------------------------------------

describe('buildMatchCoachPrompt', () => {
  it('includes the ride name in the prompt', () => {
    const ride = makeRideForScore({ activityName: 'Morning Blast', durationSeconds: 60 * 60 })
    const prompt = buildMatchCoachPrompt(ride, basePlan, 85)
    expect(prompt).toContain('Morning Blast')
  })

  it('includes the plan title in the prompt', () => {
    const ride = makeRideForScore({ durationSeconds: 60 * 60 })
    const prompt = buildMatchCoachPrompt(ride, basePlan, 85)
    expect(prompt).toContain('VO2max')
  })

  it('includes the score when provided', () => {
    const ride = makeRideForScore({ durationSeconds: 60 * 60 })
    const prompt = buildMatchCoachPrompt(ride, basePlan, 72)
    expect(prompt).toContain('72%')
  })

  it('omits score wording when score is null', () => {
    const ride = makeRideForScore({ durationSeconds: 60 * 60 })
    const prompt = buildMatchCoachPrompt(ride, { title: 'Easy Spin' }, null)
    expect(prompt).not.toContain('%')
  })

  it('is a question the athlete could have written, with no instruction to the model (ai-trainer-ops#338)', () => {
    const ride = makeRideForScore({ activityName: 'Morning Blast', durationSeconds: 60 * 60 })
    const prompt = buildMatchCoachPrompt(ride, basePlan, 72)
    expect(prompt).toMatch(/^How did "Morning Blast" go against the plan\?/)
    expect(prompt).not.toMatch(/Treat this|do not invent|app state/)
  })

  it('handles a missing ride name gracefully', () => {
    const ride = makeRideForScore({ activityName: undefined })
    const prompt = buildMatchCoachPrompt(ride, basePlan, 50)
    expect(prompt).toContain('my ride')
  })
})

describe('rideMatchBadge', () => {
  const recoveryPlan: Partial<TrainingDay> = {
    workoutType: 'recovery',
    title: 'Gentle Active Recovery Spin',
    durationMinutes: 50,
  }

  it('shows the badge the backend scored rather than recomputing it', () => {
    const ride = makeRideForScore({
      durationSeconds: 4539,
      normalizedPowerW: 160,
      tss: 31.5,
      matchScore: 85,
      matchLabel: 'Recovery',
    })

    const badge = rideMatchBadge(ride, recoveryPlan)

    expect(badge.label).toBe('Recovery')
    expect(badge.score).toBe(85)
  })

  it('never labels a well-executed recovery spin that ran long as needs work', () => {
    // The #551 regression: a recovery day with a duration went down the generic
    // cycling ladder, where an unset targetPower left the clock as the only
    // signal and 76 min against a planned 50 scored zero.
    const ride = makeRideForScore({
      durationSeconds: 4539,
      normalizedPowerW: 160,
      tss: 31.5,
    })

    const badge = rideMatchBadge(ride, recoveryPlan)

    expect(badge.label).not.toBe('Needs work')
    expect(badge.label).toBe('Warning')
  })

  it('falls back to the local score when the backend has none', () => {
    const ride = makeRideForScore({ durationSeconds: 60 * 60, normalizedPowerW: 300 })

    const badge = rideMatchBadge(ride, basePlan)

    expect(badge.score).toBe(100)
    expect(badge.label).toBe('Perfect')
  })

  it('lets an explicit label override the backend badge', () => {
    const ride = makeRideForScore({
      durationSeconds: 4539,
      matchScore: 85,
      matchLabel: 'Recovery',
      labelOverride: 'Too much',
    })

    expect(rideMatchBadge(ride, recoveryPlan).label).toBe('Too much')
  })

  it('still renders a backend badge for a ride with no plan on screen', () => {
    const ride = makeRideForScore({ matchScore: 20, matchLabel: 'Too much' })

    const badge = rideMatchBadge(ride, null)

    expect(badge.label).toBe('Too much')
  })

  it('falls back to a question mark when there is neither plan nor badge', () => {
    expect(rideMatchBadge(makeRideForScore(), null).label).toBe('?')
  })
})

describe('buildMatchCoachPrompt in German (ai-trainer-ops#121)', () => {
  it('asks in the interface language, so the coach answers in it', () => {
    const de: Translate = (text, vars) => translate('de', text, vars)
    const prompt = buildMatchCoachPrompt(
      { activityDate: '2026-10-18', sportType: 'cycling', activityName: 'Morgenrunde', durationSeconds: 3600, normalizedPowerW: 230 } as RideMetricPoint,
      { title: 'Ausdauer', durationMinutes: 60, workoutType: 'endurance' } as Partial<TrainingDay>,
      92,
      de
    )
    expect(prompt).toContain('Wie lief „Morgenrunde“ im Vergleich zum Plan?')
    expect(prompt).toContain('Ich habe 60 min, 230 W NP geschafft')
    expect(prompt).toContain('(92%)')
    expect(prompt).not.toMatch(/How did|against the plan|Nimm das als/)
  })
})
