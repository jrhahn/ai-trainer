import { Bike } from 'lucide-react'
import { useT } from '../../i18n'

/** The coach's mark beside what the coach says: the app's own logo, so the
 *  messages, the questions and the summary read as one speaker (owner,
 *  2026-12-03). Named once for a screen reader, as the speaker. `relative`
 *  holds that `sr-only` name: placed against the page instead, it sat where a
 *  scrolled feed left it and made the page taller than the screen. */
export default function CoachAvatar() {
  const t = useT()
  return (
    <span className="relative mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-amber-500" title={t('Your coach')}>
      <Bike size={15} className="text-white" aria-hidden="true" />
      <span className="sr-only">{t('Your coach')}:</span>
    </span>
  )
}
