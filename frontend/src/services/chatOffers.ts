import { apiFetch } from './api'
import type { TrainingDay } from '../types/domain'

/** An offer under a coach reply, as the server names it (ai-trainer-ops#338 T1). */
export type OfferKind = 'raceOffer' | 'raceProposal' | 'profileProposal' | 'planProposal'
export type OfferOutcome = 'accepted' | 'dismissed'

/** The athlete answered an offer under a reply: it is not offered again (ai-trainer-ops#338 T1). */
export async function resolveChatOfferRemote(
  token: string,
  messageId: string,
  kind: OfferKind,
  outcome: OfferOutcome,
): Promise<void> {
  await apiFetch(
    `/users/me/chat/${encodeURIComponent(messageId)}/offers/${kind}/resolve`,
    { token, method: 'POST', body: { outcome } },
  )
}

/** What the tap on an offered plan change entered (ai-trainer-ops#391 C8). */
export interface PlanProposalApplied {
  plan: TrainingDay[]
  planUpdateCount: number
  daySummaries?: Array<{ date: string; summary: string }>
}

/**
 * Enter a plan change the coach only offered under a reply (ai-trainer-ops#391
 * C8). The server checks it again against the plan as it is now; a 409 means
 * it no longer changes anything and nothing was entered.
 */
export async function applyPlanProposalRemote(
  token: string,
  messageId: string,
): Promise<PlanProposalApplied> {
  return apiFetch<PlanProposalApplied>(
    `/users/me/chat/${encodeURIComponent(messageId)}/plan-proposal`,
    { token, method: 'POST', body: {} },
  )
}

/**
 * Best effort: the answer itself (the race added, the profile changed) is done
 * by then, and a failed record only means the offer shows again after a reload.
 */
export function rememberOfferAnswer(
  token: string | null | undefined,
  messageId: string | undefined,
  kind: OfferKind,
  outcome: OfferOutcome,
): void {
  if (!token || !messageId) return
  resolveChatOfferRemote(token, messageId, kind, outcome).catch(() => undefined)
}
