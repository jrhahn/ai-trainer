import { describe, expect, it } from 'vitest'
import { STRAVA_DIRECT_CONNECT, offerStravaDirect } from './stravaRoute'
import { useAppStore } from '../store/useAppStore'

// Milestone 1: Strava only through intervals.icu (ai-trainer-ops#391 U6).
describe('offerStravaDirect', () => {
  it('is off in milestone 1', () => {
    expect(STRAVA_DIRECT_CONNECT).toBe(false)
  })

  it('offers no direct connection, even where the server could make one', () => {
    expect(offerStravaDirect(true)).toBe(false)
    expect(offerStravaDirect(undefined)).toBe(false)
    expect(offerStravaDirect(false)).toBe(false)
  })

  it('starts the app without the offer, before the account is loaded', () => {
    useAppStore.getState().resetAll()
    expect(useAppStore.getState().stravaAvailable).toBe(false)
  })
})
