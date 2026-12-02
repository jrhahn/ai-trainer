import { describe, expect, it } from 'vitest'
import { endsWithQuestion } from './endsWithQuestion'

describe('endsWithQuestion (ai-trainer-ops#346)', () => {
  it.each([
    'Shall I make Wednesday easy too?',
    'Soll ich den Mittwoch auch locker machen?  ',
    '**Passt dir das?**',
    'Sag mir: „Lieber Samstag oder Sonntag?“',
    '(Or would you rather rest?)',
  ])('reads %j as a question', (text) => {
    expect(endsWithQuestion(text)).toBe(true)
  })

  it.each(['Rest today.', 'Was it hard? Then rest today.', '', 'Why? Because the week is long.'])(
    'reads %j as no question',
    (text) => {
      expect(endsWithQuestion(text)).toBe(false)
    },
  )
})
