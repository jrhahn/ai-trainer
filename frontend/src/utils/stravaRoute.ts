/**
 * Whether the app offers to connect Strava directly (ai-trainer-ops#391 U6).
 *
 * Not in milestone 1: rides come from the athlete's device through
 * intervals.icu, and a ride that reaches intervals.icu only from Strava is not
 * passed on. The landing page and the onboarding said so while the dashboard
 * and Settings still offered "Connect Strava". The server keeps its Strava
 * code, and a connection made earlier still shows, so it can be disconnected;
 * only the offer to make a new one is gone. Turn it back on here.
 */
export const STRAVA_DIRECT_CONNECT = false

/** Whether to offer a direct Strava connection, given what the server says. */
export function offerStravaDirect(serverAvailable: boolean | null | undefined): boolean {
  return STRAVA_DIRECT_CONNECT && (serverAvailable ?? true)
}
