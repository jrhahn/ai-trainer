import { useState, useRef, useEffect, useLayoutEffect } from 'react'
import type { ReactNode, WheelEvent } from 'react'
import { ArrowDown, Plus, Send, Trash2 } from 'lucide-react'
import { useShallow } from 'zustand/shallow'
import ChatMessageView from './chat/ChatMessageView'
import CoachQuestion from './chat/CoachQuestion'
import TimelineEventView from './chat/TimelineEventView'
import { useAppStore } from '../store/useAppStore'
import { useProfile } from '../queries/profile'
import { clearChatHistoryRemote } from '../services/user'
import { buildFeed, groupMessagesIntoExchanges } from '../utils/coachTimeline'
import type { FeedActivity, TimelineEvent } from '../utils/coachTimeline'
import { enterSends } from '../utils/enterSends'
import { endsWithQuestion } from '../utils/endsWithQuestion'
import type { TrainingDay, ChatMessage } from '../store/useAppStore'
import { useT } from '../i18n'
import { usePlanText } from '../hooks/usePlanTranslations'
import { shownMemory } from '../utils/coachMemory'
import { useCoachTimeline } from '../hooks/useCoachTimeline'
import { useSendMessage } from '../hooks/useSendMessage'
import { button, cardFrame, cardTitle, input as inputClass, note, textButton } from './ui'

const VISIBLE_ITEM_LIMIT = 4

interface Props {
  contextWorkout?: TrainingDay
  /** A "+" beside the input that adds an activity or a race: on the dashboard
   *  the chat is the page, so they sit where the athlete writes
   *  (ai-trainer-ops#353). */
  onAddActivity?: () => void
  onAddRace?: () => void
  /** What stands before the first message, such as the note on what a new
   *  plan rests on (ai-trainer-ops#353). Shown once the oldest item is. */
  feedStart?: ReactNode
  /** No card and no title: on the dashboard the chat is the page, set on its
   *  background, with the input as a bar of its own (owner, 2026-12-03). The
   *  memory and the clearing sit in a slim line above the feed. */
  bare?: boolean
  /** Activities as feed items, placed by their time (ai-trainer-ops#351). */
  activities?: FeedActivity[]
  /** Activities waiting for the athlete's answer: after the feed, right above
   *  the input with the coach's open question, until the visit ends. */
  activitiesAwaitingAnswer?: FeedActivity[]
  className?: string
}

const NO_ACTIVITIES: FeedActivity[] = []

const sendInBar =
  'inline-flex min-h-10 min-w-10 shrink-0 items-center justify-center rounded-xl bg-amber-500 text-gray-950 hover:bg-amber-400 disabled:opacity-40'
const plusInBar =
  'inline-flex min-h-10 min-w-10 shrink-0 items-center justify-center rounded-xl text-gray-500 hover:bg-gray-100 hover:text-gray-900'

export default function AIChat({
  contextWorkout,
  onAddActivity,
  onAddRace,
  feedStart,
  bare = false,
  activities = NO_ACTIVITIES,
  activitiesAwaitingAnswer = NO_ACTIVITIES,
  className,
}: Props) {
  const t = useT()
  const planText = usePlanText()
  const noRidesYet = useAppStore((s) => s.rideMetricsHistory.length === 0)
  const userProfile = useProfile()
  const { authToken, chatHistory, coachMemory, clearChatHistory, setChatHistory, showWarning } = useAppStore(
    useShallow((s) => ({
      authToken: s.authToken,
      chatHistory: s.chatHistory,
      coachMemory: s.coachMemory,
      clearChatHistory: s.clearChatHistory,
      setChatHistory: s.setChatHistory,
      showWarning: s.showWarning,
    }))
  )
  const {
    input,
    setInput,
    loading,
    slowReply,
    stopWaiting,
    lastFailedMessage,
    staleRefreshWarning,
    sendMessage,
    forwardToCoach,
  } = useSendMessage(contextWorkout)
  const { timelineEvents, openInquiry, handleInquiryAnswer, handleInquirySkip } = useCoachTimeline(forwardToCoach)

  const [showMemory, setShowMemory] = useState(false)
  // How many feed items show, for the chat length they were set at: a new
  // message starts again from the first few, with no effect to reset them
  // (ai-trainer-ops#286).
  const [shown, setShown] = useState({ count: VISIBLE_ITEM_LIMIT, chatLength: chatHistory.length })
  const visibleItemCount = shown.chatLength === chatHistory.length ? shown.count : VISIBLE_ITEM_LIMIT
  const textareaRef = useRef<HTMLTextAreaElement>(null)
  const messagesRef = useRef<HTMLDivElement>(null)
  const feedContentRef = useRef<HTMLDivElement>(null)

  // Auto-grow the textarea as the user types
  useEffect(() => {
    const ta = textareaRef.current
    if (ta) {
      ta.style.height = 'auto'
      ta.style.height = `${Math.min(ta.scrollHeight, 128)}px`
    }
  }, [input])

  // An empty chat, the first visit's or a cleared one's, still says what one can
  // write, and before the first ride why the week is easy (ai-trainer-ops#224).
  // Not the opening message again: that one is about the day the plan was made.
  const welcomeContent = contextWorkout
    ? t("Hey, good to see you. Let's look at today's {title} session together. How are you feeling about it?", { title: planText(contextWorkout.title) })
    : [
        t('Hey, good to see you. How are you feeling about training today? We can talk plan, recovery, nutrition, or technique.'),
        noRidesYet &&
          t('I have not seen a ride of yours yet, so the first week starts easy: the first sessions measure where you are.'),
        [
          t('Just write to me here, for example:'),
          ...[t('I have no time on Saturday.'), t("I'm tired today, can we go easier?"), t('I have a race on 12 May.')].map(
            (example) => `- “${example}”`,
          ),
        ].join('\n'),
      ]
        .filter(Boolean)
        .join('\n\n')

  const displayMessages: ChatMessage[] =
    chatHistory.length > 0
      ? chatHistory
      : [{ role: 'assistant', content: welcomeContent, timestamp: '' }]
  const displayExchanges = groupMessagesIntoExchanges(displayMessages)
  const feedItems = buildFeed(displayExchanges, timelineEvents, activities)
  const visibleFeedItems = feedItems.slice(0, visibleItemCount)
  const olderItemCount = Math.max(feedItems.length - visibleItemCount, 0)
  // The feed is built newest-first and read like any chat: oldest at the top,
  // the newest right above the input (owner, 2026-12-02, ai-trainer-ops#345).
  const shownFeedItems = [...visibleFeedItems].reverse()
  // The active exchange (a just-sent question awaiting its answer) is the newest
  // item, so the typing indicator belongs to the last one shown.
  const newestItem = visibleFeedItems[0]
  const showLoadingInLatestExchange =
    loading &&
    newestItem?.type === 'exchange' &&
    newestItem.exchange.messages.at(-1)?.role === 'user'

  // Whether the athlete is reading at the bottom. Only then does new content pull
  // the view down; scrolled up into older messages they are left there, with a
  // button back down.
  const atBottomRef = useRef(true)
  const [awayFromBottom, setAwayFromBottom] = useState(false)
  // Where the view stood before older items were added above it, so it can stay
  // on the same message instead of jumping.
  const keepPositionRef = useRef<{ height: number; top: number } | null>(null)

  const scrollToBottom = () => {
    const container = messagesRef.current
    if (!container) return
    container.scrollTop = container.scrollHeight
    atBottomRef.current = true
    setAwayFromBottom(false)
  }

  const loadOlderItems = () => {
    const container = messagesRef.current
    if (container) keepPositionRef.current = { height: container.scrollHeight, top: container.scrollTop }
    setShown((current) => {
      const count = current.chatLength === chatHistory.length ? current.count : VISIBLE_ITEM_LIMIT
      return { count: Math.min(count + VISIBLE_ITEM_LIMIT, feedItems.length), chatLength: chatHistory.length }
    })
  }

  // Older items went in above: move down by what they added.
  useLayoutEffect(() => {
    const container = messagesRef.current
    const kept = keepPositionRef.current
    if (!container || !kept) return
    container.scrollTop = kept.top + (container.scrollHeight - kept.height)
    keepPositionRef.current = null
  }, [visibleItemCount])

  // New content: follow it when reading at the bottom, and always right after
  // the athlete's own message — they just wrote it and wait for the answer. Only
  // when it arrives: a failed send leaves it the last message, and a later
  // refresh must not pull back down someone who scrolled up since.
  const lastRole = chatHistory.at(-1)?.role
  const seenChatLengthRef = useRef(chatHistory.length)
  useLayoutEffect(() => {
    const ownMessageArrived = chatHistory.length > seenChatLengthRef.current && lastRole === 'user'
    seenChatLengthRef.current = chatHistory.length
    if (atBottomRef.current || ownMessageArrived) scrollToBottom()
  }, [chatHistory.length, lastRole, loading, timelineEvents.length, openInquiry?.id, activities.length, activitiesAwaitingAnswer.length])

  // The feed changes size without a new message: the phone's keyboard opens,
  // the phone turns, the dashboard's columns resize; or what is in it grows: the
  // typing dots, an answered question making way, a disclosure opened. Someone
  // reading at the bottom stays there (ai-trainer-ops#347).
  useEffect(() => {
    const container = messagesRef.current
    const content = feedContentRef.current
    if (!container || !content || typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(() => {
      if (atBottomRef.current) container.scrollTop = container.scrollHeight
    })
    observer.observe(container)
    observer.observe(content)
    return () => observer.disconnect()
  }, [])

  const handleMessagesScroll = () => {
    const container = messagesRef.current
    if (!container) return
    const distanceFromBottom = container.scrollHeight - container.scrollTop - container.clientHeight
    const atBottom = distanceFromBottom < 48
    atBottomRef.current = atBottom
    setAwayFromBottom(!atBottom)
    if (container.scrollTop < 96 && olderItemCount > 0) {
      loadOlderItems()
    }
  }

  // A feed too short to scroll gives no scroll event: a wheel toward older
  // messages loads them all the same.
  const handleMessagesWheel = (event: WheelEvent<HTMLDivElement>) => {
    const container = messagesRef.current
    if (event.deltaY < 0 && olderItemCount > 0 && (container?.scrollTop ?? 0) <= 0) {
      loadOlderItems()
    }
  }

  // The coach's last word is a question still open: no reply after it, and no
  // card question taking the turn.
  const lastMessage = displayMessages.at(-1)
  const openReplyQuestion =
    !openInquiry && !loading && lastMessage?.role === 'assistant' && endsWithQuestion(lastMessage.content)
      ? lastMessage
      : undefined

  const renderMessage = (msg: ChatMessage, key: string) => (
    <ChatMessageView
      key={key}
      msg={msg}
      awaitsAnswer={msg === openReplyQuestion}
      lastFailedMessage={lastFailedMessage}
      retryDisabled={loading || !authToken || !userProfile}
      onRetry={(failed) => void sendMessage(failed, { skipAddUserMessage: true })}
    />
  )

  const renderLoadingIndicator = () => (
    <div className="flex justify-start">
      <div className="py-2">
        <div className="flex gap-1">
          <span className="w-2 h-2 bg-gray-400 rounded-full animate-bounce" style={{ animationDelay: '0ms' }} />
          <span className="w-2 h-2 bg-gray-400 rounded-full animate-bounce" style={{ animationDelay: '150ms' }} />
          <span className="w-2 h-2 bg-gray-400 rounded-full animate-bounce" style={{ animationDelay: '300ms' }} />
        </div>
        {slowReply && (
          <div className="mt-1 flex items-center gap-3 text-sm text-gray-500">
            <span>{t('Your coach is still thinking…')}</span>
            <button type="button" onClick={stopWaiting} className={textButton}>
              {t('Stop waiting')}
            </button>
          </div>
        )}
      </div>
    </div>
  )

  const renderTimelineEvent = (event: TimelineEvent) => <TimelineEventView key={event.id} event={event} />

  const handleClearChatHistory = async () => {
    if (!authToken) return
    // One tap took the coach's opening message with it for good: it is written
    // once per account (ai-trainer-ops#224). Asked first, like clearing the memory.
    if (
      typeof window !== 'undefined' &&
      !window.confirm(t("Clear the whole conversation? Your coach's messages will be gone."))
    ) {
      return
    }
    const before = useAppStore.getState().chatHistory
    clearChatHistory()
    try {
      await clearChatHistoryRemote(authToken)
    } catch {
      // Cleared here only, it came back on the next load (ai-trainer-ops#272): put
      // it back now and say so, before anything that arrived meanwhile.
      setChatHistory([...before, ...useAppStore.getState().chatHistory])
      showWarning(t('The conversation could not be cleared. Try again.'))
    }
  }

  return (
    <div className={`${bare ? '' : cardFrame} relative flex flex-col ${className ?? 'h-[28rem]'}`}>
      {/* Header: the card's title and its two tools; bare, the tools alone. */}
      <div
        className={
          bare
            ? 'flex items-center justify-end gap-3 px-1'
            : 'flex items-center justify-between border-b border-gray-100 px-4 py-2'
        }
      >
        {!bare && <span className={cardTitle}>{t('Coach Timeline')}</span>}
        <div className="flex items-center gap-3">
          {coachMemory && (
            <button
              onClick={() => setShowMemory((v) => !v)}
              title={t('Coach memory')}
              aria-pressed={showMemory}
              className={showMemory ? 'text-sm font-medium text-gray-900' : textButton}
            >
              {t('Memory')}
            </button>
          )}
          {chatHistory.length > 0 && (
            // Named, not a bare bin: the ride cards below have a bin of their
            // own (review of 2026-12-20, ai-trainer-ops#391 U9).
            <button
              onClick={() => void handleClearChatHistory()}
              className={`inline-flex items-center gap-1.5 ${textButton}`}
            >
              <Trash2 size={14} aria-hidden="true" />
              {t('Clear chat history')}
            </button>
          )}
        </div>
      </div>

      {/* Stale-refresh warning */}
      {staleRefreshWarning && (
        <p className={`mx-4 mt-2 ${note(true)}`}>
          {t("Couldn't refresh coach state — data may be slightly out of date.")}
        </p>
      )}

      {/* Coach memory panel */}
      {showMemory && coachMemory && (
        <div className="border-b border-gray-100 px-4 py-3 text-sm text-gray-700">
          <p className="mb-1 font-medium text-gray-900">{t("Coach's notes about you")}</p>
          <p className="whitespace-pre-wrap">{shownMemory(coachMemory, t)}</p>
        </div>
      )}

      {/* Oldest at the top, newest at the bottom: conversation exchanges and system
          events (plan updates, recommendations) interleaved by time
          (ai-trainer-ops#345). */}
      <div
        ref={messagesRef}
        aria-label={t('Coach chat messages')}
        onScroll={handleMessagesScroll}
        onWheel={handleMessagesWheel}
        // On a phone the card has no fixed height (the page scrolls): with one,
        // a pinned question left the newest reply a 100 px window under two
        // text boxes (review of 2026-11-01, ai-trainer-ops#338). The feed
        // still scrolls on its own past three quarters of the screen.
        // No browser scroll anchoring: it moved the view when content grew below
        // and fired a scroll that read as the athlete scrolling up. Keeping the
        // place when older items load above is done here, by hand.
        // `relative`: an `sr-only` name in the feed is placed in it, not against
        // the page, where it made the page taller than the screen.
        className={`relative flex-1 overflow-y-auto max-h-[75vh] md:max-h-none [overflow-anchor:none] ${bare ? 'px-1 py-3' : 'p-4'}`}
      >
        <div ref={feedContentRef} className="flex flex-col gap-4">
          {olderItemCount > 0 && (
            <div className="flex justify-center pb-2" data-testid="older-history-fade" aria-hidden="true">
              <div className="h-1 w-16 rounded-full bg-gray-200" />
            </div>
          )}
          {olderItemCount === 0 && feedStart}

          {shownFeedItems.map((item, itemIndex) =>
            item.type === 'event' ? (
              renderTimelineEvent(item.event)
            ) : item.type === 'activity' ? (
              <div key={item.id}>{item.activity.node}</div>
            ) : (
              <div key={item.id} className="flex flex-col gap-2">
                {item.exchange.messages.map((msg, messageIndex) =>
                  renderMessage(msg, `${item.id}-${messageIndex}`),
                )}
                {itemIndex === shownFeedItems.length - 1 && showLoadingInLatestExchange && renderLoadingIndicator()}
              </div>
            ),
          )}
          {activitiesAwaitingAnswer.map((activity) => (
            <div key={activity.id}>{activity.node}</div>
          ))}
          {openInquiry && (
            <CoachQuestion
              inquiry={openInquiry}
              onAnswer={(answer, option) => handleInquiryAnswer(openInquiry, answer, option)}
              onSkip={() => handleInquirySkip(openInquiry)}
            />
          )}
          {loading && !showLoadingInLatestExchange && renderLoadingIndicator()}
        </div>
      </div>

      {awayFromBottom && (
        <button
          type="button"
          onClick={scrollToBottom}
          className={`absolute bottom-20 left-1/2 -translate-x-1/2 inline-flex items-center gap-1 rounded-full border border-gray-200 bg-white px-3 py-1 text-xs shadow-sm ${textButton}`}
        >
          <ArrowDown size={12} aria-hidden="true" />
          {t('Newest')}
        </button>
      )}

      {/* Input */}
      <div
        className={
          bare
            ? 'flex items-end gap-2 rounded-2xl border border-gray-200 bg-white p-2 shadow-xs focus-within:border-amber-500 focus-within:ring-2 focus-within:ring-amber-500/30'
            : 'flex gap-2 border-t border-gray-100 p-3'
        }
      >
        {(onAddActivity || onAddRace) && (
          <AddMenu onAddActivity={onAddActivity} onAddRace={onAddRace} quiet={bare} />
        )}
        <textarea
          ref={textareaRef}
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey && enterSends()) {
              e.preventDefault()
              void sendMessage()
            }
          }}
          placeholder={t('Ask your coach...')}
          aria-label={t('Message to coach')}
          rows={1}
          className={
            bare
              ? 'min-h-10 flex-1 resize-none border-0 bg-transparent px-2 py-2 text-base text-gray-900 sm:text-sm placeholder:text-gray-400 focus:outline-none'
              : `flex-1 resize-none ${inputClass}`
          }
        />
        <button
          onClick={() => void sendMessage()}
          disabled={loading || !input.trim()}
          aria-label={t('Send message')}
          // In the bar, the one filled button: amber, dark icon for contrast.
          className={bare ? sendInBar : button}
        >
          <Send size={16} />
        </button>
      </div>

    </div>
  )
}

/** "+": what the athlete adds besides words (ai-trainer-ops#353). A plain
 *  disclosure with two buttons; Escape or a choice closes it. */
function AddMenu({
  onAddActivity,
  onAddRace,
  quiet = false,
}: {
  onAddActivity?: () => void
  onAddRace?: () => void
  /** Inside the input bar: no outline of its own. */
  quiet?: boolean
}) {
  const t = useT()
  const [open, setOpen] = useState(false)
  const choose = (action?: () => void) => {
    setOpen(false)
    action?.()
  }
  return (
    <div
      className="relative"
      onKeyDown={(event) => {
        if (event.key === 'Escape') setOpen(false)
      }}
    >
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        aria-expanded={open}
        aria-controls="chat-add-menu"
        aria-label={t('Add an activity or a race')}
        title={t('Add an activity or a race')}
        className={quiet ? plusInBar : `${button} min-w-10 justify-center`}
      >
        <Plus size={16} aria-hidden="true" />
      </button>
      {open && (
        <div
          id="chat-add-menu"
          className="absolute bottom-full left-0 z-10 mb-2 flex w-48 flex-col rounded-xl border border-gray-200 bg-white p-1 shadow-sm"
        >
          {onAddActivity && (
            <button type="button" onClick={() => choose(onAddActivity)} className="min-h-10 rounded-lg px-3 text-left text-sm text-gray-900 hover:bg-gray-50">
              {t('Add activity')}
            </button>
          )}
          {onAddRace && (
            <button type="button" onClick={() => choose(onAddRace)} className="min-h-10 rounded-lg px-3 text-left text-sm text-gray-900 hover:bg-gray-50">
              {t('Add race')}
            </button>
          )}
        </div>
      )}
    </div>
  )
}
