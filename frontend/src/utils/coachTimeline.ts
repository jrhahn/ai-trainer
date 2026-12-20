import type { ReactNode } from 'react'
import type { ChatMessage } from '../types/domain'
import type {
  AthleteExperiment,
  AthleteHypothesis,
  AthleteOpenQuestion,
  PlanDayHistoryEntry,
} from '../services/user'
import { sourceLabel, summarizeDayChange } from './planHistory'
import { english, type Translate } from '../i18n'
import { parseLocalDate } from './workout'

/** The category prefix of a starting assumption (backend ``starting_hypotheses.CATEGORY_PREFIX``). */
const STARTING_PREFIX = 'starting_'

// A non-conversation entry in the Coach Timeline (#418): a plan change the coach
// made, or a recommendation the learning pipeline surfaced. These are interleaved
// with the chat exchanges by time so the athlete reads what changed in context.
export type TimelineEventKind = 'plan-update' | 'open-question' | 'hypothesis' | 'experiment'

export interface TimelineEvent {
  id: string
  kind: TimelineEventKind
  timestamp: string
  title: string
  body: string
  /** One line per day of a multi-day run, shown on request (ai-trainer-ops#91). */
  details?: string[]
  /** Its text is still on its way into the interface language (ai-trainer-ops#258). */
  translating?: boolean
}

/**
 * One plain sentence for a whole coach run (ai-trainer-ops#391 U5). A single-day
 * run names the day and what changed on it ("Wed, Oct 29: rest instead of
 * endurance"); a multi-day run collapses to a count with a short breakdown so a
 * 21-day plan generation is one line, not 21 (#435). The full per-day detail
 * stays in the plan-history DB for debugging.
 */
function summarizeBatch(
  entries: PlanDayHistoryEntry[],
  t: Translate,
  shown: (text: string) => string,
  locale?: string,
): string {
  if (entries.length === 1) {
    const [entry] = entries
    return `${dayLabel(entry.date, locale)}: ${summarizeDayChange(entry.oldDay, entry.newDay, t, shown)}`
  }
  let added = 0
  let removed = 0
  let changed = 0
  for (const e of entries) {
    if (!e.oldDay) added += 1
    else if (!e.newDay) removed += 1
    else changed += 1
  }
  const parts: string[] = []
  if (changed) parts.push(t('{n} changed', { n: changed }))
  if (added) parts.push(t('{n} new', { n: added }))
  if (removed) parts.push(t('{n} dropped', { n: removed }))
  // Every entry falls into exactly one bucket, so with ≥2 entries `parts` is
  // always non-empty — no empty-breakdown branch to guard.
  return t('Your plan changed on {count} days ({parts})', { count: entries.length, parts: parts.join(', ') })
}

/**
 * Applied plan-day changes become "plan update" entries (blocked attempts are
 * skipped). Rows are grouped by their coach run (`batchId`) so one plan
 * generation / nightly tune-up is a single card instead of one per changed day.
 * Rows without a `batchId` (written before that column existed) fall back to
 * grouping by source + timestamp so legacy history still collapses sensibly.
 *
 * Runs that were narrated as a coach chat message (`narrated`, #439) are dropped
 * here: their "what and why" is already told in the athlete's chat feed, so a
 * timeline card would be a duplicate entry.
 */
export function planUpdateEvents(
  entries: PlanDayHistoryEntry[],
  t: Translate = english,
  locale?: string,
  shown: (text: string) => string = (text) => text,
): TimelineEvent[] {
  const applied = entries.filter((entry) => entry.applied && !entry.narrated)
  const groups = new Map<string, PlanDayHistoryEntry[]>()
  for (const entry of applied) {
    const key = entry.batchId ?? `${entry.source}|${entry.recordedAt}`
    const group = groups.get(key)
    if (group) {
      group.push(entry)
    } else {
      groups.set(key, [entry])
    }
  }
  return [...groups.values()].map((group) => ({
    id: `plan-${group[0].batchId ?? group[0].id}`,
    kind: 'plan-update' as const,
    // A run is placed by its most recent row so it sorts correctly in the feed.
    timestamp: group.reduce(
      (latest, e) => (e.recordedAt > latest ? e.recordedAt : latest),
      group[0].recordedAt,
    ),
    title: sourceLabel(group[0].source, t),
    body: summarizeBatch(group, t, shown, locale),
    details:
      group.length > 1
        ? [...group]
            .sort((a, b) => a.date.localeCompare(b.date))
            .map((e) => `${dayLabel(e.date, locale)}: ${summarizeDayChange(e.oldDay, e.newDay, t, shown)}`)
        : undefined,
  }))
}

/** A plan day as the chat names it: "Wed, Oct 29", "Mi., 29. Okt.". */
export function dayLabel(date: string, locale?: string): string {
  return parseLocalDate(date).toLocaleDateString(locale, { weekday: 'short', day: 'numeric', month: 'short' })
}

/**
 * Open questions, proposed hypotheses and suggested experiments from the learning
 * pipeline become recommendation entries. Only still-actionable items are shown —
 * answered/refuted/dismissed/completed ones have already run their course.
 * `shown` gives a text in the interface language: they are stored in English
 * (ai-trainer-ops#215). `pending` says whether that text is still being
 * written (ai-trainer-ops#258).
 */
export function recommendationEvents(
  questions: AthleteOpenQuestion[],
  hypotheses: AthleteHypothesis[],
  experiments: AthleteExperiment[],
  t: Translate = english,
  shown: (text: string) => string = (text) => text,
  pending: (text: string) => boolean = () => false,
): TimelineEvent[] {
  const questionEvents: TimelineEvent[] = questions
    .filter((q) => q.status === 'open')
    .map((q) => ({
      id: `question-${q.id}`,
      kind: 'open-question',
      timestamp: q.firstAskedAt,
      title: t('Open question'),
      body: shown(q.question),
      translating: pending(q.question),
    }))
  const hypothesisEvents: TimelineEvent[] = hypotheses
    // A starting assumption is listed in the opening message and asked in the
    // pinned question: a third copy as a card came before the message that
    // introduces it (review of 2026-11-01, ai-trainer-ops#338 T7).
    .filter((h) => h.status === 'proposed' && !h.category.startsWith(STARTING_PREFIX))
    .map((h) => ({
      id: `hypothesis-${h.id}`,
      kind: 'hypothesis',
      timestamp: h.firstProposedAt,
      title: t('Coach hypothesis'),
      body: shown(h.statement),
      translating: pending(h.statement),
    }))
  const experimentEvents: TimelineEvent[] = experiments
    .filter((e) => e.status === 'suggested')
    .map((e) => ({
      id: `experiment-${e.id}`,
      kind: 'experiment',
      timestamp: e.createdAt,
      title: t('Suggested experiment'),
      body: shown(e.question),
      translating: pending(e.question),
    }))
  return [...questionEvents, ...hypothesisEvents, ...experimentEvents]
}

export interface ChatExchange {
  id: string
  messages: ChatMessage[]
}

export function groupMessagesIntoExchanges(messages: ChatMessage[]): ChatExchange[] {
  const exchanges: ChatExchange[] = []
  let current: ChatMessage[] = []

  messages.forEach((msg, index) => {
    if (msg.role === 'user') {
      if (current.length > 0) {
        exchanges.push({ id: `exchange-${exchanges.length}`, messages: current })
      }
      current = [msg]
      return
    }

    if (current.length === 0) {
      exchanges.push({ id: `exchange-${exchanges.length}`, messages: [msg] })
      return
    }

    current.push(msg)

    if (index === messages.length - 1) {
      exchanges.push({ id: `exchange-${exchanges.length}`, messages: current })
      current = []
    }
  })

  if (current.length > 0) {
    exchanges.push({ id: `exchange-${exchanges.length}`, messages: current })
  }

  return exchanges.reverse()
}

// The unified Coach Timeline feed: conversation exchanges and system events share
// one chronological (newest-first) stream so plan updates and recommendations read
// in context rather than as separate cards (#418).
export type FeedItem =
  | { type: 'exchange'; id: string; timestamp: string; exchange: ChatExchange }
  | { type: 'event'; id: string; timestamp: string; event: TimelineEvent }
  | { type: 'activity'; id: string; timestamp: string; activity: FeedActivity }

/** An activity in the feed, with its feedback on the card (ai-trainer-ops#351).
 *  The page that knows the rides renders the card; the feed only places it. */
export interface FeedActivity {
  id: string
  timestamp: string
  node: ReactNode
}

export function buildFeed(
  exchanges: ChatExchange[],
  events: TimelineEvent[],
  activities: FeedActivity[] = [],
): FeedItem[] {
  const exchangeItems: FeedItem[] = exchanges.map((exchange) => ({
    type: 'exchange',
    id: exchange.id,
    // An exchange is placed by the message that opened it: a plan change the
    // athlete's message set off is recorded after it, so its line sits below
    // the exchange, not above the message that caused it (ai-trainer-ops#391
    // U5). The empty welcome state sorts to the end (no timestamp) so real
    // events surface above it.
    timestamp: exchange.messages[0]?.timestamp ?? '',
    exchange,
  }))
  const eventItems: FeedItem[] = events.map((event) => ({
    type: 'event',
    id: event.id,
    timestamp: event.timestamp,
    event,
  }))
  const activityItems: FeedItem[] = activities.map((activity) => ({
    type: 'activity',
    id: activity.id,
    timestamp: activity.timestamp,
    activity,
  }))
  return [...exchangeItems, ...eventItems, ...activityItems].sort((a, b) =>
    a.timestamp < b.timestamp ? 1 : a.timestamp > b.timestamp ? -1 : 0,
  )
}
