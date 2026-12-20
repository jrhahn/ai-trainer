import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import { translate, type Translate } from '../i18n'
import { shownFact } from './learnedFact'

const german: Translate = (text, vars) => translate('de', text, vars)
const english: Translate = (text, vars) => translate('en', text, vars)
const same = (text: string) => text

// A tapped answer among the learned facts was English on a German screen
// (ai-trainer-ops#391 U2).
describe('shownFact', () => {
  it('words a tapped answer in German, the question and the answer through the plan texts', () => {
    const planText = (text: string) => (text === 'How many hours a week?' ? 'Wie viele Stunden pro Woche?' : text)
    expect(shownFact('Asked "How many hours a week?", answered "5 to 7".', planText, german)).toBe(
      'Auf die Frage „Wie viele Stunden pro Woche?“ hast du „5 to 7“ geantwortet.',
    )
  })

  it('words it in English too', () => {
    expect(shownFact('Asked "Do you race?", answered "No".', same, english)).toBe(
      'Asked “Do you race?”, you answered “No”.',
    )
  })

  it('leaves any other fact to the plan texts', () => {
    expect(shownFact('Rides early in the morning.', (text) => `DE ${text}`, german)).toBe('DE Rides early in the morning.')
    // Cut at 240 characters by the server: not the whole frame, so as it is.
    expect(shownFact('Asked "A very long question', same, german)).toBe('Asked "A very long question')
  })

  it('still matches the fact the backend writes, word for word', () => {
    const source = readFileSync(resolve(__dirname, '../../../backend/services/athlete_inquiry.py'), 'utf8')
    expect(source).toContain(`fact = f'Asked "{inquiry.question}", answered "{label}".'`)
  })
})
