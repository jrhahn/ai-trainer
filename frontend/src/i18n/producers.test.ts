import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import { DE } from './de'
import { syncErrorMessage } from '../hooks/useStravaSync'
import { RATING_LEVELS } from '../utils/rideRating'

// Strings that reach t() as values rather than literals translate only when
// de.ts has their exact key, and a missing one falls back to English without a
// word (review of #950, ai-trainer-ops#121). Each producer is walked here.
describe('every dynamically translated string has a German key', () => {
  it('the four sync error sentences', () => {
    const refused = Object.assign(new Error('x'), { status: 403 })
    const other = new Error('x')
    for (const source of ['strava', 'intervals'] as const) {
      for (const error of [refused, other]) {
        const sentence = syncErrorMessage(source, error)
        expect(DE[sentence], sentence).toBeDefined()
      }
    }
  })

  it('every rating level the backend scorer stores (ai-trainer-ops#391 U11)', () => {
    // The backend owns the levels; the card shows them through t().
    const scorer = readFileSync(resolve(__dirname, '../../../backend/domain/plan_compliance.py'), 'utf8')
    const level = (name: string) => scorer.match(new RegExp(`^${name} = "([^"]+)"$`, 'm'))![1]
    const backend = ['AS_PLANNED', 'CLOSE_TO_PLAN', 'DIFFERENT_FROM_PLAN', 'VERY_DIFFERENT'].map(level)
    expect(backend).toEqual([...RATING_LEVELS])
    for (const label of RATING_LEVELS) expect(DE[label], label).toBeDefined()
  })

  it('every sentence the history import ends with (ai-trainer-ops#284)', () => {
    const jobs = readFileSync(resolve(__dirname, '../../../backend/services/import_jobs.py'), 'utf8')
    const block = jobs.slice(jobs.indexOf('IMPORT_ERRORS = {')).split(/\n\}/)[0]
    const sentences = [...block.matchAll(/: "([^"]+)"/g)].map((m) => m[1])
    sentences.push(jobs.match(/^ACTIVITY_FAILED = "([^"]+)"$/m)![1])
    expect(sentences.length).toBe(5)
    for (const sentence of sentences) expect(DE[sentence], sentence).toBeDefined()
  })

  it('every week focus the season plan sends', () => {
    // Fixed English phrases from the backend, shown as "This week: Base ·
    // aerobic endurance". They stayed English in German until 2026-10-24.
    const backend = (file: string) => readFileSync(resolve(__dirname, '../../../backend/services', file), 'utf8')
    const season = backend('season_plan.py')
    const phase = backend('training_phase.py')
    const block = (source: string, name: string) => source.slice(source.indexOf(`${name} = `)).split(/\n[)}]/)[0]
    const quoted = (text: string) => [...text.matchAll(/"([^"]+)"/g)].map((m) => m[1])
    const foci = [
      ...quoted(block(season, 'PHASE_FOCUS')),
      ...quoted(season.match(/^EARLY_BUILD_FOCUS = .*$/m)![0]),
      ...quoted(season.match(/^LATE_BUILD_FOCUS = .*$/m)![0]),
      ...quoted(block(phase, 'MAINTENANCE_FOCI')),
    ]
    expect(foci.length).toBeGreaterThanOrEqual(9)
    for (const focus of foci) expect(DE[focus], focus).toBeDefined()
  })

  it('every name the store gives a failed load', () => {
    const store = readFileSync(resolve(__dirname, '../store/useAppStore.ts'), 'utf8')
    const names = [...store.matchAll(/failed\.push\('([^']+)'\)/g)].map((m) => m[1])
    expect(names.length).toBeGreaterThanOrEqual(5)
    for (const name of names) expect(DE[name], name).toBeDefined()
  })
})
