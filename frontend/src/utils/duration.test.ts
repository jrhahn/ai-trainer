import { describe, expect, it } from 'vitest'
import { formatHourRange, formatMinuteRange, formatMinutes, formatSeconds, hoursNumber } from './duration'
import { formatNumber } from '../i18n'

// One duration format for the whole app, a decimal comma in German
// (ai-trainer-ops#391 U2).
describe('formatMinutes', () => {
  it('writes zero as minutes', () => {
    expect(formatMinutes(0)).toBe('0 min')
  })

  it('keeps anything under the hour in minutes', () => {
    expect(formatMinutes(1)).toBe('1 min')
    expect(formatMinutes(45)).toBe('45 min')
    expect(formatMinutes(59)).toBe('59 min')
  })

  it('writes exact hours without minutes', () => {
    expect(formatMinutes(60)).toBe('1 h')
    expect(formatMinutes(180)).toBe('3 h')
  })

  it('writes hours and minutes with a space before each unit', () => {
    expect(formatMinutes(61)).toBe('1 h 1 min')
    expect(formatMinutes(90)).toBe('1 h 30 min')
    expect(formatMinutes(605)).toBe('10 h 5 min')
  })

  it('rounds a fraction of a minute, and never goes below zero', () => {
    expect(formatMinutes(44.6)).toBe('45 min')
    expect(formatMinutes(59.6)).toBe('1 h')
    expect(formatMinutes(-5)).toBe('0 min')
  })
})

describe('formatSeconds', () => {
  it('is empty without a duration', () => {
    expect(formatSeconds(undefined)).toBe('')
    expect(formatSeconds(null)).toBe('')
    expect(formatSeconds(0)).toBe('')
  })

  it('writes seconds in the same format as minutes', () => {
    expect(formatSeconds(45 * 60)).toBe('45 min')
    expect(formatSeconds(2 * 3600)).toBe('2 h')
    expect(formatSeconds(5430)).toBe('1 h 31 min')
  })
})

describe('hoursNumber and formatNumber', () => {
  it('uses a decimal comma in German and a point in English', () => {
    expect(hoursNumber(150, 'de')).toBe('2,5')
    expect(hoursNumber(150, 'en')).toBe('2.5')
    expect(formatNumber(10.5, 'de')).toBe('10,5')
    expect(formatNumber(10.5, 'en')).toBe('10.5')
  })

  it('drops trailing zeros and rounds to the digits asked for', () => {
    expect(hoursNumber(180, 'de')).toBe('3')
    expect(hoursNumber(100, 'de')).toBe('1,67')
    expect(formatNumber(3.25, 'de', 1)).toBe('3,3')
    expect(formatNumber(1234.5, 'de')).toBe('1234,5')
  })
})

describe('formatMinuteRange', () => {
  it('collapses a window whose ends meet', () => {
    expect(formatMinuteRange(90, 90, 'de')).toBe('1 h 30 min')
  })

  it('writes a window up to the hour in minutes', () => {
    expect(formatMinuteRange(40, 50, 'de')).toBe('40–50 min')
    expect(formatMinuteRange(45, 60, 'de')).toBe('45–60 min')
  })

  it('writes a window of hours with the language’s decimal mark', () => {
    expect(formatMinuteRange(150, 180, 'de')).toBe('2,5–3 h')
    expect(formatMinuteRange(150, 180, 'en')).toBe('2.5–3 h')
    expect(formatMinuteRange(180, 210, 'de')).toBe('3–3,5 h')
  })

  it('writes both ends in full across the hour', () => {
    expect(formatMinuteRange(50, 90, 'en')).toBe('50 min–1 h 30 min')
    expect(formatMinuteRange(45, 61, 'de')).toBe('45 min–1 h 1 min')
  })
})

describe('formatHourRange', () => {
  it('writes a week’s hours with a decimal comma in German', () => {
    expect(formatHourRange(3, 3.5, 'de')).toBe('3–3,5 h')
    expect(formatHourRange(3, 3.5, 'en')).toBe('3–3.5 h')
  })

  it('writes one value when both ends round alike', () => {
    expect(formatHourRange(4, 4, 'de')).toBe('4 h')
    expect(formatHourRange(10.5, 10.5, 'de')).toBe('10,5 h')
  })
})
