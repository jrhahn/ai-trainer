import { useState } from 'react'
import { ThumbsDown, ThumbsUp } from 'lucide-react'
import { useAppStore } from '../store/useAppStore'
import { flagWrong } from '../services/user'
import { useT } from '../i18n'
import { button, iconButton, input, note, textButton } from './ui'

/** How much of a flagged reply the message to the coach quotes. */
const QUOTE_MAX = 80

/** What the server keeps of a long reply; it refuses more. */
const EXCERPT_MAX = 4000
const NOTE_MAX = 1000

/** Thumbs up or down on a coach reply or a planned day.
 *
 * Down is "this is wrong" (ai-trainer-ops#94): a tester with little patience
 * does not write an email, so the tap is the whole report and the note is
 * optional. Up is kept beside it as a "good". What was rated goes along as the
 * athlete saw it, because a reply's live timestamp and a day the next plan run
 * rewrites cannot find it again later.
 *
 * Two quiet thumbs since the owner's call of 2026-12-04: the words "This is
 * wrong" under every reply implied that something was.
 */
export default function WrongFlag({
  target,
  flagRef,
  excerpt,
}: {
  target: 'reply' | 'day'
  /** The reply's timestamp, or the day's date and slot. Not `ref`: React keeps that one. */
  flagRef: string
  excerpt: string
}) {
  const t = useT()
  const authToken = useAppStore((s) => s.authToken)
  const setPendingCoachMessage = useAppStore((s) => s.setPendingCoachMessage)
  const [state, setState] = useState<'idle' | 'open' | 'sending' | 'sent' | 'told' | 'liked'>('idle')
  const [noteText, setNoteText] = useState('')
  const [error, setError] = useState('')
  const [sentWithNote, setSentWithNote] = useState(false)

  if (!authToken) return null

  if (state === 'told') {
    return (
      <p role="status" className={`mt-2 ${note(true)}`}>
        {t('Thanks. Your note went to your coach as well.')}
      </p>
    )
  }

  if (state === 'sent') {
    // The flag reaches the operator, not the plan: a tester who flags a wrong
    // day expects it fixed. With a note, one more tap gives it to the coach,
    // who can change the plan (review of 2026-11-01, ai-trainer-ops#338 F10).
    const tellCoach = () => {
      const said = noteText.trim()
      const [title] = excerpt.split('\n')
      const quote = excerpt.length > QUOTE_MAX ? `${excerpt.slice(0, QUOTE_MAX).trimEnd()} …` : excerpt
      setPendingCoachMessage(
        target === 'day'
          ? t('About {title} on {date}: {note}', { title, date: flagRef.split('#')[0], note: said })
          : t('About your answer “{quote}”: {note}', { quote, note: said }),
      )
      setState('told')
    }
    return (
      <div role="status" className={`mt-2 ${note(true)}`}>
        {sentWithNote ? t('Thanks. We see what you flagged, and your note.') : t('Thanks. We see what you flagged.')}
        {sentWithNote && (
          <>
            {' '}
            <button type="button" onClick={tellCoach} className={textButton}>
              {t('Tell your coach too')}
            </button>
          </>
        )}
      </div>
    )
  }

  if (state === 'idle' || state === 'liked') {
    const liked = state === 'liked'
    const like = async () => {
      setState('liked')
      setError('')
      try {
        await flagWrong(authToken, { target, verdict: 'good', ref: flagRef, excerpt: excerpt.slice(0, EXCERPT_MAX) })
      } catch (e) {
        setState('idle')
        setError(e instanceof Error ? e.message : t('It could not be sent.'))
      }
    }
    return (
      <div className="mt-1 flex items-center gap-0.5" role="group" aria-label={t('How was this?')}>
        <button
          type="button"
          onClick={() => void like()}
          disabled={liked}
          aria-pressed={liked}
          aria-label={target === 'day' ? t('This session fits') : t('Good answer')}
          title={target === 'day' ? t('This session fits') : t('Good answer')}
          className={liked ? 'inline-flex min-h-10 min-w-10 shrink-0 items-center justify-center rounded-lg text-amber-600' : iconButton}
        >
          <ThumbsUp size={14} aria-hidden="true" fill={liked ? 'currentColor' : 'none'} />
        </button>
        {!liked && (
          <button
            type="button"
            onClick={() => setState('open')}
            aria-label={t('Something is off')}
            title={t('Something is off')}
            className={iconButton}
          >
            <ThumbsDown size={14} aria-hidden="true" />
          </button>
        )}
        {liked && (
          <span role="status" className="text-xs text-gray-500">
            {t('Thanks')}
          </span>
        )}
        {error && (
          <p role="alert" className={note(false)}>
            {t(error)}
          </p>
        )}
      </div>
    )
  }

  const send = async () => {
    setState('sending')
    setError('')
    try {
      await flagWrong(authToken, { target, ref: flagRef, excerpt: excerpt.slice(0, EXCERPT_MAX), note: noteText.trim() || undefined })
      setSentWithNote(noteText.trim() !== '')
      setState('sent')
    } catch (e) {
      setError(e instanceof Error ? e.message : t('It could not be sent.'))
      setState('open')
    }
  }

  return (
    <div className="mt-2 space-y-2">
      <textarea
        value={noteText}
        onChange={(e) => setNoteText(e.target.value)}
        maxLength={NOTE_MAX}
        rows={2}
        aria-label={t('What is wrong? (optional)')}
        placeholder={t('What is wrong? (optional)')}
        className={input}
      />
      {error && (
        <p role="alert" className={note(false)}>
          {t(error)}
        </p>
      )}
      <div className="flex items-center gap-3">
        <button type="button" onClick={() => void send()} disabled={state === 'sending'} className={button}>
          {t('Send')}
        </button>
        <button type="button" onClick={() => setState('idle')} className={textButton}>
          {t('Cancel')}
        </button>
      </div>
    </div>
  )
}
