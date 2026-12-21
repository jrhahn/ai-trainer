import type { TimelineEvent } from '../../utils/coachTimeline'
import TranslationNote from '../TranslationNote'
import { dotted } from '../ui'

// A centred line with a rule on either side.
const divider =
  "flex items-center gap-3 text-center before:h-px before:flex-1 before:bg-gray-200 before:content-[''] after:h-px after:flex-1 after:bg-gray-200 after:content-['']"

/** A plan change or a recommendation in the coach timeline (#418).
 *  Out of `AIChat` (ai-trainer-ops#274). */
export default function TimelineEventView({ event }: { event: TimelineEvent }) {
  // A plan change is a log line, not a message: "PLAN GENERATION · 14 days
  // updated" used to weigh as much as the coach and was the first thing a
  // new account read (ai-trainer-ops#91). One muted line; the days on request.
  // Centred between two rules, like a date line in a messenger: it is the app
  // noting something, neither side of the conversation (ai-trainer-ops#345).
  if (event.kind === 'plan-update') {
    const line = (
      <span>
        <span className={`font-medium ${dotted}`}>{event.title}</span>
        <span className={dotted}>{event.body}</span>
      </span>
    )
    return event.details?.length ? (
      <details
        data-testid="timeline-event"
        data-event-kind={event.kind}
        className="text-xs text-gray-500"
      >
        {/* 40 px high, so a thumb hits it (ai-trainer-ops#391 U9). */}
        <summary className={`min-h-10 cursor-pointer list-none hover:text-gray-900 ${divider}`}>{line}</summary>
        <ul className="mx-auto mt-1 w-fit space-y-0.5">
          {event.details.map((detail, i) => (
            <li key={i}>{detail}</li>
          ))}
        </ul>
      </details>
    ) : (
      <p data-testid="timeline-event" data-event-kind={event.kind} className={`text-xs text-gray-500 ${divider}`}>
        {line}
      </p>
    )
  }
  // A recommendation: its title and its text, without the coloured icon and
  // the grey box (owner's review, 2026-10-24).
  return (
    <div data-testid="timeline-event" data-event-kind={event.kind} className="text-sm">
      <p className="font-medium text-gray-900">{event.title}</p>
      <p className={event.translating ? 'text-gray-700 opacity-60' : 'text-gray-700'}>{event.body}</p>
      {event.translating && <TranslationNote />}
    </div>
  )
}
