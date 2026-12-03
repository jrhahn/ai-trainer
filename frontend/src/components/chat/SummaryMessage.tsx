import { useAppStore } from '../../store/useAppStore'
import { useT } from '../../i18n'
import { splitTrainingSummary } from '../../utils/trainingSummary'
import CoachAvatar from './CoachAvatar'

/** The coach's summary of the recent training, under the status verdict
 *  (#418, #499, #623), as a coach message in the feed: it was a card beside the
 *  chat (owner, 2026-12-03, ai-trainer-ops#352). The page places it in the feed. */
export default function SummaryMessage({ summaryLoading }: { summaryLoading: boolean }) {
  const t = useT()
  const riderAssessment = useAppStore((s) => s.riderAssessment)
  const loginSummary = riderAssessment?.loginSummary
    ? splitTrainingSummary(riderAssessment.loginSummary)
    : null

  // Training status is written by the coach, not by this component (#499).
  //
  // It used to be a local `done / due` ratio over the trailing week, which the
  // coach never saw — so when the athlete asked "why am I slightly behind?" the
  // coach had no idea the badge existed and invented a reason. That ratio was
  // also wrong on its own terms: it dropped two-a-days whose ride↔plan match came
  // back `ambiguous`, counted declining an explicitly optional session as a miss,
  // and ignored unplanned work entirely, so it could only ever punish.
  //
  // The backend status pipeline now owns the verdict and the wording, and feeds
  // the very same text into the coach's prompt. Rendering it here is a plain read.
  // From #623 the verdict was the colour of the summary card and its word was
  // for screen readers only. Since the owner's review of 2026-10-24 the card is
  // white like every other, so the word is back on screen, once.
  const trainingStatus = riderAssessment?.trainingStatusLabel
    ? {
        label: riderAssessment.trainingStatusLabel,
        title: riderAssessment.trainingStatusRationale,
      }
    : null

  if (!riderAssessment?.loginSummary && !summaryLoading && !trainingStatus) return null
  // The coach says it, so it is one of the coach's messages, in the coach's
  // voice: no label over it, an opening line instead (owner, 2026-12-03). The
  // heading stays for a screen reader.
  return (
    <div className="flex justify-start gap-2">
      <CoachAvatar />
      <div
        data-testid="summary-message"
        className="max-w-[85%] rounded-2xl rounded-tl-sm border border-gray-200 bg-white px-3 py-2 text-sm text-gray-800"
        title={trainingStatus?.title}
      >
        <h3 className="sr-only">{t('Your recent training summary')}</h3>
        <p>{t('A look at your training lately:')}</p>
        {/* The verdict, once, in words (#623; owner's review, 2026-10-24). */}
        {trainingStatus && <p className="mt-1 font-semibold text-gray-900">{trainingStatus.label}</p>}
        <div className="mt-1 leading-relaxed">
          {summaryLoading ? (
            <p className="text-gray-500">{t('Preparing your training summary…')}</p>
          ) : !riderAssessment?.loginSummary ? (
            // The card can now be opened by the status alone, before the
            // first summary has been written.
            <p className="text-gray-500">{t('Your first summary lands once a ride has been analysed.')}</p>
          ) : (
            <>
              {loginSummary?.intro && <p>{loginSummary.intro}</p>}
              {loginSummary?.bullets.length ? (
                <ul className="mt-2 list-disc space-y-1 pl-5">
                  {loginSummary.bullets.map((bullet, index) => (
                    <li key={`${bullet.label ?? 'summary'}-${index}`}>
                      {bullet.label && <span className="font-medium text-gray-900">{bullet.label}: </span>}
                      {bullet.text}
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="whitespace-pre-wrap">{riderAssessment!.loginSummary}</p>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  )
}
