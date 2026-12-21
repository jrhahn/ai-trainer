import { useState } from 'react'
import { useShallow } from 'zustand/shallow'
import { localeTag, useLanguage, useT } from '../../i18n'
import type { PlanProposal } from '../../types/domain'
import { useAppStore } from '../../store/useAppStore'
import { setPlan } from '../../queries/plan'
import { refreshLoginSummary } from '../../services/ai'
import { applyPlanProposalRemote, rememberOfferAnswer } from '../../services/chatOffers'
import { dayLabel } from '../../utils/coachTimeline'
import { button, note, textButton } from '../ui'

type State = 'open' | 'adding' | 'gone' | 'failed'

/**
 * A plan change the coach only offered, under its reply (ai-trainer-ops#391 C8).
 * Nothing of it is saved until the athlete taps "Add to plan". The server checks
 * it again and enters it through the plan pipeline; the reply then reads as one
 * that changed the plan, as it does after a reload. A change that no longer fits
 * (a 409) enters nothing, and says so.
 */
export default function PlanProposalOffer({
  proposal,
  messageId,
}: {
  proposal: PlanProposal
  messageId?: string
}) {
  const t = useT()
  const language = useLanguage()
  const [state, setState] = useState<State>('open')
  const { authToken, updateChatMessage, setRiderAssessment } = useAppStore(
    useShallow((s) => ({
      authToken: s.authToken,
      updateChatMessage: s.updateChatMessage,
      setRiderAssessment: s.setRiderAssessment,
    })),
  )

  const summaries = new Map((proposal.daySummaries ?? []).map((item) => [item.date, item.summary]))
  const days = [...new Set((proposal.updates ?? []).map((update) => update.date))]
    .sort()
    .map((date) => ({
      date,
      text: summaries.get(date) ?? proposal.updates?.find((u) => u.date === date)?.title ?? '',
    }))

  const add = async () => {
    if (!authToken || !messageId) return
    setState('adding')
    try {
      const applied = await applyPlanProposalRemote(authToken, messageId)
      setPlan(applied.plan)
      updateChatMessage(messageId, {
        planProposal: undefined,
        planUpdateCount: applied.planUpdateCount,
        daySummaries: applied.daySummaries?.length ? applied.daySummaries : undefined,
      })
      // The training summary names the plan's days: ask for a new one, as a
      // change made in the chat does (ai-trainer-ops#183). Best effort.
      if (useAppStore.getState().riderAssessment) {
        refreshLoginSummary(authToken)
          .then((loginSummary) => {
            const current = useAppStore.getState().riderAssessment
            if (loginSummary && current) setRiderAssessment({ ...current, loginSummary })
          })
          .catch(() => undefined)
      }
    } catch (err) {
      setState((err as { status?: number } | null)?.status === 409 ? 'gone' : 'failed')
    }
  }

  const dismiss = () => {
    rememberOfferAnswer(authToken, messageId, 'planProposal', 'dismissed')
    if (messageId) updateChatMessage(messageId, { planProposal: undefined })
  }

  if (state === 'gone') {
    return (
      <p className={`mt-2 ${note(true)}`} data-testid="plan-proposal-gone">
        {t('This change no longer fits your plan. Nothing was changed.')}
      </p>
    )
  }

  return (
    <div
      data-testid="plan-proposal"
      className="mt-3 rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs"
    >
      <p className="font-medium text-gray-800">{t('Suggested, not in your plan yet')}</p>
      {days.length > 0 && (
        <ul className="mt-1 space-y-0.5 text-gray-700">
          {days.map((day) => (
            <li key={day.date}>
              <span className="font-medium text-gray-800">{dayLabel(day.date, localeTag(language))}:</span>{' '}
              {day.text}
            </li>
          ))}
        </ul>
      )}
      <div className="mt-2 flex items-center gap-3">
        <button
          type="button"
          onClick={() => void add()}
          disabled={state === 'adding' || !messageId}
          className={button}
        >
          {t('Add to plan')}
        </button>
        <button type="button" onClick={dismiss} disabled={state === 'adding'} className={textButton}>
          {t('No thanks')}
        </button>
      </div>
      {state === 'failed' && (
        <p className={`mt-1 ${note(false)}`}>{t('Could not add it to your plan. Please try again.')}</p>
      )}
    </div>
  )
}
