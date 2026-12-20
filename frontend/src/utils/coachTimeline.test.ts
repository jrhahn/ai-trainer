import { describe, expect, it } from 'vitest'
import { buildFeed, planUpdateEvents, recommendationEvents } from './coachTimeline'
import { translate, type Translate } from '../i18n'
import type {
  AthleteExperiment,
  AthleteHypothesis,
  AthleteOpenQuestion,
  PlanDayHistoryEntry,
} from '../services/user'

function entry(overrides: Partial<PlanDayHistoryEntry> = {}): PlanDayHistoryEntry {
  return {
    id: 'p1',
    date: '2026-06-15',
    source: 'coach_chat',
    applied: true,
    recordedAt: '2026-06-15T10:00:00.000Z',
    batchId: 'b1',
    oldDay: null,
    newDay: { workoutType: 'recovery', title: 'Recovery Ride' },
    ...overrides,
  }
}

describe('planUpdateEvents', () => {
  it('maps a single-day run to one detailed timeline event', () => {
    const events = planUpdateEvents([entry()])
    expect(events).toHaveLength(1)
    expect(events[0]).toMatchObject({
      id: 'plan-b1',
      kind: 'plan-update',
      timestamp: '2026-06-15T10:00:00.000Z',
      title: 'From our chat',
    })
    expect(events[0].body).toContain('Recovery Ride')
  })

  it('collapses a multi-day run into one card with a breakdown (#435)', () => {
    const events = planUpdateEvents([
      entry({ id: 'a', source: 'generate', batchId: 'gen1' }),
      entry({
        id: 'b',
        source: 'generate',
        batchId: 'gen1',
        recordedAt: '2026-06-15T10:00:01.000Z',
        oldDay: { workoutType: 'endurance', title: 'Base' },
        newDay: { workoutType: 'recovery', title: 'Spin' },
      }),
      entry({
        id: 'c',
        source: 'generate',
        batchId: 'gen1',
        oldDay: { workoutType: 'rest', title: 'Rest' },
        newDay: null,
      }),
    ])
    expect(events).toHaveLength(1)
    expect(events[0]).toMatchObject({
      id: 'plan-gen1',
      title: 'Your new plan',
      // Placed by the most recent row in the run.
      timestamp: '2026-06-15T10:00:01.000Z',
    })
    expect(events[0].body).toBe('Your plan changed on 3 days (1 changed, 1 new, 1 dropped)')
  })

  it('lists a multi-day run day by day, in date order (ai-trainer-ops#91)', () => {
    const [event] = planUpdateEvents([
      entry({ id: 'a', date: '2026-06-17', batchId: 'gen', newDay: { workoutType: 'tempo', title: 'Tempo' } }),
      entry({ id: 'b', date: '2026-06-16', batchId: 'gen' }),
    ])
    expect(event.details).toHaveLength(2)
    expect(event.details![0]).toMatch(/16.*: Added recovery — Recovery Ride$/)
    expect(event.details![1]).toMatch(/17.*: Added tempo — Tempo$/)
  })

  it('names the days by their titles in the interface language (ai-trainer-ops#258)', () => {
    const shown = (text: string) => `DE ${text}`
    const [single] = planUpdateEvents(
      [entry({ oldDay: { workoutType: 'endurance', title: 'Base' } })],
      undefined,
      undefined,
      shown,
    )
    expect(single.body).toContain('“DE Recovery Ride” instead of “DE Base”')
    const [run] = planUpdateEvents(
      [
        entry({ id: 'a', date: '2026-06-17', batchId: 'gen', newDay: { workoutType: 'tempo', title: 'Tempo' } }),
        entry({ id: 'b', date: '2026-06-16', batchId: 'gen', oldDay: { workoutType: 'rest', title: 'Rest' }, newDay: null }),
      ],
      undefined,
      undefined,
      shown,
    )
    expect(run.details![0]).toMatch(/: Removed rest — DE Rest$/)
    expect(run.details![1]).toMatch(/: Added tempo — DE Tempo$/)
  })

  it('gives a single-day run no details: its body is the detail', () => {
    expect(planUpdateEvents([entry()])[0].details).toBeUndefined()
  })

  it('omits empty buckets from a changed-only run breakdown', () => {
    const modified = (id: string): PlanDayHistoryEntry =>
      entry({
        id,
        source: 'generate',
        batchId: 'gen2',
        oldDay: { workoutType: 'endurance', title: 'Base' },
        newDay: { workoutType: 'tempo', title: 'Tempo' },
      })
    const events = planUpdateEvents([modified('a'), modified('b')])
    expect(events).toHaveLength(1)
    expect(events[0].body).toBe('Your plan changed on 2 days (2 changed)')
  })

  it('groups legacy rows without a batchId by source + timestamp', () => {
    const events = planUpdateEvents([
      entry({ id: 'a', batchId: null }),
      entry({ id: 'b', batchId: null }),
    ])
    expect(events).toHaveLength(1)
    expect(events[0].id).toBe('plan-a')
    expect(events[0].body).toBe('Your plan changed on 2 days (2 new)')
  })

  it('skips blocked (unapplied) changes — they kept the athlete version', () => {
    expect(planUpdateEvents([entry({ id: 'p2', applied: false })])).toEqual([])
  })

  it('drops narrated runs — their what/why is told in the chat message (#439)', () => {
    // A narrated nightly run: two applied rows, both flagged narrated.
    const narrated = planUpdateEvents([
      entry({ id: 'a', source: 'nightly_maintenance', batchId: 'n1', narrated: true }),
      entry({ id: 'b', source: 'nightly_maintenance', batchId: 'n1', narrated: true }),
    ])
    expect(narrated).toEqual([])
    // A non-narrated generation still collapses into a card.
    const events = planUpdateEvents([
      entry({ id: 'c', source: 'generate', batchId: 'gen3', narrated: false }),
    ])
    expect(events).toHaveLength(1)
    expect(events[0].id).toBe('plan-gen3')
  })
})

function question(overrides: Partial<AthleteOpenQuestion> = {}): AthleteOpenQuestion {
  return {
    id: 'q1',
    question: 'Recover faster with a rest day?',
    category: 'recovery',
    evidence: '',
    needs: '',
    evidenceCount: 1,
    status: 'open',
    resolution: null,
    firstAskedAt: '2026-06-15T09:00:00.000Z',
    updatedAt: '2026-06-15T09:00:00.000Z',
    ...overrides,
  }
}

function hypothesis(overrides: Partial<AthleteHypothesis> = {}): AthleteHypothesis {
  return {
    id: 'h1',
    statement: 'Threshold holds in the heat.',
    category: 'physiology',
    rationale: 'Hot-ride power is steady.',
    confidence: 0.6,
    evidence: [],
    alternativeExplanations: [],
    evidenceCount: 3,
    status: 'proposed',
    firstProposedAt: '2026-06-15T08:00:00.000Z',
    updatedAt: '2026-06-15T08:00:00.000Z',
    ...overrides,
  }
}

function experiment(overrides: Partial<AthleteExperiment> = {}): AthleteExperiment {
  return {
    id: 'e1',
    hypothesisId: null,
    question: 'Does a long warmup help VO2 efforts?',
    protocol: 'Add a long warmup for two weeks.',
    rationale: 'Testing readiness.',
    category: 'training',
    status: 'suggested',
    createdAt: '2026-06-15T07:00:00.000Z',
    updatedAt: '2026-06-15T07:00:00.000Z',
    ...overrides,
  }
}

describe('recommendationEvents', () => {
  it('surfaces only still-actionable recommendations, keyed by kind', () => {
    const events = recommendationEvents([question()], [hypothesis()], [experiment()])
    expect(events.map((e) => e.kind)).toEqual(['open-question', 'hypothesis', 'experiment'])
    expect(events.map((e) => e.title)).toEqual([
      'Open question',
      'Coach hypothesis',
      'Suggested experiment',
    ])
    expect(events.map((e) => e.body)).toEqual([
      'Recover faster with a rest day?',
      'Threshold holds in the heat.',
      'Does a long warmup help VO2 efforts?',
    ])
    expect(events.map((e) => e.translating)).toEqual([false, false, false])
  })

  it('marks each text still on its way into the interface language (ai-trainer-ops#258)', () => {
    const events = recommendationEvents(
      [question()],
      [hypothesis()],
      [experiment()],
      undefined,
      (text) => text,
      (text) => text !== 'Threshold holds in the heat.',
    )
    expect(events.map((e) => e.translating)).toEqual([true, false, true])
  })

  it('shows the texts in the interface language (ai-trainer-ops#215)', () => {
    const events = recommendationEvents([question()], [hypothesis()], [experiment()], undefined, (text) => `DE ${text}`)
    expect(events.map((e) => e.body)).toEqual([
      'DE Recover faster with a rest day?',
      'DE Threshold holds in the heat.',
      'DE Does a long warmup help VO2 efforts?',
    ])
  })

  it('drops answered / refuted / completed items that have run their course', () => {
    const events = recommendationEvents(
      [question({ status: 'answered' }), question({ id: 'q2', status: 'dismissed' })],
      [hypothesis({ status: 'refuted' }), hypothesis({ id: 'h2', status: 'confirmed' })],
      [experiment({ status: 'completed' }), experiment({ id: 'e2', status: 'dismissed' })],
    )
    expect(events).toEqual([])
  })

  it('shows no card for a starting assumption, which the opening message and the pinned question already hold (ai-trainer-ops#338 T7)', () => {
    const events = recommendationEvents(
      [],
      [hypothesis({ category: 'starting_weekly_volume' }), hypothesis({ id: 'h2' })],
      [],
    )
    expect(events.map((e) => e.id)).toEqual(['hypothesis-h2'])
  })
})

describe('buildFeed with activities (ai-trainer-ops#351)', () => {
  it('sorts activities in with exchanges and events, newest first', () => {
    const feed = buildFeed(
      [{ id: 'x', messages: [{ role: 'user', content: 'hi', timestamp: '2026-06-15T09:00:00.000Z' }] }],
      planUpdateEvents([entry({ recordedAt: '2026-06-15T11:00:00.000Z' })]),
      [{ id: 'activity-1', timestamp: '2026-06-15T10:00:00.000Z', node: null }],
    )
    expect(feed.map((item) => item.type)).toEqual(['event', 'activity', 'exchange'])
  })
})

describe('the plan-change line in plain words and in its place (ai-trainer-ops#391 U5)', () => {
  it('names the day and says what changed as a person would', () => {
    const [event] = planUpdateEvents(
      [
        entry({
          oldDay: { workoutType: 'endurance', title: 'Base', durationMinutes: 90 },
          newDay: { workoutType: 'rest', title: 'Base', durationMinutes: 0 },
        }),
      ],
      undefined,
      'en-GB',
    )
    expect(event.body).toBe('Mon 15 Jun: rest instead of endurance, no longer 1 h 30 min')
    expect(event.body).not.toMatch(/→|type |duration /)
  })

  it('says it in German on a German screen', () => {
    const t: Translate = (text, vars) => translate('de', text, vars)
    const [event] = planUpdateEvents(
      [
        entry({
          oldDay: { workoutType: 'endurance', title: 'Base', durationMinutes: 60 },
          newDay: { workoutType: 'recovery', title: 'Spin', durationMinutes: 45 },
        }),
      ],
      t,
      'de-DE',
    )
    expect(event.title).toBe('Aus unserem Chat')
    expect(event.body).toBe('Mo., 15. Juni: Erholung statt Ausdauer, „Spin“ statt „Base“, 45 min statt 1 h')
  })

  it('puts the line a chat message set off below that exchange, not above it', () => {
    const exchange = {
      id: 'x',
      messages: [
        { role: 'user' as const, content: 'No time on Saturday', timestamp: '2026-06-15T09:00:00.000Z' },
        { role: 'assistant' as const, content: 'Moved it.', timestamp: '2026-06-15T09:00:20.000Z' },
      ],
    }
    // Recorded while the reply was being written: after the athlete's message,
    // before the reply was saved.
    const events = planUpdateEvents([entry({ recordedAt: '2026-06-15T09:00:10.000Z' })])
    const feed = buildFeed([exchange], events)
    // Newest first: the line is newer than the exchange, so it reads below it.
    expect(feed.map((item) => item.type)).toEqual(['event', 'exchange'])
  })

  it('keeps a line from before the athlete wrote above their message', () => {
    const exchange = {
      id: 'x',
      messages: [{ role: 'user' as const, content: 'Hi', timestamp: '2026-06-15T09:00:00.000Z' }],
    }
    const feed = buildFeed([exchange], planUpdateEvents([entry({ recordedAt: '2026-06-15T08:00:00.000Z' })]))
    expect(feed.map((item) => item.type)).toEqual(['exchange', 'event'])
  })
})
