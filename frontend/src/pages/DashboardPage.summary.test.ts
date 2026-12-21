import { describe, expect, it } from 'vitest'
import { splitTrainingSummary } from '../utils/trainingSummary'
import { formatDuration } from '../utils/workout'
import { buildMatchCoachPrompt, rideMatchBadge, type RideBadge } from '../utils/rideMatch'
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

  it('formats hours and minutes in the one format of both languages (ai-trainer-ops#391 U2)', () => {
    expect(formatDuration(90 * 60)).toBe('1 h 30 min')
  })

  it('formats exact hours without a zero for the minutes', () => {
    expect(formatDuration(2 * 3600)).toBe('2 h')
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
// buildMatchCoachPrompt
// ---------------------------------------------------------------------------

const basePlan: Partial<TrainingDay> = {
  workoutType: 'intervals',
  title: 'VO2max',
  durationMinutes: 60,
  targetPower: { low: 280, high: 320 },
}

function makeRide(overrides: Partial<RideMetricPoint> = {}): RideMetricPoint {
  return {
    stravaActivityId: 1,
    activityDate: '2026-05-20',
    sportType: 'Ride',
    ...overrides,
  }
}

const rated = (score: number | null, label = 'Close to plan'): RideBadge => ({ score, label })

describe('buildMatchCoachPrompt', () => {
  it('includes the ride name in the prompt', () => {
    const ride = makeRide({ activityName: 'Morning Blast', durationSeconds: 60 * 60 })
    expect(buildMatchCoachPrompt(ride, basePlan, rated(85))).toContain('Morning Blast')
  })

  it('includes the plan title in the prompt', () => {
    const ride = makeRide({ durationSeconds: 60 * 60 })
    expect(buildMatchCoachPrompt(ride, basePlan, rated(85))).toContain('VO2max')
  })

  it('names the rating by its word, and the score only in expert mode (ai-trainer-ops#391 U11)', () => {
    const ride = makeRide({ durationSeconds: 60 * 60 })
    const plain = buildMatchCoachPrompt(ride, basePlan, rated(72))
    expect(plain).toContain('The app shows "Close to plan".')
    expect(plain).not.toContain('72')
    const expert = buildMatchCoachPrompt(ride, basePlan, rated(72), undefined, 'en', true)
    expect(expert).toContain('The app shows "Close to plan (72%)".')
  })

  it('omits score wording when score is null, even in expert mode', () => {
    const ride = makeRide({ durationSeconds: 60 * 60 })
    const prompt = buildMatchCoachPrompt(ride, { title: 'Easy Spin' }, rated(null, 'As planned'), undefined, 'en', true)
    expect(prompt).not.toContain('%')
    expect(prompt).toContain('"As planned"')
  })

  it('says there is no rating rather than inventing one', () => {
    const ride = makeRide({ durationSeconds: 60 * 60 })
    const prompt = buildMatchCoachPrompt(ride, basePlan, { score: null, label: null })
    expect(prompt).toContain('The app shows "no rating".')
  })

  it('is a question the athlete could have written, with no instruction to the model (ai-trainer-ops#338)', () => {
    const ride = makeRide({ activityName: 'Morning Blast', durationSeconds: 60 * 60 })
    const prompt = buildMatchCoachPrompt(ride, basePlan, rated(72))
    expect(prompt).toMatch(/^How did "Morning Blast" go against the plan\?/)
    expect(prompt).not.toMatch(/Treat this|do not invent|app state/)
  })

  it('names the session by its type, or plainly, when the plan has no title', () => {
    const ride = makeRide({ durationSeconds: 60 * 60 })
    expect(buildMatchCoachPrompt(ride, { workoutType: 'tempo' }, rated(80))).toContain('"tempo"')
    expect(buildMatchCoachPrompt(ride, {}, rated(80))).toContain('"the planned session"')
  })

  it('handles a missing ride name gracefully', () => {
    const ride = makeRide({ activityName: undefined })
    expect(buildMatchCoachPrompt(ride, basePlan, rated(50))).toContain('my ride')
  })
})

describe('rideMatchBadge', () => {
  it('shows the level and score the backend stored', () => {
    const ride = makeRide({ durationSeconds: 4539, normalizedPowerW: 160, tss: 31.5, matchScore: 85, matchLabel: 'Close to plan' })
    expect(rideMatchBadge(ride)).toEqual({ score: 85, label: 'Close to plan' })
  })

  it('computes nothing for a ride the backend has not rated (ai-trainer-ops#391 U11)', () => {
    // A free ride, or one without the data to compare: no rating, and no
    // local guess against whatever was planned that day.
    const ride = makeRide({ durationSeconds: 60 * 60, normalizedPowerW: 300, tss: 80 })
    expect(rideMatchBadge(ride)).toEqual({ score: null, label: null })
  })

  it('shows a stored level without a score as a level alone', () => {
    expect(rideMatchBadge(makeRide({ matchLabel: 'As planned' }))).toEqual({ score: null, label: 'As planned' })
  })

  it('lets an explicit label override the backend level, without its score', () => {
    const ride = makeRide({ matchScore: 85, matchLabel: 'Close to plan', labelOverride: 'As planned' })
    expect(rideMatchBadge(ride)).toEqual({ score: null, label: 'As planned' })
  })
})

describe('buildMatchCoachPrompt in German (ai-trainer-ops#121)', () => {
  const de: Translate = (text, vars) => translate('de', text, vars)
  const ride = { activityDate: '2026-10-18', sportType: 'cycling', activityName: 'Morgenrunde', durationSeconds: 3600, normalizedPowerW: 230 } as RideMetricPoint
  const plan = { title: 'Ausdauer', durationMinutes: 60, workoutType: 'endurance' } as Partial<TrainingDay>

  it('asks in the interface language, so the coach answers in it', () => {
    const prompt = buildMatchCoachPrompt(ride, plan, rated(92, 'As planned'), de, 'de')
    expect(prompt).toContain('Wie lief „Morgenrunde“ im Vergleich zum Plan?')
    expect(prompt).toContain('Ich habe 60 min, 230 W NP geschafft')
    expect(prompt).toContain('„Wie geplant“')
    expect(prompt).not.toContain('92')
    expect(prompt).not.toMatch(/How did|against the plan|Nimm das als/)
  })

  it('carries the score in expert mode', () => {
    expect(buildMatchCoachPrompt(ride, plan, rated(92, 'As planned'), de, 'de', true)).toContain('Wie geplant (92%)')
  })
})
