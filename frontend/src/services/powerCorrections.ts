import { apiFetch } from './api'
import type {
  PowerMeterCorrectionSchema,
  PowerMeterCorrectionsResponse,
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

/** True power from what the meter showed: measured / (1 + deviation / 100). */
export function truePower(measured: number, deviationPct: number): number {
  return measured / (1 + deviationPct / 100)
}
