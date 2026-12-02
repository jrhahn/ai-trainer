import type { AthleteInquiry } from '../../services/user'
import { useT } from '../../i18n'
import { chip, note, textButton } from '../ui'

// A question the coach could never answer from data (#506), as the newest coach
// message in the feed, tinted (owner, 2026-12-02, ai-trainer-ops#346). It used to
// be pinned above the feed: newest-first, an ordinary message was buried by the
// next exchange. Newest at the bottom, it stays right above the input until it
// is dealt with, and the input answers it.
//
// Amber is the app's one accent; the tint is the owner's one exception to "no
// tinted boxes" (review of 2026-10-24).
export default function CoachQuestion({
  inquiry,
  busy,
  error,
  onTap,
  onSkip,
}: {
  inquiry: AthleteInquiry
  busy: boolean
  error: string
  onTap: (label: string, option: number) => void
  onSkip: () => void
}) {
  const t = useT()
  return (
    <div className="flex justify-start">
      <div
        data-testid="coach-question"
        className="max-w-[90%] rounded-2xl rounded-bl-sm border border-amber-200 border-l-4 border-l-amber-500 bg-amber-50 px-3 py-2 text-sm"
      >
        <p className="text-xs font-semibold uppercase tracking-wide text-amber-900">
          {inquiry.askCount > 1 ? t('Still needs an answer') : t('Question for you')}
        </p>
        <p className="mt-1 text-gray-900">{inquiry.question}</p>
        {inquiry.whyAsking && <p className="mt-1 text-gray-600">{inquiry.whyAsking}</p>}
        {inquiry.options && inquiry.options.length > 0 && (
          <div className="mt-2 flex flex-wrap gap-1.5" role="group" aria-label={t('Answers to tap')}>
            {/* One tap answers (ai-trainer-ops#155). The index is what the server
                reads; the label is what the chat shows. */}
            {inquiry.options.map((label, index) => (
              <button
                key={`${index}-${label}`}
                type="button"
                onClick={() => onTap(label, index)}
                disabled={busy}
                className={`${chip(false)} bg-white disabled:opacity-50`}
              >
                {label}
              </button>
            ))}
          </div>
        )}
        <div className="mt-2 flex flex-wrap items-center gap-3">
          <button type="button" onClick={onSkip} disabled={busy} className={textButton}>
            {t('Skip for now')}
          </button>
          {inquiry.settingsHint && <span className="ml-auto text-gray-500">{inquiry.settingsHint}</span>}
        </div>
        {error && <p className={`mt-1 ${note(false)}`}>{t(error)}</p>}
      </div>
    </div>
  )
}
