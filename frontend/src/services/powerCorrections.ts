import { apiFetch } from './api'
import { fetchMetricsHistory, fetchRideMetricsHistory } from './user'
import { queryClient } from '../lib/queryClient'
import { EFFICIENCY_FACTOR_QUERY_KEY, PERFORMANCE_MODEL_QUERY_KEY } from '../queries/keys'
import { useAppStore } from '../store/useAppStore'
import type { RideMetricPoint } from '../store/useAppStore'
import type {
  PowerMeterCorrectionSchema,
  PowerMeterCorrectionsResponse,
  RidePowerCorrectionRequest,
  RidePowerCorrectionResponse,
} from '../types/api.gen'

/** A period in which the power meter read wrong (ai-trainer-ops#399). */
export type PowerMeterCorrection = PowerMeterCorrectionSchema

export type PowerCorrectionRideKind = 'mountain_bike' | 'other_bike'

/** What the athlete enters. `deviationPct` is how much the meter showed too
 *  much: 18 means true power = measured / 1.18; negative when it showed too
 *  little. Both dates are inclusive; no `startDate` means from the first ride. */
export interface PowerMeterCorrectionInput {
  rideKind: PowerCorrectionRideKind
  startDate: string | null
  endDate: string
  deviationPct: number
}

const PATH = '/users/me/power-corrections'

export async function fetchPowerCorrections(token: string): Promise<PowerMeterCorrection[]> {
  const response = await apiFetch<PowerMeterCorrectionsResponse>(PATH, { token })
  return response.corrections
}

export function createPowerCorrection(
  token: string,
  input: PowerMeterCorrectionInput,
): Promise<PowerMeterCorrectionsResponse> {
  return apiFetch<PowerMeterCorrectionsResponse>(PATH, { token, method: 'POST', body: input })
}

export function updatePowerCorrection(
  token: string,
  id: string,
  input: PowerMeterCorrectionInput,
): Promise<PowerMeterCorrectionsResponse> {
  return apiFetch<PowerMeterCorrectionsResponse>(`${PATH}/${encodeURIComponent(id)}`, {
    token,
    method: 'PUT',
    body: input,
  })
}

export function deletePowerCorrection(
  token: string,
  id: string,
): Promise<PowerMeterCorrectionsResponse> {
  return apiFetch<PowerMeterCorrectionsResponse>(`${PATH}/${encodeURIComponent(id)}`, {
    token,
    method: 'DELETE',
  })
}

/** Which rule a ride's power follows: a period in Settings, a deviation chosen
 *  on the ride, or as measured (ai-trainer-ops#403). */
export type RidePowerRule = RidePowerCorrectionRequest['rule']

/** The athlete's choice on one ride; `period` takes it back. */
export function chooseRidePowerCorrection(
  token: string,
  ride: Pick<RideMetricPoint, 'stravaActivityId' | 'externalActivityId'>,
  rule: RidePowerRule,
  deviationPct: number | null,
): Promise<RidePowerCorrectionResponse> {
  const body: RidePowerCorrectionRequest = {
    rule,
    deviationPct: rule === 'ride' ? deviationPct : null,
    // The number of an intervals.icu ride does not survive the browser (#441).
    externalActivityId: ride.externalActivityId ?? null,
  }
  return apiFetch<RidePowerCorrectionResponse>(`/users/me/ride-power-correction/${ride.stravaActivityId}`, {
    token,
    method: 'PUT',
    body,
  })
}

/** Read again what a changed correction changed: the rides, the fitness after
 *  them, the FTP estimate and the Efficiency Factor. */
export async function reloadCorrectedRides(token: string): Promise<void> {
  const [rides, metrics] = await Promise.all([fetchRideMetricsHistory(token), fetchMetricsHistory(token)])
  const { setRideMetricsHistory, setMetricsHistory } = useAppStore.getState()
  setRideMetricsHistory(rides)
  setMetricsHistory(metrics)
  await Promise.all([
    queryClient.invalidateQueries({ queryKey: [PERFORMANCE_MODEL_QUERY_KEY] }),
    queryClient.invalidateQueries({ queryKey: [EFFICIENCY_FACTOR_QUERY_KEY] }),
  ])
}

/** True power from what the meter showed: measured / (1 + deviation / 100). */
export function truePower(measured: number, deviationPct: number): number {
  return measured / (1 + deviationPct / 100)
}
