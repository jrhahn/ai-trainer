import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import { translate } from './index'

// Server messages with numbers in them (ai-trainer-ops#121, slice 3).
describe('server messages with numbers, in German', () => {
  const allowance =
    'You have used the free coaching allowance: 5,000,000 of 5,000,000 tokens in the last 30 days. ' +
    'Add your own AI key (Gemini or OpenAI) in Settings to keep going without a limit, or get in touch ' +
    'with whoever runs this coach. The allowance frees up again as older usage ages out of the 30-day window.'

  it('words the spent allowance with German numbers', () => {
    const german = translate('de', allowance)
    expect(german).toMatch(/^Du hast das freie Coaching-Kontingent aufgebraucht: 5\.000\.000 von 5\.000\.000 Tokens in den letzten 30 Tagen\./)
    expect(german).toContain('30-Tage-Fenster')
    expect(translate('en', allowance)).toBe(allowance)
  })

  it('falls through to English when the two day counts disagree', () => {
    // The window length must be the same number as "the last N days"; a backend
    // that ever split them would print a wrong German number otherwise.
    const mismatched = allowance.replace('30-day window', '7-day window')
    expect(translate('de', mismatched)).toBe(mismatched)
  })

  it('is still the sentence the backend writes, word for word', () => {
    // token_accounting.py builds it from f-string parts; each fixed part must stay.
    // These source checks are deliberately literal: reformatting the backend (a
    // changed quote style, a parenthesised concatenation) fails them, and the
    // failing `part` names what to look at.
    const source = readFileSync(resolve(__dirname, '../../../backend/services/token_accounting.py'), 'utf8')
      .replace(/(["'])\s*\n\s*f?\1/g, '')
    for (const part of [
      'You have used the free coaching allowance: ',
      ' tokens in the last ',
      ' days. Add your own AI key (Gemini or OpenAI) in Settings to keep going without a limit, or get in touch with whoever runs this coach. The allowance frees up again as older usage ages out of the ',
      '-day window.',
    ]) {
      expect(source, part).toContain(part)
    }
  })

  it('words the password reset reply, minutes included, as the auth router writes it', () => {
    const reply = 'If this address has an account, a link to reset the password is on its way. It works for 60 minutes.'
    expect(translate('de', reply)).toBe(
      'Wenn zu dieser Adresse ein Konto gehört, ist ein Link zum Zurücksetzen des Passworts unterwegs. Er gilt 60 Minuten.'
    )
    const source = readFileSync(resolve(__dirname, '../../../backend/routers/auth_router.py'), 'utf8')
      .replace(/(["'])\s*\n\s*f?\1/g, '')
    expect(source).toContain('If this address has an account, a link to reset the password is on its way. It works for ')
    expect(source).toContain(' minutes.')
    expect(translate('de', reply.replace('60 minutes', '1 minutes'))).toMatch(/Er gilt 1 Minute\.$/)
    // A backend that fixes its own plural keeps matching.
    expect(translate('de', reply.replace('60 minutes', '1 minute'))).toMatch(/Er gilt 1 Minute\.$/)
  })

  it('words a race in the coach notes, as the races router writes it there (ai-trainer-ops#258)', () => {
    expect(translate('de', '2026-08-30 at 07:00: 120 km, 2000 m climbing')).toBe(
      '30.08.2026 um 07:00: 120 km, 2000 Höhenmeter'
    )
    expect(translate('de', '2027-05-01: 42.2 km, 350 m climbing')).toBe('01.05.2027: 42,2 km, 350 Höhenmeter')
    expect(translate('en', '2027-05-01: 42.2 km, 350 m climbing')).toBe('2027-05-01: 42.2 km, 350 m climbing')
    // A name, a discipline and a duration; no distance (ai-trainer-ops#429).
    expect(
      translate('de', '2027-06-12: "Hill, up and down", MTB marathon, over a fixed time of 6 h, 2400 m climbing')
    ).toBe('12.06.2027: „Hill, up and down“, MTB-Marathon, über eine feste Zeit von 6 h, 2400 Höhenmeter')
    expect(translate('de', '2027-06-12: MTB cross-country (XC) race, expected to take about 1 h 30 min')).toBe(
      '12.06.2027: MTB-Cross-Country (XC), erwartet etwa 1 h 30 min'
    )
    expect(translate('de', '2027-06-12: "Club race"')).toBe('12.06.2027: „Club race“')
    expect(translate('de', '2027-06-12: race')).toBe('12.06.2027: Rennen')
    const source = readFileSync(resolve(__dirname, '../../../backend/routers/users/races.py'), 'utf8')
      .replace(/(["'])\s*\n\s*f?\1/g, '')
    expect(source).toContain('time_part = f" at {event.start_time}" if event.start_time else ""')
    expect(source).toContain('return f"{event.date}{time_part}: {facts}"')
    const facts = readFileSync(resolve(__dirname, '../../../backend/domain/race_facts.py'), 'utf8')
    for (const [, words] of facts.matchAll(/^ {4}"[a-z_]+": "([^"]+)",$/gm)) {
      expect(translate('de', `2027-06-12: ${words}`), words).toMatch(/^12\.06\.2027: /)
    }
  })

  it('words the limits the chat stores, every session and a weekday (ai-trainer-ops#185, #231)', () => {
    expect(translate('de', 'At most 60 min per session')).toBe('Höchstens 60 min pro Einheit')
    expect(translate('de', 'At most 60 min on Tuesdays')).toBe('Dienstags höchstens 60 min')
    expect(translate('de', 'At most 45 min on Saturdays')).toBe('Samstags höchstens 45 min')
    const source = readFileSync(resolve(__dirname, '../../../backend/domain/availability.py'), 'utf8')
    expect(source).toContain('return f"At most {minutes} min per session"')
    expect(source).toContain('return f"At most {minutes} min on {weekday.capitalize()}s"')
  })

  it('words the pinned and freed days and the goals the chat stores (ai-trainer-ops#265)', () => {
    expect(translate('de', 'Long ride on Saturday 2026-10-31')).toBe('Lange Ausfahrt am Samstag, 31.10.')
    expect(translate('de', 'Long ride on Sunday 2026-11-01, at least 180 min')).toBe(
      'Lange Ausfahrt am Sonntag, 01.11., mindestens 180 min',
    )
    expect(translate('de', 'No training on Wednesday 2026-11-04')).toBe('Kein Training am Mittwoch, 04.11.')
    expect(translate('de', 'No rides on Saturday 2026-11-21')).toBe('Keine Fahrten am Samstag, 21.11.')
    expect(translate('de', '4,000 m of climbing in one ride')).toBe('4.000 Höhenmeter in einer Fahrt')
    expect(translate('de', '12,500 m of climbing in one week')).toBe('12.500 Höhenmeter in einer Woche')
    expect(translate('de', '200 km in one week')).toBe('200 km in einer Woche')
    expect(translate('de', '160 km in one ride')).toBe('160 km in einer Fahrt')
    const availability = readFileSync(resolve(__dirname, '../../../backend/domain/availability.py'), 'utf8')
    expect(availability).toContain('when = f"{WEEKDAY_LABELS[day.weekday()].capitalize()} {day.isoformat()}"')
    expect(availability).toContain('return f"Long ride on {when}" + (f", at least {minutes} min" if minutes else "")')
    expect(availability).toContain('return f"No training on {when}"')
    const goals = readFileSync(resolve(__dirname, '../../../backend/services/goal_progress.py'), 'utf8')
    expect(goals).toContain('return f"{value:,.0f} m" if metric == ELEVATION else f"{value:,.0f} km"')
    expect(goals).toContain('what = "of climbing" if metric == ELEVATION else ""')
    expect(goals).toContain('where = "in one ride" if scope == RIDE else "in one week"')
  })

  it('words a limit for the next such day only (ai-trainer-ops#295)', () => {
    expect(translate('de', 'At most 120 min on Saturday 2026-10-31 only')).toBe('Nur Samstag, 31.10.: höchstens 120 min')
    expect(translate('de', 'At most 60 min on Tuesday 2026-11-03 only')).toBe('Nur Dienstag, 03.11.: höchstens 60 min')
    const source = readFileSync(resolve(__dirname, '../../../backend/domain/availability.py'), 'utf8')
    expect(source).toContain('return f"At most {minutes} min on {weekday.capitalize()} {constraint_date} only"')
  })

  it('words "plan day N is invalid" as routers/users/plan.py writes it', () => {
    const source = readFileSync(resolve(__dirname, '../../../backend/routers/users/plan.py'), 'utf8')
    expect(source).toContain('plan day {index} is invalid')
    expect(translate('de', 'plan day 3 is invalid')).toBe('Plantag 3 ist ungültig.')
  })

  it.each([
    ['Input should be less than or equal to 700', 'Der Wert darf höchstens 700 sein.'],
    ['Input should be greater than or equal to 1', 'Der Wert muss mindestens 1 sein.'],
    ['Input should be less than 5', 'Der Wert muss kleiner als 5 sein.'],
    ['Input should be greater than 0', 'Der Wert muss größer als 0 sein.'],
    ['Input should be less than or equal to 0.5', 'Der Wert darf höchstens 0,5 sein.'],
    ['String should have at most 2000 characters', 'Höchstens 2000 Zeichen.'],
    ['String should have at least 1 character', 'Mindestens 1 Zeichen.'],
    ['Field required', 'Dieses Feld fehlt.'],
    ['Input should be a valid integer, unable to parse string as an integer', 'Bitte eine ganze Zahl eingeben.'],
    ['Input should be a valid number, unable to parse string as a number', 'Bitte eine Zahl eingeben.'],
    ['plan day 3 is invalid', 'Plantag 3 ist ungültig.'],
    ['Input should be a valid string', 'Bitte einen Text eingeben.'],
    ['Input should be a valid boolean, unable to interpret input', 'Bitte ja oder nein wählen.'],
    ['value is not a valid email address: An email address must have an @-sign.', 'Das ist keine gültige E-Mail-Adresse.'],
    ["String should match pattern '^\\d{4}-\\d{2}-\\d{2}$'", 'Das Format stimmt nicht.'],
    ["Input should be 'cycling', 'running' or 'strength'", 'Bitte einen der angebotenen Werte wählen.'],
  ])('translates "%s"', (english, german) => {
    expect(translate('de', english)).toBe(german)
  })

  it('words a refused key with its provider, as llm.py writes it', () => {
    const refused = 'The AI provider (gemini) refused the API key. If you added your own key, check it in Settings → Your AI Provider Key.'
    expect(translate('de', refused)).toBe(
      'Der KI-Anbieter (gemini) hat den API-Schlüssel abgelehnt. Wenn du einen eigenen Schlüssel hinterlegt hast, prüf ihn unter Coach & KI → Dein KI-Schlüssel.'
    )
    const source = readFileSync(resolve(__dirname, '../../../backend/services/llm.py'), 'utf8').replace(/(["'])\s*\n\s*f?\1/g, '')
    expect(source).toContain('refused the API key. If you added your own key, check it in Settings → Your AI Provider Key.')
  })

  it('leaves a message no pattern knows as it is', () => {
    expect(translate('de', 'Something else entirely, 42 times')).toBe('Something else entirely, 42 times')
  })
})

// The chips for glandular fever (ai-trainer-ops#387).
describe('the glandular-fever chips, in German', () => {
  it('words the month and the doctor’s OK with German dates', () => {
    expect(
      translate('de', "Glandular fever since 2026-12-19: no hard training until 2027-01-15 and a doctor's OK"),
    ).toBe('Pfeiffersches Drüsenfieber seit 19.12.2026: kein hartes Training bis 15.01.2027 und bis zum ärztlichen Okay')
    expect(translate('de', 'Glandular fever cleared by a doctor: build up gradually')).toBe(
      'Pfeiffersches Drüsenfieber ärztlich freigegeben: Steig langsam wieder ein',
    )
  })

  it('is still the label the backend writes', () => {
    const source = readFileSync(resolve(__dirname, '../../../backend/domain/athlete_states.py'), 'utf8')
    expect(source).toContain('f"Glandular fever since {starts_on.isoformat()}: no hard training "')
    expect(source).toContain('f"until {until.isoformat()} and a doctor\'s OK"')
    expect(source).toContain('"Glandular fever cleared by a doctor: build up gradually"')
  })
})

// Every state chip under a coach reply, in German with German dates. A kind
// added to athlete_states.py without a row here fails the first test: give it
// its German words in de.ts and a row below.
describe('the state chips, in German', () => {
  const chips: Record<string, ReadonlyArray<readonly [string, string]>> = {
    ill: [
      ['Ill since 2026-12-18', 'Krank seit 18.12.2026'],
      ['Ill until 2026-12-21', 'Krank bis 21.12.2026'],
    ],
    fever: [
      ['Ill with fever since 2026-12-18: no training', 'Krank mit Fieber seit 18.12.2026: kein Training'],
      ['Ill with fever until 2026-12-21: no training', 'Krank mit Fieber bis 21.12.2026: kein Training'],
    ],
    reduced: [['Less to give on 2026-12-20', 'Weniger Kraft am 20.12.2026']],
    tired: [['Tired for days: easy until 2026-12-22', 'Seit Tagen müde: locker bis 22.12.2026']],
    clearance: [
      [
        'Warning sign on 2026-12-19: no training until a doctor has checked it',
        'Warnzeichen am 19.12.2026: kein Training, bis eine Ärztin oder ein Arzt es abgeklärt hat',
      ],
      ['Cleared by a doctor: the plan goes on', 'Ärztlich freigegeben: Der Plan geht weiter'],
    ],
    injury: [
      [
        'Pain since 2026-12-17: no big-gear or low-cadence work',
        'Schmerzen seit 17.12.2026: keine dicken Gänge, keine niedrige Trittfrequenz',
      ],
    ],
    mono: [
      [
        "Glandular fever since 2026-12-19: no hard training until 2027-01-15 and a doctor's OK",
        'Pfeiffersches Drüsenfieber seit 19.12.2026: kein hartes Training bis 15.01.2027 und bis zum ärztlichen Okay',
      ],
      [
        'Glandular fever cleared by a doctor: build up gradually',
        'Pfeiffersches Drüsenfieber ärztlich freigegeben: Steig langsam wieder ein',
      ],
    ],
  }
  // Not tied to one kind: an illness taken back or over.
  const ending: ReadonlyArray<readonly [string, string]> = [
    ['Not ill: the illness is removed', 'Doch nicht krank: Die Krankheit ist gelöscht'],
    ['Well again: easy days until 2026-12-23', 'Wieder gesund: lockere Tage bis 23.12.2026'],
  ]
  const source = readFileSync(resolve(__dirname, '../../../backend/domain/athlete_states.py'), 'utf8')

  it('has German words for every kind the backend stores', () => {
    const kinds = [...source.matchAll(/^KIND_\w+ = "(\w+)"$/gm)].map((m) => m[1]).sort()
    expect(kinds.length).toBeGreaterThan(0)
    expect(kinds).toEqual(Object.keys(chips).sort())
  })

  it.each([...Object.values(chips).flat(), ...ending])('words “%s” in German', (english, german) => {
    expect(translate('de', english)).toBe(german)
    expect(translate('en', english)).toBe(english)
  })

  it('is still the label the backend writes', () => {
    for (const part of [
      'f"Warning sign on {starts_on.isoformat()}: no training until a doctor "',
      '"has checked it"',
      'return f"Pain since {starts_on.isoformat()}: no big-gear or low-cadence work"',
      'return f"Ill with fever since {starts_on.isoformat()}: no training"',
      'return f"Ill with fever until {ends_on.isoformat()}: no training"',
      'return f"Ill since {starts_on.isoformat()}"',
      'return f"Ill until {ends_on.isoformat()}"',
      'return f"Tired for days: easy until {(ends_on or starts_on).isoformat()}"',
      'return f"Less to give on {starts_on.isoformat()}"',
      'return "Not ill: the illness is removed"',
      'return "Cleared by a doctor: the plan goes on"',
      'f"Well again: easy days until "',
      'f"{(ends_on + timedelta(days=easy_days)).isoformat()}"',
    ]) {
      expect(source, part).toContain(part)
    }
  })
})
