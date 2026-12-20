import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import {
  describeEntry,
  groupEntriesByDate,
  sourceLabel,
  summarizeDayChange,
} from './planHistory'
import type { PlanDayHistoryEntry } from '../services/user'
import { translate, type Translate } from '../i18n'
import { planUpdateEvents } from './coachTimeline'

describe('sourceLabel', () => {
  it('maps known trigger keys to friendly labels', () => {
    // Plain words, not the pipeline's (ai-trainer-ops#391 U5).
    expect(sourceLabel('coach_chat')).toBe('From our chat')
    expect(sourceLabel('ride_review')).toBe('After your ride')
    expect(sourceLabel('activity_import')).toBe('After a synced activity')
    expect(sourceLabel('generate')).toBe('Your new plan')
    expect(sourceLabel('nightly_maintenance')).toBe('Nightly plan check')
    // Resolving an ambiguous match ticks the session; the history has to say it
    // was the athlete's own answer, not another automatic sync (#574).
    expect(sourceLabel('manual_match')).toBe('Match you confirmed')
    // Logging a session ticks it too, under its own trigger (ai-trainer-ops#111).
    expect(sourceLabel('workout_log')).toBe('Activity you logged')
    // Well again: the illness's rest days came back (ai-trainer-ops#232).
    expect(sourceLabel('illness_return')).toBe('Sessions back after the illness')
    expect(sourceLabel('clearance_hold')).toBe('Paused until a doctor has checked it')
    expect(sourceLabel('clearance_return')).toBe("Sessions back after the doctor's all-clear")
    // An illness guards the plan at once (ai-trainer-ops#384).
    expect(sourceLabel('illness_hold')).toBe('Eased or paused while you are ill')
    // The coach's one look after an intervals.icu connect (ai-trainer-ops#306).
    expect(sourceLabel('history_review')).toBe('Look at your imported rides')
    // The rebuild that replaced it (ai-trainer-ops#306, the owner's (c)).
    expect(sourceLabel('history_rebuild')).toBe('Rebuilt from your imported rides')
  })

  it('names every trigger the backend records, in English and German (ai-trainer-ops#306)', () => {
    // A trigger without a label of its own reads "History Rebuild" in either
    // language, title-cased from its key.
    const pipeline = readFileSync(resolve(__dirname, '../../../backend/services/plan_pipeline.py'), 'utf8')
    const block = pipeline.slice(pipeline.indexOf('_SOURCE_POLICY')).split('\n}')[0]
    const keys = [...block.matchAll(/^\s+"(\w+)": \(/gm)].map((m) => m[1])
    const german: Translate = (key, values) => translate('de', key, values)

    expect(keys).toContain('history_rebuild')
    expect(keys.length).toBeGreaterThan(12)
    for (const key of keys) {
      const fallback = key.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase())
      expect(sourceLabel(key), key).not.toBe(fallback)
      expect(sourceLabel(key, german), key).not.toBe(sourceLabel(key))
    }
  })

  it('names a logged session in German', () => {
    const t: Translate = (key, values) => translate('de', key, values)
    expect(sourceLabel('workout_log', t)).toBe('Von dir eingetragene Aktivität')
    expect(sourceLabel('illness_return', t)).toBe('Einheiten nach der Krankheit zurück')
    expect(sourceLabel('history_review', t)).toBe('Blick auf deine importierten Fahrten')
    expect(sourceLabel('history_rebuild', t)).toBe('Neu aufgebaut aus deinen importierten Fahrten')
  })

  it('title-cases unknown keys as a fallback', () => {
    expect(sourceLabel('some_new_trigger')).toBe('Some New Trigger')
  })
})

describe('summarizeDayChange', () => {
  it('describes an added day', () => {
    expect(summarizeDayChange(null, { workoutType: 'intervals', title: 'VO2max' })).toBe(
      'Added intervals — VO2max',
    )
  })

  it('describes a removed day', () => {
    expect(summarizeDayChange({ workoutType: 'intervals', title: 'VO2max' }, null)).toBe(
      'Removed intervals — VO2max',
    )
  })

  it('falls back to "workout" when an added/removed day has no type or title', () => {
    expect(summarizeDayChange(null, {})).toBe('Added workout')
    expect(summarizeDayChange({}, null)).toBe('Removed workout')
  })

  it('returns "No change" when both days are null', () => {
    expect(summarizeDayChange(null, null)).toBe('No change')
  })

  it('describes changed fields', () => {
    const summary = summarizeDayChange(
      { workoutType: 'endurance', durationMinutes: 90 },
      { workoutType: 'recovery', durationMinutes: 45 },
    )
    // In plain words, the duration in the app's one format (ai-trainer-ops#391 U2, U5).
    expect(summary).toBe('recovery instead of endurance, 45 min instead of 1 h 30 min')
  })

  it('describes a title change', () => {
    expect(
      summarizeDayChange({ title: 'Old title' }, { title: 'New title' }),
    ).toBe('“New title” instead of “Old title”')
  })

  it('says what a day no longer has, or now has, when one side is missing', () => {
    const summary = summarizeDayChange(
      { workoutType: 'endurance', title: 'A', durationMinutes: 60 },
      {},
    )
    expect(summary).toBe('no longer endurance, no longer “A”, no longer 1 h')
    expect(summarizeDayChange({}, { workoutType: 'tempo', durationMinutes: 45 })).toBe('now tempo, now 45 min')
  })

  it('falls back to "Minor adjustment" when the compared fields are unchanged', () => {
    const day = { workoutType: 'endurance' as const, title: 'A', durationMinutes: 60 }
    expect(summarizeDayChange(day, { ...day })).toBe('Minor adjustment')
  })

  it('reports when a day is marked complete', () => {
    const day = { workoutType: 'endurance' as const, title: 'A', durationMinutes: 60 }
    expect(summarizeDayChange(day, { ...day, completed: true })).toBe('marked as done')
  })
})

describe('describeEntry', () => {
  const base: PlanDayHistoryEntry = {
    id: 'h1',
    date: '2026-05-01',
    source: 'auto_adapt',
    applied: true,
    recordedAt: '2026-05-01T10:00:00Z',
    batchId: 'b1',
    oldDay: { workoutType: 'endurance' },
    newDay: { workoutType: 'recovery' },
  }

  it('frames an applied change plainly', () => {
    expect(describeEntry(base)).toBe('Automatic adjustment: recovery instead of endurance')
  })

  it('frames a blocked change as kept-your-version', () => {
    expect(describeEntry({ ...base, applied: false })).toBe(
      'Automatic adjustment: suggested recovery instead of endurance, your version stayed',
    )
  })
})

describe('groupEntriesByDate', () => {
  const entry = (id: string, date: string): PlanDayHistoryEntry => ({
    id,
    date,
    source: 'user_edit',
    applied: true,
    recordedAt: `${date}T10:00:00Z`,
    batchId: `batch-${id}`,
    oldDay: null,
    newDay: { workoutType: 'endurance' },
  })

  it('groups entries by training day, latest day first, preserving entry order', () => {
    const groups = groupEntriesByDate([
      entry('a', '2026-05-02'),
      entry('b', '2026-05-01'),
      entry('c', '2026-05-02'),
    ])

    expect(groups.map((g) => g.date)).toEqual(['2026-05-02', '2026-05-01'])
    expect(groups[0].entries.map((e) => e.id)).toEqual(['a', 'c'])
    expect(groups[1].entries.map((e) => e.id)).toEqual(['b'])
  })

  it('returns an empty array for no entries', () => {
    expect(groupEntriesByDate([])).toEqual([])
  })
})

describe('in German (ai-trainer-ops#103 Q27)', () => {
  const t: Translate = (text, vars) => translate('de', text, vars)

  it('names the change and keeps the nouns capitalised', () => {
    const entry = {
      id: 'h1',
      date: '2026-10-16',
      source: 'nightly_maintenance',
      applied: false,
      recordedAt: '2026-10-16T00:00:00Z',
      oldDay: { workoutType: 'rest', title: 'Rest' },
      newDay: { workoutType: 'endurance', title: 'Rest' },
    } as PlanDayHistoryEntry

    expect(describeEntry(entry, 'de')).toBe(
      'Nächtliche Planprüfung: vorgeschlagen war Ausdauer statt Ruhetag, deine Version bleibt',
    )
  })

  it('counts a batch in German', () => {
    const day = (date: string) => ({
      id: date,
      date,
      source: 'generate',
      applied: true,
      recordedAt: '2026-10-16T00:00:00Z',
      batchId: 'b1',
      oldDay: null,
      newDay: { workoutType: 'rest', title: 'Rest' },
    }) as unknown as PlanDayHistoryEntry

    const [event] = planUpdateEvents([day('2026-10-16'), day('2026-10-17')], t, 'de-DE')

    expect(event.title).toBe('Dein neuer Plan')
    expect(event.body).toBe('Dein Plan hat sich an 2 Tagen geändert (2 neu)')
  })
})

describe('describeEntry in the interface language (ai-trainer-ops#258)', () => {
  it('names the day by its title in the interface language', () => {
    const entry: PlanDayHistoryEntry = {
      id: 'e1',
      date: '2026-10-27',
      source: 'nightly_maintenance',
      applied: true,
      recordedAt: '2026-10-26T03:00:00Z',
      batchId: 'b1',
      oldDay: { workoutType: 'endurance', title: 'Endurance Ride' },
      newDay: { workoutType: 'recovery', title: 'Recovery Spin' },
    }

    const text = describeEntry(entry, 'de', (title) => `DE ${title}`)

    expect(text).toContain('„DE Endurance Ride“')
    expect(text).toContain('„DE Recovery Spin“')
  })

  it('names a side without a title plainly, and keeps the English without `shown`', () => {
    const shown = (title: string) => `DE ${title}`
    expect(summarizeDayChange({ workoutType: 'endurance', title: 'Base' }, { workoutType: 'endurance' }, undefined, shown)).toBe(
      'no longer “DE Base”',
    )
    expect(summarizeDayChange({ workoutType: 'endurance' }, { workoutType: 'endurance', title: 'Spin' }, undefined, shown)).toBe(
      'now “DE Spin”',
    )
    expect(
      describeEntry({
        id: 'e2',
        date: '2026-10-27',
        source: 'coach_chat',
        applied: true,
        recordedAt: '2026-10-26T03:00:00Z',
        batchId: null,
        oldDay: null,
        newDay: { workoutType: 'recovery', title: 'Recovery Spin' },
      }),
    ).toContain('— Recovery Spin')
  })
})
