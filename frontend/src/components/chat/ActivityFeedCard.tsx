import type { RideMetricPoint } from '../../store/useAppStore'
import { useT } from '../../i18n'
import ActivityRow from '../ActivityRow'

/** An activity as an item in the coach feed, with its feedback on the card: the
 *  legs, the match with the plan, and the questions only the athlete can answer
 *  (owner, 2026-12-03, ai-trainer-ops#351). One waiting for an answer is tinted
 *  like the coach's own questions. */
export default function ActivityFeedCard({
  ride,
  isNew,
  awaitsAnswer,
  onEdit,
  onRemove,
}: {
  ride: RideMetricPoint
  isNew: boolean
  awaitsAnswer: boolean
  onEdit: (ride: RideMetricPoint) => void
  onRemove: (ride: RideMetricPoint) => void
}) {
  const t = useT()
  return (
    <div
      data-testid="feed-activity"
      data-awaits-answer={awaitsAnswer ? 'yes' : undefined}
      className={
        awaitsAnswer
          ? 'rounded-2xl border border-amber-200 border-l-4 border-l-amber-500 bg-amber-50 px-3 py-1'
          : 'rounded-2xl border border-gray-200 bg-white px-3 py-1'
      }
    >
      {awaitsAnswer && (
        <p className="pt-1 text-xs font-semibold uppercase tracking-wide text-amber-900">{t('Needs your answer')}</p>
      )}
      <ActivityRow ride={ride} isNew={isNew} onEdit={onEdit} onRemove={onRemove} stacked />
    </div>
  )
}
